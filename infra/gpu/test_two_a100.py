"""Independent CPU deployment tests; every Docker/model/device operation is fake.

The fake blueprints retain no actual credentials, model bytes or host identity.
They exercise the complete twelve-cell reconfiguration and failure transactions.
"""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys

import pytest

from infra.gpu import two_a100 as deploy


def digest(value):return hashlib.sha256(value.encode()).hexdigest()


class FakeDocker:
    def __init__(self,rows):
        self.rows={row['Id']:deepcopy(row) for row in rows.values()}
        self.operations=[];self.counter=0;self.fail_create=None;self.fail_rename=None
    def inspect(self,ident):
        row=self.rows.get(ident)
        if row is None:row=next((row for row in self.rows.values() if row['Name'].lstrip('/')==ident),None)
        return deepcopy(row)
    def network(self,name):
        return {'Name':name,'Internal':True,'IPAM':{'Config':[{'Subnet':'10.200.0.0/24'}]}}
    def create(self,name,body):
        self.counter+=1
        failure=self.fail_create
        if failure and failure==(self.counter,'before'):raise RuntimeError('Synthetic create failure before acknowledgment')
        ident=digest('clone:'+str(self.counter))
        config={key:deepcopy(value) for key,value in body.items() if key not in {'HostConfig','NetworkingConfig'}}
        host=deepcopy(body['HostConfig']);mounts=[]
        for mount in host.get('Mounts') or []:
            mounts.append({'Type':mount['Type'],'Source':mount['Source'],'Destination':mount['Target'],
                           'RW':not mount.get('ReadOnly',False)})
        for bind in host.get('Binds') or []:
            source,target,*mode=bind.split(':')
            mounts.append({'Type':'bind','Source':source,'Destination':target,'RW':not mode or mode[0]!='ro'})
        row={'Id':ident,'Name':'/'+name,'Image':body['Image'],'Config':config,'HostConfig':host,
             'Mounts':mounts,'State':{'Running':False},
             'NetworkSettings':{'Networks':{host['NetworkMode']:{'IPAddress':'10.200.0.2'}}}}
        self.rows[ident]=row;self.operations.append(('create',ident,name))
        if failure and failure==(self.counter,'after'):raise RuntimeError('Synthetic lost create acknowledgment')
        return ident
    def rename(self,ident,name):
        self.operations.append(('rename',ident,name))
        failure=self.fail_rename
        if failure and failure[0]==len([row for row in self.operations if row[0]=='rename']):
            self.fail_rename=None
            if failure[1]=='after':self.rows[ident]['Name']='/'+name
            raise RuntimeError('Synthetic lost rename acknowledgment')
        assert not any(row['Name']=='/'+name and key!=ident for key,row in self.rows.items())
        self.rows[ident]['Name']='/'+name
    def remove(self,ident):
        self.operations.append(('remove',ident));assert not self.rows[ident]['State']['Running']
        self.rows.pop(ident)
    def running(self):return [{'Id':key} for key,row in self.rows.items() if row['State']['Running']]
    def start(self,ident):self.operations.append(('start',ident));self.rows[ident]['State']['Running']=True
    def stop(self,ident):self.operations.append(('stop',ident));self.rows[ident]['State']['Running']=False


