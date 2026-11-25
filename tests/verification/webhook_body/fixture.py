"""Actual source server with fail-closed DB/business/upstream guards; no startup on import."""
from __future__ import annotations
import argparse
import asyncio
import hashlib
import importlib
import json
import os
from pathlib import Path
import socket
import signal
import sys
import time

SCOPE = 'isolated-synthetic-webhook-body-probe'
ROOT = Path(__file__).resolve().parents[3]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def private_json(path, value):
    with Path(path).open('x') as stream:
        os.fchmod(stream.fileno(), 0o600)
        json.dump(value, stream, indent=2)
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--settings', type=Path, required=True)
    args = parser.parse_args()
    if os.environ.get('TULSHE_WEBHOOK_BODY_CHILD') != '1':
        raise RuntimeError('No coordinator execution release')
    if args.settings.is_symlink() or args.settings.stat().st_mode & 0o077:
        raise RuntimeError('Private coordinator settings required')
    cfg = json.loads(args.settings.read_text())
    root, folder = Path(cfg['source_root']), Path(cfg['run_root'])
    if (cfg['scope'] != SCOPE or root != ROOT
            or Path(os.environ['TULSHE_DATA_ROOT']).resolve() != folder / 'data'
            or os.environ.get('TULSHE_PROFILE') != 'cpu-dev'
            or os.environ.get('DATABASE_URL') != 'postgresql://synthetic:synthetic@127.0.0.1:1/unreachable'
            or os.environ.get('TULSHE_PAYMENT_SANDBOX_ENABLED') != '0'
            or os.environ.get('TULSHE_PAYMENT_POLICY_FILE') is not None
            or not os.environ.get('TULSHE_FIXTURE_WEBHOOK_SECRET', '').startswith('synthetic-probe-')
            or not os.environ.get('TULSHE_SIGNING_KEY', '').startswith('synthetic-probe-')):
        raise RuntimeError('Explicit synthetic environment required')
    for relative, expected in cfg['source_sha256'].items():
        if digest(root / relative) != expected:
            raise RuntimeError('Actual API source changed before import')
    sys.path.insert(0, str(root))
    counters = dict.fromkeys(['database', 'transaction', 'migration', 'reducer',
                             'payment_secret', 'vendor', 'http', 'socket', 'subprocess'], 0)
    inventory = []

    def blocked(kind, name):
        inventory.append(name)
        def reject(*args, **kwargs):
            counters[kind] += 1
            raise RuntimeError('Synthetic probe guard: ' + kind)
        return reject

    # Install transport/DB fences before importing any application module.
    import subprocess
    socket.socket.connect = blocked('socket', 'socket.socket.connect')
    socket.socket.connect_ex = blocked('socket', 'socket.socket.connect_ex')
    socket.create_connection = blocked('socket', 'socket.create_connection')
    subprocess.Popen = blocked('subprocess', 'subprocess.Popen')
    os.system = blocked('subprocess', 'os.system')
    import http.client
    import urllib.request
    import httpx
    http.client.HTTPConnection.connect = blocked('http', 'http.client.HTTPConnection.connect')
    urllib.request.urlopen = blocked('http', 'urllib.request.urlopen')
    httpx.Client.send = blocked('http', 'httpx.Client.send')
    httpx.AsyncClient.send = blocked('http', 'httpx.AsyncClient.send')
    import psycopg
    psycopg.connect = blocked('database', 'psycopg.connect')
    psycopg.Connection.connect = blocked('database', 'psycopg.Connection.connect')
    psycopg.AsyncConnection.connect = blocked('database', 'psycopg.AsyncConnection.connect')
    db = importlib.import_module('services.api.db')
    db.transaction = blocked('transaction', 'services.api.db.transaction')
    db.migrate = blocked('migration', 'services.api.db.migrate')
    db.audit = blocked('reducer', 'services.api.db.audit')
    # Definitions load with DB/network already fenced; replace business entry
    # points before actual main.py binds route dependencies or runs any request.
    purchase = importlib.import_module('services.api.purchases')
    billing = importlib.import_module('services.api.billing')
    jobs = importlib.import_module('services.api.jobs')
    commerce = importlib.import_module('services.api.commerce')
    for module, names in [(purchase, ['reduce_event']),
                          (billing, ['grant', 'journal', 'settle']),
                          (jobs, ['terminal']),
                          (commerce, ['apply_canonical', 'bind'])]:
        for name in names:
            if not callable(getattr(module, name)):
                raise RuntimeError('Required business guard entry point changed')
            setattr(module, name, blocked('reducer', module.__name__ + '.' + name))
    commerce.secret = blocked('payment_secret', 'services.api.commerce.secret')
    channels = importlib.import_module('services.api.payment_channels')
    for class_name in ['StripeSandbox', 'AppleSandbox', 'GooglePlaySandbox']:
        cls = getattr(channels, class_name)
        for name in ['checkout', 'notification', 'canonical']:
            if hasattr(cls, name):
                setattr(cls, name, blocked('vendor', cls.__module__ + '.' + class_name + '.' + name))
    api = importlib.import_module('services.api.main')
    if api.config.DATA_ROOT != folder / 'data' or api.config.PROFILE != 'cpu-dev':
        raise RuntimeError('Application synthetic configuration mismatch')
    expected = {'/v1/webhooks/fixture': api.fixture_webhook,
                '/v1/webhooks/stripe': commerce.webhook}
    # The commerce route is a real typed dynamic path, not a substituted handler.
    endpoints = {getattr(route, 'path', None): getattr(route, 'endpoint', None)
                 for route in api.app.routes}
    if (endpoints.get('/v1/webhooks/fixture') is not expected['/v1/webhooks/fixture']
            or endpoints.get('/v1/webhooks/{channel}') is not commerce.webhook):
        raise RuntimeError('Actual webhook endpoints are unavailable')
    from .campaign import make_observed_app, CURRENT_REQUEST
    original_authenticate = purchase.authenticate_webhook
    handoffs = {}
    def observe_authenticate(raw, header):
        # Audit the actual signer with synthetic bytes/key; the submitted header
        # remains deliberately invalid, so no purchase event is ever accepted.
        ident = CURRENT_REQUEST.get()
        handoffs[ident] = {'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest(),
            'synthetic_hmac': purchase.signature(raw, 1700000000)}
        return original_authenticate(raw, header)
    purchase.authenticate_webhook = observe_authenticate
    import uvicorn
    app = make_observed_app(api.app, cfg['control_nonce'], counters, handoffs)
    listener = socket.socket(fileno=cfg['listen_fd'])
    if listener.getsockname() != ('127.0.0.1', cfg['port']):
        raise RuntimeError('Inherited owned loopback socket mismatch')
    metadata = {'scope': SCOPE, 'pid': os.getpid(), 'source_commit': cfg['source_commit'],
                'source_sha256': cfg['source_sha256'], 'guards_installed': inventory,
                'lifespan': 'off', 'uvicorn_version': uvicorn.__version__,
                'body_parser': 'uvicorn default auto; no application body cap added',
                'timeout_keep_alive_seconds': 5, 'limit_concurrency': None,
                'data_root': str(folder / 'data'), 'business_counters': counters}
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=cfg['port'],
        lifespan='off', loop='asyncio', access_log=False, log_level='warning',
        timeout_graceful_shutdown=3))
    private_json(folder / 'server-bootstrap.json', metadata)
    # Installed Uvicorn restores then re-raises its captured termination signal.
    # Keep that owned-child cleanup signal observable so final counters persist.
    # Uvicorn still owns graceful stop; no request/body behavior is substituted.
    def record_cleanup_signal(sig, frame):
        metadata['cleanup_signal'] = sig
    signal.signal(signal.SIGTERM, record_cleanup_signal)
    signal.signal(signal.SIGINT, record_cleanup_signal)
    try:
        asyncio.run(server.serve(sockets=[listener]))
    finally:
        metadata['business_counters'] = counters
        metadata['finished_at_monotonic'] = time.monotonic()
        private_json(folder / 'server-final.json', metadata)
        listener.close()


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        print(json.dumps({'bootstrap_error_class': type(error).__name__}), flush=True)
        raise SystemExit(1)
