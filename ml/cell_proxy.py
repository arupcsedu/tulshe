"""Loopback-only forwarder into a Docker internal network without general egress."""
import argparse,asyncio,ipaddress
async def serve(address,port,subnet,idle_timeout=35,connection_timeout=40):
    if not 1<=idle_timeout<=900 or not idle_timeout<=connection_timeout<=1200:raise ValueError('Proxy deadlines must be positive and bounded')
    network=ipaddress.ip_network(subnet)
    if not network.is_private or network.prefixlen<16 or ipaddress.ip_address(address) not in network:raise ValueError('Only the dedicated inspected private cell network may be forwarded')
    semaphore=asyncio.Semaphore(8)
    async def forward(reader,writer):
        async with semaphore:
            remote=None
            try:
                incoming,remote=await asyncio.wait_for(asyncio.open_connection(address,port),2)
                async def copy(source,target):
                    while block:=await asyncio.wait_for(source.read(65536),idle_timeout):target.write(block);await target.drain()
                await asyncio.wait_for(asyncio.gather(copy(reader,remote),copy(incoming,writer)),connection_timeout)
            except (OSError,asyncio.TimeoutError):pass
            finally:
                writer.close()
                if remote:remote.close()
    server=await asyncio.start_server(forward,'127.0.0.1',port)
    async with server:await server.serve_forever()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--address',required=True);p.add_argument('--port',type=int,required=True);p.add_argument('--subnet',required=True);p.add_argument('--idle-timeout',type=float,default=35);p.add_argument('--connection-timeout',type=float,default=40);a=p.parse_args();asyncio.run(serve(a.address,a.port,a.subnet,a.idle_timeout,a.connection_timeout))
