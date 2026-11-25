"""CPU-only staging fault tests. Every Docker/DB/GPU operation is fake.

No test container, native profile or hardware support is established here.
"""
from contextlib import contextmanager
from copy import deepcopy
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import pytest

from infra.gpu import calculator_stage as stage
from infra.gpu import two_a100 as ctl

def h(value):return hashlib.sha256(value.encode()).hexdigest()

@pytest.fixture
def world(tmp_path,monkeypatch):
    root=tmp_path/'project';root.mkdir();state=root/'.data/two-a100'
    monkeypatch.setattr(stage,'ROOT',root);monkeypatch.setattr(ctl,'ROOT',root);monkeypatch.setattr(ctl,'STATE',state)
    # Prevent any incidental host/GPU command, DB or socket probe in this unit.
    monkeypatch.setattr(stage.subprocess,'check_output',lambda *a,**k:pytest.fail('Host command reached CPU fault fixture'))
    monkeypatch.setattr(stage,'free_port',lambda:None)
    monkeypatch.setattr(stage.os,'chown',lambda *a,**k:None)
    monkeypatch.setattr(stage,'runtime_owner',lambda path:{'uid':1006,'gid':1006,'mode':0o700})
    generation='20261125T210000Z-1234abcd';nonce='a'*32;rows={};records={}
    for key,cell in ctl.CELLS.items():
        ident=stage.OLD_ID if key=='text' else h('unit-cell:'+key)
        image=stage.IMAGE if key=='text' else 'sha256:'+h('unit-image:'+key)
        source=root/'.data/unit-original'/key
        mounts=[{'Type':'bind','Source':str(source/'runtime'),'Destination':'/runtime','Mode':'rw','RW':True,'Propagation':'rprivate'},
                {'Type':'bind','Source':str(state/'devices'/str(cell.device)),'Destination':'/shared','Mode':'rw','RW':True,'Propagation':'rprivate'},
                {'Type':'bind','Source':'/synthetic-immutable-models/'+key,'Destination':'/models','Mode':'ro','RW':False,'Propagation':'rprivate'},
                {'Type':'bind','Source':str(source/'token'),'Destination':'/run/cell.token','Mode':'ro','RW':False,'Propagation':'rprivate'}]
        config={'Hostname':cell.name,'Image':image,'User':'1006:1006','Env':['SYNTHETIC_UNIT=1'],
            'Cmd':['-m','services.workers.isolated_entrypoint','--target','vllm','--','--model','/models'],
            'Entrypoint':['/usr/bin/python3'],'WorkingDir':'/runtime',
            'Labels':{ctl.LABEL:'two-a100','com.tulshe.two-a100-profile':key,'com.tulshe.two-a100-original':h('older:'+key)}}
        host={'ReadonlyRootfs':True,'Privileged':False,'CapDrop':['ALL'],'PortBindings':{},
            'NetworkMode':'tulshe-unit-'+key,'Mounts':None,'Binds':[m['Source']+':'+m['Destination']+':'+m['Mode'] for m in mounts],
            'DeviceRequests':[{'Driver':'nvidia','Count':0,'DeviceIDs':[str(cell.device)],'Capabilities':[['gpu']],'Options':{}}],
            'RestartPolicy':{'Name':'no','MaximumRetryCount':0},'AutoRemove':False,'OomKillDisable':False}
        row={'Id':ident,'Image':image,'Name':'/'+cell.name,'Config':config,'HostConfig':host,'Mounts':mounts,
            'State':{'Running':False,'Status':'exited','Pid':0,'StartedAt':'0001-01-01T00:00:00Z'},'RestartCount':0,
            'NetworkSettings':{'Networks':{host['NetworkMode']:{'NetworkID':'unit-network-'+key,'IPAddress':''}}}}
        rows[ident]=row;records[key]={'id':ident,'image':image,'original_id':h('older:'+key),'original_name':cell.name,
            'backup_name':cell.name+'-old-backup','assigned_device':cell.device,'fingerprint':ctl.fingerprint(row)}
    monkeypatch.setattr(stage,'OLD_SEAL',records['text']['fingerprint'])
    for number in range(59):
        row=deepcopy(rows[stage.OLD_ID]);row.update(Id=h('unrelated:'+str(number)),Name='/unit-unrelated-'+str(number));rows[row['Id']]=row
    foreign=deepcopy(rows[stage.OLD_ID]);foreign.update(Id=stage.FOREIGN,Image=stage.FOREIGN_IMAGE,Name='/ragbench_engine')
    foreign['State'].update(Running=True,Status='running',Pid=123456,StartedAt='unit-foreign-epoch');rows[stage.FOREIGN]=foreign
    monkeypatch.setattr(stage,'FOREIGN_FP',stage.raw_fp(foreign))
    applied={'profile':'two-a100','cells':records}
    cfg={'engine':'vllm','model_id':'Qwen/Qwen3.5-9B','release_id':'qwen35-9b-c2022362-vllm-0191',
         'image_digest':stage.IMAGE,'chat_template_kwargs':{'enable_thinking':False}}
    for name,value in {'.data/two-a100/applied.json':applied,'.data/text-runtime.json':cfg,
                       '.data/runtime-env.json':{'unchanged-main-flags':'synthetic-unit'}}.items():stage.publish(root/name,value)
    stage.publish(root/'.data/text-runtime.token',b'synthetic-private-unit-token-not-native',raw=True)
    stage.publish(root/stage.PROJECT_SNAPSHOT,{'docker':{ident:{} for ident in rows}})
    stage.publish(root/stage.BASELINE,{'synthetic-unit-baseline':True,'snapshot_sha256':stage.sha(root/stage.PROJECT_SNAPSHOT)})
    source={'commit':'a'*40,'hashes':{'synthetic-unit-source':'b'*64}}
    monkeypatch.setattr(stage,'source_snapshot',lambda:deepcopy(source))
    database={'host':'127.0.0.1','port':55432,'dbname':'tulshe','user':'tulshe',
        'dsn_sha256':'d'*64,'database_connection_performed':False}
    actual_control_database=stage.control_database
    monkeypatch.setattr(stage,'control_database',lambda:deepcopy(database))
    @contextmanager
    def exclusive():yield
    @contextmanager
    def maintenance(device):
        assert device==0
        marker=state/'maintenance/0.json';raw=stage.packed({'device':0,'owner':'c'*32,'profile':'two-a100'})
        # Match the pinned product context: file fsync only. The executor must
        # additionally make the new directory entry durable before mutation.
        marker.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        descriptor=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(descriptor,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        try:yield
        finally:
            stage.need(stage.private_bytes(marker)==raw,'Normal fixture maintenance owner changed');marker.unlink()
    fake_ctl=SimpleNamespace(CELLS=ctl.CELLS,creation_body=ctl.creation_body,fingerprint=ctl.fingerprint,
        attest_clone=ctl.attest_clone,exclusive=exclusive,admission_maintenance=maintenance,
        assert_fault_controls_clear=ctl.assert_fault_controls_clear,idle=lambda device:None)
    monkeypatch.setattr(stage,'controller',lambda:fake_ctl)
    original_class=stage.Docker
    class FakeDocker(original_class):
        def __init__(self):
            self.rows=rows;self.pending=None;self.deadline=time.monotonic()+300;self.inner=self
            self.operations=[];self.failure=None
        def inspect(self,ident):
            return deepcopy(self.rows.get(ident) or next((x for x in self.rows.values() if x['Name']=='/'+ident),None))
        def network(self,name):return {'Id':'unit-network-'+name.removeprefix('tulshe-unit-'),'Name':name,'Internal':True}
        def inventory(self):return {key:stage.signature(value) for key,value in self.rows.items()}
        def call(self,method,path,body=None,params=None,timeout=None,**kw):
            assert method=='POST' and ('/start' not in path and '/stop' not in path and '/exec' not in path)
            operation='create' if path=='/containers/create' else 'rename'
            ordinal=1+sum(x[0]==operation for x in self.operations)
            if self.failure==(operation,ordinal,'before'):raise TimeoutError('Synthetic uncertain transport before side effect')
            if operation=='create':
                ident=h('unit-parser-clone');config={k:deepcopy(v) for k,v in body.items() if k not in ('HostConfig','NetworkingConfig')}
                host=deepcopy(body['HostConfig']);mounts=[]
                for bind in host['Binds']:
                    src,dest,mode=bind.split(':');mounts.append({'Type':'bind','Source':src,'Destination':dest,'Mode':mode,'RW':mode=='rw','Propagation':'rprivate'})
                row={'Id':ident,'Image':body['Image'],'Name':'/'+params['name'],'Config':config,'HostConfig':host,'Mounts':mounts,
                    'State':{'Running':False,'Status':'created','Pid':0,'StartedAt':'0001-01-01T00:00:00Z'},'RestartCount':0,
                    'NetworkSettings':{'Networks':{host['NetworkMode']:{'NetworkID':self.network(host['NetworkMode'])['Id'],'Aliases':deepcopy(body['NetworkingConfig']['EndpointsConfig'][host['NetworkMode']]['Aliases']),'IPAddress':''}}}}
                self.rows[ident]=row;response={'Id':ident}
            else:
                ident=path.split('/')[2];assert not any(x['Name']=='/'+params['name'] for x in self.rows.values())
                self.rows[ident]['Name']='/'+params['name'];response=None
            self.operations.append((operation,ident,deepcopy(params)))
            if self.failure==(operation,ordinal,'after'):raise TimeoutError('Synthetic lost acknowledgment after side effect')
            return response
    docker=FakeDocker();monkeypatch.setattr(stage,'Docker',lambda _ctl:docker)
    directory=root/'.data/calculator-stage'/generation;directory.mkdir(parents=True,mode=0o700)
    body=stage.proposal(fake_ctl,rows[stage.OLD_ID],applied,cfg,generation,nonce)
    old_pair={name:stage.private_bytes(root/name) for name in stage.FILES[:2]}
    plan={'version':1,'created_at':stage.utc(),'generation':generation,'nonce':nonce,'source':source,'control_database':database,
        'old_text':deepcopy(rows[stage.OLD_ID]),'applied':applied,'inventory':docker.inventory(),
        'foreign':stage.signature(foreign),'private_network_id':'unit-network-text',
        'all_host_before_count':len(rows),'protected_project_ids':sorted(rows),
        'files':{name:stage.sha(root/name) for name in stage.FILES},
        'old_pair_b64':{name:base64.b64encode(value).decode() for name,value in old_pair.items()},
        'proposal':body,'native_activation_allowed':False,'model_qualified':False,'maximum_seconds':300}
    path=directory/'plan.json';stage.publish(path,plan)
    monkeypatch.setenv('TULSHE_CALCULATOR_STAGE_APPLY_RELEASE','1')
    return SimpleNamespace(root=root,plan=plan,path=path,directory=directory,docker=docker,ctl=fake_ctl,
        old_pair=old_pair,foreign=deepcopy(foreign),original_docker_class=original_class,
        actual_control_database=actual_control_database)

def test_complete_stopped_apply_preserves_rollback_foreign_other_cells_and_has_no_authority(world):
    assert stage.apply(world.path,stage.sha(world.path))==0
    deployment=stage.read(world.root/'.data/two-a100/applied.json');cfg=stage.read(world.root/'.data/text-runtime.json')
    for key,value in world.plan['applied']['cells'].items():
        if key!='text':assert deployment['cells'][key]==value
    assert cfg=={**json.loads(world.old_pair['.data/text-runtime.json']),'parser_settings':{'tool_call_parser':'qwen3_coder'}}
    assert world.docker.rows[stage.OLD_ID]['Name']=='/'+world.plan['proposal']['rollback_name']
    assert ctl.fingerprint(world.docker.rows[stage.OLD_ID])==stage.OLD_SEAL
    assert world.docker.rows[stage.FOREIGN]==world.foreign
    assert len(world.docker.rows)==73 and all(not r['State']['Running'] for k,r in world.docker.rows.items() if k!=stage.FOREIGN)
    assert [x[0] for x in world.docker.operations]==['create','rename','rename']
    assert not (world.root/'.data/two-a100/maintenance/0.json').exists()
    assert stage.read(world.directory/'apply/result.json')['native_activations']==0

def test_all_host_count_is_sealed_separately_from_protected_project_scope(world):
    extra=deepcopy(world.docker.rows[stage.OLD_ID]);extra.update(Id=h('extra-host-owner'),Name='/unit-extra-host-owner')
    world.docker.rows[extra['Id']]=extra
    plan=stage.read(world.path);plan['inventory']=world.docker.inventory();plan['all_host_before_count']=73
    assert len(plan['protected_project_ids'])==72
    stage.publish(world.path,plan,replace=True)
    assert stage.apply(world.path,stage.sha(world.path))==0
    result=stage.read(world.directory/'apply/result.json')
    assert result['all_host_inventory_count']==74 and result['protected_project_inventory_count']==73
    assert world.docker.rows[extra['Id']]==extra

def test_unreviewed_inventory_addition_blocks_before_staging(world):
    extra=deepcopy(world.docker.rows[stage.OLD_ID]);extra.update(Id=h('unreviewed-new-owner'),Name='/unit-unreviewed-owner')
    world.docker.rows[extra['Id']]=extra
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert world.docker.operations==[]

def test_normal_fence_directory_is_durable_before_any_docker_transport(world,monkeypatch):
    events=[];original_sync=stage.fsync_dir;original_call=world.docker.call
    marker_parent=world.root/'.data/two-a100/maintenance'
    def synced(path):
        result=original_sync(path)
        if path==marker_parent:events.append('fence-directory-durable')
        return result
    def transported(method,path,**kwargs):
        assert 'fence-directory-durable' in events
        events.append('docker-transport');return original_call(method,path,**kwargs)
    monkeypatch.setattr(stage,'fsync_dir',synced);monkeypatch.setattr(world.docker,'call',transported)
    assert stage.apply(world.path,stage.sha(world.path))==0
    assert events.index('fence-directory-durable')<events.index('docker-transport')

def test_fence_directory_fsync_failure_cannot_create_or_publish_pair(world,monkeypatch):
    original=stage.fsync_dir;failed=False
    def synced(path):
        nonlocal failed
        if path==world.root/'.data/two-a100/maintenance' and not failed:
            failed=True;raise OSError('Synthetic admission directory fsync failure')
        return original(path)
    monkeypatch.setattr(stage,'fsync_dir',synced)
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert failed and world.docker.operations==[]
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())
    result=stage.read(world.directory/'apply/result.json')
    assert result['pretransport_failed_without_shared_mutations'] is True
    assert not (world.root/'.data/two-a100/maintenance/0.json').exists()