@pytest.fixture
def world(tmp_path,monkeypatch):
    root=tmp_path/'project';root.mkdir();state=root/'.data/two-a100'
    layout=root/'two-a100.json';definition=json.loads(deploy.LAYOUT.read_text())
    # The host layout may already declare every installed optional profile.
    # This fixture models the preserved base deployment independently; each
    # optional-profile test adds only the declarations it is exercising.
    definition['groups']={str(device):[key for key,cell in deploy.BASE_CELLS.items()if cell.device==device]
                          for device in(0,4)}
    layout.write_text(json.dumps(definition))
    baseline=root/'baseline.json';rows={};snapshot={}
    monkeypatch.setattr(deploy,'ROOT',root);monkeypatch.setattr(deploy,'STATE',state)
    monkeypatch.setattr(deploy,'LAYOUT',layout);monkeypatch.setattr(deploy,'BASELINE',baseline)
    monkeypatch.setattr(deploy.subprocess,'check_output',lambda *_a,**_k:pytest.fail('CPU fixture reached a host/GPU command'))
    for key,cell in deploy.BASE_CELLS.items():
        previous=2 if key=='research' else 1 if key in {'image','conditioned-audio','wan'} else cell.device
        private=root/'.data'/key;private.mkdir(parents=True)
        token=private/'service.token';token.write_text('synthetic-service-token-of-sufficient-length');token.chmod(0o600)
        mounts=[{'Type':'bind','Source':str(private/'state'),'Target':'/runtime','ReadOnly':False},
                {'Type':'bind','Source':str(root/'.data'/('old-gpu'+str(previous))),'Target':'/shared','ReadOnly':False},
                {'Type':'bind','Source':'/immutable-checkpoints/'+key,'Target':'/models','ReadOnly':True},
                {'Type':'bind','Source':str(token),'Target':'/run/cell.token','ReadOnly':True}]
        if key=='video720':
            mounts[2]['Target']='/models/base'
            mounts.append({'Type':'bind','Source':'/immutable-checkpoints/super-resolution','Target':'/models/sr','ReadOnly':True})
        row={'Id':digest('original:'+key),'Image':'sha256:'+digest('image:'+key),'Name':'/'+cell.name,
             'Config':{'Image':'sha256:'+digest('image:'+key),'User':'1001:1001',
                       'Env':['TULSHE_CELL_TOKEN_FILE=/run/cell.token','HF_HUB_OFFLINE=1',
                              'NVIDIA_VISIBLE_DEVICES='+str(previous)],
                       'Cmd':['-m','synthetic.fixed_runtime','--port',str(cell.upstream)],
                       'Entrypoint':['/usr/bin/python3'],'WorkingDir':'/opt/tulshe','Labels':{'original':'true'}},
             'HostConfig':{'ReadonlyRootfs':True,'Privileged':False,'CapDrop':['ALL'],'PortBindings':{},
                           'NetworkMode':'tulshe-'+key+'-private','Mounts':mounts,'Binds':None,
                           'Devices':[],'SecurityOpt':['no-new-privileges'],
                           'DeviceRequests':[{'Driver':'','Count':0,'DeviceIDs':[str(previous)],'Capabilities':[['gpu']]}],
                           'RestartPolicy':{'Name':'unless-stopped','MaximumRetryCount':0},'AutoRemove':False},
             'Mounts':[{'Type':'bind','Source':m['Source'],'Destination':m['Target'],'RW':not m['ReadOnly']} for m in mounts],
             'State':{'Running':False},
             'NetworkSettings':{'Networks':{'tulshe-'+key+'-private':{'IPAddress':''}}}}
        rows[key]=row;snapshot[cell.name]={'container_id':row['Id'],'runtime_image_digest':row['Image'],
                                         'configuration_sha256':deploy.fingerprint(row)}
    baseline.write_text(json.dumps({'native_cells':snapshot}))
    return {'root':root,'state':state,'rows':rows,'baseline':json.loads(baseline.read_text()),'docker':FakeDocker(rows)}


@pytest.mark.parametrize('key',list(deploy.BASE_CELLS))
def test_creation_keeps_model_command_and_private_isolation_while_remapping_only_two_gpus(world,key):
    original=deepcopy(world['rows'][key]);cell=deploy.CELLS[key]
    body=deploy.creation_body(key,original)
    assert body['Image']==original['Image'] and body['Cmd']==original['Config']['Cmd']
    assert body['User']==original['Config']['User'] and body['Entrypoint']==original['Config']['Entrypoint']
    assert body['HostConfig']['ReadonlyRootfs'] and body['HostConfig']['CapDrop']==['ALL']
    assert body['HostConfig']['Privileged'] is False and body['HostConfig']['PortBindings']=={}
    assert body['HostConfig']['RestartPolicy']=={'Name':'no','MaximumRetryCount':0}
    assert body['HostConfig']['DeviceRequests'][0]['DeviceIDs']==[str(cell.device)]
    assert cell.device in {0,4}
    env=dict(value.split('=',1) for value in body['Env'])
    assert env['NVIDIA_VISIBLE_DEVICES']==str(cell.device) and env['CUDA_VISIBLE_DEVICES']=='0'
    before={m['Target']:m for m in original['HostConfig']['Mounts']}
    after={m['Target']:m for m in body['HostConfig']['Mounts']}
    assert {k:v for k,v in after.items() if k.startswith('/models')}=={k:v for k,v in before.items() if k.startswith('/models')}
    assert after['/run/cell.token']==before['/run/cell.token']
    assert after['/runtime']==before['/runtime']
    assert after['/shared']['Source']==str(world['state']/'devices'/str(cell.device))
    assert world['rows'][key]==original


def test_bind_style_shared_mount_is_remapped_without_rewriting_model_or_state(world):
    row=world['rows']['image'];host=row['HostConfig']
    shared=next(m for m in host['Mounts'] if m['Target']=='/shared');host['Mounts'].remove(shared)
    host['Binds']=[shared['Source']+':/shared:rw','/immutable-extra:/extra:ro']
    body=deploy.creation_body('image',row)
    assert body['HostConfig']['Binds']==[str(world['state']/'devices/0')+':/shared:rw','/immutable-extra:/extra:ro']


def story_token_row(world):
    row=deepcopy(world['rows']['wan'])
    row['Config']['Env']=['TULSHE_STORY_TOKEN_FILE=/run/service.token',
        'TULSHE_CELL_TOKEN_FILE=','TULSHE_CONDITIONED_TOKEN_FILE=','HF_HUB_OFFLINE=1']
    mount=next(m for m in row['Mounts']if m['Destination']=='/run/cell.token')
    mount['Destination']='/run/service.token'
    return row,mount


