"""CPU boundary tests; fake bytes and child scripts never qualify a model."""
import fcntl,hashlib,json,os,signal,subprocess,sys,threading,time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import httpx,pytest
from fastapi.testclient import TestClient
from . import video720 as m,video720_client as client,video720_server as server,video720_engine as engine
from .validation import MediaError

@pytest.mark.parametrize('prompt',['',' ','x'*385,'Unicode বাংলা','tab\ttext','line\ntext','null\0text','delete\x7f','bad\ud800'])
def test_public_prompt_rejects_outside_fixed_ascii_envelope(prompt):
    with pytest.raises(MediaError)as e:m.settings(prompt)
    assert e.value.code=='INVALID_INPUT'

@pytest.mark.parametrize('parameters',[{'width':864},{'height':1080},{'seed':43},{'seed':True},{'seed':42.0},{'sr_steps':3},{'duration_seconds':6},{'num_inference_steps':8},{'reference_audio':'forbidden'}])
def test_public_parameters_cannot_bypass_frozen_qualified_math(parameters):
    with pytest.raises(MediaError):m.settings('An original blue sailboat.',parameters)

def test_composite_checkpoint_binds_both_tensors_and_default_off_no_http(monkeypatch):
    monkeypatch.delenv('TULSHE_VIDEO_720_ENABLED',raising=False)
    monkeypatch.setattr(m,'status',lambda:pytest.fail('Default-off lookup contacted native service'))
    assert m.capabilities('team',180)==[]
    cap=m.capabilities('team',180,health={},include_disabled=True)[0]
    assert cap['price_credits']==225 and cap['auto_eligible']is False and cap['qualified']is False
    assert cap['limits']['component_pins']==m.COMPONENT_PINS and cap['limits']['max_input_characters']==384
    assert hashlib.sha256(json.dumps(m.COMPONENT_PINS,sort_keys=True,separators=(',',':')).encode()).hexdigest()==m.CHECKPOINT

@pytest.fixture
def configured(tmp_path,monkeypatch):
    token=tmp_path/'token';token.write_text('t'*48);token.chmod(0o600)
    value={'schema_version':'1.0.0','enabled':True,'base_url':'http://127.0.0.1:18112','token_file':str(token),'model_id':m.MODEL,'upstream_revision':m.REVISION,'release_id':m.RELEASE,'checkpoint_digest':m.CHECKPOINT,'runtime_image_digest':'sha256:'+'a'*64,'adapter_digest':m.source_digest(),'resource_pool_id':'gpu-media','max_execution_seconds':900}
    path=tmp_path/'runtime.json';path.write_text(json.dumps(value));path.chmod(0o600)
    monkeypatch.setenv('TULSHE_VIDEO_720_RUNTIME_FILE',str(path));return value,path

@pytest.mark.parametrize('change',[{'base_url':'http://example.test:18112'},{'enabled':1},{'max_execution_seconds':900.0},{'checkpoint_digest':m.BASE_CHECKPOINT},{'adapter_digest':'0'*64}])
def test_exact_private_configuration_and_composite_pins(configured,change):
    config,path=configured;config.update(change);path.write_text(json.dumps(config))
    with pytest.raises(MediaError):m.configuration()

class FakeGenerator:
    capability_id=m.CAPABILITY;suffix='.mp4'
    def __init__(self):self.calls=0;self.block=threading.Event();self.entered=threading.Event();self.metadata={}
    def health(self):return{'ready':True,'model_id':m.MODEL,'release_id':m.RELEASE,'checkpoint_digest':m.CHECKPOINT,'runtime_image_digest':'sha256:'+'a'*64,'adapter_digest':m.source_digest()}
    @staticmethod
    def validate(body):return m.settings(body.get('prompt'),body.get('parameters'))
    def generate_job(self,body,path,*,cancelled):
        self.calls+=1;raw=path.parent/('raw-'+path.stem);raw.mkdir();(raw/'result.json').write_text('clean child receipt placeholder');self.entered.set()
        self.block.wait(2)
        if cancelled():raise InterruptedError()
        path.write_bytes(b'fake protocol video only');return self.metadata

def body(g):return{'schema_version':'1.0.0','request_id':'one','job_id':'job_one','workspace_id':'workspace_one','capability_id':m.CAPABILITY,**{k:g.health()[k]for k in ['model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest']},'prompt':'A blue sailboat on calm water.','parameters':m.settings('fixture')}

