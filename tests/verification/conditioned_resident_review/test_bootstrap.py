"""Independent CPU-only bootstrap and plan-boundary checks."""
import fcntl,json,os
from pathlib import Path
from types import SimpleNamespace
from infra.gpu import resident_hardening as rh
from services.workers import isolated_entrypoint as bootstrap
from services.workers.media.native import pins
from services.workers.media.native.conditioned_protocol import adapter_digest


def test_constructor_and_generation_share_guard_with_drain_before_server(monkeypatch,tmp_path):
    from services.asset_processing import client
    key=tmp_path/'cell.token';key.write_text('synthetic-private-key-'+'x'*40);key.chmod(0o600)
    lock=tmp_path/'device.lock';trace=[];threads=[];before=adapter_digest()
    for name in [*bootstrap.THREAD_ENV,'TULSHE_MEDIA_TOKEN_FILE','TULSHE_CONDITIONED_TOKEN_FILE','TULSHE_ENGINE_TOKEN_FILE','TULSHE_TOKENIZER_TOKEN_FILE']:
        monkeypatch.setenv(name,os.environ.get(name,'synthetic-pre-bootstrap-value'))
    monkeypatch.setenv('TULSHE_CELL_TOKEN_FILE',str(key));monkeypatch.setenv('TULSHE_MEDIA_GPU_LOCK',str(lock));monkeypatch.setenv('TULSHE_DECODE_MODE','broker')
    monkeypatch.setattr(client,'readiness',lambda:{'ready':True})
    monkeypatch.setattr(bootstrap.gpu_device,'synchronize_loaded_cuda',lambda:trace.append('drained'))
    monkeypatch.setattr(pins,'gpu_serial',pins.gpu_serial) # restore runtime patch after this test.
    torch=SimpleNamespace(set_num_threads=lambda n:threads.append(('intra',n)),set_num_interop_threads=lambda n:threads.append(('inter',n)))
    generator=SimpleNamespace(health=lambda:{'ready':True})
    app=SimpleNamespace(state=SimpleNamespace(store=SimpleNamespace(generator=generator)))
    def server(application,*args,**kwargs):
        assert application.state.store.generator.health()['ready']
        with lock.open('a+b') as other:
            fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB);fcntl.flock(other,fcntl.LOCK_UN)
        trace.append('serving')
        with pins.gpu_serial():trace.append('generation')
        return 'served'
    uvicorn=SimpleNamespace(run=server)
    def invoke(module,**kwargs):
        assert module=='services.workers.media.native.server'
        assert os.environ['OMP_NUM_THREADS']=='4' and os.environ['OPENBLAS_NUM_THREADS']=='1'
        with pins.gpu_serial():trace.append('constructor') # must not reacquire/deadlock outer initialization lock.
        return uvicorn.run(app)
    assert bootstrap.run('media',[],invoke=invoke,uvicorn_module=uvicorn,torch_module=torch)=='served'
    assert trace==['constructor','drained','serving','generation','drained']
    assert threads==[('intra',4),('inter',1)] and adapter_digest()==before


def test_plan_preserves_upstream_opt_source_without_broad_app_mount_or_inline_secret(monkeypatch,tmp_path):
    project=tmp_path/'project';modelroot=tmp_path/'models';model=modelroot/('a'*40);model.mkdir(parents=True)
    token=project/'.data/media-runtime.token';token.parent.mkdir(parents=True);secret='synthetic-cell-token-'+'y'*40;token.write_text(secret);token.chmod(0o600)
    monkeypatch.setattr(rh,'ROOT',project);monkeypatch.setattr(rh,'MODEL_ROOT',modelroot);monkeypatch.setattr(rh,'source_files',lambda:{'services/workers/example.py':'0'*64})
    row={'Id':'b'*64,'Image':'sha256:'+'c'*64,'Name':'/tulshe-speech-gpu4','Config':{'Entrypoint':['/usr/bin/python3'],'Cmd':['-m','services.workers.media.native.server','--profile','speech','--model-path','/models','--root','/runtime','--port','18104'],'Env':['PYTHONPATH=/workspace:/opt/source:/opt/acestep']},'HostConfig':{'DeviceRequests':[{'DeviceIDs':['4']}],'PortBindings':{'18104/tcp':[{'HostIp':'127.0.0.1','HostPort':'18104'}]}},'Mounts':[{'Source':str(model),'Destination':'/models','RW':False},{'Source':str(project/'.data/speech-runtime'),'Destination':'/runtime','RW':True},{'Source':str(project/'.data/media-gpu4'),'Destination':'/shared','RW':True},{'Source':str(project),'Destination':'/workspace','RW':False}]}
    plan=rh.make_plan([row])[0];argv=rh.launch_args(plan,'sha256:'+'d'*64)
    assert plan['python_path']=='/opt/tulshe:/opt/source:/opt/acestep'
    assert all(mount['destination']!='/workspace' for mount in plan['mounts'])
    assert secret not in json.dumps(plan) and secret not in repr(argv)
    assert '--read-only' in argv and '--cap-drop' in argv and '--network' in argv and '-p' not in argv
