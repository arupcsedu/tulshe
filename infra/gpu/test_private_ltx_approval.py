"""Operator preparation with synthetic native evidence and fake read-only DB.

These fixtures execute no model and are never serving/training qualification.
"""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import struct
from types import SimpleNamespace

import pytest

from infra.gpu import private_ltx_approval as cli
from services.api.db import digest
from services.model_lab.test_production import native,write
from services.workers.media.native.private_ltx_adapter import TARGETS


class Result:
    def __init__(self,value):self.value=value
    def fetchone(self):return deepcopy(self.value)
    def fetchall(self):return deepcopy(self.value)


class ReadOnlyDB:
    def __init__(self,current,source,imports):
        self.current=current;self.source=source;self.imports=imports;self.calls=[];self.registered=False
    def execute(self,statement,args=()):
        assert statement.lstrip().startswith(('SELECT','SET TRANSACTION'))
        assert 'FOR UPDATE'not in statement
        self.calls.append((statement,args))
        if statement.startswith('SET TRANSACTION'):return Result(None)
        if 'SELECT c.*'in statement:return Result(self.current)
        if 'SELECT * FROM model_lab_campaigns'in statement:return Result(self.source)
        if 'SELECT kind,slot,source,content,content_sha256'in statement:return Result([self.imports[args[0]]])
        if 'SELECT 1 FROM model_lab_production_pairs'in statement:return Result({'exists':1}if self.registered else None)
        raise AssertionError(statement)


@pytest.fixture
def prepared(native,tmp_path,monkeypatch):
    # Expand the tiny existing synthetic receipt fixture to all S00 names and
    # exact factor shapes. Zero bytes remain explicitly synthetic CPU data.
    header={};offset=0
    for target in TARGETS:
        for letter,shape in [('A',[4,4096]),('B',[4096,4])]:
            name='diffusion_model.'+target.removesuffix('.weight')+'.lora_'+letter+'.weight'
            header[name]={'dtype':'F32','shape':shape,'data_offsets':[offset,offset+65536]};offset+=65536
    raw=json.dumps(header,separators=(',',':')).encode();raw+=b' '*((-len(raw))%8)
    adapter=native['training']/'adapter_model.safetensors'
    adapter.write_bytes(struct.pack('<Q',len(raw))+raw+b'\0'*offset);adapter.chmod(0o600)
    sha=hashlib.sha256(adapter.read_bytes()).hexdigest()
    native['adapter'].update(adapter_sha256=sha,targets=[target.removesuffix('.weight')for target in TARGETS])
    manifest_sha=write(native['training']/'adapter.json',native['adapter'])
    native['result']['adapter_sha256']=sha
    native['result']['artifacts']=[{'role':role,'path':name,'sha256':checksum,'size_bytes':(native['training']/name).stat().st_size}
        for role,name,checksum in [('adapter','adapter_model.safetensors',sha),('adapter-manifest','adapter.json',manifest_sha)]]
    result_sha=write(native['training']/'result.json',native['result'])
    native['receipt_value']['qualification']['adapter_sha256']=sha;native['receipt_value']['result_sha256']=result_sha
    write(native['receipt'],native['receipt_value'])
    native['store'].mkdir(mode=0o700)
    policy={'devices':[0,4],'base_revision':cli.production.pins.UPSTREAM_REVISION,'dataset_id':cli.DATASET_ID}
    current={'id':'currentCampaign','workspace_id':'workspaceA','dataset_id':cli.DATASET_ID,'policy':policy,
        'config_sha256':digest(policy),'head_epoch':2,'current_head_epoch':2,'current_campaign_id':'currentCampaign',
        'revision':2,'latest_revision':2}
    source={'id':'historicalCampaign','workspace_id':'workspaceA','dataset_id':cli.DATASET_ID,
        'policy':policy,'config_sha256':digest(policy),'head_epoch':1,'revision':1}
    splits={name:{'groups':1,'records':1,'sha256':str(i)*64}for i,name in enumerate(['train','validation','test'],1)}
    content={'status':'verified','dataset_id':cli.DATASET_ID,'manifest_digest':'a'*64,'splits':splits}
    receipt={'kind':'dataset_import','slot':'import','source':'importer','content':content,'content_sha256':digest(content)}
    db=ReadOnlyDB(current,source,{current['id']:receipt,source['id']:receipt})
    @contextmanager
    def reader():yield db
    runtime={'readiness':{'runtime_image_digest':native['profile']['runtime_image_digest'],
        'executor_digest':cli.native.source_digest(),'source_digest':cli.native.source_digest()},
        'launch':{'story_profile':{**native['profile'],'max_execution_seconds':1800,
            'private_evaluation_worker':cli.native.WORKER_MODULE}},'adapter_store':str(native['store']),
        'dataset_root':str(tmp_path/'datasets'),'input_hashes':{'synthetic-stage':'c'*64}}
    monkeypatch.setattr(cli,'runtime_metadata',lambda _:deepcopy(runtime))
    monkeypatch.setattr(cli,'manifests',lambda _,digests:{key:{'manifest_digest':key,'import_id':'d'*64,
        'manifest_sha256':'e'*64,'manifest_file':'synthetic-manifest.json','splits':splits}for key in digests})
    license_file=tmp_path/'noncommercial.json';write(license_file,{'purpose':'noncommercial_research','user_attested':True,
        'base_revision':cli.production.pins.UPSTREAM_REVISION,'commercial_release_approved':False})
    prompt=tmp_path/'prompt.txt';prompt.write_text('Original geometric object in an empty synthetic studio; camera slowly moves left.\n');prompt.chmod(0o600)
    args=SimpleNamespace(runtime_client_file=tmp_path/'client.json',adapter_store=native['store'],
        training_dir=native['training'],intent_file=native['intent'],receipt_file=native['receipt'],
        workspace_id='workspaceA',campaign_id='currentCampaign',source_adapter_campaign_id='historicalCampaign',
        approved_pair_id='newPair',license_attestation=license_file,weights=Path(native['profile']['model_path']),
        source=Path(native['profile']['source_path']),area=tmp_path/'new-area',prompt_file=prompt,
        max_credits=630,max_execution_seconds=7200,max_storage_bytes=268435456)
    return SimpleNamespace(args=args,native=native,db=db,reader=reader,runtime=runtime,root=tmp_path)