def test_story_readiness_key_uses_exact_private_owned_readonly_mount(world):
    row,mount=story_token_row(world);path=Path(mount['Source'])
    assert path.stat().st_uid==os.getuid()and path.stat().st_mode&0o077==0
    before=deepcopy(row);original=path.read_bytes()
    assert deploy.private_token(row)==original.decode().strip()
    assert row==before and path.read_bytes()==original and world['docker'].operations==[]


@pytest.mark.parametrize('change',['writable','wrong-destination','duplicate-mount','symlink','public-mode'])
def test_story_readiness_key_refuses_wrong_or_writable_mount_and_changed_custody(world,change):
    row,mount=story_token_row(world);path=Path(mount['Source'])
    if change=='writable':mount['RW']=True
    elif change=='wrong-destination':mount['Destination']='/run/other.token'
    elif change=='duplicate-mount':row['Mounts'].append(deepcopy(mount))
    elif change=='symlink':
        alternate=path.with_name('alternate.token');alternate.write_bytes(path.read_bytes());alternate.chmod(0o600)
        path.unlink();path.symlink_to(alternate)
    else:path.chmod(0o644)
    before=deepcopy(row)
    with pytest.raises(RuntimeError):deploy.private_token(row)
    assert row==before and world['docker'].operations==[]


@pytest.mark.parametrize('mutation',['running','id','image','root-user','writable-checkpoint','foreign-state','published-port','privileged'])
def test_plan_rejects_unreviewed_or_running_originals_without_mutation(world,mutation):
    row=world['docker'].rows[world['rows']['image']['Id']]
    if mutation=='running':row['State']['Running']=True
    elif mutation=='id':world['baseline']['native_cells'][row['Name'][1:]]['container_id']='unknown'
    elif mutation=='image':row['Image']='sha256:'+digest('foreign-image')
    elif mutation=='root-user':row['Config']['User']='root'
    elif mutation=='writable-checkpoint':next(m for m in row['Mounts'] if m['Destination']=='/models')['RW']=True
    elif mutation=='foreign-state':next(m for m in row['Mounts'] if m['Destination']=='/runtime')['Source']='/another-project/state'
    elif mutation=='published-port':row['HostConfig']['PortBindings']={'8000/tcp':[{'HostPort':'8000'}]}
    elif mutation=='privileged':row['HostConfig']['Privileged']=True
    deploy.BASELINE.write_text(json.dumps(world['baseline']))
    with pytest.raises(RuntimeError):deploy.plan(world['docker'])
    assert world['docker'].operations==[]


def test_apply_creates_twelve_stopped_clones_retains_originals_and_is_idempotent(world):
    docker=world['docker'];before={key:deploy.fingerprint(row) for key,row in world['rows'].items()}
    result=deploy.apply(docker)
    assert result['allowed_devices']==[0,4] and len(result['cells'])==12
    assert result['running_profiles']=={0:[],4:[]}
    assert not any(op[0] in {'start','stop'} for op in docker.operations)
    assert len(docker.rows)==24
    saved=json.loads((world['state']/'applied.json').read_text())
    for key,record in saved['cells'].items():
        original=docker.inspect(record['original_id']);clone=docker.inspect(deploy.CELLS[key].name)
        assert original['Name']=='/'+record['backup_name'] and not original['State']['Running']
        assert deploy.fingerprint(original)==before[key]
        assert clone['Id']==record['id'] and deploy.device_ids(clone)==[deploy.CELLS[key].device]
    operations=list(docker.operations)
    assert deploy.apply(docker)['already_applied'] is True and docker.operations==operations


def test_network_egress_is_rejected_before_creating_a_replacement(world,monkeypatch):
    monkeypatch.setattr(world['docker'],'network',lambda _name:{'Internal':False})
    with pytest.raises(RuntimeError,match='external egress'):deploy.apply(world['docker'])
    assert world['docker'].operations==[]


@pytest.mark.parametrize('operation,point',[('create','before'),('create','after'),('rename-original','before'),
                                         ('rename-original','after'),('rename-clone','before'),('rename-clone','after')])
def test_lost_configuration_acknowledgment_restores_original_names_without_model_start(world,operation,point):
    docker=world['docker']
    if operation=='create':docker.fail_create=(3,point)
    else:docker.fail_rename=(1 if operation=='rename-original' else 2,point)
    with pytest.raises(RuntimeError):deploy.apply(docker)
    assert len(docker.rows)==12
    for key,row in world['rows'].items():
        restored=docker.inspect(deploy.CELLS[key].name)
        assert restored and restored['Id']==row['Id'] and not restored['State']['Running']
    assert not any(op[0] in {'start','stop'} for op in docker.operations)
    assert not (world['state']/'applied.json').exists()