@pytest.mark.parametrize('failure',[('create',1,'before'),('create',1,'after'),('rename',1,'before'),
    ('rename',1,'after'),('rename',2,'before'),('rename',2,'after')])
def test_uncertain_transport_never_retries_or_races_rollback_and_retains_fence(world,failure):
    world.docker.failure=failure
    assert stage.apply(world.path,stage.sha(world.path))==2
    result=stage.read(world.directory/'apply/result.json')
    assert result['owned_fence_retained'] is True and result['resolved'] is False
    assert (world.root/'.data/two-a100/maintenance/0.json').exists()
    assert (world.root/'.data/two-a100/devices/0'/('calculator-stage-'+world.plan['nonce']+'.poison')).exists()
    assert not any('rollback' in p.name for p in (world.directory/'apply').glob('*.claim.json'))
    assert world.docker.rows[stage.FOREIGN]==world.foreign
    assert all(not r['State']['Running'] for k,r in world.docker.rows.items() if k!=stage.FOREIGN)

def test_known_validation_failure_rolls_back_exact_pair_and_names_without_deletion(world,monkeypatch):
    original=stage.expected_new
    def fail_after_create(*args,**kwargs):raise ValueError('Synthetic independent configuration rejection')
    monkeypatch.setattr(stage,'expected_new',fail_after_create)
    # Rollback revalidation also rejects the unreviewed clone, so it stays
    # stopped under a retained fence; no attempt to adopt/delete/start it.
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())
    assert world.docker.rows[stage.OLD_ID]['Name']=='/'+stage.CANONICAL
    assert len(world.docker.rows)==73
    assert stage.read(world.directory/'apply/result.json')['owned_fence_retained'] is True