def test_preparation_produces_real_private_approval_and_closed_pair_without_activation(prepared):
    before_env=dict(os.environ);before_source=cli.native.source_digest()
    value=cli.prepare(prepared.args,reader=prepared.reader)
    authority=cli.native.load(value['authority_file']);operator=cli.native.load(value['operator_record'])
    pair=cli.native.load(value['pair_file']);approved=authority['approved_pairs'][0]
    assert authority['adapter_store']==str(prepared.native['store'])and authority['enabled']is True
    assert approved['source_adapter_campaign_id']=='historicalCampaign'and approved['campaign_id']=='currentCampaign'
    assert approved['head_epoch']==2 and approved['parameters']['duration_seconds']==5
    assert approved['budgets']['max_credits']==630 and approved['reference_asset_id']is None
    assert 'agent_scope'not in approved and 'agent_manifest_digest'not in approved
    assert approved['prompt']==prepared.args.prompt_file.read_text()
    assert pair['command_schema_version']==2 and pair['commands']['candidate'][2]==cli.native.WORKER_MODULE
    assert '--lora'not in pair['commands']['baseline']and pair['commands']['candidate'].count('--lora')==1
    assert pair['settings']['stage_1_steps']==30 and pair['settings']['precision']=='bfloat16'
    assert operator['registration_performed']is False and operator['database_mutations']==operator['gpu_calls']==0
    assert dict(os.environ)==before_env and cli.native.source_digest()==before_source
    assert all(Path(value[key]).stat().st_mode&0o777==0o600 for key in ['authority_file','pair_file','operator_record'])
    assert prepared.args.area.stat().st_mode&0o777==0o700
    assert all(statement.lstrip().startswith('SELECT')for statement,_ in prepared.db.calls)


def test_private_serving_role_scope_requires_operator_opt_in_and_computes_manifest_pin(prepared):
    from services.api import model_lab as lab
    prepared.args.agent_scope='private-serving-v1'
    value=cli.prepare(prepared.args,reader=prepared.reader)
    document=cli.native.load(value['authority_file']);approved=document['approved_pairs'][0]
    assert approved['agent_scope']=='private-serving-v1'
    assert approved['agent_manifest_digest']==digest(lab.role_manifest(required=True,scope='private-serving-v1'))
    assert cli.native.load(value['operator_record'])['agent_manifest_digest']==approved['agent_manifest_digest']
    assert not value['registration_performed']and value['gpu_calls']==value['jobs_admitted']==0