def test_status_counts_exactly_one_running_profile_per_selected_gpu(world):
    docker=world['docker'];deploy.apply(docker)
    for key in ('text','music'):docker.rows[docker.inspect(deploy.CELLS[key].name)['Id']]['State']['Running']=True
    result=deploy.status(docker)
    assert result['running_profiles']=={0:['text'],4:['music']}
    docker.rows[docker.inspect(deploy.CELLS['image'].name)['Id']]['State']['Running']=True
    with pytest.raises(RuntimeError,match='More than one'):deploy.status(docker)


@pytest.mark.parametrize('allocation',[
    {'Count':0,'DeviceIDs':['0','1','2','4']},
    {'Count':-1,'DeviceIDs':[]},
    {'Count':1,'DeviceIDs':[]},
    {'Count':0,'DeviceIDs':['GPU-unknown-physical-identity']},
])
def test_foreign_allocations_prevent_activation_before_any_maintenance_or_model_operation(world,monkeypatch,allocation):
    docker=world['docker'];deploy.apply(docker);docker.operations.clear()
    foreign=deepcopy(world['rows']['text']);foreign.update(Id=digest('foreign'),Name='/foreign-benchmark')
    foreign['State']['Running']=True;foreign['HostConfig']['DeviceRequests']=[allocation];docker.rows[foreign['Id']]=foreign
    def forbidden(*_args,**_kwargs):pytest.fail('Foreign allocation reached maintenance, hardware or mutation')
    monkeypatch.setattr(deploy,'admission_maintenance',forbidden);monkeypatch.setattr(deploy,'hardware',forbidden)
    with pytest.raises(RuntimeError,match='Foreign GPU allocation'):deploy.activate(docker,'text')
    assert docker.operations==[] and docker.rows[foreign['Id']]['State']['Running']


def activation(world,monkeypatch):
    docker=world['docker'];deploy.apply(docker);deployment=json.loads((world['state']/'applied.json').read_text())
    events=[]
    @contextmanager
    def maintenance(device):
        events.append(('maintenance-enter',device))
        try:yield
        finally:events.append(('maintenance-exit',device))
    monkeypatch.setattr(deploy,'admission_maintenance',maintenance)
    monkeypatch.setattr(deploy,'drained',lambda device:events.append(('drained',device)))
    monkeypatch.setattr(deploy,'hardware',lambda device:81920)
    monkeypatch.setattr(deploy,'ready',lambda d,key,record:d.inspect(record['id']))
    monkeypatch.setattr(deploy,'start_proxy',lambda d,key,row:events.append(('proxy',key,deploy.CELLS[key].port,deploy.CELLS[key].upstream)))
    docker.operations.clear()
    return docker,deployment,events


def install_optional_fixture(world,keys):
    """Publish explicit, stopped, sealed fake rows; never install a real model."""
    docker=world['docker'];path=world['state']/'applied.json';deployment=json.loads(path.read_text())
    value=json.loads(deploy.LAYOUT.read_text())
    for key in keys:
        cell=deploy.OPTIONAL_CELLS[key];template=world['rows']['image'if cell.device==0 else'video']
        body=deploy.creation_body(key,template);body['Cmd'][-1]=str(cell.upstream)
        ident=docker.create(cell.name,body)
        deployment['cells'][key]={'id':ident,'image':template['Image'],'original_id':template['Id'],
            'assigned_device':cell.device,'fingerprint':deploy.fingerprint(docker.inspect(ident))}
        group=value['groups'][str(cell.device)]
        if key not in group:group.append(key)
    path.write_text(json.dumps(deployment));deploy.LAYOUT.write_text(json.dumps(value))
    docker.operations.clear();return deployment


@pytest.mark.parametrize('declare_all_optionals',[False,True])
def test_optional_registry_does_not_require_install_or_create_optional_rows_during_base_apply(world,declare_all_optionals):
    docker=world['docker'];assert len(deploy.BASE_CELLS)==12 and set(deploy.OPTIONAL_CELLS)=={'image-pair','image-reference','zimage','video-native720','video-native1080','native-qwen-adapter','native-ace-adapter','native-flux-adapter','native-ltx-lab','private-ltx-eval','private-ltx-eval-gpu0','speech-bengali','research64k-bf16','ltx25','story-ltx','story-wan'}
    assert set(deploy.CELLS)==set(deploy.BASE_CELLS)|set(deploy.OPTIONAL_CELLS)
    if declare_all_optionals:
        definition=json.loads(deploy.LAYOUT.read_text())
        for key,cell in deploy.OPTIONAL_CELLS.items():definition['groups'][str(cell.device)].append(key)
        deploy.LAYOUT.write_text(json.dumps(definition))
    assert set(deploy.plan(docker)[0])==set(deploy.BASE_CELLS)
    result=deploy.apply(docker);assert set(result['cells'])==set(deploy.BASE_CELLS)
    assert len([op for op in docker.operations if op[0]=='create'])==12
    assert not any(docker.inspect(cell.name)for cell in deploy.OPTIONAL_CELLS.values())