def test_active_purge_preserves_child_drain_receipt_until_worker_finishes(tmp_path):
    g=FakeGenerator();store=server.Store(tmp_path,g);b=body(g);store.submit(b);assert g.entered.wait(1)
    raw=tmp_path/('raw-'+store.file('one').stem);assert raw.exists()
    result=store.purge('one','workspace_one');assert result['pending']is True and(raw/'result.json').is_file()
    g.block.set()
    for _ in range(100):
        if not store.cancels:break
        time.sleep(.01)
    assert not raw.exists()and not store.output_path('one').exists()and g.calls==1
    assert store.submit(b)['state']=='cancelled'and g.calls==1

def test_duplicate_input_never_reinfers_and_workspace_cannot_read_or_purge(tmp_path):
    g=FakeGenerator();store=server.Store(tmp_path,g);b=body(g);store.submit(b);assert g.entered.wait(1)
    store.submit(b);assert g.calls==1
    for operation in [store.status,store.purge]:
        with pytest.raises(MediaError):operation('one','foreign')
    b['prompt']='A different public prompt.'
    with pytest.raises(MediaError)as error:store.submit(b)
    assert error.value.code=='IDEMPOTENCY_CONFLICT';g.block.set()
    for _ in range(100):
        if not store.cancels:break
        time.sleep(.01)

def test_server_scope_and_adapter_fail_before_native_intent(tmp_path):
    g=FakeGenerator();app=server.create_app(g,tmp_path,'t'*48)
    with TestClient(app)as api:
        b=body(g)
        assert api.post('/v1/media/generate',json=b).status_code==401
        headers={'Authorization':'Bearer '+'t'*48,'X-Workspace-ID':'foreign'}
        assert api.post('/v1/media/generate',headers=headers,json=b).status_code==422
        headers['X-Workspace-ID']='workspace_one';b['adapter_digest']='0'*64
        assert api.post('/v1/media/generate',headers=headers,json=b).status_code==422
        assert not list(tmp_path.glob('*.json'))and g.calls==0

def test_restart_marks_interrupted_failed_and_removes_only_known_raw(tmp_path):
    ident='interrupted';name=hashlib.sha256(ident.encode()).hexdigest()
    (tmp_path/(name+'.json')).write_text(json.dumps({'request_id':ident,'workspace_id':'one','state':'processing'}))
    known=tmp_path/('raw-'+name);known.mkdir();(known/'partial').write_text('partial')
    unknown=tmp_path/('raw-'+'b'*64);unknown.mkdir()
    store=server.Store(tmp_path,FakeGenerator())
    assert store.get(ident,'one')['state']=='failed'and not known.exists()and unknown.is_dir()

def redirect_lock(monkeypatch,tmp_path):
    original=engine.Path;lock=tmp_path/'gpu4.lock'
    monkeypatch.setattr(engine,'Path',lambda value:lock if str(value)=='/shared/gpu4.lock'else original(value))
    return lock

def test_custody_clears_only_own_fence_after_proved_drain(tmp_path,monkeypatch):
    lock=redirect_lock(monkeypatch,tmp_path);poison=Path(str(lock)+'.poison')
    with engine._device_custody(lambda:False,lambda:None)as descriptor:
        assert poison.is_file()and os.fstat(descriptor).st_ino==lock.stat().st_ino
    assert not poison.exists()
    with pytest.raises(MediaError):
        with engine._device_custody(lambda:False,lambda:None):poison.write_text('foreign fence')
    assert poison.read_text()=='foreign fence'

def test_unconfirmed_drain_retains_fence_and_child_inherited_lock(tmp_path,monkeypatch):
    lock=redirect_lock(monkeypatch,tmp_path);child=None
    def unconfirmed():raise MediaError('CHILD_CUDA_DRAIN_UNCONFIRMED','unknown')
    try:
        with pytest.raises(MediaError):
            with engine._device_custody(lambda:False,unconfirmed)as fd:
                child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(10)'],pass_fds=(fd,),start_new_session=True)
        assert Path(str(lock)+'.poison').exists()
        with lock.open('a')as other:
            with pytest.raises(BlockingIOError):fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
    finally:
        if child is not None:child.kill();child.wait(timeout=3)


