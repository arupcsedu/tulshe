"""CPU/fake-Docker proofs for current dedicated-cache transition custody."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from infra.gpu import cache_window as window, qualify_cache as launcher
from services.workers import text_cache_entrypoint as wrapper


class Docker:
    def __init__(self, events):
        self.events = events; self.rows = {}; self.fail_create = False; self.fail_start = False
        self.client = SimpleNamespace(close=lambda: events.append('close'))
    def inspect(self, ident):
        return next((row for row in self.rows.values() if ident in {row['Id'], row['Name'].lstrip('/')}), None)
    def stop(self, ident):
        self.events.append(('stop', ident)); self.rows[ident]['State']['Running'] = False
    def network(self, _name): return {'Internal': True}
    def running(self): return [{'Id': row['Id']} for row in self.rows.values() if row['State']['Running']]
    def call(self, method, path, **_kwargs):
        if path.startswith('/images/'):
            return {'RepoDigests': list(launcher.IMAGES.values())}
        if path.startswith('/networks/'):return {'Internal':True}
        assert method == 'DELETE' and path.startswith('/containers/')
        ident = path.split('/')[2]; self.events.append(('delete', ident)); self.rows.pop(ident, None)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv('TULSHE_GPU_PROFILE', raising=False)
    events=[]; docker=Docker(events); controller=window.controller
    monkeypatch.setattr(controller, 'ROOT', tmp_path)
    monkeypatch.setattr(controller, 'STATE', tmp_path/'.data/two-a100')
    monkeypatch.setattr(launcher, 'ROOT', tmp_path)
    monkeypatch.setattr(launcher, 'port_available', lambda _port:None)
    monkeypatch.setenv('TULSHE_TEXT_CACHE_ROOT', str(tmp_path/'cache-control'))
    deployment={'cells': {}}
    for number,key in enumerate(['text','research','image','music'], 1):
        ident=f'{number:064x}'; deployment['cells'][key]={'id':ident}
        docker.rows[ident]={'Id':ident,'Name':'/'+controller.CELLS[key].name,'State':{'Running':key in {'text','music'}},
            'HostConfig':{'DeviceRequests':[{'DeviceIDs':[str(controller.CELLS[key].device)],'Count':0}]},'Config':{}}
    monkeypatch.setattr(controller, 'Docker', lambda:docker)
    monkeypatch.setattr(controller, 'applied', lambda _docker: deployment)
    monkeypatch.setattr(controller, 'attest_clone', lambda key,row,record: events.append(('attest',key)) if row['Id']==record['id'] else pytest.fail('Canonical identity mismatch'))
    @contextmanager
    def exclusive():
        events.append('controller-lock')
        yield
        events.append('controller-unlock')
    @contextmanager
    def maintenance(device):
        assert device==0; events.append('admission-fence')
        try: yield
        finally: events.append('admission-unfence')
    monkeypatch.setattr(controller, 'exclusive', exclusive)
    monkeypatch.setattr(controller, 'admission_maintenance', maintenance)
    def drained(device):
        assert device==0
        assert not any(row['State']['Running'] and controller.device_ids(row)==[0] for row in docker.rows.values())
        events.append('drained')
    monkeypatch.setattr(controller, 'drained', drained)
    monkeypatch.setattr(controller, 'hardware', lambda device:80000 if device==0 else pytest.fail('Wrong GPU'))
    monkeypatch.setattr(launcher, 'assert_empty_device', lambda device: events.append(('empty',device)))
    model=tmp_path/'model'; model.mkdir(); files=[]
    for name,content in [('tokenizer.json',b'{}'),('chat_template.jinja',b'public synthetic template')]:
        (model/name).write_bytes(content)
        files.append({'file':name,'size_bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()})
    (model/'tulshe-snapshot.json').write_text(json.dumps({'model_id':'Qwen/Qwen3.5-9B','upstream_revision':'c202236235762e1c871ad0ccb60c8ee5ba337b9a','checkpoint_digest':launcher.digest(files),'files':files}))
    monkeypatch.setattr(launcher, 'MODEL', model)
    source=tmp_path/'services/workers/text_cache_entrypoint.py'; source.parent.mkdir(parents=True);source.write_text('public fake source')
    def run(args, **_kwargs):
        events.append(('command',list(args)))
        if args[0]=='nvidia-smi':return SimpleNamespace(stdout='GPU-'+'1'*8+'-'+'1'*4+'-'+'1'*4+'-'+'1'*4+'-'+'1'*12)
        if args[1:3]==['image','inspect']:return SimpleNamespace(stdout=json.dumps([{'RepoDigests':list(launcher.IMAGES.values())}]))
        if args[1]=='create':
            ident=f'{100+len(docker.rows):064x}';name=args[args.index('--name')+1]
            labels=dict(args[i+1].split('=',1) for i,value in enumerate(args) if value=='--label')
            devices=[{'DeviceIDs':[args[args.index('--gpus')+1].split('=')[1]],'Count':0}] if '--gpus' in args else []
            docker.rows[ident]={'Id':ident,'Name':'/'+name,'State':{'Running':False},'Image':'sha256:'+'f'*64,
                'Config':{'Labels':labels,'Env':[args[i+1] for i,value in enumerate(args) if value=='-e']},
                'HostConfig':{'DeviceRequests':devices,'Runtime':'runc','Privileged':False,'Devices':[]},
                'NetworkSettings':{'Networks':{'tulshe-cache-private':{'IPAddress':'172.19.0.2'}}}}
            if docker.fail_create:raise TimeoutError('Synthetic lost create acknowledgement')
            return SimpleNamespace(stdout=ident)
        if args[1]=='start':
            docker.rows[args[2]]['State']['Running']=True
            if docker.fail_start:raise TimeoutError('Synthetic lost start acknowledgement')
            return SimpleNamespace(stdout=args[2])
        if args[1]=='inspect':
            if '--format' in args:return SimpleNamespace(stdout='true')
            return SimpleNamespace(stdout=json.dumps([docker.inspect(args[2])]))
        raise AssertionError(args)
    monkeypatch.setattr(launcher, 'run', run)
    monkeypatch.setattr(launcher.subprocess, 'run', lambda *_a,**_k:SimpleNamespace(returncode=0,stdout='',stderr=''))
    class Client:
        def __init__(self,**_kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*_args):pass
        def get(self,*_args,**_kwargs):return SimpleNamespace(status_code=200)
        def post(self,*_args,**_kwargs):events.append('native-reset');return SimpleNamespace(status_code=200,json=lambda:{'reset_verified':True})
    monkeypatch.setattr(launcher.httpx, 'Client', Client)
    return SimpleNamespace(events=events,docker=docker,deployment=deployment,root=tmp_path)


@pytest.mark.parametrize('engine',['vllm','sglang'])
def test_default_launch_is_gpu0_and_fenced_before_owned_peer_eviction(world,engine):
    record=launcher.launch(engine,'cache-current','workspace_alpha',18320)
    assert record['gpu']==0 and record['physical_device_policy']=='exclusive-drained-gpu0-lifetime-v2'
    commands=[event[1] for event in world.events if isinstance(event,tuple) and event[0]=='command']
    create=[args for args in commands if args[1]=='create']
    assert len(create)==(2 if engine=='sglang' else 1)
    assert create[0][create[0].index('--gpus')+1]=='device=0'
    assert 'TULSHE_CACHE_GPU_LOCK=/shared/gpu0.lock' in create[0]
    assert str(world.root/'.data/two-a100/devices/0')+':/shared' in create[0]
    if engine=='sglang':assert '--gpus' not in create[1] and 'NVIDIA_VISIBLE_DEVICES=void' in create[1]
    assert world.events.index('admission-fence') < next(i for i,e in enumerate(world.events) if isinstance(e,tuple) and e[0]=='stop')
    assert world.events.index('drained') < next(i for i,e in enumerate(world.events) if isinstance(e,tuple) and e[0]=='command' and e[1][0]=='nvidia-smi')
    assert world.docker.rows[world.deployment['cells']['music']['id']]['State']['Running']
    assert all(not world.docker.rows[v['id']]['State']['Running'] for k,v in world.deployment['cells'].items() if k!='music')
    assert (Path(record['folder'])/'launch.json').stat().st_mode&0o077==0


@pytest.mark.parametrize('device',[1,2,3,4,True,'0'])
def test_wrong_device_fails_before_any_controller_or_files(world,device):
    with pytest.raises(ValueError):launcher.launch('vllm','cache-wrong','workspace_alpha',18320,gpu=device)
    assert world.events==[]
    assert not (world.root/'.data/text-cache-candidates').exists()


def test_foreign_gpu0_allocation_is_retained_before_fence_or_stop(world):
    world.docker.rows['foreign']={'Id':'foreign','Name':'/foreign','State':{'Running':True},'HostConfig':{'DeviceRequests':[{'DeviceIDs':['0'],'Count':0}]},'Config':{}}
    with pytest.raises(RuntimeError,match='Foreign GPU allocation'):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert world.docker.rows['foreign']['State']['Running']
    assert 'admission-fence' not in world.events
    assert not any(isinstance(e,tuple) and e[0] in {'stop','command','delete'} for e in world.events)


def test_fault_fence_is_not_cleared_and_prevents_mutation(world):
    path=world.root/'.data/two-a100/devices/0/controller.poison';path.parent.mkdir(parents=True);path.symlink_to(world.root/'absent')
    with pytest.raises(RuntimeError,match='fault fence'):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert path.is_symlink() and 'admission-fence' not in world.events


def test_unreadable_legacy_fault_directory_cannot_silently_hide_a_fault(world):
    base=world.root/'.data/media-gpu4';base.mkdir(parents=True);(base/'historical.poison').write_text('retained')
    base.chmod(0)
    try:
        with pytest.raises(RuntimeError,match='cannot be inspected'):
            launcher.launch('vllm','cache-new','workspace_alpha',18320)
        assert 'admission-fence' not in world.events
        assert world.docker.rows[world.deployment['cells']['text']['id']]['State']['Running']
    finally:base.chmod(0o700)


def test_unconfirmed_drain_poison_prevents_any_cache_create(world,monkeypatch):
    monkeypatch.setattr(window.controller,'drained',lambda _device:(_ for _ in ()).throw(RuntimeError('Synthetic retained context')))
    with pytest.raises(RuntimeError,match='retained context'):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert (world.root/'.data/two-a100/devices/0/controller.poison').is_file()
    assert not any(isinstance(e,tuple) and e[0]=='command' and (e[1][0]=='nvidia-smi' or e[1][1] in {'create','start'}) for e in world.events)


@pytest.mark.parametrize('failure',['fail_create','fail_start'])
def test_lost_acknowledgement_destroys_only_recorded_owned_cell(world,failure):
    setattr(world.docker,failure,True)
    with pytest.raises(TimeoutError):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert set(world.docker.rows)=={v['id'] for v in world.deployment['cells'].values()}
    assert any(isinstance(e,tuple) and e[0]=='delete' for e in world.events)
    assert not (world.root/'.data/two-a100/devices/0/controller.poison').exists()


def test_cleanup_retires_before_reset_destroy_and_preserves_gpu4(world,monkeypatch):
    record=launcher.launch('sglang','cache-new','workspace_alpha',18320)
    monkeypatch.setattr(window,'retire',lambda _record:world.events.append('durable-retirement'))
    launcher.cleanup(record)
    assert world.events.index('durable-retirement')<world.events.index('native-reset')
    assert record['destroyed'] and record['native_reset_verified']
    assert set(world.docker.rows)=={v['id'] for v in world.deployment['cells'].values()}
    assert world.docker.rows[world.deployment['cells']['music']['id']]['State']['Running']
    world.docker.rows[world.deployment['cells']['text']['id']]['State']['Running']=True
    launcher.cleanup(record) # Exact cells are already absent; keep the new canonical owner.
    assert world.docker.rows[world.deployment['cells']['text']['id']]['State']['Running']
    assert not (world.root/'.data/two-a100/devices/0/controller.poison').exists()


@pytest.mark.parametrize('change',['owner','device'])
def test_cleanup_refuses_changed_identity_before_retirement_or_delete(world,monkeypatch,change):
    record=launcher.launch('vllm','cache-new','workspace_alpha',18320)
    row=world.docker.rows[record['container_id']]
    if change=='owner':row['Config']['Labels'][window.LABEL]='foreign-owner'
    else:row['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['4']
    monkeypatch.setattr(window,'retire',lambda _record:pytest.fail('Changed cell retired registry state'))
    with pytest.raises(RuntimeError):launcher.cleanup(record)
    assert record['container_id'] in world.docker.rows


@pytest.mark.parametrize('state',['registration','lease'])
def test_existing_registry_dependencies_fail_before_peer_mutation(world,state):
    root=world.root/'cache-control';root.mkdir()
    with sqlite3.connect(root/'cells.sqlite') as db:
        db.executescript('CREATE TABLE cells(id,container_id,state);CREATE TABLE leases(expires_at);')
        if state=='registration':db.execute("INSERT INTO cells VALUES('cache-old','old','active')")
        else:db.execute('INSERT INTO leases VALUES(?)',(10**12,))
    with pytest.raises(RuntimeError,match='Retire|Drain'):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert not any(isinstance(e,tuple) and e[0] in {'stop','command'} for e in world.events)


def test_cleanup_retires_exact_registered_profile_and_leaves_purge_verification_honest(world):
    from services.workers import text_cache
    import time
    record=launcher.launch('vllm','cache-new','workspace_alpha',18320)
    cfg=record['config'];folder=Path(record['folder']);proof=folder/'qualified.json'
    proof.write_text(json.dumps({'pins':{key:cfg[key] for key in text_cache.PINS},
        'limits':{key:cfg[key] for key in ['max_input_tokens','max_output_tokens','context_window','concurrency']},
        'checks':{key:True for key in text_cache.CHECKS},'control_code_sha256':text_cache.control_code_digest()}))
    store=text_cache.configured()
    store.register(cfg,cell_id=cfg['deployment_cell_id'],workspace_id=cfg['workspace_namespace'],
        service_token_file=folder/'inference.token',control_token_file=folder/'control.token',
        container_id=record['container_id'],proof_path=proof,expires_at=time.time()+600,
        attest=lambda _row:world.docker.inspect(record['container_id']))
    launcher.cleanup(record)
    row=store.status()[0]
    assert row['state']=='retired' and row['epoch']==1
    assert row['purge_state']=='pending' and row['purge_verified']==0
    assert record['container_id'] not in world.docker.rows


def test_no_run_does_not_read_files_controller_or_registry(world,monkeypatch):
    monkeypatch.setattr(window,'runtime_environment',lambda:pytest.fail('No-run read configuration'))
    with pytest.raises(SystemExit):launcher.main(['--engine','vllm','--cell-id','cache-new','--workspace','workspace_alpha','--port','18320'])
    assert world.events==[]


def test_registry_and_fault_directory_symlinks_fail_closed(world):
    target=world.root/'cache-control';target.mkdir();(target/'cells.sqlite').symlink_to(world.root/'absent')
    with pytest.raises(RuntimeError,match='Unsafe cache'):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert 'admission-fence' not in world.events


def test_low_memory_cannot_create_a_cache(world,monkeypatch):
    monkeypatch.setattr(window.controller,'hardware',lambda _device:65535)
    with pytest.raises(RuntimeError,match='64GiB'):launcher.launch('vllm','cache-new','workspace_alpha',18320)
    assert not any(isinstance(e,tuple) and e[0]=='command' and (e[1][0]=='nvidia-smi' or e[1][1] in {'create','start'}) for e in world.events)


@pytest.mark.parametrize('failure',['duplicate','primary_name','tokenizer_name','port','snapshot','model_bytes','image','network','missing_network','wrapper'])
def test_preparation_failure_never_evicts_a_healthy_runtime(world,monkeypatch,failure):
    if failure=='duplicate':(world.root/'.data/text-cache-candidates/cache-new').mkdir(parents=True)
    elif failure=='port':monkeypatch.setattr(launcher,'port_available',lambda _port:(_ for _ in ()).throw(ValueError('Synthetic occupied loopback port')))
    elif failure in {'primary_name','tokenizer_name'}:
        suffix='-tokenizer' if failure=='tokenizer_name' else ''
        world.docker.rows['existing']={'Id':'existing','Name':'/tulshe-cache-new'+suffix,'State':{'Running':False},'HostConfig':{'DeviceRequests':[]},'Config':{}}
    elif failure=='snapshot':(launcher.MODEL/'tulshe-snapshot.json').write_text('{}')
    elif failure=='model_bytes':(launcher.MODEL/'tokenizer.json').write_text('changed public bytes')
    elif failure=='wrapper':(world.root/'services/workers/text_cache_entrypoint.py').unlink()
    elif failure=='image':
        original=launcher.run
        monkeypatch.setattr(launcher,'run',lambda args,**kw:SimpleNamespace(stdout='[]') if args[1:3]==['image','inspect'] else original(args,**kw))
    elif failure in {'network','missing_network'}:
        original=world.docker.call
        monkeypatch.setattr(world.docker,'call',lambda method,path,**kw:(None if failure=='missing_network' else {'Internal':False}) if path.startswith('/networks/') else original(method,path,**kw))
    with pytest.raises((ValueError,KeyError,FileNotFoundError)):
        launcher.launch('sglang' if failure=='tokenizer_name' else 'vllm','cache-new','workspace_alpha',18320)
    assert 'admission-fence' not in world.events
    assert not any(isinstance(e,tuple) and e[0]=='stop' for e in world.events)
    assert world.docker.rows[world.deployment['cells']['text']['id']]['State']['Running']
    assert not any(isinstance(e,tuple) and e[0]=='command' and e[1][1] in {'create','start'} for e in world.events)


def test_scoped_cleanup_can_destroy_own_faulted_cell_but_never_clear_fault(world):
    record=launcher.launch('vllm','cache-new','workspace_alpha',18320)
    path=world.root/'.data/two-a100/devices/0/controller.poison';path.write_text('retained fault')
    launcher.cleanup(record)
    assert record['destroyed'] and path.read_text()=='retained fault'
    with pytest.raises(RuntimeError,match='fault fence'):
        launcher.launch('vllm','cache-later','workspace_alpha',18321)


@pytest.mark.parametrize('removed',[True,False])
def test_remove_acknowledgement_is_reconciled_by_exact_absence(world,monkeypatch,removed):
    record=launcher.launch('vllm','cache-new','workspace_alpha',18320)
    original=world.docker.call
    def delete(method,path,**kwargs):
        if method=='DELETE':
            if removed:original(method,path,**kwargs)
            raise TimeoutError('Synthetic lost remove acknowledgement')
        return original(method,path,**kwargs)
    monkeypatch.setattr(world.docker,'call',delete)
    if removed:
        launcher.cleanup(record)
        assert record['destroyed'] and not (world.root/'.data/two-a100/devices/0/controller.poison').exists()
    else:
        with pytest.raises(TimeoutError):launcher.cleanup(record)
        assert record['container_id'] in world.docker.rows
        assert (world.root/'.data/two-a100/devices/0/controller.poison').is_file()


def test_probe_wrong_device_never_reaches_control_transport(world,monkeypatch):
    from infra.gpu import cache_proof
    monkeypatch.setattr(cache_proof,'_probe',lambda *_a,**_k:pytest.fail('Wrong-device probe reached transport'))
    for device in [1,2,4]:
        with pytest.raises(ValueError):cache_proof.probe({'gpu':device})


def test_malformed_current_record_cannot_enter_controller_custody(world):
    with pytest.raises(RuntimeError,match='launch owner'):
        with window.window({'gpu':0}):pytest.fail('Malformed cache entered transition')
    assert world.events==[]


def test_default_registration_requires_new_gpu0_physical_proof_before_signer(world,monkeypatch):
    from infra.gpu import register_cache
    record=launcher.launch('vllm','cache-new','workspace_alpha',18320)
    proof=world.root/'old-proof.json';proof.write_text('{}')
    monkeypatch.setattr(register_cache,'configured',lambda:pytest.fail('Old proof reached signer'))
    with pytest.raises(ValueError,match='fresh GPU0 cache proof'):
        register_cache.main(['--launch-record',str(Path(record['folder'])/'launch.json'),
            '--proof',str(proof),'--workspace-id','workspace_alpha','--run'])


def test_current_registration_attests_primary_and_auxiliary_under_controller_lock(world,monkeypatch):
    from infra.gpu import register_cache
    record=launcher.launch('sglang','cache-new','workspace_alpha',18320)
    proof=world.root/'proof.json';proof.write_text(json.dumps({'physical_profile':{
        'device':0,'policy':record['physical_device_policy'],'wrapper_sha256':record['physical_wrapper_sha256']}}))
    def register(cfg,**kwargs):
        assert world.events[-1]=='controller-lock'
        assert len(cfg['auxiliary_container_ids'])==1
        return {'cache_profile':{'manifest':{'cell_id':cfg['deployment_cell_id'],
            'profile_id':'public-test-profile','expires_at':kwargs['expires_at']}}}
    monkeypatch.setattr(register_cache,'configured',lambda:SimpleNamespace(register=register))
    value=register_cache.main(['--launch-record',str(Path(record['folder'])/'launch.json'),
        '--proof',str(proof),'--workspace-id','workspace_alpha','--run'])
    assert value['deployment_cell_id']=='cache-new' and value['cache_qualified']


def test_entrypoint_gpu0_mutex_encloses_empty_check_and_engine_without_cuda(monkeypatch):
    from services.workers import isolated_entrypoint,text_cache_runtime
    events=[]
    monkeypatch.delenv('TULSHE_GPU_PROFILE',raising=False)
    monkeypatch.setenv('TULSHE_CACHE_GPU_LOCK','/shared/gpu0.lock')
    monkeypatch.setenv('TULSHE_CACHE_GPU_UUID','GPU-'+'1'*8+'-'+'1'*4+'-'+'1'*4+'-'+'1'*4+'-'+'1'*12)
    @contextmanager
    def serial(path):
        assert path=='/shared/gpu0.lock';events.append('lock')
        try:yield
        finally:events.append('unlock')
    monkeypatch.setattr(wrapper,'serial',serial);monkeypatch.setattr(wrapper,'fenced',lambda _path:False)
    monkeypatch.setattr(wrapper,'assert_empty_device',lambda _identity:events.append('empty'))
    monkeypatch.setattr(isolated_entrypoint,'thread_bounds',lambda:events.append('threads'))
    monkeypatch.setattr(text_cache_runtime,'main',lambda:events.append('engine'))
    wrapper.main();assert events==['lock','empty','threads','engine','unlock']