def test_unknown_scope_rejected_before_any_native_or_dataset_input_read(prepared,monkeypatch):
    prepared.args.agent_scope='campaign-v1'
    monkeypatch.setattr(cli,'runtime_metadata',lambda *_:pytest.fail('Invalid role scope reached runtime preparation'))
    with pytest.raises(ValueError,match='APPROVAL_AGENT_SCOPE'):cli.prepare(prepared.args,reader=prepared.reader)
    assert not prepared.args.area.exists()


@pytest.mark.parametrize('change',['superseded','history_manifest','registered','unreviewed_license','wrong_store','budget'])
def test_preflight_rejects_changed_scope_without_preparing_authority(prepared,change):
    if change=='superseded':prepared.db.current['current_head_epoch']=3
    elif change=='history_manifest':
        record=deepcopy(prepared.db.imports['historicalCampaign']);record['content']['manifest_digest']='f'*64
        record['content_sha256']=digest(record['content']);prepared.db.imports['historicalCampaign']=record
    elif change=='registered':prepared.db.registered=True
    elif change=='unreviewed_license':write(prepared.args.license_attestation,{'purpose':'commercial'})
    elif change=='wrong_store':
        path=prepared.root/'old-store';path.mkdir(mode=0o700);prepared.args.adapter_store=path
    elif change=='budget':prepared.args.max_credits=500
    with pytest.raises(ValueError):cli.prepare(prepared.args,reader=prepared.reader)
    assert not prepared.args.area.exists()


def test_head_changed_during_snapshot_hashing_leaves_no_authority_file(prepared,monkeypatch):
    original=cli.production.build_pair
    def changed(*args,**kwargs):
        pair=original(*args,**kwargs);prepared.db.current['current_head_epoch']=3;return pair
    monkeypatch.setattr(cli.production,'build_pair',changed)
    with pytest.raises(ValueError):cli.prepare(prepared.args,reader=prepared.reader)
    assert not(prepared.args.area/'authority.json').exists()
    assert cli.native.load(prepared.args.area/'failure.json')['status']=='failed'


def test_old_approval_store_and_existing_area_cannot_be_overwritten(prepared):
    prepared.args.area.mkdir(mode=0o700);marker=prepared.args.area/'existing';marker.write_bytes(b'original')
    with pytest.raises(ValueError):cli.prepare(prepared.args,reader=prepared.reader)
    assert marker.read_bytes()==b'original'and list(prepared.args.area.iterdir())==[marker]


def test_database_context_explicitly_uses_read_only_transaction(monkeypatch):
    from services.api import db
    conn=ReadOnlyDB(None,None,{})
    @contextmanager
    def transaction():yield conn
    monkeypatch.setattr(db,'transaction',transaction)
    with cli.read_connection()as actual:assert actual is conn
    assert conn.calls==[('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY',())]


@pytest.fixture
def staged_metadata(tmp_path,monkeypatch):
    root=tmp_path/'private-runtime';root.mkdir(mode=0o700)
    folder=root/'profile';folder.mkdir(mode=0o700)
    store=tmp_path/'adapter-store';store.mkdir(mode=0o700)
    image='sha256:'+'a'*64;source='b'*64
    launch={'runtime_image_digest':image,'executor_digest':source}
    stage={'runtime_image_digest':image,'executor_digest':source,'container_id':'private-container'}
    body={'Image':image,'HostConfig':{'DeviceRequests':[{'DeviceIDs':['4']}],
        'Mounts':[{'Type':'bind','Source':str(store),'Target':'/registry','ReadOnly':True}]}}
    journal={'phase':'published','profile':cli.native.CELL,
        'records':{cli.native.CELL:{'id':'private-container','image':image}},
        'intents':{cli.native.CELL:{'body':body}}}
    launch_file=folder/'profile.json';stage_file=root/'native-stage.json';journal_file=folder/'stage.json'
    write(launch_file,launch);write(stage_file,stage);write(journal_file,journal)
    config={'schema_version':cli.native.SCHEMA,'runtime_profile_file':str(launch_file),'stage_file':str(stage_file),
        'signing_private_key_file':str(root/'signing.pem'),'receipt_public_key_file':str(root/'receipt.pem'),
        'service_token_file':str(root/'token'),'requests_root':str(root/'requests'),'base_url':'http://127.0.0.1:18128'}
    client=root/'client.json';write(client,config)
    ready={'available':True,'runtime_image_digest':image,'executor_digest':source,'source_digest':source,
           'model_starts':0,'generation_calls':0}
    calls=[]
    def subprocess(command,**kwargs):
        calls.append((command,kwargs))
        return SimpleNamespace(returncode=0,stdout=json.dumps(ready).encode(),stderr=b'')
    monkeypatch.setattr(cli.subprocess,'run',subprocess)
    return SimpleNamespace(client=client,journal=journal,journal_file=journal_file,ready=ready,calls=calls,store=store)


