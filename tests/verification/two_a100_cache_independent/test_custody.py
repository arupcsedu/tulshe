"""Independent cache transition acceptance with no Docker, nvidia or model calls.

The fake owns synthetic Docker rows, temporary snapshot bytes and SQLite only.
Any unrecognized subprocess/HTTP operation fails instead of reaching the host.
"""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from types import SimpleNamespace

import pytest

from infra.gpu import cache_window, qualify_cache, cache_proof


class World:
    def __init__(self, root):
        self.root=root;self.rows={};self.events=[];self.next_id=100;self.failure=None
        self.network_present=True;self.network_internal=True;self.image_present=True;self.live_jobs=False;self.unknown_removed=set()
        self.client=SimpleNamespace(close=lambda:self.events.append(('close',)))
        self.deployment={'cells':{}}
        for index,name in enumerate(['text','research','image','music'],1):
            ident=f'{index:064x}';device=cache_window.controller.CELLS[name].device
            self.rows[ident]={'Id':ident,'Name':'/'+cache_window.controller.CELLS[name].name,
                'State':{'Running':name in {'text','music'}},'Config':{'Labels':{},'Env':[]},
                'HostConfig':{'DeviceRequests':[{'DeviceIDs':[str(device)],'Count':0}]}}
            self.deployment['cells'][name]={'id':ident}
    def inspect(self,ident):
        self.events.append(('inspect',ident))
        if ident in self.unknown_removed:raise OSError('Synthetic unavailable exact-ID inspection')
        return next((row for row in self.rows.values() if ident in {row['Id'],row['Name'].lstrip('/')}),None)
    def stop(self,ident):
        self.events.append(('stop',ident));self.rows[ident]['State']['Running']=False
    def running(self):return [{'Id':row['Id']} for row in self.rows.values() if row['State']['Running']]
    def network(self,name):return self.call('GET','/networks/'+name)
    def call(self,method,path,**kwargs):
        self.events.append(('docker',method,path))
        if method=='GET' and path.startswith('/images/'):
            return {'RepoDigests':list(qualify_cache.IMAGES.values())}
        if method=='GET' and path.startswith('/networks/'):
            return {'Internal':self.network_internal} if self.network_present else None
        if method=='DELETE' and path.startswith('/containers/'):
            ident=path.split('/')[2]
            if self.failure=='remove-before':raise TimeoutError('Synthetic missing delete acknowledgement before mutation')
            self.rows.pop(ident,None)
            if self.failure=='remove-after-unknown':
                self.unknown_removed.add(ident);raise TimeoutError('Synthetic unavailable delete acknowledgement')
            if self.failure=='remove-after':raise TimeoutError('Synthetic missing delete acknowledgement after mutation')
            return None
        raise AssertionError(('Unsupported fake Docker operation',method,path))
    def command(self,args,**kwargs):
        args=list(args);self.events.append(('command',args))
        if args[0]=='nvidia-smi':
            assert args[1:3]==['-i','0']
            return SimpleNamespace(returncode=0,stdout='GPU-11111111-1111-1111-1111-111111111111',stderr='')
        assert args[0]=='docker', 'No real subprocess is permitted.'
        if args[1:3]==['image','inspect']:
            return SimpleNamespace(returncode=0,stdout=json.dumps([{'RepoDigests':list(qualify_cache.IMAGES.values())}]) if self.image_present else '[]',stderr='')
        if args[1:3]==['network','inspect']:
            return SimpleNamespace(returncode=0 if self.network_present else 1,stdout='',stderr='')
        if args[1]=='create':
            auxiliary='--gpus' not in args
            failure=self.failure.removeprefix('aux-') if self.failure and self.failure.startswith('aux-') and auxiliary else self.failure if not self.failure or not self.failure.startswith('aux-') else None
            if failure=='create-before':raise TimeoutError('Synthetic missing create acknowledgement before mutation')
            self.next_id+=1;ident=f'{self.next_id:064x}';name=args[args.index('--name')+1]
            labels=dict(args[i+1].split('=',1) for i,key in enumerate(args) if key=='--label')
            requests=[{'DeviceIDs':[args[args.index('--gpus')+1].partition('=')[2]],'Count':0}] if '--gpus' in args else []
            self.rows[ident]={'Id':ident,'Name':'/'+name,'State':{'Running':False},
                'Image':'sha256:'+'f'*64,'Config':{'Labels':labels,'Env':[args[i+1] for i,key in enumerate(args) if key=='-e']},
                'HostConfig':{'DeviceRequests':requests,'Runtime':'runc','Privileged':False,'Devices':[]},
                'NetworkSettings':{'Networks':{'tulshe-cache-private':{'IPAddress':'172.30.0.2'}}}}
            if failure=='create-after':raise TimeoutError('Synthetic missing create acknowledgement after mutation')
            return SimpleNamespace(returncode=0,stdout=ident,stderr='')
        if args[1]=='start':
            auxiliary=not self.rows[args[2]]['HostConfig']['DeviceRequests']
            failure=self.failure.removeprefix('aux-') if self.failure and self.failure.startswith('aux-') and auxiliary else self.failure if not self.failure or not self.failure.startswith('aux-') else None
            if failure=='start-before':raise TimeoutError('Synthetic missing start acknowledgement before mutation')
            self.rows[args[2]]['State']['Running']=True
            if failure=='start-after':raise TimeoutError('Synthetic missing start acknowledgement after mutation')
            return SimpleNamespace(returncode=0,stdout=args[2],stderr='')
        if args[1]=='logs':return SimpleNamespace(returncode=0,stdout='',stderr='')
        if args[1]=='inspect' or args[1:3]==['container','inspect']:
            if '--format' in args:return SimpleNamespace(returncode=0,stdout='true',stderr='')
            ident=args[3] if args[1]=='container' else args[2]
            row=self.inspect(ident)
            return SimpleNamespace(returncode=0 if row else 1,stdout=json.dumps([row]) if row else '[]',stderr='')
        raise AssertionError(('Unsupported fake command',args))