@pytest.mark.parametrize('keys',[
    ['image-reference'],['zimage'],['video-native720'],['video-native1080'],
    ['image-reference','zimage'],list(deploy.OPTIONAL_CELLS),
])
def test_layout_and_applied_accept_only_installed_optional_subset_with_exact_custody(world,keys):
    docker=world['docker'];deploy.apply(docker);deployment=install_optional_fixture(world,keys)
    assert {key for keys_in_group in deploy.layout()['groups'].values()for key in keys_in_group}==set(deploy.BASE_CELLS)|set(keys)
    assert set(deploy.applied(docker)['cells'])==set(deploy.BASE_CELLS)|set(keys)
    assert set(deploy.status(docker)['cells'])==set(deployment['cells'])
    assert docker.operations==[]
    for key in keys:
        cell=deploy.CELLS[key];row=docker.inspect(deployment['cells'][key]['id'])
        assert deploy.device_ids(row)==[cell.device] and cell.device in {0,4}
        assert row['Config']['Cmd'][-1]==str(cell.upstream)
        assert cell.text or cell.upstream==cell.port
        assert not row['State']['Running']


@pytest.mark.parametrize('mutation',['missing-base','unknown','duplicate','wrong-device','extra-group'])
def test_layout_rejects_optional_inventory_or_device_changes(world,mutation):
    value=json.loads(deploy.LAYOUT.read_text())
    if mutation=='missing-base':value['groups']['0'].remove('image')
    elif mutation=='unknown':value['groups']['0'].append('unreviewed-profile')
    elif mutation=='duplicate':value['groups']['0'].append('image')
    elif mutation=='wrong-device':value['groups']['4'].append('image-reference')
    elif mutation=='extra-group':value['groups']['1']=[]
    deploy.LAYOUT.write_text(json.dumps(value))
    with pytest.raises(RuntimeError):deploy.layout()
    assert world['docker'].operations==[]


