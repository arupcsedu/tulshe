"""Loopback TCP forwarding into the inspected no-egress conditioning network."""
import argparse,asyncio,ipaddress
async def serve(address,port,subnet):
 network=ipaddress.ip_network(subnet)
 if not network.is_private or network.prefixlen<16 or ipaddress.ip_address(address) not in network:raise ValueError('Only the inspected dedicated private cell network is allowed')
 slots=asyncio.Semaphore(16)
 async def forward(reader,writer):
  remote=None;tasks=[]
  async with slots:
   try:
    incoming,remote=await asyncio.wait_for(asyncio.open_connection(address,port),2)
    async def copy(source,target):
     while block:=await asyncio.wait_for(source.read(65536),35):target.write(block);await target.drain()
    tasks=[asyncio.create_task(copy(reader,remote)),asyncio.create_task(copy(incoming,writer))]
    await asyncio.wait(tasks,timeout=90,return_when=asyncio.FIRST_COMPLETED)
   except (OSError,asyncio.TimeoutError):pass
   finally:
    for task in tasks:task.cancel()
    await asyncio.gather(*tasks,return_exceptions=True)
    for stream in [writer,remote]:
     if stream:
      stream.close()
      try:await stream.wait_closed()
      except OSError:pass
 server=await asyncio.start_server(forward,'127.0.0.1',port)
 async with server:await server.serve_forever()
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--address',required=True);parser.add_argument('--port',required=True,type=int);parser.add_argument('--subnet',required=True);args=parser.parse_args();asyncio.run(serve(args.address,args.port,args.subnet))
