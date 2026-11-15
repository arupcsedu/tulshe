"""Strict host boundary to the pinned offline decoder cell; no codec fallback."""
from contextlib import contextmanager
import fcntl,hashlib,json,os,re,secrets,shutil,signal,subprocess,tempfile,threading,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2];MAX_INPUT=512*1024*1024;MAX_OUTPUT=134217728;MAX_JSON=65536
class SandboxError(ValueError):
    def __init__(self,code,message='The isolated media processor rejected this operation.'):self.code=code;super().__init__(message)
class SandboxUnavailable(SandboxError):pass

def configuration():
    path=Path(os.getenv('TULSHE_DECODE_RUNTIME_FILE',str(ROOT/'.data/decode-runtime.json')))
    try:value=json.loads(path.read_text())
    except Exception:raise SandboxUnavailable('sandbox_unavailable','The pinned media sandbox is unavailable. Run its documented build command.') from None
    if value.get('version')!=1 or value.get('policy')!='decode-cell-v1' or not re.fullmatch(r'sha256:[0-9a-f]{64}',str(value.get('image_id',''))):raise SandboxUnavailable('sandbox_pin_invalid')
    for relative,expected in value.get('source_sha256',{}).items():
        target=ROOT/relative
        if not target.resolve().is_relative_to(ROOT.resolve()) or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:raise SandboxUnavailable('sandbox_source_changed','The media sandbox source changed; rebuild and repin it before use.')
    if set(value.get('source_sha256',{}))!={'services/asset_processing/worker.py','infra/sandbox/Dockerfile','infra/sandbox/fonts.conf'}:raise SandboxUnavailable('sandbox_pin_invalid')
    return value

@contextmanager
def _slot(deadline,cancelled):
    root=Path('/dev/shm')/('tulshe-decode-slots-'+str(os.getuid()));root.mkdir(exist_ok=True,mode=0o700)
    streams=[];selected=None
    try:
        maximum=int(os.getenv('TULSHE_DECODE_CONCURRENCY','4'))
        if not 1<=maximum<=8:raise SandboxUnavailable('sandbox_configuration_invalid')
        for index in range(maximum):streams.append((root/str(index)).open('a+b'))
        while selected is None:
            if cancelled():raise InterruptedError('Media processing cancelled before dispatch')
            for stream in streams:
                try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB);selected=stream;break
                except BlockingIOError:pass
            if selected:break
            if time.monotonic()>=deadline:raise SandboxUnavailable('sandbox_busy','The media validation queue is busy. Retry the same upload.')
            time.sleep(.02)
        yield
    finally:
        for stream in streams:stream.close()