@pytest.mark.parametrize('mutation',['missing-base','unknown','changed-image','changed-fingerprint','wrong-device','running-peer'])
def test_applied_optional_records_preserve_exact_registry_pins_and_single_owner(world,mutation):
    docker=world['docker'];deploy.apply(docker);deployment=install_optional_fixture(world,['image-reference'])
    row=docker.rows[deployment['cells']['image-reference']['id']]
    if mutation=='missing-base':deployment['cells'].pop('text')
    elif mutation=='unknown':deployment['cells']['unreviewed-profile']=deployment['cells']['image-reference']
    elif mutation=='changed-image':row['Image']='sha256:'+digest('unreviewed-optional-image')
    elif mutation=='changed-fingerprint':row['Config']['Cmd'].append('--unreviewed')
    elif mutation=='wrong-device':row['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['4']
    elif mutation=='running-peer':
        row['State']['Running']=True;docker.rows[deployment['cells']['image']['id']]['State']['Running']=True
    (world['state']/'applied.json').write_text(json.dumps(deployment))
    with pytest.raises(RuntimeError):deploy.status(docker)
    assert docker.operations==[]


@pytest.mark.parametrize('key',list(deploy.OPTIONAL_CELLS))
def test_known_optional_profile_requires_install_before_maintenance_or_peer_eviction(world,monkeypatch,key):
    docker=world['docker'];deploy.apply(docker);docker.operations.clear()
    def forbidden(*_args,**_kwargs):pytest.fail('Uninstalled optional profile reached a lifecycle action')
    monkeypatch.setattr(deploy,'admission_maintenance',forbidden);monkeypatch.setattr(deploy,'hardware',forbidden)
    with pytest.raises(RuntimeError,match='not installed'):deploy.activate(docker,key)
    assert docker.operations==[]


def test_optional_switch_drains_same_gpu_peers_and_preserves_other_gpu(world,monkeypatch):
    docker,_deployment,events=activation(world,monkeypatch)
    deployment=install_optional_fixture(world,['image-reference','zimage','video-native1080'])
    peer=deployment['cells']['image-reference']['id'];other=deployment['cells']['video-native1080']['id']
    docker.rows[peer]['State']['Running']=True;docker.rows[other]['State']['Running']=True
    result=deploy.activate(docker,'zimage')
    assert docker.operations==[('stop',peer),('start',deployment['cells']['zimage']['id'])]
    assert result['running_profiles']=={0:['zimage'],4:['video-native1080']}
    assert events==[('maintenance-enter',0),('drained',0),('proxy','zimage',18114,18114),('maintenance-exit',0)]


def test_optional_and_legacy_image_share_one_port_only_under_gpu_exclusion():
    assert deploy.CELLS['image'].port==deploy.CELLS['image-reference'].port==18101
    assert deploy.CELLS['image'].device==deploy.CELLS['image-reference'].device==0
    assert deploy.CELLS['video-native720'].port==18115 and deploy.CELLS['video-native720'].device==4
    assert deploy.CELLS['video-native1080'].port==18116 and deploy.CELLS['video-native1080'].device==4


def test_fingerprint_preserves_the_false_seal_for_nullable_docker_default_without_mutation(world):
    before=deepcopy(world['rows']['text']);before['HostConfig']['OomKillDisable']=False
    # The pre-fix wire seal is the compatibility oracle, independently built
    # without invoking the fingerprint function's normalization.
    value={key:deepcopy(before[key]) for key in ('Id','Image','Config','HostConfig','Mounts')}
    encode=lambda item:json.dumps(item,sort_keys=True,separators=(',',':'),default=str).encode()
    value['Mounts']=sorted(value['Mounts'],key=lambda item:(item['Destination'],encode(item)))
    sealed=hashlib.sha256(encode(value)).hexdigest()
    after=deepcopy(before);after['HostConfig']['OomKillDisable']=None
    unchanged_before=deepcopy(before);unchanged_after=deepcopy(after)
    assert deploy.fingerprint(before)==sealed==deploy.fingerprint(after)
    assert before==unchanged_before and after==unchanged_after
    assert after['HostConfig']['OomKillDisable'] is None


@pytest.mark.parametrize('mutation',[
    'oom-true','oom-missing','oom-zero','oom-string','other-null-field','device',
    'image','id','privileged','writable-root','writable-model','network',
    'root-user','command','mount-source','memory-limit','cap-drop',
])
def test_nullable_oom_default_does_not_hide_other_custody_or_isolation_changes(world,mutation):
    row=deepcopy(world['rows']['text']);row['HostConfig']['OomKillDisable']=False
    expected=deploy.fingerprint(row);changed=deepcopy(row)
    changed['HostConfig']['OomKillDisable']=None
    if mutation=='oom-true':changed['HostConfig']['OomKillDisable']=True
    elif mutation=='oom-missing':del changed['HostConfig']['OomKillDisable']
    elif mutation=='oom-zero':changed['HostConfig']['OomKillDisable']=0
    elif mutation=='oom-string':changed['HostConfig']['OomKillDisable']='false'
    elif mutation=='other-null-field':changed['HostConfig']['UnreviewedNullableControl']=None
    elif mutation=='device':changed['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['4']
    elif mutation=='image':changed['Image']='sha256:'+digest('unreviewed-image')
    elif mutation=='id':changed['Id']=digest('unreviewed-container')
    elif mutation=='privileged':changed['HostConfig']['Privileged']=True
    elif mutation=='writable-root':changed['HostConfig']['ReadonlyRootfs']=False
    elif mutation=='writable-model':next(m for m in changed['Mounts'] if m['Destination']=='/models')['RW']=True
    elif mutation=='network':changed['HostConfig']['NetworkMode']='unreviewed-network'
    elif mutation=='root-user':changed['Config']['User']='root'
    elif mutation=='command':changed['Config']['Cmd'].append('--unreviewed')
    elif mutation=='mount-source':next(m for m in changed['Mounts'] if m['Destination']=='/runtime')['Source']='/foreign/state'
    elif mutation=='memory-limit':changed['HostConfig']['Memory']=1024
    elif mutation=='cap-drop':changed['HostConfig']['CapDrop']=[]
    original=deepcopy(changed)
    assert deploy.fingerprint(changed)!=expected
    assert changed==original


def test_first_start_nullable_oom_default_keeps_the_existing_applied_seal_and_activation(world,monkeypatch):
    for row in world['docker'].rows.values():row['HostConfig']['OomKillDisable']=False
    docker,deployment,_events=activation(world,monkeypatch)
    applied_path=world['state']/'applied.json';sealed_bytes=applied_path.read_bytes()
    original_start=docker.start
    def first_start(ident):
        original_start(ident)
        docker.rows[ident]['HostConfig']['OomKillDisable']=None
    monkeypatch.setattr(docker,'start',first_start)
    result=deploy.activate(docker,'text');ident=deployment['cells']['text']['id']
    assert result['running_profiles']=={0:['text'],4:[]}
    assert docker.operations==[('start',ident)]
    assert docker.rows[ident]['HostConfig']['OomKillDisable'] is None
    assert deploy.fingerprint(docker.inspect(ident))==deployment['cells']['text']['fingerprint']
    assert applied_path.read_bytes()==sealed_bytes
    assert not list((world['state']/'devices').rglob('*.poison'))


def test_switch_stops_only_the_owned_peer_and_preserves_other_device(world,monkeypatch):
    docker,deployment,events=activation(world,monkeypatch)
    image=deployment['cells']['image']['id'];music=deployment['cells']['music']['id']
    docker.rows[image]['State']['Running']=True;docker.rows[music]['State']['Running']=True
    result=deploy.activate(docker,'text')
    assert docker.operations==[('stop',image),('start',deployment['cells']['text']['id'])]
    assert result['running_profiles']=={0:['text'],4:['music']} and docker.rows[music]['State']['Running']
    assert events==[('maintenance-enter',0),('drained',0),('proxy','text',18000,8000),('maintenance-exit',0)]


@pytest.mark.parametrize('key,port',[('conditioned-audio',18109),('wan',18110)])
def test_conditioned_profile_proxy_keeps_original_audio_and_wan_ports(world,monkeypatch,key,port):
    docker,_deployment,events=activation(world,monkeypatch)
    deploy.activate(docker,key)
    assert ('proxy',key,port,port) in events


def test_insufficient_free_memory_never_starts_the_new_profile(world,monkeypatch):
    docker,_deployment,_events=activation(world,monkeypatch)
    monkeypatch.setattr(deploy,'hardware',lambda device:1000)
    with pytest.raises(RuntimeError,match='Insufficient'):deploy.activate(docker,'research')
    assert not any(op[0]=='start' for op in docker.operations)


def test_remaining_compute_context_never_starts_a_replacement(world,monkeypatch):
    docker,_deployment,_events=activation(world,monkeypatch)
    def dirty(_device):raise RuntimeError('Synthetic live compute context')
    monkeypatch.setattr(deploy,'drained',dirty)
    with pytest.raises(RuntimeError,match='compute context'):deploy.activate(docker,'video')
    assert not any(op[0]=='start' for op in docker.operations)
    assert (world['state']/'devices/4/controller.poison').is_file()


def test_existing_fault_fence_is_retained_before_any_maintenance(world,monkeypatch):
    docker,_deployment,_events=activation(world,monkeypatch)
    poison=world['state']/'devices/4/foreign.poison';poison.write_text('retain exact fault')
    monkeypatch.setattr(deploy,'admission_maintenance',lambda _:pytest.fail('Fault reached maintenance'))
    with pytest.raises(RuntimeError,match='fault fence'):deploy.activate(docker,'video')
    assert poison.read_text()=='retain exact fault' and docker.operations==[]


def test_failed_start_readiness_stops_only_its_candidate_and_fences_unknown_drain(world,monkeypatch):
    docker,deployment,_events=activation(world,monkeypatch);calls=[]
    def drained(_device):
        calls.append('drain')
        if len(calls)>1:raise RuntimeError('Synthetic postfailure drain unknown')
    def unready(*_args):raise TimeoutError('Synthetic candidate startup timeout')
    monkeypatch.setattr(deploy,'drained',drained);monkeypatch.setattr(deploy,'ready',unready)
    with pytest.raises(TimeoutError):deploy.activate(docker,'text')
    ident=deployment['cells']['text']['id']
    assert docker.operations==[('start',ident),('stop',ident)]
    fence=json.loads((world['state']/'devices/0/controller.poison').read_text())
    assert fence['cell_id']==ident and fence['device']==0


def test_maintenance_marker_survives_for_full_switch_and_only_exact_owner_removes_it(world,monkeypatch):
    from services.api import capacity,config,db
    monkeypatch.setattr(config,'DATA_ROOT',world['root']/'.data');events=[]
    class Connection:
        def execute(self,query):events.append(query)
    @contextmanager
    def transaction():yield Connection()
    monkeypatch.setattr(db,'transaction',transaction)
    path=capacity.maintenance_path(0)
    def idle(device):assert device==0 and path.is_file()
    monkeypatch.setattr(deploy,'idle',idle)
    with deploy.admission_maintenance(0):
        assert json.loads(path.read_text())['device']==0 and capacity.in_maintenance(0)
    assert not path.exists() and any('pg_advisory_xact_lock' in value for value in events)
    with pytest.raises(RuntimeError,match='different maintenance owner'):
        with deploy.admission_maintenance(0):path.write_text('{"owner":"another-controller"}')
    assert path.read_text()=='{"owner":"another-controller"}'


def test_existing_maintenance_marker_is_not_overwritten(world,monkeypatch):
    from services.api import capacity,config,db
    monkeypatch.setattr(config,'DATA_ROOT',world['root']/'.data')
    class Connection:
        def execute(self,_query):pass
    @contextmanager
    def transaction():yield Connection()
    monkeypatch.setattr(db,'transaction',transaction)
    path=capacity.maintenance_path(4);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text('{"owner":"prior-controller"}')
    with pytest.raises(FileExistsError):
        with deploy.admission_maintenance(4):pytest.fail('Existing owner was overwritten')
    assert path.read_text()=='{"owner":"prior-controller"}'


@pytest.mark.skipif(not hasattr(os,'pidfd_open') or not hasattr(signal,'pidfd_send_signal'),reason='Linux pidfd ownership proof')
def test_proxy_termination_never_signals_a_changed_process_identity():
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],
                           stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                           start_new_session=True)
    try:
        ticks=Path(f'/proc/{child.pid}/stat').read_text().rsplit(')',1)[1].split()[19]
        with pytest.raises(RuntimeError,match='identity changed'):deploy.terminate_proxy(child.pid,str(int(ticks)+1))
        assert child.poll() is None
        deploy.terminate_proxy(child.pid,ticks)
        assert child.wait(timeout=5)==-signal.SIGTERM
    finally:
        if child.poll() is None:child.kill();child.wait(timeout=5)