def test_config_second_write_failure_is_recoverable_from_prewrite_intent(world,monkeypatch):
    original=stage.publish;failed=False
    def publication(path,value,**options):
        nonlocal failed
        if path==world.root/'.data/text-runtime.json' and not failed:
            failed=True;raise OSError('Synthetic disk failure between two config files')
        return original(path,value,**options)
    monkeypatch.setattr(stage,'publish',publication)
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert stage.read(world.directory/'apply/result.json')['known_mutations_rolled_back'] is True
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())
    assert world.docker.rows[stage.OLD_ID]['Name']=='/'+stage.CANONICAL
    assert not (world.root/'.data/two-a100/maintenance/0.json').exists()
    assert len(world.docker.rows)==73

def test_interrupt_after_success_flag_never_accepts_a_rolled_back_generation(world):
    # Deliver an exception at the actual asynchronous-signal boundary after
    # result.passed is set, without adding a production-only test hook.
    triggered=False;previous=sys.gettrace()
    def interrupt(frame,event,arg):
        nonlocal triggered
        if frame.f_code is stage.apply.__code__ and event=='line' and frame.f_locals.get('result',{}).get('passed') is True:
            triggered=True;sys.settrace(None);raise InterruptedError('Synthetic late SIGTERM after verified success flag')
        return interrupt
    sys.settrace(interrupt)
    try:code=stage.apply(world.path,stage.sha(world.path))
    finally:sys.settrace(previous)
    assert triggered and code==2
    result=stage.read(world.directory/'apply/result.json')
    assert result['passed'] is False and result['staged_stopped'] is False and result['error_class']=='InterruptedError'
    assert result['known_mutations_rolled_back'] is True
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())
    assert world.docker.rows[stage.OLD_ID]['Name']=='/'+stage.CANONICAL