def test_runtime_metadata_uses_frozen_readiness_without_mutating_parent_environment(staged_metadata,monkeypatch):
    monkeypatch.setenv(cli.native.CONFIG_ENV,'original-environment-value')
    before=dict(os.environ);value=cli.runtime_metadata(staged_metadata.client)
    assert value['adapter_store']==str(staged_metadata.store)and len(value['input_hashes'])==4
    assert dict(os.environ)==before
    command,kwargs=staged_metadata.calls[0]
    assert command[:3]==[cli.sys.executable,'-B','-c']
    assert kwargs['env'][cli.native.CONFIG_ENV]==str(staged_metadata.client)
    assert 'docker'not in command


def test_runtime_metadata_binds_the_explicit_gpu0_stopped_cell(staged_metadata):
    s=staged_metadata;config=cli.native.load(s.client)
    launch=cli.native.load(config['runtime_profile_file']);launch['physical_device']=0
    write(Path(config['runtime_profile_file']),launch)
    cell=cli.native.cell(0);s.journal['profile']=cell
    for key in ['intents','records']:s.journal[key][cell]=s.journal[key].pop(cli.native.CELL)
    s.journal['intents'][cell]['body']['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['0']
    write(s.journal_file,s.journal)
    assert cli.runtime_metadata(s.client)['launch']['physical_device']==0
    s.journal['intents'][cell]['body']['HostConfig']['DeviceRequests'][0]['DeviceIDs']=['4']
    write(s.journal_file,s.journal)
    with pytest.raises(ValueError,match='APPROVAL_STAGED_DEVICE'):cli.runtime_metadata(s.client)


def test_gpu0_approval_freezes_its_uuid_and_owned_planning_capability(prepared):
    p=prepared;uuid='GPU-12345678-1234-1234-1234-123456789abc'
    p.runtime['launch'].update(physical_device=0,physical_uuid=uuid)
    p.runtime['launch']['story_profile'].update(private_physical_device=0,private_gpu_uuid=uuid)
    intent=cli.native.load(p.native['intent']);intent.update(device=0,gpu_uuid=uuid)
    intent_sha=write(p.native['intent'],intent)
    p.native['result'].update(physical_device=0,physical_uuid=uuid)
    result_sha=write(p.native['training']/'result.json',p.native['result'])
    receipt=p.native['receipt_value'];receipt.update(device=0,gpu_uuid=uuid,intent_sha256=intent_sha,result_sha256=result_sha)
    write(p.native['receipt'],receipt)
    value=cli.prepare(p.args,reader=p.reader);authority=cli.native.load(value['authority_file'])
    assert authority['runtime']['physical_device']==0 and authority['runtime']['gpu_uuid']==uuid
    assert set(authority['runtime'])=={'runtime_image_digest','executor_digest','source_digest','physical_device','gpu_uuid'}
    assert authority['agent_capability_id']=='text-qwen35-9b'


@pytest.mark.parametrize('change',['writable','duplicate','wrong_image','readiness'])
def test_runtime_metadata_rejects_wrong_registry_or_stale_stage(staged_metadata,change):
    s=staged_metadata
    if change=='writable':s.journal['intents'][cli.native.CELL]['body']['HostConfig']['Mounts'][0]['ReadOnly']=False
    elif change=='duplicate':
        mounts=s.journal['intents'][cli.native.CELL]['body']['HostConfig']['Mounts'];mounts.append(deepcopy(mounts[0]))
    elif change=='wrong_image':s.journal['records'][cli.native.CELL]['image']='sha256:'+'f'*64
    elif change=='readiness':s.ready['available']=False
    write(s.journal_file,s.journal)
    with pytest.raises(ValueError):cli.runtime_metadata(s.client)


def test_manifest_verification_is_metadata_only_and_rejects_ambiguous_digest(tmp_path,monkeypatch):
    from ml.ltx_lab import kubric
    root=tmp_path/'dataset';root.mkdir(mode=0o700);imports=root/'imports';imports.mkdir(mode=0o700)
    importer=kubric.importer_digest();ident=kubric.digest({'schema':kubric.SCHEMA,'archive':kubric.ARCHIVE_SHA256,'importer_digest':importer})
    first=imports/ident;first.mkdir(mode=0o700)
    source=root/'source';source.mkdir(mode=0o700);documents={}
    for name,url in [('README.md',kubric.README_URL),('CC-BY-4.0.txt',kubric.LICENSE_URL)]:
        path=source/name;path.write_bytes(b'SYNTHETIC SOURCE DOCUMENT FIXTURE');path.chmod(0o600)
        documents[name]={'path':'source/'+name,'url':url,'sha256':cli.native.file_sha(path)}
    splits={}
    for name,groups,records in [('train',70,1120),('validation',15,240),('test',15,240)]:
        path=first/(name+'.jsonl');path.write_bytes(b'{"video":"raw/NEVER_OPEN.mp4","pose":"raw/NEVER_OPEN.npz","reference":"NEVER_OPEN.png"}\n');path.chmod(0o600)
        splits[name]={'groups':groups,'records':records,'records_file':f'imports/{ident}/{name}.jsonl','sha256':cli.native.file_sha(path)}
    value={'schema_version':kubric.SCHEMA,'dataset_id':cli.DATASET_ID,'import_id':ident,'status':'validated',
        'importer_digest':importer,'release_qualified':False,'qualification':{'test_sealed':True},'splits':splits,
        'source':{'url':kubric.BASE_URL+kubric.ARCHIVE,'sha256':kubric.ARCHIVE_SHA256,'size_bytes':kubric.ARCHIVE_SIZE,
            'repository_revision':kubric.REPOSITORY_REVISION,'license':'CC-BY-4.0','documents':documents}}
    checksum=kubric.digest(value);value['manifest_digest']=checksum;write(first/'manifest.json',value)
    def forbidden(*_args,**_kwargs):pytest.fail('Serving preparation must never inspect corpus media/arrays/references/archive')
    monkeypatch.setattr(kubric,'verify_import',forbidden)
    monkeypatch.setattr(kubric,'_duplicate_audit',forbidden)
    monkeypatch.setattr(kubric,'_archive',forbidden)
    allowed={first/'manifest.json',*(first/(name+'.jsonl')for name in splits),*(source/name for name in documents)}
    original=cli.native.private_read;reads=[]
    def metadata_only(path,*args,**kwargs):
        path=Path(path);assert path in allowed;reads.append(path);return original(path,*args,**kwargs)
    monkeypatch.setattr(cli.native,'private_read',metadata_only)
    result=cli.manifests(root,{checksum})
    assert result[checksum]['import_id']==ident and set(reads)==allowed
    assert result[checksum]['sealed_test_media_accessed']is False and result[checksum]['archive_opened']is False
    assert result[checksum]['live_media_requalified']is False
    second=imports/('b'*64);second.mkdir(mode=0o700);write(second/'manifest.json',value)
    allowed.add(second/'manifest.json')
    with pytest.raises(ValueError,match='AMBIGUOUS|METADATA_CHANGED'):cli.manifests(root,{checksum})
    (second/'manifest.json').unlink();second.rmdir()
    # Even a self-consistent changed metadata document may not redirect a read
    # to raw media, a pose array or an image through its declared paths.
    value['source']['documents']['README.md']['path']='raw/NEVER_OPEN.mp4'
    value['manifest_digest']=kubric.digest({key:item for key,item in value.items()if key!='manifest_digest'})
    write(first/'manifest.json',value)
    with pytest.raises(ValueError,match='DOCUMENTS'):cli.manifests(root,{value['manifest_digest']})
    value['source']['documents']['README.md']['path']='source/README.md'
    value['splits']['test']['records_file']='raw/NEVER_OPEN.npz'
    value['manifest_digest']=kubric.digest({key:item for key,item in value.items()if key!='manifest_digest'})
    write(first/'manifest.json',value)
    with pytest.raises(ValueError,match='SPLITS'):cli.manifests(root,{value['manifest_digest']})


def test_error_output_cannot_echo_credentials_or_arbitrary_private_diagnostics():
    assert cli.error_code(ValueError('APPROVAL_SCOPE'))=='APPROVAL_SCOPE'
    assert cli.error_code(ValueError('PRODUCTION_ADAPTER_CHANGED'))=='PRODUCTION_ADAPTER_CHANGED'
    assert cli.error_code(ValueError('APPROVAL_FAILED\nsecret_value'))=='APPROVAL_PREPARATION_FAILED'
    assert cli.error_code(ValueError('postgresql://user:secret@private/db'))=='APPROVAL_PREPARATION_FAILED'