def test_proxy_replacement_retains_an_unowned_loopback_listener(monkeypatch):
    monkeypatch.setattr(deploy,'proxy_record_paths',lambda:[])
    monkeypatch.setattr(deploy,'legacy_proxy_records',lambda _port:[])
    monkeypatch.setattr(deploy,'terminate_proxy',lambda *_args:pytest.fail('An unowned listener was terminated'))
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));listener.listen(2);port=listener.getsockname()[1]
        with pytest.raises(RuntimeError,match='unowned listener'):deploy.stop_proxy(port)
        assert listener.getsockname()[1]==port


def fence(world,kind):
    base={'device':world['state']/'devices/0','media':world['root']/'.data/media-gpu4','legacy':world['root']/'.data/gpu1-shared','resident':world['root']/'.data/resident-hardening/devices','controller':world['state']/'devices/0'}[kind]
    base.mkdir(parents=True,exist_ok=True);p=base/('controller.poison'if kind=='controller'else'uncertain.poison');p.write_bytes(b'preserve original unknown work');return p

@pytest.mark.parametrize('kind',['device','media','legacy','resident','controller'])
@pytest.mark.parametrize('boundary',['stop','drain'])
def test_new_fault_during_peer_eviction_blocks_hardware_and_start(world,monkeypatch,kind,boundary):
    d,dep,events=activation(world,monkeypatch);peer=dep['cells']['image']['id'];d.rows[peer]['State']['Running']=True
    retained=[]
    if boundary=='stop':
        original=d.stop
        def stop(ident):original(ident);retained.append(fence(world,kind))
        monkeypatch.setattr(d,'stop',stop)
    else:
        def drained(device):events.append(('drained',device));retained.append(fence(world,kind))
        monkeypatch.setattr(deploy,'drained',drained)
    monkeypatch.setattr(deploy,'hardware',lambda device:pytest.fail('Fault passed to hardware/start'))
    with pytest.raises(RuntimeError,match='fault fence'):deploy.activate(d,'text')
    assert d.operations==[('stop',peer)]
    assert retained[0].read_bytes()==b'preserve original unknown work'
    assert not any(e[0]=='proxy'for e in events)