def test_operator_rollback_after_success_preserves_stopped_variant_and_old_bytes(world,monkeypatch):
    assert stage.apply(world.path,stage.sha(world.path))==0
    operator=world.directory/'operator-resolution.json'
    stage.publish(operator,{'plan_sha256':stage.sha(world.path),'nonce':world.plan['nonce'],
        'current_source_commit':world.plan['source']['commit'],'no_mutation_rpc_inflight_confirmed':True,
        'rollback_exact_owned_generation':True})
    monkeypatch.setenv('TULSHE_CALCULATOR_STAGE_ROLLBACK_RELEASE','1')
    assert stage.rollback(world.path,stage.sha(world.path),operator)==0
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())
    assert world.docker.rows[stage.OLD_ID]['Name']=='/'+stage.CANONICAL
    assert len(world.docker.rows)==73 and world.docker.rows[stage.FOREIGN]==world.foreign

def test_interrupt_after_rollback_success_flag_is_never_reported_as_pass(world,monkeypatch):
    assert stage.apply(world.path,stage.sha(world.path))==0
    operator=world.directory/'operator-resolution.json'
    stage.publish(operator,{'plan_sha256':stage.sha(world.path),'nonce':world.plan['nonce'],
        'current_source_commit':world.plan['source']['commit'],'no_mutation_rpc_inflight_confirmed':True,
        'rollback_exact_owned_generation':True})
    monkeypatch.setenv('TULSHE_CALCULATOR_STAGE_ROLLBACK_RELEASE','1')
    previous=sys.getprofile();triggered=False
    def interrupt(frame,event,arg):
        nonlocal triggered
        outcome=frame.f_locals.get('out') if frame.f_code is stage.rollback.__code__ else None
        # Real C dict.update return is still inside the protected try. Unlike
        # line/opcode tracing, this directly observes the completed mutation.
        if (event=='c_return' and isinstance(outcome,dict) and outcome.get('passed') is True
            and getattr(arg,'__name__',None)=='update' and getattr(arg,'__self__',None) is outcome):
            triggered=True;sys.setprofile(None);raise InterruptedError('Synthetic late rollback SIGTERM')
    sys.setprofile(interrupt)
    try:code=stage.rollback(world.path,stage.sha(world.path),operator)
    finally:sys.setprofile(previous)
    result=stage.read(world.directory/'apply/rollback-result.json')
    assert triggered and code==2 and result['passed'] is False and result['error_class']=='InterruptedError'
    assert all(stage.private_bytes(world.root/name)==data for name,data in world.old_pair.items())
    assert world.docker.rows[stage.OLD_ID]['Name']=='/'+stage.CANONICAL