def test_parent_sigkill_leaves_inherited_lock_and_durable_fence(tmp_path):
    script='''import json,os,subprocess,sys\nfrom pathlib import Path\nfrom services.workers.media.native import video720_engine as e\noriginal=e.Path;lock=Path(sys.argv[1]);e.Path=lambda value:lock if str(value)=="/shared/gpu4.lock"else original(value)\nwith e._device_custody(lambda:False,lambda:None)as fd:\n child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"],pass_fds=(fd,),start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n print(json.dumps({"pid":child.pid}),flush=True)\n os.kill(os.getpid(),9)\n'''
    lock=tmp_path/'crash.lock';parent=subprocess.Popen([sys.executable,'-c',script,str(lock)],stdout=subprocess.PIPE,text=True)
    child=json.loads(parent.stdout.readline())['pid'];parent.wait(timeout=3)
    try:
        assert parent.returncode==-9 and Path(str(lock)+'.poison').exists()
        with lock.open('a')as other:
            with pytest.raises(BlockingIOError):fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
    finally:os.killpg(child,signal.SIGKILL)


def test_setup_failure_releases_local_attempt_lock(tmp_path,monkeypatch):
    g=object.__new__(engine.NativeVideo720Generator);g.runtime_digest='sha256:'+'a'*64;g.lock=threading.Lock();g.active=False
    monkeypatch.setenv('TULSHE_MEDIA_GPU_LOCK','/shared/gpu4.lock');monkeypatch.setenv('TULSHE_VIDEO_720_GPU_UUID','GPU-65be4c86-ba09-d1e9-808c-982249492645')
    output=tmp_path/('c'*64+'.mp4');(tmp_path/('raw-'+output.stem)).mkdir()
    with pytest.raises(FileExistsError):g.generate_job(body(FakeGenerator()),output,cancelled=lambda:False)
    assert g.active is False and g.lock.acquire(blocking=False)
    g.lock.release()


def test_lost_submit_ack_uses_original_status_key_once_and_never_resubmits(configured,tmp_path):
    config,_=configured;calls=[]
    health={**{k:v for k,v in config.items()if k not in{'schema_version','enabled','base_url','token_file'}},'ready':True,'capability_id':m.CAPABILITY,'max_duration_seconds':5,'native_720_generation':False}
    def handler(request):
        calls.append((request.method,request.url.path))
        if request.url.path=='/healthz':return httpx.Response(200,json=health)
        if request.method=='POST':raise httpx.ReadError('Synthetic lost acknowledgment',request=request)
        return httpx.Response(404,json={'error':'unknown original attempt'})
    with pytest.raises(MediaError)as error:
        client.generate_video720('A blue boat.',{},tmp_path/'out.mp4',job_id='job1',workspace_id='workspace1',_transport=httpx.MockTransport(handler),_sleep=lambda _seconds:None)
    assert error.value.code=='ATTEMPT_UNKNOWN'
    assert calls==[('GET','/healthz'),('POST','/v1/media/generate'),('GET','/v1/media/job1')]
    assert not(tmp_path/'out.mp4').exists()


def test_definitive_submit_rejection_never_polls_or_resubmits(configured,tmp_path):
    config,_=configured;calls=[]
    health={**{k:v for k,v in config.items()if k not in{'schema_version','enabled','base_url','token_file'}},'ready':True,'capability_id':m.CAPABILITY,'max_duration_seconds':5,'native_720_generation':False}
    def handler(request):
        calls.append((request.method,request.url.path))
        return httpx.Response(200,json=health)if request.method=='GET'else httpx.Response(422,json={'error':'rejected'})
    with pytest.raises(MediaError)as error:
        client.generate_video720('A blue boat.',{},tmp_path/'out.mp4',job_id='job1',workspace_id='workspace1',_transport=httpx.MockTransport(handler))
    assert error.value.code=='DISPATCH_REJECTED'and calls==[('GET','/healthz'),('POST','/v1/media/generate')]


