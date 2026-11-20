"""Own fixed120s native store and shared-device bootstrap; no default activation."""
import argparse,asyncio,fcntl,json,os,secrets,stat,time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import JSONResponse
from .validation import MediaError

def owner_lock(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    fd=os.open(root/'.owner.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):os.close(fd);raise MediaError('STORE_OWNED','An exact regular owner lock is required.')
    owner=os.fdopen(fd,'a')
    try:fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:owner.close();raise MediaError('STORE_OWNED','Another private worker owns this exact attempt store.')from None
    return owner

def create_app(generator,root,token,*,owner=None):
    from .server import Store
    if not isinstance(token,str)or len(token)<32:raise ValueError('A private service token is required')
    owned=owner or owner_lock(root)
    try:store=Store(root,generator)
    except BaseException:owned.close();raise
    @asynccontextmanager
    async def lifespan(app):
        try:yield
        finally:
            with store.lock:active=list(store.cancels.values())
            for event in active:event.set()
            deadline=time.monotonic()+2
            while store.cancels and time.monotonic()<deadline:await asyncio.sleep(.01)
            if not store.cancels:owned.close()
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    @app.middleware('http')
    async def auth(request,call_next):
        if not secrets.compare_digest(request.headers.get('authorization',''),'Bearer '+token):return JSONResponse({'error':{'code':'UNAUTHORIZED'}},status_code=401)
        return await call_next(request)
    @app.exception_handler(MediaError)
    async def error(request,exc):return JSONResponse({'error':{'code':exc.code,'message':str(exc)}},status_code=404 if exc.code=='NOT_FOUND' else 409 if exc.code=='IDEMPOTENCY_CONFLICT' else 422)
    @app.get('/healthz')
    def health():return generator.health()
    @app.post('/v1/media/generate',status_code=202)
    async def generate(request:Request):
        captured=bytearray()
        async for part in request.stream():
            captured.extend(part)
            if len(captured)>16000:raise HTTPException(413,'Bounded request exceeded')
        try:body=json.loads(captured)
        except ValueError:raise MediaError('INVALID_INPUT','A bounded JSON object is required')from None
        if not isinstance(body,dict)or body.get('workspace_id')!=request.headers.get('x-workspace-id'):raise MediaError('ASSET_SCOPE','Trusted workspace header and body must match.')
        return store.submit(body)
    @app.get('/v1/media/{ident}')
    def status(ident:str,request:Request):return store.status(ident,request.headers.get('x-workspace-id',''))
    @app.post('/v1/media/{ident}/cancel')
    def cancel(ident:str,request:Request):return store.cancel(ident,request.headers.get('x-workspace-id',''))
    @app.delete('/v1/media/{ident}')
    def purge(ident:str,request:Request):return store.purge(ident,request.headers.get('x-workspace-id',''))
    app.state.store=store;app.state.owner=owned
    return app

def _serve():
    import uvicorn
    from .music120 import NativeMusic120Generator
    p=argparse.ArgumentParser();p.add_argument('--model-path',required=True);p.add_argument('--root',required=True);p.add_argument('--port',type=int,default=18111);args=p.parse_args()
    root=Path(args.root);owner=owner_lock(root)
    try:
        generator=NativeMusic120Generator(args.model_path,os.environ['TULSHE_MEDIA_RUNTIME_DIGEST'],root.parent)
        token=Path(os.environ['TULSHE_MEDIA_TOKEN_FILE']).read_text().strip()
        uvicorn.run(create_app(generator,root,token,owner=owner),host='0.0.0.0',port=args.port,access_log=False,log_level='warning')
    finally:owner.close()

if __name__=='__main__':
    import sys
    from services.workers.isolated_entrypoint import run
    run('media',sys.argv[1:],invoke=lambda module,run_name:_serve())
