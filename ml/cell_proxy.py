"""Loopback-only forwarder into a Docker internal network without general egress."""
import argparse,asyncio,ipaddress
async def serve(address,port,subnet,idle_timeout=35,connection_timeout=40,*,max_connections=8):
    if not 1<=idle_timeout<=900 or not idle_timeout<=connection_timeout<=1200:raise ValueError('Proxy deadlines must be positive and bounded')
    if type(max_connections)is not int or not 1<=max_connections<=128:raise ValueError('Proxy admission must be bounded')
    network=ipaddress.ip_network(subnet)
    if not network.is_private or network.prefixlen<16 or ipaddress.ip_address(address) not in network:raise ValueError('Only the dedicated inspected private cell network may be forwarded')
    loop=asyncio.get_running_loop();tasks=set()
    async def close(writer,deadline):
        writer.close()
        remaining=deadline-loop.time()
        if remaining<=0:
            writer.transport.abort();return
        try:await asyncio.wait_for(writer.wait_closed(),min(.25,remaining))
        except (OSError,asyncio.TimeoutError):writer.transport.abort()
        except BaseException:
            writer.transport.abort();raise
    async def forward(reader,writer,deadline):
        remote=None;copies=[]
        try:
            async with asyncio.timeout_at(deadline):
                incoming,remote=await asyncio.wait_for(asyncio.open_connection(address,port),min(2,deadline-loop.time()))
                async def copy(source,target):
                    while True:
                        block=await asyncio.wait_for(source.read(65536),idle_timeout)
                        if not block:
                            if target.can_write_eof():
                                target.write_eof();await asyncio.wait_for(target.drain(),idle_timeout)
                            return
                        target.write(block);await asyncio.wait_for(target.drain(),idle_timeout)
                copies=[asyncio.create_task(copy(reader,remote)),asyncio.create_task(copy(incoming,writer))]
                await asyncio.gather(*copies)
        except (OSError,asyncio.TimeoutError):pass
        finally:
            for task in copies:task.cancel()
            if copies:await asyncio.gather(*copies,return_exceptions=True)
            try:await close(writer,deadline)
            finally:
                if remote:await close(remote,deadline)
    def accept(reader,writer):
        # No coroutine is created for excess connections and no permit queue
        # exists. The deadline begins before the forwarding task can run.
        if len(tasks)>=max_connections:
            writer.transport.abort();return
        task=asyncio.create_task(forward(reader,writer,loop.time()+connection_timeout))
        tasks.add(task);task.add_done_callback(tasks.discard)
    server=await asyncio.start_server(accept,'127.0.0.1',port,backlog=max_connections)
    try:
        # start_server is already accepting. Server.serve_forever/__aexit__
        # would await active clients before our owned-task cleanup on cancel.
        await asyncio.Event().wait()
    finally:
        server.close()
        pending=list(tasks)
        for task in pending:task.cancel()
        if pending:await asyncio.gather(*pending,return_exceptions=True)
        await server.wait_closed()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--address',required=True);p.add_argument('--port',type=int,required=True);p.add_argument('--subnet',required=True);p.add_argument('--idle-timeout',type=float,default=35);p.add_argument('--connection-timeout',type=float,default=40);a=p.parse_args();asyncio.run(serve(a.address,a.port,a.subnet,a.idle_timeout,a.connection_timeout))