@pytest.mark.parametrize('case',['completed','cancelled','scope-changed','no-drain','forced'])
def test_real_cpu_child_scope_force_and_clean_cancellation_custody(tmp_path,monkeypatch,case):
    lock=redirect_lock(monkeypatch,tmp_path);poison=Path(str(lock)+'.poison')
    monkeypatch.setenv('TULSHE_MEDIA_GPU_LOCK','/shared/gpu4.lock');monkeypatch.setenv('TULSHE_VIDEO_720_GPU_UUID','GPU-65be4c86-ba09-d1e9-808c-982249492645')
    generator=object.__new__(engine.NativeVideo720Generator);generator.runtime_digest='sha256:'+'a'*64;generator.lock=threading.Lock();generator.active=False
    output=tmp_path/('e'*64+'.mp4');children=[];signals=[];original_popen=subprocess.Popen;original_signal=engine._signal_owned
    script='''import hashlib,json,sys,time\nfrom pathlib import Path\nraw=sys.stdin.buffer.read();envelope=json.loads(raw);output=Path(sys.argv[1]);receipt=Path(sys.argv[2]);case=sys.argv[3]\nif case=="forced":time.sleep(20)\noutput.write_bytes(b"fake protocol bytes, no model output")\nvalue={"scope_sha256":hashlib.sha256(raw).hexdigest(),"adapter_digest":envelope["adapter_digest"],"state":"cancelled"if case=="cancelled"else"completed","cuda_synchronized_before_exit":case!="no-drain","metadata":{}}\nif case=="scope-changed":value["scope_sha256"]="0"*64\nreceipt.write_text(json.dumps(value))\n'''
    def spawn(args,**kwargs):
        assert args[1:3]==['-m','services.workers.media.native.video720_engine']
        assert kwargs['pass_fds']and kwargs['stdin']==subprocess.PIPE and kwargs['start_new_session']is True
        process=original_popen([sys.executable,'-c',script,args[args.index('--output')+1],args[args.index('--result')+1],case],**kwargs)
        children.append(process);return process
    def own_signal(process,identity,value):signals.append(value);return original_signal(process,identity,value)
    monkeypatch.setattr(engine.subprocess,'Popen',spawn);monkeypatch.setattr(engine,'_signal_owned',own_signal)
    monkeypatch.setattr(engine,'validate_video',lambda path,expected=None:{'decode_sandbox':{'full_decode':True}})
    if case=='forced':
        count=iter([0.]);monkeypatch.setattr(engine,'time',SimpleNamespace(monotonic=lambda:next(count,851.),sleep=time.sleep,time=time.time))
    try:
        if case=='completed':
            metadata=generator.generate_job(body(FakeGenerator()),output,cancelled=lambda:False)
            assert metadata['child_execution']['reaped']is True and metadata['cuda_synchronized_before_release']is True and output.exists()
        else:
            with pytest.raises((MediaError,InterruptedError)):generator.generate_job(body(FakeGenerator()),output,cancelled=lambda:False)
        assert len(children)==1 and children[0].poll()is not None
        assert poison.exists()is(case in{'scope-changed','no-drain','forced'})
        if case=='forced':assert signal.SIGKILL in signals
        assert generator.active is False and generator.lock.acquire(blocking=False);generator.lock.release()
    finally:
        for process in children:
            if process.poll()is None:process.kill();process.wait(timeout=3)


def test_child_cancel_before_torch_import_writes_exact_clean_receipt(tmp_path,monkeypatch):
    import io
    original=engine.Path;lock=tmp_path/'gpu4.lock';lock.touch();descriptor=os.open(lock,os.O_RDWR)
    Path(str(lock)+'.poison').write_text('owned custody')
    attempts=tmp_path/'attempts';raw=attempts/('raw-'+'f'*64);raw.mkdir(parents=True);(raw/'cancel').touch()
    def paths(value):
        if str(value)=='/shared/gpu4.lock':return lock
        if str(value)=='/shared/gpu4.lock.poison':return Path(str(lock)+'.poison')
        if str(value)=='/runtime/attempts':return attempts
        return original(value)
    monkeypatch.setattr(engine,'Path',paths);monkeypatch.setenv('TULSHE_VIDEO_720_LOCK_FD',str(descriptor))
    payload=json.dumps({'body':body(FakeGenerator()),'gpu_uuid':'GPU-65be4c86-ba09-d1e9-808c-982249492645','adapter_digest':m.source_digest(),'runtime_image_digest':'sha256:'+'a'*64}).encode()
    monkeypatch.setattr(sys,'stdin',SimpleNamespace(buffer=io.BytesIO(payload)))
    try:
        assert 'torch'not in sys.modules and engine._child(raw/'output.mp4',raw/'result.json')is True
        result=json.loads((raw/'result.json').read_text())
        assert result['state']=='cancelled'and result['cuda_synchronized_before_exit']is True
        assert result['scope_sha256']==hashlib.sha256(payload).hexdigest()and'torch'not in sys.modules
    finally:os.close(descriptor)