@pytest.mark.parametrize('when',['before','after'])
def test_root_resolves_create_uncertainty_without_second_create_or_fake_ack(world,monkeypatch,when):
    world.docker.failure=('create',1,when);assert stage.apply(world.path,stage.sha(world.path))==2
    # A new operator command is a fresh process: root has independently
    # confirmed no mutation RPC remains in flight; no time-based inference.
    world.docker.pending=None;world.docker.failure=None
    operator=world.directory/'operator-resolution.json'
    value={'plan_sha256':stage.sha(world.path),'nonce':world.plan['nonce'],
        'current_source_commit':world.plan['source']['commit'],'no_mutation_rpc_inflight_confirmed':True,
        'rollback_exact_owned_generation':True}
    if when=='after':value['resolved_created_id']=h('unit-parser-clone')
    else:value['no_created_container_confirmed']=True
    stage.publish(operator,value);monkeypatch.setenv('TULSHE_CALCULATOR_STAGE_ROLLBACK_RELEASE','1')
    assert stage.rollback(world.path,stage.sha(world.path),operator)==0
    assert len([op for op in world.docker.operations if op[0]=='create'])==(1 if when=='after' else 0)
    assert not (world.directory/'apply/create-stopped.ack.json').exists()
    assert all(stage.private_bytes(world.root/name)==data for name,data in world.old_pair.items())
    assert not (world.root/'.data/two-a100/maintenance/0.json').exists()
    assert world.docker.rows[stage.FOREIGN]==world.foreign

