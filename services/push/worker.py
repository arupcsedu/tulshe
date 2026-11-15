"""Explicit sender entry point. Merely running --once never contacts a vendor."""
import argparse
import json
import logging
import time
from .runtime import create_service

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');parser.add_argument('--allow-network',action='store_true');args=parser.parse_args()
    # Dedicated process: do not instrument HTTP client URLs (APNs token path).
    for name in ('httpx','httpcore'):logging.getLogger(name).setLevel(logging.CRITICAL)
    from services.api.db import transaction
    service=create_service(transaction,with_transports=args.allow_network)
    if not args.allow_network or not service.policy.delivery_enabled:
        print(json.dumps({'status':'disabled','outbound_send':False}));return
    while True:
        status=service.dispatch_once(allow_network=True)
        print(json.dumps({'status':status}))
        if args.once:return
        if status in {'idle','disabled'}:time.sleep(1)

if __name__=='__main__':main()