@pytest.mark.parametrize('kind',['device','media','legacy','resident','controller'])
@pytest.mark.parametrize('already_running',[True,False])
def test_fault_during_ready_never_publishes_proxy(world,monkeypatch,kind,already_running):
    d,dep,events=activation(world,monkeypatch);target=dep['cells']['text']['id'];d.rows[target]['State']['Running']=already_running
    retained=[]
    def ready(docker,key,record):retained.append(fence(world,kind));return docker.inspect(record['id'])
    monkeypatch.setattr(deploy,'ready',ready)
    with pytest.raises(RuntimeError,match='fault fence'):deploy.activate(d,'text')
    assert retained[0].read_bytes()==b'preserve original unknown work'
    assert not any(e[0]=='proxy'for e in events)
    if already_running:assert d.operations==[] and d.rows[target]['State']['Running']
    else:assert d.operations==[('start',target),('stop',target)] and not d.rows[target]['State']['Running']


def test_direct_owned_call_rechecks_fence_before_any_mutation(world,monkeypatch):
    d,dep,events=activation(world,monkeypatch);p=fence(world,'device')
    with pytest.raises(RuntimeError,match='fault fence'):deploy.activate_owned(d,'text',dep)
    assert d.operations==[] and not events and p.read_bytes()==b'preserve original unknown work'


def test_fence_writer_never_follows_parent_symlink(world):
    outside=world['root']/'outside';outside.mkdir()
    parent=world['state']/'devices/0';parent.parent.mkdir(parents=True);parent.symlink_to(outside,target_is_directory=True)
    with pytest.raises(OSError):deploy.fence_controller(0,{'reason':'unknown'})
    assert not list(outside.iterdir())


def test_fence_writer_preserves_existing_symlink_and_target(world):
    parent=world['state']/'devices/0';parent.mkdir(parents=True)
    target=world['root']/'operator-evidence';target.write_bytes(b'retain');marker=parent/'controller.poison';marker.symlink_to(target)
    deploy.fence_controller(0,{'reason':'unknown'})
    assert marker.is_symlink() and target.read_bytes()==b'retain'


def test_fence_writer_detects_directory_detachment_without_replacement_writes(world,monkeypatch):
    parent=world['state']/'devices/0';parent.mkdir(parents=True);archive=parent.with_name('archived');original=deploy.os.fsync;moved=[]
    def fsync(fd):
        original(fd)
        if not moved:
            parent.rename(archive);parent.mkdir();moved.append(True)
    monkeypatch.setattr(deploy.os,'fsync',fsync)
    with pytest.raises(RuntimeError,match='directory changed'):deploy.fence_controller(0,{'reason':'unknown'})
    assert not list(parent.iterdir()) and (archive/'controller.poison').is_file()
