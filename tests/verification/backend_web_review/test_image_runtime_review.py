"""Independent no-model/no-Docker regressions for image device custody."""
import copy,json,subprocess,threading
from pathlib import Path
from types import SimpleNamespace
import httpx,pytest
from infra.gpu import image_runtime as runtime
from services.workers.image.adapter import NativeImageGenerator
from services.workers.image.device import gpu_serial

@pytest.mark.parametrize('failure',[InterruptedError('synthetic cancel'),RuntimeError('synthetic pipeline failure')])
def test_physical_mutex_survives_python_unwind_until_cuda_drains(tmp_path,monkeypatch,failure):
    monkeypatch.setenv('TULSHE_IMAGE_GPU_LOCK',str(tmp_path/'gpu1.lock'))
    kernel_queued=threading.Event();sync_entered=threading.Event();drain=threading.Event();second_entered=threading.Event();errors=[];devices=[]
    class CUDA:
        def reset_peak_memory_stats(self,*args,**kwargs):pass
        def synchronize(self,device=None):devices.append(device);sync_entered.set();assert drain.wait(2)
    class Generator:
        def __init__(self,**kw):pass
        def manual_seed(self,seed):return self
    def pipeline(**kw):kernel_queued.set();raise failure
    generator=object.__new__(NativeImageGenerator);generator.model={'steps':4,'guidance':1.};generator.lock=threading.Lock();generator.torch=SimpleNamespace(cuda=CUDA(),Generator=Generator);generator.pipeline=pipeline;generator.device='cuda:0'
    def first():
        try:generator.generate('Public synthetic no-model fixture.',{},tmp_path/'unused.png')
        except BaseException as error:errors.append(type(error).__name__)
    def second():
        with gpu_serial():second_entered.set()
    worker=threading.Thread(target=first);waiter=threading.Thread(target=second)
    try:
        worker.start();assert kernel_queued.wait(1);waiter.start()
        assert sync_entered.wait(.3),'Python unwind never synchronizes the queued CUDA work'
        assert not second_entered.wait(.1),'Physical mutex released before CUDA work completed'
        assert devices==['cuda:0'],'Drain must select the exact image device'
    finally:
        drain.set();worker.join(2);waiter.join(2)
    assert second_entered.is_set() and errors