def test_unknown_source_or_main_runtime_change_blocks_before_docker_mutation(world,monkeypatch):
    stage.publish(world.root/'.data/runtime-env.json',{'unexpected-change':True},replace=True)
    with pytest.raises(RuntimeError):stage.apply(world.path,stage.sha(world.path))
    assert world.docker.operations==[]

@pytest.mark.parametrize('change',['head','code'])
def test_different_committed_source_or_code_is_rejected_before_transport(world,monkeypatch,change):
    value=deepcopy(world.plan['source'])
    if change=='head':value['commit']='b'*40
    else:value['hashes']['synthetic-unit-source']='c'*64
    monkeypatch.setattr(stage,'source_snapshot',lambda:value)
    with pytest.raises(RuntimeError):stage.apply(world.path,stage.sha(world.path))
    assert world.docker.operations==[]

def test_inherited_disposable_control_database_is_rejected_before_transport(world,monkeypatch):
    database=deepcopy(world.plan['control_database']);database['port']=55123
    monkeypatch.setattr(stage,'control_database',lambda:database)
    with pytest.raises(RuntimeError):stage.apply(world.path,stage.sha(world.path))
    assert world.docker.operations==[]

@pytest.mark.parametrize('key',['PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE'])
def test_libpq_environment_override_is_closed_before_db_import_or_transport(world,monkeypatch,key):
    monkeypatch.setenv(key,'synthetic-untrusted-override')
    monkeypatch.setattr(stage,'control_database',world.actual_control_database)
    with pytest.raises(RuntimeError,match='Inherited libpq'):stage.apply(world.path,stage.sha(world.path))
    assert world.docker.operations==[] and not (world.directory/'apply').exists()

def test_even_new_digest_cannot_change_reviewed_physical_device_or_launch(world):
    value=stage.read(world.path);value['proposal']['create_body']['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['4']
    stage.publish(world.path,value,replace=True)
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert world.docker.operations==[]

def test_existing_foreign_admission_marker_is_never_removed(world):
    marker=world.root/'.data/two-a100/maintenance/0.json';stage.publish(marker,{'owner':'unrelated'})
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert stage.read(marker)=={'owner':'unrelated'} and world.docker.operations==[]

def test_wrong_observed_runtime_owner_blocks_before_create(world,monkeypatch):
    monkeypatch.setattr(stage,'runtime_owner',lambda path:{'uid':0,'gid':0,'mode':0o700})
    assert stage.apply(world.path,stage.sha(world.path))==2
    assert world.docker.operations==[]
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())

def test_reconcile_never_adopts_unknown_created_id_or_mutates(world,capsys):
    world.docker.failure=('create',1,'after');assert stage.apply(world.path,stage.sha(world.path))==2
    before=deepcopy(world.docker.rows);operations=list(world.docker.operations)
    assert stage.reconcile(world.path,stage.sha(world.path))==0
    assert world.docker.rows==before and world.docker.operations==operations
    assert 'operator_resolution_required' in capsys.readouterr().out

def test_explicit_root_release_is_required_before_transport(world,monkeypatch):
    monkeypatch.delenv('TULSHE_CALCULATOR_STAGE_APPLY_RELEASE')
    with pytest.raises(RuntimeError):stage.apply(world.path,stage.sha(world.path))
    assert world.docker.operations==[]

