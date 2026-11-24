"""Instance-owned lifetime bounds for the pinned private HTTP MCP servers.

This module never invokes a provider tool. Session expiry retires an idle
transport; durable supplier-operation state remains in the existing gateway.
"""
import asyncio
from contextlib import asynccontextmanager,AsyncExitStack
from contextvars import ContextVar
from dataclasses import dataclass
import inspect
import json
import math
from numbers import Real
import time
from types import MethodType

_RESERVATION=ContextVar('tulshe_mcp_session_reservation',default=None)
_TRANSPORT=ContextVar('tulshe_mcp_transport_slot',default=None)
_SCOPE_SLOT='_tulshe_private_mcp_slot'
CLOSE_WAIT_SECONDS=2.0
SHUTDOWN_SECONDS=5.0


@dataclass(frozen=True)
class SessionPolicy:
    max_sessions:int=64
    idle_timeout_seconds:float=120

    def __post_init__(self):
        if type(self.max_sessions) is not int or not 1<=self.max_sessions<=256:
            raise ValueError('Private MCP session capacity must be an integer from 1 to 256')
        value=self.idle_timeout_seconds
        if isinstance(value,bool) or not isinstance(value,Real) or not 1<=value<=3600 or not math.isfinite(value):
            raise ValueError('Private MCP idle duration must be finite and between 1 and 3600 seconds')
        object.__setattr__(self,'idle_timeout_seconds',float(value))

    @property
    def sweep_interval(self):return min(1.0,self.idle_timeout_seconds/4.0)


@dataclass(eq=False)
class _Slot:
    number:int
    owner:object
    last_activity:float
    state:str='reserved'
    http_active:int=1
    logical_active:int=0
    transport:object=None
    session:object=None
    session_id:str|None=None
    connect_started:bool=False
    connect_exited:bool=False
    close_task:asyncio.Task|None=None
    close_error:BaseException|None=None
    close_reported:bool=False
    terminate_done:asyncio.Event|None=None
    connect_done:asyncio.Event|None=None

    @property
    def queued(self):return self.session is not None and bool(self.session._in_flight)

    @property
    def active(self):return bool(self.http_active or self.logical_active or (not self.connect_exited and self.queued))


