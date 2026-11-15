"""Loopback forwarder to the owned Docker internal network, with no egress route."""
import argparse,asyncio,ipaddress
async def serve(address,port,subnet):
 network=ipaddress.ip_network(subnet)
 if not network.is_private or network.prefixlen<16 or ipaddress.ip_address(address) not in network:raise ValueError('Only the inspected private retrieval subnet is allowed')
 slots=asyncio.Semaphore(4)
 async def forward(reader,writer):
  async with slots:
   remote=None
   try:
    incoming,remote=await asyncio.wait_for(asyncio.open_connection(address,port),2)
    async def copy(source,target):
     while block:=await asyncio.wait_for(source.read(65536),190):target.write(block);await target.drain()
    await asyncio.wait_for(asyncio.gather(copy(reader,remote),copy(incoming,writer)),200)
   except (OSError,asyncio.TimeoutError):pass
   finally:
    writer.close()
    if remote:remote.close()
 server=await asyncio.start_server(forward,'127.0.0.1',port)
 async with server:await server.serve_forever()
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--address',required=True);p.add_argument('--port',type=int,default=18120);p.add_argument('--subnet',required=True);a=p.parse_args();asyncio.run(serve(a.address,a.port,a.subnet))