def _stop(process,name):
    try:subprocess.run(['docker','kill',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,check=False)
    except (OSError,subprocess.TimeoutExpired):pass
    if process.poll() is None:
        try:os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError:pass
    try:process.wait(timeout=2)
    except subprocess.TimeoutExpired:pass

def _execute_local(envelope,files,*,output=None,cancelled=lambda:False,timeout=45,max_output_bytes=MAX_OUTPUT,memory_bytes=536870912,work_bytes=None,test_policy=False):
    if isinstance(timeout,bool) or not isinstance(timeout,(int,float)) or not 0<timeout<=240 or not 1<=max_output_bytes<=MAX_OUTPUT:raise SandboxError('sandbox_limits_invalid')
    if memory_bytes not in {134217728,268435456,536870912,1073741824}:raise SandboxError('sandbox_limits_invalid')
    cfg=configuration();started=time.monotonic();deadline=started+timeout
    temporary_root=Path(os.getenv('TULSHE_DECODE_TMPDIR','/dev/shm/tulshe-decode'));temporary_root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if temporary_root.stat().st_mode & 0o077:raise SandboxUnavailable('sandbox_scratch_permissions')
    with _slot(deadline,cancelled),tempfile.TemporaryDirectory(prefix='cell-',dir=temporary_root) as directory:
        staged=Path(directory);total=0
        if len(files)>32:raise SandboxError('sandbox_input_limit')
        for name,source in files.items():
            source=Path(source)
            if not re.fullmatch(r'f[0-9]+(?:\.[a-z0-9]{1,8})?',name) or not source.is_file() or source.is_symlink():raise SandboxError('sandbox_input_invalid')
            total+=source.stat().st_size
            if total>MAX_INPUT:raise SandboxError('sandbox_input_limit')
            shutil.copyfile(source,staged/name);(staged/name).chmod(0o400)
        request={**envelope,'version':1,'max_output_bytes':max_output_bytes}
        if test_policy:request['test_policy']=True
        encoded=json.dumps(request,separators=(',',':')).encode()
        if len(encoded)>MAX_JSON:raise SandboxError('sandbox_request_limit')
        (staged/'request.json').write_bytes(encoded);(staged/'request.json').chmod(0o400)
        name='tulshe-decode-'+secrets.token_hex(12);uid=os.getuid();gid=os.getgid();quota=work_bytes or max_output_bytes+8*1024*1024
        command=['docker','run','--rm','--pull','never','--name',name,'--network','none','--ipc','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges:true','--pids-limit','64','--cpus','1','--memory',str(memory_bytes),'--memory-swap',str(memory_bytes),'--user',f'{uid}:{gid}','--log-driver','none','--ulimit','nofile=64:64','--ulimit','core=0:0','--ulimit','cpu=240:240','--tmpfs',f'/work:rw,noexec,nosuid,nodev,size={quota},nr_inodes=128,mode=0700,uid={uid},gid={gid}','--tmpfs',f'/tmp:rw,noexec,nosuid,nodev,size=16777216,nr_inodes=128,mode=0700,uid={uid},gid={gid}','--mount',f'type=bind,src={staged},dst=/inputs,readonly',cfg['image_id']]
        destination=Path(output) if output is not None else None;quarantine=None
        if destination:
            destination.parent.mkdir(parents=True,exist_ok=True);quarantine=destination.with_name(destination.name+'.sandbox-'+secrets.token_hex(8))
        try:process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,start_new_session=True)
        except OSError:raise SandboxUnavailable('sandbox_runtime_unavailable') from None
        result={};failure=[];stderr_bytes=0
        def discard_errors():
            nonlocal stderr_bytes
            for block in iter(lambda:process.stderr.read(4096),b''):stderr_bytes+=len(block) # Never retain decoder diagnostics.
        def receive():
            try:
                line=process.stdout.readline(MAX_JSON+1)
                if not line or len(line)>MAX_JSON or not line.endswith(b'\n'):raise SandboxError('sandbox_response_invalid')
                header=json.loads(line)
                if not isinstance(header,dict) or header.get('version')!=1:raise SandboxError('sandbox_response_invalid')
                if header.get('status')!='ok':raise SandboxError(header.get('code','decode_rejected'))
                size=header.get('output_bytes');metadata=header.get('metadata')
                if isinstance(size,bool) or not isinstance(size,int) or not 0<=size<=max_output_bytes or not isinstance(metadata,dict):raise SandboxError('sandbox_response_invalid')
                checksum=hashlib.sha256();count=0
                if size:
                    if quarantine is None:raise SandboxError('sandbox_response_invalid')
                    with quarantine.open('xb') as target:
                        while count<size:
                            block=process.stdout.read(min(65536,size-count))
                            if not block:raise SandboxError('sandbox_output_truncated')
                            target.write(block);checksum.update(block);count+=len(block)
                    if checksum.hexdigest()!=header.get('output_sha256'):raise SandboxError('sandbox_output_integrity')
                if process.stdout.read(1):raise SandboxError('sandbox_response_invalid')
                result.update(header)
            except BaseException as error:failure.append(error if isinstance(error,SandboxError) else SandboxError('sandbox_response_invalid'))
        reader=threading.Thread(target=receive,daemon=True);errors=threading.Thread(target=discard_errors,daemon=True);reader.start();errors.start()
        try:
            while process.poll() is None:
                if cancelled():_stop(process,name);raise InterruptedError('Media processing cancelled')
                if time.monotonic()>=deadline:_stop(process,name);raise SandboxError('sandbox_deadline')
                if failure:_stop(process,name);break
                time.sleep(.02)
            reader.join(timeout=2);errors.join(timeout=2)
            if failure:raise failure[0]
            if reader.is_alive() or process.returncode!=0 or not result:raise SandboxError('sandbox_resource_or_decode_failure')
            if destination:
                if not result.get('output_bytes') or quarantine is None:raise SandboxError('sandbox_output_missing')
                os.replace(quarantine,destination)
            metadata=result['metadata'];metadata['_sandbox']={'image_id':cfg['image_id'],'policy':cfg['policy'],'network':'none','full_decode':metadata.get('full_decode',False),'wall_seconds':time.monotonic()-started}
            return metadata
        finally:
            if process.poll() is None:_stop(process,name)
            try:subprocess.run(['docker','rm','--force',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5,check=False)
            except (OSError,subprocess.TimeoutExpired):pass
            process.stdout.close();process.stderr.close()
            if quarantine:quarantine.unlink(missing_ok=True)

def _mode():
    profile=os.getenv('TULSHE_PROFILE','cpu-dev');mode=os.getenv('TULSHE_DECODE_MODE','host' if profile=='cpu-dev' else 'disabled')
    if mode not in {'host','broker'} or mode=='host' and profile!='cpu-dev':raise SandboxUnavailable('sandbox_mode_required','This profile requires the private media-processing broker.')
    return mode

def _broker_client(timeout=5):
    import httpx
    path=os.getenv('TULSHE_DECODE_BROKER_SOCKET');keyfile=os.getenv('TULSHE_DECODE_BROKER_TOKEN_FILE')
    try:
        secret=Path(keyfile).read_text().strip()
        if not path or len(secret)<32 or Path(keyfile).stat().st_mode&0o077:raise ValueError()
    except (TypeError,OSError,ValueError):raise SandboxUnavailable('sandbox_broker_configuration') from None
    return httpx.Client(transport=httpx.HTTPTransport(uds=path),base_url='http://decode.internal',headers={'Authorization':'Bearer '+secret},timeout=timeout,trust_env=False)

def _execute_remote(envelope,files,*,output=None,cancelled=lambda:False,timeout=45,max_output_bytes=MAX_OUTPUT,memory_bytes=536870912,work_bytes=None,test_policy=False):
    if test_policy:raise SandboxError('sandbox_private_test_only')
    from .recipes import plan_from_arguments,RecipeError
    request=dict(envelope)
    if request.get('action')=='ffmpeg':
        try:request={'action':'transcode','recipe':plan_from_arguments(request['arguments'],request['output'])}
        except RecipeError:raise SandboxError('sandbox_recipe_invalid') from None
    if request.get('action') not in {'scan','probe','transcode'}:raise SandboxError('sandbox_method_invalid')
    items=[];total=0
    for name,path in files.items():
        path=Path(path)
        if not re.fullmatch(r'f[0-9]+(?:\.[a-z0-9]{1,8})?',name) or path.is_symlink() or not path.is_file():raise SandboxError('sandbox_input_invalid')
        size=path.stat().st_size;total+=size
        with path.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
        items.append({'name':name,'size':size,'sha256':checksum})
    if total>MAX_INPUT or len(items)>32:raise SandboxError('sandbox_input_limit')
    ident=secrets.token_hex(16);body={'version':1,'task_id':ident,'operation':request,'files':items,'timeout':timeout,'max_output_bytes':max_output_bytes}
    header=json.dumps(body,separators=(',',':')).encode()+b'\n'
    if len(header)>MAX_JSON:raise SandboxError('sandbox_request_limit')
    def chunks():
        yield header
        for item in items:
            with Path(files[item['name']]).open('rb') as stream:
                for block in iter(lambda:stream.read(65536),b''):
                    if cancelled():raise InterruptedError('Media processing cancelled')
                    yield block
    destination=Path(output) if output is not None else None;quarantine=destination.with_name(destination.name+'.sandbox-'+secrets.token_hex(8)) if destination else None
    result=[];failure=[];done=threading.Event();client=_broker_client(timeout+10)
    def exchange():
        try:
            with client.stream('POST','/v1/process',content=chunks(),headers={'Content-Type':'application/octet-stream','Content-Length':str(len(header)+total)}) as response:
                if response.status_code!=200:raise SandboxError('sandbox_broker_rejected')
                iterator=response.iter_bytes(65536);pending=bytearray()
                while b'\n' not in pending:
                    pending.extend(next(iterator))
                    if len(pending)>MAX_JSON+65536:raise SandboxError('sandbox_response_invalid')
                line,remainder=bytes(pending).split(b'\n',1)
                if len(line)>MAX_JSON:raise SandboxError('sandbox_response_invalid')
                value=json.loads(line);size=value.get('output_bytes');metadata=value.get('metadata')
                if value.get('version')!=1 or value.get('status')!='ok' or isinstance(size,bool) or not isinstance(size,int) or not 0<=size<=max_output_bytes or not isinstance(metadata,dict):raise SandboxError(value.get('code','sandbox_response_invalid'))
                checksum=hashlib.sha256();count=0;stream=None
                try:
                    if size:
                        if quarantine is None:raise SandboxError('sandbox_response_invalid')
                        quarantine.parent.mkdir(parents=True,exist_ok=True);stream=quarantine.open('xb')
                    for block in __import__('itertools').chain([remainder],iterator):
                        count+=len(block)
                        if count>size:raise SandboxError('sandbox_output_limit')
                        if block:
                            if stream is None:raise SandboxError('sandbox_response_invalid')
                            stream.write(block);checksum.update(block)
                    if count!=size or size and checksum.hexdigest()!=value.get('output_sha256'):raise SandboxError('sandbox_output_integrity')
                finally:
                    if stream:stream.close()
                result.append(metadata)
        except BaseException as error:failure.append(error if isinstance(error,(SandboxError,InterruptedError)) else SandboxUnavailable('sandbox_broker_unavailable'))
        finally:done.set()
    thread=threading.Thread(target=exchange,daemon=True);thread.start();deadline=time.monotonic()+timeout
    try:
        while not done.wait(.02):
            if cancelled() or time.monotonic()>=deadline:
                try:
                    with _broker_client(2) as control:control.delete('/v1/tasks/'+ident)
                except Exception:pass
                thread.join(3)
                if cancelled():raise InterruptedError('Media processing cancelled')
                raise SandboxError('sandbox_deadline')
        if failure:raise failure[0]
        if not result:raise SandboxError('sandbox_response_invalid')
        if destination:
            if quarantine is None or not quarantine.is_file():raise SandboxError('sandbox_output_missing')
            os.replace(quarantine,destination)
        return result[0]
    finally:
        client.close()
        if quarantine:quarantine.unlink(missing_ok=True)

def _execute(envelope,files,**kwargs):
    return (_execute_local if _mode()=='host' else _execute_remote)(envelope,files,**kwargs)

def readiness():
    try:
        mode=_mode()
        if mode=='host':
            value=_execute_local({'action':'isolation-test'},{},test_policy=True,timeout=5)
            return {'ready':True,'mode':mode,'image_id':value['_sandbox']['image_id'],'policy':value['_sandbox']['policy']}
        with _broker_client(7) as client:
            response=client.get('/internal/readiness');response.raise_for_status();value=response.json()
        if value.get('ready') is not True or not re.fullmatch(r'sha256:[a-f0-9]{64}',str(value.get('image_id',''))):raise ValueError()
        return {**value,'mode':'broker'}
    except Exception as error:return {'ready':False,'mode':os.getenv('TULSHE_DECODE_MODE','unconfigured'),'error':error.code if isinstance(error,SandboxError) else 'sandbox_broker_unavailable'}

def probe(path,*,count_frames=False,cancelled=lambda:False,timeout=45,max_duration_seconds=180,max_width=4096,max_height=4096,max_tracks=4,max_frame_rate=60,max_frames=10800):
    options={key:value for key,value in locals().items() if key in {'count_frames','max_duration_seconds','max_width','max_height','max_tracks','max_frame_rate','max_frames'}}
    return _execute({'action':'probe','input':'/inputs/f0','options':options},{'f0':Path(path)},cancelled=cancelled,timeout=timeout)

def validate_content(row,path,*,cancelled=lambda:False):
    return _execute({'action':'scan','input':'/inputs/f0','mime_type':row['mime_type'],'size_bytes':row['size_bytes'],'sha256':row.get('checksum',row.get('sha256'))},{'f0':Path(path)},cancelled=cancelled,timeout=60)

def run_ffmpeg(args,*,inputs=None,output=None,cancelled=lambda:False,timeout=180,max_output_bytes=MAX_OUTPUT):
    if not isinstance(args,list) or not args:raise SandboxError('sandbox_arguments_invalid')
    destination=Path(output or args[-1]).resolve()
    if str(args[-1])!=str(output or args[-1]):raise SandboxError('sandbox_output_invalid')
    mapping={};files={};concats=[]
    def add(path):
        path=Path(path).resolve()
        if path==destination:raise SandboxError('sandbox_output_alias')
        if path not in mapping:
            suffix=path.suffix.lower();suffix=suffix if re.fullmatch(r'\.[a-z0-9]{1,8}',suffix) else ''
            name='f'+str(len(mapping))+suffix;mapping[path]='/inputs/'+name;files[name]=path
        return mapping[path]
    for path in inputs or []:add(path)
    for index,argument in enumerate(args[:-1]):
        if argument=='-i' and index+1<len(args):
            candidate=Path(args[index+1])
            if candidate.is_file():
                add(candidate)
                if '-f' in args[:index] and args[max(0,index-5):index].count('concat'):
                    concats.append(candidate.resolve())
        if isinstance(argument,str):
            for match in re.finditer(r'subtitles=([^,:]+)',argument):
                if not Path(match.group(1)).is_file():raise SandboxError('sandbox_subtitle_invalid')
                add(Path(match.group(1)))
    for listing in concats:
        if listing.stat().st_size>16384:raise SandboxError('sandbox_concat_limit')
        for line in listing.read_text().splitlines():
            match=re.fullmatch(r"file '([a-zA-Z0-9_.-]{1,120})'",line)
            if not match:raise SandboxError('sandbox_concat_invalid')
            add(listing.parent/match.group(1))
    # Rewritten concat files contain only staged relative paths under /inputs.
    with tempfile.TemporaryDirectory(prefix='tulshe-concat-',dir='/dev/shm') as scratch:
        for listing in concats:
            target=Path(scratch)/('list'+str(len(files))+'.txt')
            lines=[]
            for line in listing.read_text().splitlines():
                name=re.fullmatch(r"file '([a-zA-Z0-9_.-]{1,120})'",line).group(1);lines.append("file '"+Path(mapping[(listing.parent/name).resolve()]).name+"'\n")
            target.write_text(''.join(lines));files[Path(mapping[listing]).name]=target
        rewritten=[]
        for argument in args[:-1]:
            value=str(argument)
            for original,replacement in sorted(mapping.items(),key=lambda item:-len(str(item[0]))):value=value.replace(str(original),replacement)
            if 'subtitles=' in value and ':fontsdir=' not in value:value=value.replace('subtitles=', 'subtitles=',1)+':fontsdir=/opt/fonts'
            rewritten.append(value)
        suffix=destination.suffix.lower()
        if suffix not in {'.mp4','.wav','.mp3','.png','.jpg','.jpeg','.m4a'}:suffix=''
        sandbox_output='/work/output'+suffix;rewritten.append(sandbox_output)
        return _execute({'action':'ffmpeg','arguments':rewritten,'output':sandbox_output},files,output=destination,cancelled=cancelled,timeout=timeout,max_output_bytes=max_output_bytes,memory_bytes=1073741824)