class SessionBounds:
    def __init__(self,manager,*,policy=None,clock=None,path='/mcp'):
        self.manager=manager;self.policy=SessionPolicy() if policy is None else policy
        if not isinstance(self.policy,SessionPolicy):raise ValueError('A server-owned SessionPolicy is required')
        self.clock=time.monotonic if clock is None else clock
        if not callable(self.clock):raise ValueError('A monotonic clock is required')
        self.path=path;self._slots={};self._next=0;self._lock=asyncio.Lock()
        self.accepting=False;self._sweeper=None;self._bound=False
        self.admitted=0;self.rejected=0;self.expired=0;self.termination_faults=0;self.shutdown_incomplete=False

    def _now(self):
        value=self.clock()
        if isinstance(value,bool) or not isinstance(value,Real) or not math.isfinite(value):raise RuntimeError('Private MCP monotonic clock is invalid')
        return float(value)

    def snapshot(self):
        values=list(self._slots.values())
        return {'capacity':self.policy.max_sessions,'idle_timeout_seconds':self.policy.idle_timeout_seconds,
            'slots':len(values),'reserved':sum(s.state=='reserved' for s in values),
            'initialized':sum(s.state=='initialized' for s in values),'closing':sum(s.state=='closing' for s in values),
            'http_active':sum(s.http_active for s in values),'logical_active':sum(s.logical_active for s in values),
            'queued_sessions':sum(s.queued for s in values),'close_tasks':sum(s.close_task is not None and not s.close_task.done() for s in values),
            'sweeper_running':self._sweeper is not None and not self._sweeper.done(),'termination_faults':self.termination_faults,
            'admitted':self.admitted,'rejected':self.rejected,'expired':self.expired,'accepting':self.accepting,
            'shutdown_incomplete':self.shutdown_incomplete}

    async def _response(self,send,status,code=None):
        headers=[(b'cache-control',b'no-store')]
        body=b''
        if code:
            headers.append((b'content-type',b'application/json'))
            body=json.dumps({'error':{'code':code,'message':'The private MCP session limit is reached.' if status==429 else 'The private MCP server is stopping.'}},separators=(',',':')).encode()
        if status==429:headers.append((b'retry-after',b'1'))
        await send({'type':'http.response.start','status':status,'headers':headers})
        await send({'type':'http.response.body','body':body})

    async def handle(self,app,scope,receive,send,sessions):
        """Called only after authentication and the existing GET/unknown checks."""
        if scope.get('path')!=self.path:return await app(scope,receive,send)
        slot=None;reservation=False;status=None
        async with self._lock:
            if sessions:
                transport=self.manager._server_instances.get(sessions[0].decode('ascii',errors='replace'))
                slot=getattr(transport,'_tulshe_slot',None)
                if slot is None or slot.owner is not self or slot.state=='closing':status=404
                elif not self.accepting:status=503
                else:slot.http_active+=1
            elif not self.accepting:status=503
            elif len(self._slots)>=self.policy.max_sessions:
                self.rejected+=1;status=429
            else:
                self._next+=1;slot=_Slot(self._next,self,self._now())
                self._slots[slot.number]=slot;reservation=True;self.admitted+=1
        if status is not None:
            return await self._response(send,status,'MCP_SESSION_LIMIT' if status==429 else 'MCP_SERVICE_STOPPING' if status==503 else None)
        scoped=dict(scope);scoped[_SCOPE_SLOT]=slot
        token=_RESERVATION.set((self,slot)) if reservation else None
        response_status=None
        async def observed_send(message):
            nonlocal response_status
            if message['type']=='http.response.start':response_status=message['status']
            await send(message)
        try:return await app(scoped,receive,observed_send)
        except BaseException:
            if reservation and slot.transport is not None and not slot.logical_active and not slot.queued:self._start_close(slot)
            raise
        finally:
            if token is not None:_RESERVATION.reset(token)
            slot.http_active-=1;slot.last_activity=self._now()
            if slot.transport is None:self._slots.pop(slot.number,None)
            else:
                if reservation and response_status is not None and response_status>=400 and not slot.active:self._start_close(slot)
                self._release(slot)

    def attach(self,key,transport):
        reservation=_RESERVATION.get()
        if (not reservation or reservation[0] is not self or reservation[1].number not in self._slots
            or reservation[1].transport is not None):raise RuntimeError('MCP transport has no owned admission reservation')
        slot=reservation[1];slot.transport=transport;slot.session_id=key;slot.state='initialized'
        slot.terminate_done=asyncio.Event();slot.connect_done=asyncio.Event()
        transport._tulshe_slot=slot
        original_connect=transport.connect;original_terminate=transport.terminate
        slot._original_terminate=original_terminate
        bounds=self
        @asynccontextmanager
        async def connect(instance):
            slot.connect_started=True
            try:
                async with original_connect() as streams:
                    token=_TRANSPORT.set(slot)
                    try:yield streams
                    finally:_TRANSPORT.reset(token)
            finally:
                slot.connect_exited=True;slot.connect_done.set();bounds._release(slot)
        async def terminate(instance):
            bounds._start_close(slot)
            # DELETE awaits the transport close call, not its own HTTP cleanup.
            # Waiting for connect exit here would deadlock its active HTTP pin.
            await slot.terminate_done.wait()
            if slot.close_error is not None:raise slot.close_error
        transport.connect=MethodType(connect,transport);transport.terminate=MethodType(terminate,transport)

    def bind_server(self,server):
        original=server._handle_request
        if tuple(inspect.signature(original).parameters)!=('message','req','session','lifespan_context','raise_exceptions'):
            raise RuntimeError('Review the pinned SDK request-handler signature before changing it')
        bounds=self
        original_run=server.run
        if tuple(inspect.signature(original_run).parameters)!=('read_stream','write_stream','initialization_options','raise_exceptions','stateless'):
            raise RuntimeError('Review the pinned SDK session-run signature before changing it')
        async def run(instance,read_stream,write_stream,initialization_options,raise_exceptions=False,stateless=False):
            slot=_TRANSPORT.get()
            if slot is None or slot.owner is not bounds:
                return await original_run(read_stream,write_stream,initialization_options,raise_exceptions,stateless)
            # MCP1.21.0 Server.run scheduling, with one association before its
            # first incoming-message iteration. Wrapping a scheduled handler
            # cannot cover work queued before that handler begins.
            import anyio
            from mcp.server.session import ServerSession
            async with AsyncExitStack() as stack:
                lifespan_context=await stack.enter_async_context(instance.lifespan(instance))
                session=await stack.enter_async_context(ServerSession(read_stream,write_stream,initialization_options,stateless=stateless))
                slot.session=session
                async with anyio.create_task_group() as group:
                    async for incoming in session.incoming_messages:
                        group.start_soon(instance._handle_message,incoming,session,lifespan_context,raise_exceptions)
        async def request(instance,message,req,session,lifespan_context,raise_exceptions):
            metadata=message.message_metadata
            context=getattr(metadata,'request_context',None)
            slot=context.scope.get(_SCOPE_SLOT) if context is not None else None
            if slot is None:return await original(message,req,session,lifespan_context,raise_exceptions)
            if slot.owner is not bounds or slot.number not in bounds._slots or slot.state=='closing':
                # A queued handler may reach us after its disconnected HTTP
                # request was retired. No tool body has run, so do not dispatch.
                from mcp.types import ErrorData
                import anyio
                try:await message.respond(ErrorData(code=-32000,message='The private MCP session expired.'))
                except (anyio.BrokenResourceError,anyio.ClosedResourceError):pass
                return
            slot.session=session;slot.logical_active+=1
            try:return await original(message,req,session,lifespan_context,raise_exceptions)
            finally:
                slot.logical_active-=1;slot.last_activity=bounds._now();bounds._release(slot)
        server._handle_request=MethodType(request,server)
        server.run=MethodType(run,server)

    def _fault(self,slot):
        if not slot.close_reported:slot.close_reported=True;self.termination_faults+=1

    def _release(self,slot):
        if (not slot.connect_exited or slot.active or (slot.close_task is not None and not slot.close_task.done())):return
        registry=self.manager._server_instances
        if registry.get(slot.session_id) is slot.transport:registry.pop(slot.session_id,None)
        self._slots.pop(slot.number,None)

    def _start_close(self,slot):
        if slot.close_task is not None:return slot.close_task
        slot.state='closing'
        async def close():
            try:
                await slot._original_terminate()
                slot.terminate_done.set()
                await slot.connect_done.wait()
            except BaseException as error:
                slot.close_error=error;slot.terminate_done.set();self._fault(slot)
                raise
        slot.close_task=asyncio.create_task(close(),name='tulshe-mcp-close')
        def completed(task):
            try:task.exception()
            except asyncio.CancelledError:pass
            self._release(slot)
        slot.close_task.add_done_callback(completed)
        return slot.close_task

    async def sweep_once(self):
        async with self._lock:
            now=self._now();tasks=[]
            for slot in list(self._slots.values()):
                if slot.state!='initialized' or slot.active or now<slot.last_activity+self.policy.idle_timeout_seconds:continue
                self.expired+=1;tasks.append(self._start_close(slot))
        if tasks:
            _done,pending=await asyncio.wait(tasks,timeout=CLOSE_WAIT_SECONDS)
            for slot in self._slots.values():
                if slot.close_task in pending:self._fault(slot)
        return self.snapshot()

    async def _sweep(self):
        try:
            while True:
                await asyncio.sleep(self.policy.sweep_interval)
                await self.sweep_once()
        except asyncio.CancelledError:raise
        except Exception:
            self.accepting=False;self.shutdown_incomplete=True
            raise

    async def shutdown(self):
        deadline=asyncio.get_running_loop().time()+SHUTDOWN_SECONDS
        self.accepting=False
        if self._sweeper is not None:
            self._sweeper.cancel()
            try:await self._sweeper
            except asyncio.CancelledError:pass
            except Exception:self.shutdown_incomplete=True
        for slot in list(self._slots.values()):
            if slot.transport is not None and not slot.active:self._start_close(slot)
        tasks=[s.close_task for s in self._slots.values() if s.close_task is not None and not s.close_task.done()]
        if tasks:
            # Reserve the final second for joining cancellation of our own
            # cleanup runners; do not confuse this with interrupting SDK work.
            _done,pending=await asyncio.wait(tasks,timeout=max(0,deadline-asyncio.get_running_loop().time()-1))
            if pending:
                self.shutdown_incomplete=True
                for slot in self._slots.values():
                    if slot.close_task in pending:self._fault(slot);slot.close_task.cancel()
                _joined,unfinished=await asyncio.wait(pending,timeout=max(0,deadline-asyncio.get_running_loop().time()))
                if unfinished:self.shutdown_incomplete=True
        if self._slots:self.shutdown_incomplete=True

    def bind_lifespan(self,app):
        if self._bound:raise RuntimeError('MCP bounds already own a lifespan')
        self._bound=True;original=app.router.lifespan_context;bounds=self
        @asynccontextmanager
        async def lifespan(instance):
            async with original(instance) as state:
                bounds.accepting=True;bounds._sweeper=asyncio.create_task(bounds._sweep(),name='tulshe-mcp-sweep')
                try:yield state
                finally:
                    import anyio
                    with anyio.CancelScope(shield=True):await bounds.shutdown()
        app.router.lifespan_context=lifespan
