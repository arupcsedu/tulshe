"""Owned subprocess peer for actual SDK disconnect tests; never a paid client."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main(args):
    token=Path(args.token_file).read_text().strip()
    async with streamablehttp_client(args.url,headers={'Authorization':'Bearer '+token}) as (read,write,ident):
        async with ClientSession(read,write) as session:
            await session.initialize()
            def output(value):
                destination=Path(args.output);temporary=destination.with_suffix('.new');temporary.write_text(json.dumps(value));os.replace(temporary,destination)
            output({'session_id':ident(),'initialized':True})
            if args.tool:
                arguments=json.loads(Path(args.arguments_file).read_text()) if args.arguments_file else {}
                value=await session.call_tool(args.tool,arguments)
                output({'session_id':ident(),'initialized':True,'result':value.model_dump(mode='json')})
                if args.hold_after_result:await asyncio.Event().wait()
            else:await asyncio.Event().wait()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--url',required=True);parser.add_argument('--token-file',required=True);parser.add_argument('--output',required=True);parser.add_argument('--tool');parser.add_argument('--arguments-file');parser.add_argument('--hold-after-result',action='store_true');args=parser.parse_args()
    assert args.url.startswith('http://127.0.0.1:')
    asyncio.run(main(args))