@pytest.fixture
def world(tmp_path,monkeypatch):
    monkeypatch.delenv('TULSHE_GPU_PROFILE',raising=False)
    instance=World(tmp_path);controller=cache_window.controller
    monkeypatch.setattr(controller,'ROOT',tmp_path);monkeypatch.setattr(controller,'STATE',tmp_path/'.data/two-a100')
    monkeypatch.setattr(qualify_cache,'ROOT',tmp_path)
    monkeypatch.setenv('TULSHE_TEXT_CACHE_ROOT',str(tmp_path/'cache-registry'))
    monkeypatch.setattr(controller,'Docker',lambda:instance)
    monkeypatch.setattr(controller,'applied',lambda docker:instance.deployment)
    def attest(key,row,record):
        assert row['Id']==record['id'] and row['Name']=='/'+controller.CELLS[key].name
        instance.events.append(('attest',key))
    monkeypatch.setattr(controller,'attest_clone',attest)
    @contextmanager
    def maintenance(device):
        assert device==0;instance.events.append(('maintenance',))
        if instance.live_jobs:raise RuntimeError('Synthetic live GPU0 job or execution lease')
        try:yield
        finally:instance.events.append(('unfence',))
    monkeypatch.setattr(controller,'admission_maintenance',maintenance)
    def drained(device):
        assert device==0
        assert not any(row['State']['Running'] and controller.device_ids(row)==[0] for row in instance.rows.values())
        instance.events.append(('drained',))
    monkeypatch.setattr(controller,'drained',drained)
    monkeypatch.setattr(controller,'hardware',lambda device:80000 if device==0 else pytest.fail('Wrong physical GPU'))
    monkeypatch.setattr(qualify_cache,'assert_empty_device',lambda device:instance.events.append(('empty',device)))
    monkeypatch.setattr(qualify_cache,'port_available',lambda port:instance.events.append(('port',port)))
    monkeypatch.setattr(qualify_cache.subprocess,'run',instance.command)
    monkeypatch.setattr(qualify_cache.subprocess,'check_output',lambda *a,**kw:pytest.fail('Unexpected real subprocess query'))
    model=tmp_path/'synthetic-model';model.mkdir();files=[]
    for name,content in [('tokenizer.json',b'{}'),('chat_template.jinja',b'Original public fixture')]:
        (model/name).write_bytes(content);files.append({'file':name,'size_bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()})
    snapshot={'model_id':'Qwen/Qwen3.5-9B','upstream_revision':'c202236235762e1c871ad0ccb60c8ee5ba337b9a',
              'files':files,'checkpoint_digest':qualify_cache.digest(files)}
    (model/'tulshe-snapshot.json').write_text(json.dumps(snapshot));monkeypatch.setattr(qualify_cache,'MODEL',model)
    source=tmp_path/'services/workers/text_cache_entrypoint.py';source.parent.mkdir(parents=True);source.write_text('Original synthetic wrapper')
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,*args,**kwargs):instance.events.append(('health',));return SimpleNamespace(status_code=200)
        def post(self,*args,**kwargs):instance.events.append(('reset',));return SimpleNamespace(status_code=200,json=lambda:{'reset_verified':True})
    monkeypatch.setattr(qualify_cache.httpx,'Client',Client)
    return instance


def launch(engine='vllm'):
    return qualify_cache.launch(engine,'cache-independent','namespace_independent',18320)


def mutated(world):
    return [event for event in world.events if event[0]=='stop'
            or event[0]=='command' and event[1][0]=='docker' and event[1][1] in {'create','start'}
            or event[0]=='docker' and event[1]=='DELETE']


@pytest.mark.parametrize('device',[1,2,4,True,False,'0'])
def test_wrong_physical_device_is_rejected_before_any_host_control(world,device):
    with pytest.raises(ValueError):qualify_cache.launch('vllm','cache-independent','namespace_independent',18320,gpu=device)
    assert world.events==[] and not (world.root/'.data/text-cache-candidates').exists()


@pytest.mark.parametrize('engine',['vllm','sglang'])
def test_default_launch_uses_one_gpu0_engine_and_only_cpu_tokenizer(world,engine):
    record=launch(engine);creates=[event[1] for event in world.events if event[0]=='command' and event[1][1]=='create']
    assert record['gpu']==0 and len(creates)==(2 if engine=='sglang' else 1)
    assert creates[0][creates[0].index('--gpus')+1]=='device=0'
    if engine=='sglang':
        assert '--gpus' not in creates[1] and 'NVIDIA_VISIBLE_DEVICES=void' in creates[1]
    assert world.rows[world.deployment['cells']['music']['id']]['State']['Running'] is True
    assert next(i for i,event in enumerate(world.events) if event[0]=='maintenance') < next(i for i,event in enumerate(world.events) if event[0]=='stop')


@pytest.mark.parametrize('prerequisite',['directory','model','image','network','missing-network','primary-name','tokenizer-name','occupied-port'])
def test_known_prerequisite_failure_preserves_healthy_text_before_eviction(world,monkeypatch,prerequisite):
    if prerequisite=='directory':(world.root/'.data/text-cache-candidates/cache-independent').mkdir(parents=True)
    if prerequisite=='model':(qualify_cache.MODEL/'tokenizer.json').write_text('changed')
    if prerequisite=='image':world.image_present=False
    if prerequisite=='network':world.network_internal=False
    if prerequisite=='missing-network':world.network_present=False
    if prerequisite=='occupied-port':monkeypatch.setattr(qualify_cache,'port_available',lambda port:(_ for _ in ()).throw(ValueError('Synthetic occupied loopback port')))
    if prerequisite in {'primary-name','tokenizer-name'}:
        name='tulshe-cache-independent'+('-tokenizer' if prerequisite=='tokenizer-name' else '')
        world.rows['named-foreign']={'Id':'named-foreign','Name':'/'+name,'State':{'Running':False},'Config':{},'HostConfig':{'DeviceRequests':[]}}
    with pytest.raises((RuntimeError,ValueError,FileNotFoundError)):
        launch('sglang' if prerequisite=='tokenizer-name' else 'vllm')
    assert mutated(world)==[]
    assert world.rows[world.deployment['cells']['text']['id']]['State']['Running'] is True


@pytest.mark.parametrize('blocker',['foreign','jobs','lease','registration','fault'])
def test_foreign_work_live_jobs_registry_leases_and_faults_block_without_mutation(world,blocker):
    if blocker=='foreign':world.rows['foreign']={'Id':'foreign','Name':'/unowned-gpu0','State':{'Running':True},'Config':{},'HostConfig':{'DeviceRequests':[{'DeviceIDs':['0'],'Count':0}]}}
    if blocker=='jobs':world.live_jobs=True
    if blocker in {'lease','registration'}:
        folder=world.root/'cache-registry';folder.mkdir()
        with sqlite3.connect(folder/'cells.sqlite') as conn:
            conn.executescript('CREATE TABLE cells(id,container_id,state);CREATE TABLE leases(expires_at);')
            if blocker=='lease':conn.execute('INSERT INTO leases VALUES(?)',(10**12,))
            else:conn.execute("INSERT INTO cells VALUES('cache-unrelated','foreign-id','active')")
    if blocker=='fault':
        marker=world.root/'.data/two-a100/devices/0/controller.poison';marker.parent.mkdir(parents=True);marker.write_text('Retained uncertainty')
    with pytest.raises(RuntimeError):launch()
    assert mutated(world)==[]
    assert world.rows[world.deployment['cells']['text']['id']]['State']['Running'] is True
    if blocker=='fault':assert marker.read_text()=='Retained uncertainty'


@pytest.mark.parametrize('failure',['create-before','create-after','start-before','start-after',
    'aux-create-before','aux-create-after','aux-start-before','aux-start-after'])
def test_uncertain_create_or_start_removes_only_this_launchs_attested_cells(world,failure):
    original=set(world.rows);world.failure=failure
    with pytest.raises(TimeoutError):launch('sglang' if failure.startswith('aux-') else 'vllm')
    assert set(world.rows)==original
    assert world.rows[world.deployment['cells']['music']['id']]['State']['Running'] is True
    assert not (world.root/'.data/two-a100/devices/0/controller.poison').exists()


def test_lost_successful_delete_acknowledgement_reconciles_exact_absence(world):
    record=launch();world.failure='remove-after'
    qualify_cache.cleanup(record)
    assert record['destroyed'] is True and record['container_id'] not in world.rows
    assert not (world.root/'.data/two-a100/devices/0/controller.poison').exists()


def test_unconfirmed_delete_retains_owned_cell_and_fault_fence(world):
    record=launch();world.failure='remove-before'
    with pytest.raises(TimeoutError):qualify_cache.cleanup(record)
    assert record['container_id'] in world.rows
    assert (world.root/'.data/two-a100/devices/0/controller.poison').is_file()


def test_delete_followed_by_unknown_exact_inspection_retains_fault_without_repeating_delete(world):
    record=launch();world.failure='remove-after-unknown';world.events.clear()
    with pytest.raises(OSError):qualify_cache.cleanup(record)
    deletes=[event for event in world.events if event[0]=='docker' and event[1]=='DELETE']
    assert len(deletes)==1 and deletes[0][2].endswith(record['container_id'])
    assert (world.root/'.data/two-a100/devices/0/controller.poison').is_file()


def test_cleanup_after_original_absence_never_drains_or_poisons_later_canonical_owner(world):
    record=launch();qualify_cache.cleanup(record)
    text=world.rows[world.deployment['cells']['text']['id']];text['State']['Running']=True
    world.events.clear();qualify_cache.cleanup(record)
    assert text['State']['Running'] is True and ('drained',) not in world.events
    assert mutated(world)==[] and not (world.root/'.data/two-a100/devices/0/controller.poison').exists()


def test_exact_owned_renamed_id_remains_owned_but_unowned_name_replacement_is_preserved(world):
    record=launch();row=world.rows[record['container_id']];row['Name']='/operator-renamed-own-cell'
    qualify_cache.cleanup(record)
    assert row['Id'] not in world.rows
    replacement=deepcopy(row);replacement.update(Id='f'*64,Name='/tulshe-cache-independent')
    replacement['Config']['Labels'][cache_window.LABEL]='another-private-owner'
    world.rows[replacement['Id']]=replacement;world.events.clear()
    with pytest.raises(RuntimeError):qualify_cache.cleanup(record)
    assert world.rows[replacement['Id']]==replacement and mutated(world)==[]


def test_owned_fault_cleanup_preserves_all_existing_fault_markers(world):
    record=launch('sglang');marker=world.root/'.data/two-a100/devices/0/controller.poison';marker.write_text('Never clear automatically')
    qualify_cache.cleanup(record)
    assert record['destroyed'] and marker.read_text()=='Never clear automatically'
    assert record['container_id'] not in world.rows and all(ident not in world.rows for ident in record['auxiliary_container_ids'])


def test_unreadable_legacy_fault_directory_fails_closed_before_peer_eviction(world):
    folder=world.root/'.data/media-gpu4';folder.mkdir(parents=True)
    (folder/'historical.poison').write_text('Uncertain historical CUDA drain')
    folder.chmod(0)
    try:
        with pytest.raises(RuntimeError):launch()
    finally:folder.chmod(0o700)
    assert mutated(world)==[]
    assert world.rows[world.deployment['cells']['text']['id']]['State']['Running'] is True


def test_scoped_cleanup_retires_sqlite_profile_before_destruction_without_fabricated_purge_proof(world):
    from services.workers import text_cache
    record=launch();store=text_cache.configured();cfg=record['config']
    with store.connection() as conn:
        conn.execute("INSERT INTO cells(id,workspace,release_id,profile_id,profile_digest,config,service_token_file,control_token_file,container_id,state,expires_at) VALUES(?,?,?,?,?,?,?,?,?,'active',?)",
            (cfg['deployment_cell_id'],cfg['workspace_namespace'],cfg['release_id'],'synthetic-proof','0'*64,json.dumps(cfg),'synthetic-service-file','synthetic-control-file',record['container_id'],time.time()+300))
    original=world.call
    def call(method,path,**kwargs):
        if method=='DELETE':
            with store.connection() as conn:
                row=conn.execute('SELECT state,epoch FROM cells').fetchone()
                assert row['state']=='retired' and row['epoch']==1
        return original(method,path,**kwargs)
    world.call=call
    qualify_cache.cleanup(record)
    with store.connection() as conn:
        row=conn.execute('SELECT state,epoch,purge_state,purge_verified FROM cells').fetchone()
        assert tuple(row)==('retired',1,'pending',0)


@pytest.mark.parametrize('device',[1,2,4])
def test_wrong_device_registration_fails_before_runtime_environment_or_signing(world,monkeypatch,device):
    from infra.gpu import register_cache
    record=world.root/'foreign-launch.json'
    record.write_text(json.dumps({'gpu':device,'folder':str(world.root),'config':{'workspace_namespace':'namespace_independent'}}))
    monkeypatch.setattr(cache_window,'runtime_environment',lambda:pytest.fail('Wrong-device registration loaded runtime credentials'))
    monkeypatch.setattr(register_cache,'configured',lambda:pytest.fail('Wrong-device registration reached signer'))
    with pytest.raises(ValueError):register_cache.main(['--launch-record',str(record),'--proof',str(world.root/'absent-proof'),'--workspace-id','namespace_independent','--run'])
    assert world.events==[]


@pytest.mark.parametrize('device',[1,2,4])
def test_wrong_device_proof_never_reaches_any_transport(world,monkeypatch,device):
    monkeypatch.setattr(cache_proof,'_probe',lambda *args,**kwargs:pytest.fail('Wrong GPU reached inference transport'))
    with pytest.raises(ValueError):cache_proof.probe({'gpu':device})
    assert world.events==[]
