"""Authenticated durable private evaluator; unknown attempts never re-infer."""
import argparse
import json
import os
from pathlib import Path
import secrets

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import private_ltx_profile as profile
from .story_video_server import StoryVideoStore
from .validation import MediaError


def create_app(generator, root, token):
    profile.require(type(token) is str and len(token) >= 32, 'PRIVATE_LTX_SERVICE_TOKEN')
    store = StoryVideoStore(root, generator)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    @app.middleware('http')
    async def auth(request, call_next):
        if not secrets.compare_digest(request.headers.get('authorization',''),'Bearer '+token):
            return JSONResponse({'error':{'code':'UNAUTHORIZED'}},status_code=401)
        return await call_next(request)
    @app.exception_handler(MediaError)
    async def error(request, exc):
        status = 404 if exc.code == 'NOT_FOUND' else 409 if exc.code in {'IDEMPOTENCY_CONFLICT','STORE_OWNED'} else 422
        return JSONResponse({'error':{'code':exc.code}},status_code=status)
    @app.get('/healthz')
    def health(): return generator.health()
    @app.post('/v1/private-evaluations',status_code=202)
    async def submit(request: Request):
        raw = bytearray()
        async for part in request.stream():
            raw.extend(part)
            if len(raw) > profile.story.MAX_SOURCE_BYTES*4//3+131072:
                return JSONResponse({'error':{'code':'ASSET_LIMIT'}},status_code=413)
        try: body = json.loads(raw)
        except ValueError: raise MediaError('INVALID_INPUT','JSON required') from None
        profile.require(type(body) is dict and body.get('workspace_id') == request.headers.get('x-workspace-id'),
                        'PRIVATE_LTX_SCOPE')
        return store.submit(body)
    @app.get('/v1/private-evaluations/{ident}')
    def status(ident: str, request: Request):
        return store.status(ident,request.headers.get('x-workspace-id',''))
    @app.post('/v1/private-evaluations/{ident}/cancel')
    def cancel(ident: str, request: Request):
        return store.cancel(ident,request.headers.get('x-workspace-id',''))
    @app.delete('/v1/private-evaluations/{ident}')
    def purge(ident: str, request: Request):
        return store.purge(ident,request.headers.get('x-workspace-id',''))
    app.state.store = store
    return app


def main():
    import uvicorn
    from .private_ltx_runtime import PrivateLTXGenerator
    from .conditioned_ltx_server import prune_abandoned_payloads
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile-file',required=True); parser.add_argument('--root',required=True)
    parser.add_argument('--port',type=int,default=profile.PORT); args=parser.parse_args()
    launch = profile.load(args.profile_file)
    profile.require(args.port == profile.port(profile.device(launch)), 'PRIVATE_LTX_PORT')
    generator = PrivateLTXGenerator(launch,root=Path(args.root)/'inputs')
    token = profile.private_read(os.environ['TULSHE_PRIVATE_LTX_TOKEN_FILE']).decode().strip()
    app = create_app(generator,Path(args.root)/'attempts',token)
    app.state.abandoned_payloads_removed = prune_abandoned_payloads(app.state.store)
    uvicorn.run(app,host='0.0.0.0',port=args.port,access_log=False,log_level='warning')


if __name__ == '__main__': main()