@pytest.fixture
def launch_world(tmp_path,monkeypatch):
    # Exercise historical GPU1 recovery through fake Docker only. Default
    # two-A100 launch rejection has its own independent policy regressions.
    monkeypatch.setenv('TULSHE_GPU_PROFILE','legacy-four-a100')
    from infra.gpu import launch_policy
    monkeypatch.setattr(launch_policy,'_inspect',lambda _: {
        'HostConfig':{'DeviceRequests':[{'DeviceIDs':['1'],'Count':0}],
                      'Runtime':'runc','Devices':[],'Privileged':False},
        'Config':{'Env':[]}})
    root=tmp_path/'project';source=root/'services/workers/image';source.mkdir(parents=True);(source/'server.py').write_text('# public synthetic source only\n');(source.parent/'gpu_device.py').write_text('# public shared-device fixture only\n');state=root/'.data/image-hardened';state.mkdir(parents=True)
    (root/'.data/image-runtime.token').write_text('synthetic-private-service-key-'*3);(root/'.data/image-runtime.token').chmod(0o600)
    monkeypatch.setattr(runtime,'ROOT',root);monkeypatch.setattr(runtime,'STATE',state);monkeypatch.setattr(runtime,'MODEL',tmp_path/'public-model-fixture')
    world=SimpleNamespace(old_image='sha256:'+'a'*64,new_image='sha256:'+'b'*64,base_image='sha256:'+'c'*64,proxy_alive=False,healthy=True,commands=[],health_calls=0,proxy_calls=0,clock=0.,old=None,internal=True)
    def tick():world.clock+=1;return world.clock
    monkeypatch.setattr(runtime,'time',SimpleNamespace(monotonic=tick,time=lambda:1234567890,sleep=lambda _:None))
    def run(args,**kwargs):
        world.commands.append(args)
        if args[:3]==['docker','image','inspect']:
            value=world.base_image if args[3]==runtime.BASE else world.new_image
            return subprocess.CompletedProcess(args,0,value+'\n','')
        if args[:3]==['docker','network','inspect']:return subprocess.CompletedProcess(args,0,json.dumps([{'Internal':world.internal,'Labels':{runtime.LABEL:'true'},'IPAM':{'Config':[{'Subnet':'172.23.0.0/16'}]}}]),'')
        if args[:2]==['docker','run']:
            world.old={**world.old,'Image':world.new_image,'State':{'Running':True}};return subprocess.CompletedProcess(args,0,'d'*64+'\n','')
        return subprocess.CompletedProcess(args,0,'','')
    monkeypatch.setattr(runtime,'subprocess',SimpleNamespace(run=run,DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(runtime,'inspect',lambda _:world.old)
    class HTTP:
        def __init__(self,*args,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,*args,**kwargs):
            world.health_calls+=1
            if not world.healthy or not world.proxy_alive:raise httpx.ConnectError('synthetic unavailable private ingress')
            return httpx.Response(200,json={'ready':True,'runtime_image_digest':world.new_image})
    monkeypatch.setattr(runtime,'httpx',SimpleNamespace(Client=HTTP,HTTPError=httpx.HTTPError))
    def proxy():world.proxy_calls+=1;world.proxy_alive=True
    monkeypatch.setattr(runtime,'proxy',proxy)
    world.old={'Id':'e'*64,'Image':world.new_image,'State':{'Running':True},'Config':{'Labels':{runtime.LABEL:'true'}},'NetworkSettings':{'Networks':{runtime.NETWORK:{'IPAddress':'172.23.0.2'}}}}
    return world

def test_running_same_image_is_not_readiness_when_health_fails(launch_world):
    launch_world.healthy=False
    try:result=runtime.launch()
    except (TimeoutError,RuntimeError,ValueError):return
    assert result.get('ready') is not True,'Running container state is not authenticated service readiness'

def test_same_image_recovers_missing_proxy_before_reporting_ready(launch_world):
    result=runtime.launch()
    assert result['ready'] is True
    assert launch_world.proxy_calls>=1 and launch_world.health_calls>=1,'Idempotent launcher omitted ingress recovery/health validation'

def test_replace_never_stops_an_unowned_same_name_container(launch_world):
    launch_world.old['Image']=launch_world.old_image;launch_world.old['Config']['Labels']={}
    with pytest.raises(ValueError,match='owner|attest'):runtime.launch(replace=True)
    destructive=[cmd for cmd in launch_world.commands if cmd[:2] in [['docker','stop'],['docker','rename'],['docker','rm']]]
    assert not destructive,'Replacement mutated an unrelated same-name container before ownership attestation'


def test_replacement_retires_managed_proxy_before_recreating_ingress(launch_world,monkeypatch):
    launch_world.old['Image']=launch_world.old_image;launch_world.proxy_alive=True;events=[]
    def stop():events.append('stop-proxy');launch_world.proxy_alive=False
    def start():
        assert not launch_world.proxy_alive,'Old managed listener still owns ingress during replacement'
        events.append('start-proxy');launch_world.proxy_alive=True
    monkeypatch.setattr(runtime,'stop_proxy',stop);monkeypatch.setattr(runtime,'proxy',start)
    assert runtime.launch(replace=True)['ready'] is True
    assert events.index('stop-proxy')<events.index('start-proxy')

def test_existing_noninternal_network_is_rejected_before_container_launch(launch_world):
    launch_world.internal=False
    with pytest.raises(ValueError,match='internal|network'):runtime.launch(replace=True)
    assert not any(cmd[:2]==['docker','run'] for cmd in launch_world.commands)

def test_source_snapshot_drops_files_removed_since_previous_build(launch_world):
    stale=runtime.STATE/'source/services/workers/image/removed_module.py';stale.parent.mkdir(parents=True);stale.write_text('# stale unapproved source')
    assert runtime.launch()['ready'] is True
    assert not stale.exists()

def test_failed_startup_never_restarts_legacy_rollback_after_device_poison(launch_world,monkeypatch):
    launch_world.old['Image']=launch_world.old_image
    def failed(_image):
        marker=runtime.ROOT/'.data/gpu1-shared/gpu1.lock.poison';marker.write_text('{"version":1,"error_class":"SyntheticCudaFault"}')
        raise RuntimeError('synthetic poisoned startup')
    monkeypatch.setattr(runtime,'wait_ready',failed)
    with pytest.raises(RuntimeError,match='startup|FENCED|fenc'):runtime.launch(replace=True)
    assert not any(cmd[:2]==['docker','start'] for cmd in launch_world.commands),'Automatic rollback bypassed the persistent device fence'

def test_stop_success_rename_failure_restores_exact_original_running_cell(launch_world,monkeypatch):
    world=launch_world;world.old['Image']=world.old_image;world.old['Name']='/'+runtime.NAME
    run=runtime.subprocess.run
    monkeypatch.setattr(runtime,'inspect',lambda _:copy.deepcopy(world.old))
    def fail_rename(args,**kwargs):
        if args[:2]==['docker','stop']:
            world.commands.append(args);world.old['State']['Running']=False
            return subprocess.CompletedProcess(args,0,'','')
        if args[:2]==['docker','rename']:
            world.commands.append(args)
            raise subprocess.CalledProcessError(1,args)
        if args[:2]==['docker','start']:
            world.commands.append(args);assert args[2]==world.old['Id'];world.old['State']['Running']=True
            return subprocess.CompletedProcess(args,0,'','')
        return run(args,**kwargs)
    monkeypatch.setattr(runtime.subprocess,'run',fail_rename)
    with pytest.raises(subprocess.CalledProcessError):runtime.launch(replace=True)
    assert world.old['State']['Running']
    assert ['docker','start',world.old['Id']] in world.commands
    assert not any(args[:2]==['docker','run'] for args in world.commands)
