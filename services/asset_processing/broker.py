"""Private Unix-socket processing broker. Run separately from the API identity."""
import argparse,asyncio,hashlib,hmac,json,os,re,secrets,tempfile,threading
from pathlib import Path
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse,StreamingResponse
from .client import MAX_INPUT,MAX_OUTPUT,MAX_JSON,SandboxError,_execute_local
from .recipes import arguments_from_plan,RecipeError

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None);TASKS={};TASK_LOCK=threading.Lock()
def secret():
    path=Path(os.environ['TULSHE_DECODE_BROKER_TOKEN_FILE'])
    value=path.read_text().strip()
    if len(value)<32 or path.stat().st_mode&0o077:raise RuntimeError('Private broker token file is required')
    return value
@app.middleware('http')
async def boundary(request,call_next):
    try:
        if not hmac.compare_digest(request.headers.get('authorization',''),'Bearer '+secret()):return JSONResponse({'error':'unauthorized'},status_code=401)
        return await call_next(request)
    except Exception:return JSONResponse({'error':'decode_rejected'},status_code=422)

@app.get('/internal/readiness')
async def readiness():
    try:
        value=await asyncio.to_thread(_execute_local,{'action':'isolation-test'},{},test_policy=True,timeout=5)
        return {'ready':True,'image_id':value['_sandbox']['image_id'],'policy':value['_sandbox']['policy']}
    except Exception:return JSONResponse({'ready':False,'error':'sandbox_unavailable'},status_code=503)

@app.delete('/v1/tasks/{ident}')
async def cancel(ident):
    if not re.fullmatch(r'[a-f0-9]{32}',ident):return JSONResponse({'error':'invalid_task'},status_code=422)
    with TASK_LOCK:event=TASKS.get(ident)
    if event:event.set()
    return {'cancel_requested':True}

def validate_header(header):
    if not isinstance(header,dict) or set(header)!={'version','task_id','operation','files','timeout','max_output_bytes'} or header['version']!=1 or not re.fullmatch(r'[a-f0-9]{32}',str(header['task_id'])):raise ValueError()
    if isinstance(header['timeout'],bool) or not isinstance(header['timeout'],(int,float)) or not 0<header['timeout']<=240 or isinstance(header['max_output_bytes'],bool) or not isinstance(header['max_output_bytes'],int) or not 1<=header['max_output_bytes']<=MAX_OUTPUT:raise ValueError()
    files=header['files']
    if not isinstance(files,list) or not 1<=len(files)<=32:raise ValueError()
    names=set();total=0
    for file in files:
        if not isinstance(file,dict) or set(file)!={'name','size','sha256'} or not re.fullmatch(r'f[0-9]+(?:\.[a-z0-9]{1,8})?',str(file['name'])) or file['name'] in names or isinstance(file['size'],bool) or not isinstance(file['size'],int) or not 0<file['size']<=MAX_INPUT or not re.fullmatch(r'[a-f0-9]{64}',str(file['sha256'])):raise ValueError()
        names.add(file['name']);total+=file['size']
    if total>MAX_INPUT:raise ValueError()
    operation=header['operation']
    if not isinstance(operation,dict):raise ValueError()
    action=operation.get('action')
    if action=='probe':
        if set(operation)!={'action','input','options'} or not isinstance(operation['options'],dict) or set(operation['options'])-{'count_frames','max_duration_seconds','max_width','max_height','max_tracks','max_frame_rate','max_frames'}:raise ValueError()
    elif action=='scan':
        if set(operation)!={'action','input','mime_type','size_bytes','sha256'} or operation['mime_type'] not in {'text/plain','image/png','image/jpeg','audio/wav','audio/mpeg','video/mp4'} or not 0<operation['size_bytes']<=20*1024*1024:raise ValueError()
    elif action=='transcode':
        if set(operation)!={'action','recipe'}:raise ValueError()
        args=arguments_from_plan(operation['recipe']);operation={'action':'ffmpeg','arguments':args,'output':args[-1]}
    else:raise ValueError()
    if action in {'probe','scan'} and operation.get('input') not in {'/inputs/'+name for name in names}:raise ValueError()
    return operation,total

