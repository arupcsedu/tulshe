"""Prevent raw exception/DB failing-row text from reaching server tracebacks."""
import json,logging
from starlette.exceptions import HTTPException
from .telemetry import telemetry

LOG=logging.getLogger('tulshe.safe_errors')
CLASSES={'DatabaseError','IntegrityError','ForeignKeyViolation','UniqueViolation','UndefinedTable','OperationalError','SerializationFailure','DeadlockDetected','ValueError','RuntimeError','TimeoutError','Exception','KeyError','TypeError','PermissionError','FileNotFoundError','EncryptionError'}

class SafeErrorBoundary:
    def __init__(self,app):self.app=app
    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        started=False;finished=False
        async def observed(message):
            nonlocal started,finished
            if message['type']=='http.response.start':started=True
            elif message['type']=='http.response.body' and not message.get('more_body',False):finished=True
            await send(message)
        try:await self.app(scope,receive,observed)
        except HTTPException:raise # Typed API errors remain the app exception handler's responsibility.
        except Exception as error:
            name=type(error).__name__;name=name if name in CLASSES else 'UnhandledError'
            # Never use exc_info, repr(error), error.args, request URL or body.
            LOG.error('unhandled_request_failure class=%s',name)
            try:telemetry().count('tulshe_request_failures',attributes={'stage':'api','status':'error','method':scope.get('method','unknown')})
            except Exception:pass
            if not started:
                body=json.dumps({'error':{'code':'request_failed','message':'The service could not complete this request. Retry using the same request key.'}},separators=(',',':')).encode()
                await send({'type':'http.response.start','status':500,'headers':[(b'content-type',b'application/json'),(b'cache-control',b'private, no-store'),(b'x-content-type-options',b'nosniff')]})
                await send({'type':'http.response.body','body':body})
            elif not finished:
                # A partial stream cannot change its HTTP status. End it without
                # exposing internal details; clients resume from durable state.
                try:await send({'type':'http.response.body','body':b'','more_body':False})
                except Exception:pass