@pytest.mark.skipif(not hasattr(os,'fork'),reason='Linux process-finalization fence test')
def test_fence_io_failure_exits_without_context_finalizer_clearing_original_marker(world,monkeypatch):
    def failed_fence(*args,**kwargs):raise OSError('Synthetic fault-record I/O failure')
    monkeypatch.setattr(stage,'hold_fence',failed_fence);world.docker.failure=('create',1,'after')
    child=os.fork()
    if child==0:
        # Only the child runs fake transports; real process exit is essential
        # to test Python generator-finalization behavior, with no Docker/GPU.
        stage.apply(world.path,stage.sha(world.path));os._exit(99)
    _,status=os.waitpid(child,0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status)==3
    marker=world.root/'.data/two-a100/maintenance/0.json'
    assert stage.read(marker)=={'device':0,'owner':'c'*32,'profile':'two-a100'}
    assert (world.directory/'apply/emergency-retained-fence.json').is_file()
    assert all(stage.private_bytes(world.root/name)==value for name,value in world.old_pair.items())

def test_executor_source_contains_no_native_lifecycle_or_model_transport():
    import ast
    tree=ast.parse(Path(stage.__file__).read_text())
    forbidden={'start','stop','remove','exec','activate','activate_owned','ready','hardware','drained'}
    assert not [node for node in ast.walk(tree) if isinstance(node,ast.Call)
        and isinstance(node.func,ast.Attribute) and node.func.attr in forbidden]
    assert 'nvidia-smi' not in Path(stage.__file__).read_text()

@pytest.mark.parametrize('wrong',[
    lambda p:p['proposal']['create_body']['HostConfig']['DeviceRequests'][0].update(DeviceIDs=['4']),
    lambda p:p['old_text']['Config'].update(User='0'),
])
def test_exact_plan_digest_prevents_tampering(world,wrong):
    expected=stage.sha(world.path);value=stage.read(world.path);wrong(value);stage.publish(world.path,value,replace=True)
    with pytest.raises(RuntimeError):stage.apply(world.path,expected)
    assert world.docker.operations==[]


def observed_never_started_shape(row,plan):
    """Attachment/state schema from actual root inspect ef0c47b90b3a11b8.

    No native output, Docker action or current runtime receipt is fabricated.
    Only the actual schema is applied to the existing in-memory CPU fixture.
    """
    network=plan['proposal']['create_body']['HostConfig']['NetworkMode']
    aliases=deepcopy(plan['proposal']['create_body']['NetworkingConfig']['EndpointsConfig'][network]['Aliases'])
    row['State']={'Status':'created','Running':False,'Paused':False,'Restarting':False,
        'OOMKilled':False,'Dead':False,'Pid':0,'ExitCode':0,'Error':'',
        'StartedAt':'0001-01-01T00:00:00Z','FinishedAt':'0001-01-01T00:00:00Z'}
    row['NetworkSettings']={'SandboxID':'','SandboxKey':'','Ports':{},'Networks':{network:{
        'IPAMConfig':None,'Links':None,'Aliases':aliases,'DriverOpts':None,'GwPriority':0,
        'NetworkID':'','EndpointID':'','Gateway':'','IPAddress':'','MacAddress':'','IPPrefixLen':0,
        'IPv6Gateway':'','GlobalIPv6Address':'','GlobalIPv6PrefixLen':0,'DNSNames':None}}}
    return row


@pytest.fixture
def unmaterialized_clone(world):
    plan=world.plan;response=world.docker.call('POST','/containers/create',
        body=plan['proposal']['create_body'],params={'name':plan['proposal']['staging_name']})
    row=observed_never_started_shape(world.docker.inspect(response['Id']),plan)
    network=world.docker.network(plan['proposal']['create_body']['HostConfig']['NetworkMode'])
    return row,network


def test_actual_never_started_empty_network_schema_is_accepted_after_private_network_attestation(world,unmaterialized_clone):
    row,network=unmaterialized_clone
    record=stage.expected_new(world.ctl,world.plan['old_text'],row,world.plan,private_network=network)
    assert record['id']==row['Id'] and record['assigned_device']==0
    assert record['fingerprint']==ctl.fingerprint(row)
    assert network['Id']==world.plan['private_network_id'] and network['Internal'] is True