@app.post('/v1/process')
async def process(request:Request):
    # One fixed binary envelope: bounded JSON line then exact concatenated bytes.
    raw_length=request.headers.get('content-length','')
    if not raw_length.isdecimal() or not 0<int(raw_length)<=MAX_INPUT+MAX_JSON:return JSONResponse({'error':'transfer_limit'},status_code=413)
    directory=tempfile.TemporaryDirectory(prefix='broker-',dir='/dev/shm/tulshe-decode-broker');folder=Path(directory.name)
    response_started=False;event=threading.Event();header=None;stream=None;index=0;remaining=0;checks=None;received=0;pending=bytearray();files={};ident=None
    try:
        async for block in request.stream():
            received+=len(block)
            if received>int(raw_length):raise ValueError()
            if header is None:
                pending.extend(block)
                if b'\n' not in pending:
                    if len(pending)>MAX_JSON:raise ValueError()
                    continue
                line,block=bytes(pending).split(b'\n',1);pending.clear()
                if len(line)>MAX_JSON:raise ValueError()
                header=json.loads(line);operation,total=validate_header(header)
                if len(line)+1+total!=int(raw_length):raise ValueError()
                ident=header['task_id']
                with TASK_LOCK:
                    if ident in TASKS or len(TASKS)>=8:raise ValueError()
                    TASKS[ident]=event
            while block:
                if index>=len(header['files']):raise ValueError()
                item=header['files'][index]
                if stream is None:
                    path=folder/item['name'];files[item['name']]=path;stream=path.open('xb');remaining=item['size'];checks=hashlib.sha256()
                piece=block[:remaining];block=block[len(piece):];stream.write(piece);checks.update(piece);remaining-=len(piece)
                if remaining==0:
                    stream.close();stream=None
                    if checks.hexdigest()!=item['sha256']:raise ValueError()
                    index+=1
        if header is None or stream is not None or index!=len(header['files']) or received!=int(raw_length):raise ValueError()
        if operation['action']=='ffmpeg':
            # Concat manifests can reference only other provided staged objects.
            args=operation['arguments']
            for at,value in enumerate(args):
                if value=='concat':
                    following=args.index('-i',at);name=args[following+1].removeprefix('/inputs/')
                    listing=files[name]
                    if listing.stat().st_size>16384:raise ValueError()
                    for line in listing.read_text().splitlines():
                        match=re.fullmatch(r"file '(f[0-9]+(?:\.[a-z0-9]{1,8})?)'",line)
                        if not match or match.group(1) not in files:raise ValueError()
        target=folder/'result.bin' if operation['action']=='ffmpeg' else None
        future=asyncio.create_task(asyncio.to_thread(_execute_local,operation,files,output=target,cancelled=event.is_set,timeout=header['timeout'],max_output_bytes=header['max_output_bytes'],memory_bytes=1073741824 if target else 536870912))
        try:
            while not future.done():
                if await request.is_disconnected():event.set()
                await asyncio.wait([future],timeout=.05)
            metadata=await future
        except BaseException:
            event.set()
            try:await asyncio.shield(future)
            except BaseException:pass
            raise
        size=target.stat().st_size if target else 0
        checksum=None
        if target:
            with target.open('rb') as source:checksum=hashlib.file_digest(source,'sha256').hexdigest()
        line=json.dumps({'version':1,'status':'ok','metadata':metadata,'output_bytes':size,'output_sha256':checksum},separators=(',',':')).encode()+b'\n'
        def response():
            try:
                yield line
                if target:
                    with target.open('rb') as source:
                        for block in iter(lambda:source.read(65536),b''):yield block
            finally:directory.cleanup()
        response_started=True
        return StreamingResponse(response(),media_type='application/octet-stream',headers={'Content-Length':str(len(line)+size)})
    except Exception:return JSONResponse({'error':'decode_rejected'},status_code=422)
    finally:
        if stream:stream.close()
        if ident:
            with TASK_LOCK:TASKS.pop(ident,None)
        if not response_started:directory.cleanup()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--socket',required=True);args=parser.parse_args();secret()
    socket=Path(args.socket);socket.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    scratch=Path('/dev/shm/tulshe-decode-broker');scratch.mkdir(mode=0o700,exist_ok=True)
    if scratch.stat().st_mode&0o077:raise RuntimeError('Broker scratch must be private')
    os.umask(0o077)
    import uvicorn
    uvicorn.run(app,uds=str(socket),access_log=False,log_level='warning')
if __name__=='__main__':main()