def test_complete_apply_handles_actual_unmaterialized_created_attachment_without_any_start(world,monkeypatch):
    original=world.docker.call
    def call(method,path,**options):
        response=original(method,path,**options)
        if path=='/containers/create':observed_never_started_shape(world.docker.rows[response['Id']],world.plan)
        return response
    monkeypatch.setattr(world.docker,'call',call)
    assert stage.apply(world.path,stage.sha(world.path))==0
    result=stage.read(world.directory/'apply/result.json')
    assert result['passed'] and result['native_activations']==result['model_posts']==0
    assert [operation[0] for operation in world.docker.operations]==['create','rename','rename']
    assert all(not row['State']['Running'] for key,row in world.docker.rows.items() if key!=stage.FOREIGN)


@pytest.mark.parametrize('change',[
    lambda row:row['State'].update(Status='exited'),
    lambda row:row['State'].update(StartedAt='2026-11-25T21:00:00Z'),
    lambda row:row['State'].update(Pid=123456),
    lambda row:row['State'].update(Running=True),
    lambda row:row['State'].update(Paused=True),
    lambda row:row['State'].update(Restarting=True),
    lambda row:row.update(RestartCount=1),
])
def test_empty_network_is_rejected_outside_exact_never_started_state(world,unmaterialized_clone,change):
    row,network=unmaterialized_clone;change(row)
    with pytest.raises(RuntimeError):
        stage.expected_new(world.ctl,world.plan['old_text'],row,world.plan,private_network=network)


@pytest.mark.parametrize('change',[
    lambda settings,endpoint:settings.update(SandboxID='unexpected-sandbox'),
    lambda settings,endpoint:settings.update(SandboxKey='/unexpected/netns'),
    lambda settings,endpoint:endpoint.update(EndpointID='unexpected-endpoint'),
    lambda settings,endpoint:endpoint.update(IPAddress='172.20.0.3'),
    lambda settings,endpoint:endpoint.update(Gateway='172.20.0.1'),
    lambda settings,endpoint:endpoint.update(MacAddress='02:42:ac:14:00:03'),
    lambda settings,endpoint:endpoint.update(NetworkID='f'*64),
    lambda settings,endpoint:endpoint.pop('NetworkID'),
    lambda settings,endpoint:endpoint.update(Aliases=['unreviewed-alias']),
    lambda settings,endpoint:settings.update(Networks={}),
])
def test_empty_network_cannot_hide_any_materialized_or_wrong_attachment(world,unmaterialized_clone,change):
    row,network=unmaterialized_clone;settings=row['NetworkSettings'];endpoint=next(iter(settings['Networks'].values()))
    change(settings,endpoint)
    with pytest.raises(RuntimeError):
        stage.expected_new(world.ctl,world.plan['old_text'],row,world.plan,private_network=network)


@pytest.mark.parametrize('change',[
    lambda network:network.update(Internal=False),
    lambda network:network.update(Id='e'*64),
    lambda network:network.update(Name='different-private-network'),
])
def test_empty_created_network_never_substitutes_for_actual_private_network_attestation(world,unmaterialized_clone,change):
    row,network=unmaterialized_clone;change(network)
    with pytest.raises(RuntimeError,match='Actual sealed private Docker network changed'):
        stage.expected_new(world.ctl,world.plan['old_text'],row,world.plan,private_network=network)


def test_stopped_after_start_requires_actual_sealed_network_id(world,unmaterialized_clone):
    row,network=unmaterialized_clone
    row['State'].update(Status='exited',StartedAt='2026-11-25T21:00:00Z',FinishedAt='2026-11-25T21:01:00Z')
    endpoint=next(iter(row['NetworkSettings']['Networks'].values()))
    endpoint.update(NetworkID=world.plan['private_network_id'],EndpointID='realized-endpoint',IPAddress='172.20.0.3')
    record=stage.expected_new(world.ctl,world.plan['old_text'],row,world.plan,private_network=network)
    assert record['id']==row['Id']
    endpoint['NetworkID']=''
    with pytest.raises(RuntimeError,match='exact never-started clone'):
        stage.expected_new(world.ctl,world.plan['old_text'],row,world.plan,private_network=network)
