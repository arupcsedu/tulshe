"""CPU adversarial controls; synthetic fixtures establish no native quality."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import private_ltx_profile as p, private_ltx_client as client
from .validation import MediaError


def synthetic_application(adapter_sha256):
    """Explicit fake fuser evidence for isolated transport validator unit tests."""
    from .private_ltx_adapter import TARGETS,UPSTREAM_FILES,base
    structural={'adapter_sha256':adapter_sha256,'upstream_mapping_verified':True,'rank':4,
        'base_revision':base.UPSTREAM_REVISION,'native_source_revision':base.NATIVE_SOURCE_REVISION,
        'base_transformer_sha256':next(row['sha256']for row in base.FILES if row['path']==base.COMPONENT_FILES['transformer']),
        'target_count':16,'factor_tensor_count':32,'unmatched_factors':[],
        'adapter_header_sha256':'a'*64,'base_header_sha256':'b'*64,
        'factor_sha256':{target.removesuffix('.weight')+'.lora_'+letter+'.weight':'c'*64 for target in TARGETS for letter in ['A','B']},
        'upstream_sources':{name:'d'*64 for name in UPSTREAM_FILES}}
    return {'schema_version':'ltx-private-adapter-application-v1','variant':'candidate',
        'native_pipeline_completed':True,'adapter_sha256':adapter_sha256,'adapter_strength':1.0,
        'private_adapter_applied':True,'additional_lora_count':1,'actual_fuser_observed':True,
        'structural':structural,'structural_digest':p.digest(structural),
        'stages':{stage:{'target_count':16,'factor_tensor_count':32,'targets':sorted(TARGETS),'patch_calls':1}
                  for stage in ['stage_1','stage_2']}}


@pytest.fixture
def protocol():
    key=Ed25519PrivateKey.generate()
    pins={'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64,
          'binding_source_digest':'c'*64,'story_source_digest':'d'*64,
          'physical_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}
    ctx={'experiment_id':'experimentA','config_sha256':'e'*64,'campaign_id':'campaignA','head_epoch':2,
         'pair_digest':'f'*64,'variant':'candidate','native_action_id':'actionA','native_attempt_id':'attemptA',
         'parent_lease_token':'leaseA','parent_worker_id':'parentA'}
    prompt='A camera slowly circles a static arrangement of geometric objects.'
    at=datetime.now(timezone.utc)
    body={'schema_version':p.SCHEMA,'request_id':'attemptA','workspace_id':'workspaceA','job_id':'jobA',
          'context':ctx,'pins':pins,'source_adapter_campaign_id':'historicalCampaign',
          'adapter_sha256':'1'*64,'approval_digest':'2'*64,'prompt':prompt,
          'prompt_digest':hashlib.sha256(prompt.encode()).hexdigest(),'reference_digest':None,
          'settings_digest':'3'*64,'command_digest':'4'*64,
          'parameters':p.story.settings('video-ltx25',prompt,{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42}),
          'conditioning_refs':{'duration_ms':5000,'master_offset_ms':0},'assets':{},
          'issued_at':at.isoformat(),'expires_at':(at+timedelta(seconds=1800)).isoformat()}
    return SimpleNamespace(key=key,launch=pins,body=body,at=at)


def test_signed_envelope_accepts_only_frozen_video_profile(protocol):
    signed=p.signed(protocol.body,protocol.key)
    assert p.validate_envelope(signed,protocol.launch,protocol.key.public_key(),now=protocol.at)==protocol.body
    assert 'signature'not in protocol.body


@pytest.mark.parametrize('mutation',[
    lambda b:b.update(prompt='Changed scene'),lambda b:b.update(adapter_path='/tmp/unapproved'),
    lambda b:b['context'].update(head_epoch=True),lambda b:b['context'].update(variant='unapproved'),
    lambda b:b['pins'].update(physical_uuid='GPU-00000000-0000-0000-0000-000000000000'),
    lambda b:b['parameters'].update(duration_seconds=30),lambda b:b['parameters'].update(seed=43),
    lambda b:b['parameters'].update(num_inference_steps=8),lambda b:b['parameters'].update(resolution='1080p'),
    lambda b:b.update(expires_at=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()),
    lambda b:b.update(issued_at=(datetime.now(timezone.utc)+timedelta(seconds=10)).isoformat()),
    lambda b:b.update(prompt=[]),lambda b:b['assets'].update(master='unapproved'),
    lambda b:b['conditioning_refs'].update(duration_ms=30000),
])
def test_even_host_signed_malformed_or_out_of_profile_input_is_rejected(protocol,mutation):
    body=deepcopy(protocol.body);mutation(body)
    with pytest.raises(MediaError):p.validate_envelope(p.signed(body,protocol.key),protocol.launch,protocol.key.public_key())


def test_untrusted_signature_and_modified_assets_are_rejected(protocol):
    body=p.signed(protocol.body,protocol.key)
    body['assets']={'reference':'changed'}
    with pytest.raises(MediaError,match='PRIVATE_LTX_SIGNATURE'):
        p.validate_envelope(body,protocol.launch,protocol.key.public_key())
    with pytest.raises(MediaError,match='PRIVATE_LTX_SIGNATURE'):
        p.verify(p.signed(protocol.body,Ed25519PrivateKey.generate()),protocol.key.public_key())


def test_private_atomic_intent_is_create_only_durable_and_owner_private(tmp_path):
    tmp_path.chmod(0o700);path=tmp_path/'intent.json'
    p.atomic(path,{'attempt':'one'},exclusive=True)
    assert p.load(path)=={'attempt':'one'}and path.stat().st_mode&0o777==0o600
    with pytest.raises(FileExistsError):p.atomic(path,{'attempt':'two'},exclusive=True)
    assert p.load(path)=={'attempt':'one'}
    path.chmod(0o644)
    with pytest.raises(MediaError):p.private_read(path)


def test_private_read_rejects_symlink_and_hard_link(tmp_path):
    tmp_path.chmod(0o700);original=tmp_path/'source';original.write_text('private');original.chmod(0o600)
    link=tmp_path/'link';link.symlink_to(original)
    with pytest.raises(MediaError):p.private_read(link)
    import os
    os.link(original,tmp_path/'hard')
    with pytest.raises(MediaError):p.private_read(original)


def test_lost_post_ack_recovers_only_original_get_without_reinference(monkeypatch):
    calls=[];intent={'request_id':'attemptA','workspace_id':'workspaceA','job_id':'jobA'}
    def handler(request):
        calls.append((request.method,request.url.path))
        if request.method=='POST':raise httpx.ReadTimeout('synthetic lost ACK',request=request)
        return httpx.Response(200,json={**intent,'state':'completed'})
    monkeypatch.setattr(client.time,'sleep',lambda _:None)
    with httpx.Client(base_url='http://private',transport=httpx.MockTransport(handler))as http:
        assert client._observe(http,intent,first_body={'signed':'synthetic'})['state']=='completed'
    assert calls==[('POST','/v1/private-evaluations'),('GET','/v1/private-evaluations/attemptA')]


def test_recovery_missing_original_never_posts_new_inference(monkeypatch):
    calls=[];intent={'request_id':'attemptA','workspace_id':'workspaceA','job_id':'jobA'}
    def handler(request):calls.append(request.method);return httpx.Response(404,json={'error':{'code':'NOT_FOUND'}})
    with httpx.Client(base_url='http://private',transport=httpx.MockTransport(handler))as http:
        with pytest.raises(client.NativeUncertain):client._observe(http,intent)
    assert calls==['GET']


def test_cancelled_before_first_submission_never_posts_generate():
    calls=[];intent={'request_id':'attemptA','workspace_id':'workspaceA','job_id':'jobA'}
    def handler(request):calls.append(request.method);return httpx.Response(200,json={})
    with httpx.Client(base_url='http://private',transport=httpx.MockTransport(handler))as http:
        with pytest.raises(InterruptedError):
            client._observe(http,intent,first_body={'signed':'synthetic'},cancelled=lambda:True)
    assert calls==[]


def test_revocation_cancels_only_original_then_observes_terminal(monkeypatch):
    calls=[];intent={'request_id':'attemptA','workspace_id':'workspaceA','job_id':'jobA'}
    def handler(request):
        calls.append((request.method,request.url.path))
        return httpx.Response(200,json={**intent,'state':'cancelled'})
    monkeypatch.setattr(client.time,'sleep',lambda _:None)
    with httpx.Client(base_url='http://private',transport=httpx.MockTransport(handler))as http:
        assert client._observe(http,intent,cancelled=lambda:True)['state']=='cancelled'
    assert calls==[('POST','/v1/private-evaluations/attemptA/cancel'),('GET','/v1/private-evaluations/attemptA')]


def _custody_world(tmp_path,*,stop_failure=False):
    tmp_path.chmod(0o700)
    old={'id':'prior-id','image':'sha256:'+'a'*64};native={'id':'private-id','image':'sha256:'+'b'*64}
    deployed={'cells':{'story-ltx':old,p.CELL:native}}
    rows={'prior-id':{'Id':'prior-id','State':{'Running':True}},'private-id':{'Id':'private-id','State':{'Running':False}}}
    calls=[]
    def stop(ident):
        calls.append(('stop',ident))
        if stop_failure:raise RuntimeError('synthetic stop error')
        rows[ident]['State']['Running']=False
    docker=SimpleNamespace(inspect=lambda ident:rows[ident],stop=stop)
    gpu=SimpleNamespace(CELLS={'story-ltx':SimpleNamespace(device=4),p.CELL:SimpleNamespace(device=4,free_mib=73728)},
        attest_clone=lambda *_:None,drained=lambda _:None,assert_activation_faults_clear=lambda _:None,
        hardware=lambda _:80000,activate_owned=lambda *_:calls.append(('activate',p.CELL)),
        fence_controller=lambda device,value:calls.append(('fence',value)))
    return gpu,docker,deployed,calls


@pytest.mark.parametrize('failure',['stop','drain'])
def test_custody_precedes_any_stop_and_survives_stop_or_drain_failure(tmp_path,monkeypatch,failure):
    gpu,docker,deployed,calls=_custody_world(tmp_path,stop_failure=failure=='stop')
    monkeypatch.setattr(client,'_physical_context_guard',lambda *_:{'device':4,'synthetic_context_fixture':True})
    if failure=='drain':monkeypatch.setattr(client,'_wait_drained',lambda *_,**__:(_ for _ in ()).throw(RuntimeError('synthetic drain error')))
    intent={'context':{'native_action_id':'actionA'},'job_id':'jobA'};state={}
    with pytest.raises(RuntimeError):client._prepare(gpu,docker,deployed,tmp_path,intent,state)
    custody=p.load(tmp_path/'custody.json')
    assert custody['previous_record']==deployed['cells']['story-ltx']
    assert custody['intent_sha256']==p.digest(intent)and custody['peer_stop_sent']is True
    assert not any(operation[0]=='activate'for operation in calls)
    client._host_failure(gpu,tmp_path,intent,state,RuntimeError('failure'))
    assert p.load(tmp_path/'failure.json')['status_only']is True
    assert calls[-1][0]=='fence'


@pytest.mark.parametrize('failure',['foreign-first','foreign-second','query-unavailable','malformed-top'])
def test_foreign_non_docker_context_blocks_before_custody_or_peer_stop(tmp_path,monkeypatch,failure):
    """Actual strict helper, synthetic host snapshots; never query real NVML."""
    from infra.gpu import ltx_campaign_probe as probe
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    snapshots=iter([{99123} if failure=='foreign-first'else{111},
                    {99123} if failure=='foreign-second'else{111}])
    reads=[]
    def physical(device):
        reads.append(device)
        if failure=='query-unavailable':raise ValueError('PROBE_PHYSICAL_CONTEXT_QUERY_UNAVAILABLE')
        return next(snapshots)
    def top(method,path,*,params):
        assert method=='GET'and path=='/containers/prior-id/top'and params=={'ps_args':'-eo pid'}
        assert not(tmp_path/'custody.json').exists()and calls==[]
        return {'Titles':['PID'],'Processes':[['unreadable']]if failure=='malformed-top'else[['111']]}
    monkeypatch.setattr(probe,'_physical_compute_pids',physical);docker.call=top
    state={};intent={'context':{'native_action_id':'actionA'},'job_id':'jobA'}
    with pytest.raises(ValueError,match='PROBE_'):
        client._prepare(gpu,docker,deployed,tmp_path,intent,state)
    assert reads and all(device==4 for device in reads)
    assert state=={}and calls==[]and not(tmp_path/'custody.json').exists()
    assert docker.inspect('prior-id')['State']['Running']is True


def test_attested_gpu4_prior_contexts_are_checked_before_durable_peer_eviction(tmp_path,monkeypatch):
    from infra.gpu import ltx_campaign_probe as probe
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    reads=[]
    def physical(device):
        assert not(tmp_path/'custody.json').exists()and calls==[]
        reads.append(device);return {111}
    monkeypatch.setattr(probe,'_physical_compute_pids',physical)
    docker.call=lambda *args,**kwargs:{'Titles':['PID'],'Processes':[['111'],['112']]}
    intent={'context':{'native_action_id':'actionA'},'job_id':'jobA'};state={}
    client._prepare(gpu,docker,deployed,tmp_path,intent,state)
    custody=p.load(tmp_path/'custody.json')
    assert reads==[4,4]and calls==[('stop','prior-id'),('activate',p.CELL)]
    assert custody['physical_context_guard']['prior_container_id']=='prior-id'
    assert custody['physical_context_guard']['confirmed_compute_host_pids']==[111]
    assert custody['physical_context_guard']['local_proc_namespace_used']is False


def test_gpu0_cold_path_checks_empty_physical_contexts_without_eviction(tmp_path,monkeypatch):
    from infra.gpu import ltx_campaign_probe as probe
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    gpu.CELLS[p.cell(0)]=SimpleNamespace(device=0,free_mib=73728)
    deployed['cells'][p.cell(0)]=deployed['cells'].pop(p.CELL)
    del gpu.CELLS[p.CELL]
    gpu.activate_owned=lambda _docker,profile,_deployment:calls.append(('activate',profile))
    reads=[]
    monkeypatch.setattr(probe,'_physical_compute_pids',lambda device:reads.append(device)or set())
    docker.call=lambda *_a,**_k:pytest.fail('Cold GPU0 has no previous container to inspect')
    intent={'context':{'native_action_id':'actionA','physical_device':0},'job_id':'jobA'};state={}
    client._prepare(gpu,docker,deployed,tmp_path,intent,state)
    custody=p.load(tmp_path/'custody.json')
    assert reads==[0,0]and calls==[('activate',p.cell(0))]
    assert custody['previous_profile']is custody['previous_record']is None
    assert custody['physical_context_guard']['device']==0
    assert custody['physical_context_guard']['prior_container_id']is None
    assert docker.inspect('prior-id')['State']['Running']is True


def test_foreign_gpu0_physical_context_cannot_be_treated_as_cold(tmp_path,monkeypatch):
    from infra.gpu import ltx_campaign_probe as probe
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    gpu.CELLS[p.cell(0)]=SimpleNamespace(device=0,free_mib=73728)
    deployed['cells'][p.cell(0)]=deployed['cells'].pop(p.CELL)
    del gpu.CELLS[p.CELL]
    monkeypatch.setattr(probe,'_physical_compute_pids',lambda device:{99123})
    state={};intent={'context':{'native_action_id':'actionA','physical_device':0},'job_id':'jobA'}
    with pytest.raises(ValueError,match='FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION'):
        client._prepare(gpu,docker,deployed,tmp_path,intent,state)
    assert state=={}and calls==[]and not(tmp_path/'custody.json').exists()


def test_gpu0_resident_owned_profile_is_rejected_before_any_context_custody(tmp_path,monkeypatch):
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    gpu.CELLS['research0']=SimpleNamespace(device=0)
    deployed['cells']['research0']=deployed['cells']['story-ltx']
    monkeypatch.setattr(client,'_physical_context_guard',lambda *_:pytest.fail('GPU0 must be cold before context admission'))
    intent={'context':{'native_action_id':'actionA','physical_device':0},'job_id':'jobA'};state={}
    with pytest.raises(MediaError,match='PRIOR_CUSTODY_MISSING'):
        client._prepare(gpu,docker,deployed,tmp_path,intent,state)
    assert state=={}and calls==[]and not(tmp_path/'custody.json').exists()


def test_restore_requires_original_terminal_evidence_and_exact_prior_identity(tmp_path):
    gpu,docker,deployed,calls=_custody_world(tmp_path)
    with pytest.raises(MediaError):client._restore(gpu,docker,deployed,tmp_path,{'native_confirmed':False})
    assert calls==[]
    state={'native_confirmed':True,'native_record':{'id':'different'},'previous_profile':'story-ltx'}
    with pytest.raises(MediaError):client._restore(gpu,docker,deployed,tmp_path,state)
    assert calls==[]


def test_no_config_readiness_is_inert_and_unavailable(monkeypatch):
    monkeypatch.delenv(p.CONFIG_ENV,raising=False)
    value=client.readiness()
    assert value['available']is False and value['model_starts']==value['generation_calls']==0


def test_profile_source_closure_does_not_redefine_historical_story_digest():
    source=p.story.source_digest();files=p.source_files()
    assert 'services/workers/media/native/private_ltx_runtime.py'in files
    assert 'services/model_lab/production.py'in files
    assert p.story.source_digest()==source


def test_runtime_has_no_public_injected_runner_or_authority_boolean():
    import inspect
    from .private_ltx_runtime import PrivateLTXGenerator
    assert set(inspect.signature(PrivateLTXGenerator).parameters)=={'launch','root'}


def test_private_durable_store_does_not_replay_completed_attempt_after_restart(tmp_path,protocol):
    """Explicitly synthetic bytes: protocol durability, never a video-quality proof."""
    import time
    from fastapi.testclient import TestClient
    from .private_ltx_server import create_app
    tmp_path.chmod(0o700)
    class SyntheticGenerator:
        max_output_bytes=p.story.MAX_BYTES
        def __init__(self):
            self.root=tmp_path/'inputs';self.root.mkdir(mode=0o700,exist_ok=True);self.calls=0
        def validate(self,body):return p.validate_envelope(body,protocol.launch,protocol.key.public_key())
        def health(self):return {'ready':True,'synthetic':True}
        def generate_job(self,body,path,*,cancelled):
            self.calls+=1;path.write_bytes(b'EXPLICIT_SYNTHETIC_CPU_FIXTURE'*100)
            return {'synthetic':True,'native_execution_verified':False,'sha256':p.file_sha(path)}
    first=SyntheticGenerator();app=create_app(first,tmp_path/'attempts','x'*48)
    headers={'Authorization':'Bearer '+'x'*48,'X-Workspace-ID':'workspaceA'}
    body=p.signed(protocol.body,protocol.key)
    try:
        with TestClient(app)as http:
            assert http.post('/v1/private-evaluations',json=body,headers=headers).status_code==202
            deadline=time.monotonic()+2
            while True:
                status=http.get('/v1/private-evaluations/attemptA',headers=headers).json()
                if status['state']=='completed':break
                assert time.monotonic()<deadline;time.sleep(.01)
            assert first.calls==1
            assert http.post('/v1/private-evaluations',json=body,headers=headers).json()['state']=='completed'
            changed=deepcopy(protocol.body);changed['context']['variant']='baseline'
            assert http.post('/v1/private-evaluations',json=p.signed(changed,protocol.key),headers=headers).status_code==409
            assert http.get('/v1/private-evaluations/attemptA',headers={**headers,'X-Workspace-ID':'workspaceB'}).status_code==404
    finally:app.state.store.owner.close()
    second=SyntheticGenerator();app2=create_app(second,tmp_path/'attempts','x'*48)
    try:
        with TestClient(app2)as http:
            assert http.post('/v1/private-evaluations',json=body,headers=headers).json()['state']=='completed'
            assert second.calls==0
    finally:app2.state.store.owner.close()


def test_signed_native_receipt_rejects_other_job_and_unsigned_claim(protocol):
    expected={'canonical_job_id':'jobA','pair_digest':'a'*64,'variant':'candidate'}
    intent={'expected_metadata':expected,'context':{'variant':'candidate'}}
    value={**expected,'native_execution_verified':True,'native_process_drained':True,
        'synthetic':False,'quality_qualified':False,'release_qualified':False,
        'codec':'h264+aac','frame_count':120,'duration_ms':5000,'width':854,'height':480,
        'decode_sandbox':{'full_decode':True},'approved_adapter_sha256':'1'*64,
        'adapter_application':synthetic_application('1'*64)}
    signed=p.signed(value,protocol.key)
    assert client._signed_metadata(signed,intent,protocol.key.public_key())==value
    wrong={**value,'canonical_job_id':'otherJob'}
    with pytest.raises(MediaError):client._signed_metadata(p.signed(wrong,protocol.key),intent,protocol.key.public_key())
    with pytest.raises(MediaError):client._signed_metadata(value,intent,protocol.key.public_key())


def test_runtime_rejects_source_change_before_placement_or_model_load(tmp_path,monkeypatch):
    from . import private_ltx_runtime as runtime
    from services.model_lab import production
    calls=[]
    monkeypatch.setattr(runtime,'placement',lambda:calls.append('placement'))
    monkeypatch.setattr(runtime,'verify_snapshot',lambda _:calls.append('snapshot'))
    launch={'schema_version':p.SCHEMA,'runtime_image_digest':'sha256:'+'a'*64,
        'executor_digest':'0'*64,'binding_source_digest':production.source_digest(),
        'story_source_digest':p.story.source_digest(),'physical_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        'story_profile':{},'adapter_store':str(tmp_path),'signing_public_key_file':str(tmp_path/'public.pem'),
        'receipt_private_key_file':str(tmp_path/'private.pem'),'signing_public_key_sha256':'1'*64,
        'receipt_public_key_sha256':'2'*64}
    with pytest.raises(MediaError,match='PRIVATE_LTX_SOURCE_CHANGED'):
        runtime.PrivateLTXGenerator(launch,root=tmp_path/'inputs')
    assert calls==[]


def test_canonical_client_cpu_transaction_restores_before_returning_any_output(tmp_path,monkeypatch,protocol):
    """Fake Docker/HTTP/decoder only; exercises custody and contract, not CUDA."""
    from contextlib import contextmanager
    import json
    from cryptography.hazmat.primitives import serialization
    from services.api import model_lab_production_jobs as bridge
    from infra.gpu import two_a100 as gpu
    from . import story_video_runtime
    tmp_path.chmod(0o700);requests=tmp_path/'requests';requests.mkdir(mode=0o700)
    receipt_key=Ed25519PrivateKey.generate()
    def keyfile(name,key,private):
        path=tmp_path/name
        raw=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())if private else key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
        path.write_bytes(raw);path.chmod(0o600);return str(path)
    config={'requests_root':str(requests),'base_url':'http://127.0.0.1:18128',
        'signing_private_key_file':keyfile('sign.pem',protocol.key,True),
        'receipt_public_key_file':keyfile('receipt.pem',receipt_key,False),
        'service_token_file':str(tmp_path/'token')}
    Path(config['service_token_file']).write_text('x'*48);Path(config['service_token_file']).chmod(0o600)
    launch=dict(protocol.launch);stage={'container_id':'private-id'}
    monkeypatch.setattr(client,'_configuration',lambda **_: (config,launch,stage))
    monkeypatch.setattr(client,'_physical_context_guard',lambda *_:{'device':4,'synthetic_context_fixture':True})
    ctx=protocol.body['context'];job={'id':'jobA','workspace_id':'workspaceA','_lease_token':'childLease',
        'payload':{'model_lab_production_context':ctx,'conditioning_refs':protocol.body['conditioning_refs']}}
    runtime={key:launch[key]for key in ['runtime_image_digest','executor_digest']};runtime['source_digest']=launch['executor_digest']
    pair={key:protocol.body[key]for key in ['source_adapter_campaign_id','adapter_sha256','approval_digest','prompt','prompt_digest','reference_digest','settings_digest']}
    pair.update(runtime=runtime,parameters=protocol.body['parameters'],command_digests={'candidate':protocol.body['command_digest']})
    calls=[]
    monkeypatch.setattr(bridge,'native_context',lambda _: {'context':ctx,'pair':pair,'pins':runtime})
    monkeypatch.setattr(bridge,'guard',lambda _:True)
    monkeypatch.setattr(bridge,'native_state',lambda _,state,evidence=None:calls.append(('native-state',state,evidence)))
    @contextmanager
    def sources(_):yield {}
    monkeypatch.setattr(bridge,'local_sources',sources)
    old={'id':'prior-id','image':'sha256:'+'9'*64};native={'id':'private-id','image':launch['runtime_image_digest']}
    deployed={'cells':{'story-ltx':old,p.CELL:native}}
    rows={'prior-id':{'Id':'prior-id','State':{'Running':True}},'private-id':{'Id':'private-id','State':{'Running':False}}}
    directory=requests/p.digest({'workspace':'workspaceA','job':'jobA','action':ctx['native_action_id']})
    def stop(ident):
        assert (directory/'intent.json').exists()and (directory/'custody.json').exists()
        calls.append(('stop',ident));rows[ident]['State']['Running']=False
    fake_docker=SimpleNamespace(inspect=lambda ident:deepcopy(rows[ident]),stop=stop,client=SimpleNamespace(close=lambda:None))
    monkeypatch.setattr(gpu,'Docker',lambda:fake_docker)
    monkeypatch.setattr(gpu,'applied',lambda _:deployed)
    monkeypatch.setattr(gpu,'attest_clone',lambda *_:None)
    monkeypatch.setattr(gpu,'assert_activation_faults_clear',lambda _:None)
    monkeypatch.setattr(gpu,'foreign_allocations',lambda *_:[])
    monkeypatch.setattr(gpu,'hardware',lambda _:80000)
    monkeypatch.setattr(gpu,'drained',lambda _:None)
    def activate(_,key,deployment):
        calls.append(('activate',key));rows[deployment['cells'][key]['id']]['State']['Running']=True
    monkeypatch.setattr(gpu,'activate_owned',activate)
    @contextmanager
    def exclusive():yield
    @contextmanager
    def maintenance(device,**kwargs):
        assert device==4 and kwargs['active_job_id']=='jobA'
        assert kwargs['training_action_id']==ctx['native_action_id']and kwargs['cleanup_only']is False
        yield
    monkeypatch.setattr(gpu,'exclusive',exclusive);monkeypatch.setattr(gpu,'admission_maintenance',maintenance)
    data=b'EXPLICIT_SYNTHETIC_CPU_TRANSPORT_FIXTURE'*100
    decoded={'sha256':hashlib.sha256(data).hexdigest(),'size_bytes':len(data),'codec':'h264+aac',
        'frame_count':120,'duration_ms':5000,'frame_rate':24,'width':854,'height':480,
        'decode_sandbox':{'full_decode':True},'mime_type':'video/mp4'}
    monkeypatch.setattr(story_video_runtime,'validate_output',lambda *_args,**_kwargs:decoded)
    def handler(request):
        calls.append(('http',request.method,request.url.path))
        if request.url.path=='/healthz':return httpx.Response(200,json=p.health(launch,ready=True))
        if request.method=='DELETE':return httpx.Response(200,json={'request_id':ctx['native_attempt_id'],'deleted':True,'pending':False})
        assert request.method=='POST'and request.url.path=='/v1/private-evaluations'
        body=json.loads(request.content)
        assert p.verify(body,protocol.key.public_key())['job_id']=='jobA'
        metadata={**decoded,**launch,'context':ctx,'pair_digest':ctx['pair_digest'],'variant':ctx['variant'],
            'canonical_job_id':'jobA','request_id':body['request_id'],'workspace_id':'workspaceA',
            'campaign_id':ctx['campaign_id'],'head_epoch':ctx['head_epoch'],
            **{key:body[key]for key in ['source_adapter_campaign_id','approval_digest','prompt_digest','reference_digest','settings_digest','command_digest']},
            'adapter_sha256':body['adapter_sha256'],'approved_adapter_sha256':body['adapter_sha256'],
            'envelope_sha256':p.digest(body),'native_execution_verified':True,'native_process_drained':True,'physical_device':4,
            'synthetic':False,'quality_qualified':False,'release_qualified':False,
            'adapter_application':synthetic_application(body['adapter_sha256'])}
        return httpx.Response(202,json={'request_id':body['request_id'],'workspace_id':'workspaceA','job_id':'jobA',
            'state':'completed','metadata':p.signed(metadata,receipt_key),'video_base64':__import__('base64').b64encode(data).decode()})
    original_http=httpx.Client
    monkeypatch.setattr(client.httpx,'Client',lambda *args,**kwargs:original_http(*args,transport=httpx.MockTransport(handler),**kwargs))
    output,mime,metadata=client.execute_variant(job)
    assert mime=='video/mp4'and output.read_bytes()==data
    assert metadata['prior_profile_restored']is True and 'context'not in metadata
    assert rows['prior-id']['State']['Running']is True and rows['private-id']['State']['Running']is False
    assert [entry[1]for entry in calls if entry[0]=='native-state']==['preparing','running','restoring','done']
    assert [entry[1:]for entry in calls if entry[0]=='http']==[('GET','/healthz'),('POST','/v1/private-evaluations'),
        ('DELETE','/v1/private-evaluations/attemptA')]
    assert p.load(directory/'custody.json')['restored']is True
    # An ACK lost after restoration/publication preparation observes the signed
    # local completion. It acquires no controller, starts no model and sends no POST.
    monkeypatch.setattr(gpu,'exclusive',lambda:(_ for _ in ()).throw(AssertionError('No GPU recovery entry')))
    monkeypatch.setattr(client.httpx,'Client',lambda *_args,**_kwargs:(_ for _ in ()).throw(AssertionError('No HTTP replay')))
    recovered=client.recover_variant(job)
    assert recovered[0]==output and recovered[2]['native_receipt_sha256']==metadata['native_receipt_sha256']


@pytest.mark.parametrize('mode',['correct','wrong_health','other_job','pending'])
def test_retention_purge_is_scoped_to_exact_runtime_and_original_attempt(tmp_path,monkeypatch,protocol,mode):
    tmp_path.chmod(0o700);requests=tmp_path/'requests';requests.mkdir(mode=0o700)
    token=tmp_path/'token';token.write_text('x'*48);token.chmod(0o600)
    config={'requests_root':str(requests),'base_url':'http://private','service_token_file':str(token)}
    launch=protocol.launch;ctx=protocol.body['context']
    job={'id':'jobA','workspace_id':'workspaceA','payload':{'internal_purpose':'model_lab_production',
        'model_lab_production_context':ctx,'runtime_image_digest':launch['runtime_image_digest']}}
    directory=requests/p.digest({'workspace':'workspaceA','job':'jobA','action':ctx['native_action_id']});directory.mkdir(mode=0o700)
    p.atomic(directory/'intent.json',{'job_id':'jobA','workspace_id':'workspaceA','context':ctx},exclusive=True)
    output=directory/'output.mp4';output.write_bytes(b'PRIVATE_RAW_COPY');output.chmod(0o600)
    monkeypatch.setattr(client,'_configuration',lambda **_: (config,launch,{}))
    monkeypatch.setattr(client,'_offline_purge',lambda *_:False)
    calls=[]
    def handler(request):
        calls.append((request.method,request.url.path))
        if request.url.path=='/healthz':
            health=p.health(launch,ready=True)
            if mode=='wrong_health':health['executor_digest']='0'*64
            return httpx.Response(200,json=health)
        if request.method=='GET':return httpx.Response(200,json={'request_id':ctx['native_attempt_id'],'workspace_id':'workspaceA',
            'job_id':'otherJob'if mode=='other_job'else'jobA','state':'completed'})
        assert request.method=='DELETE'
        return httpx.Response(200,json={'request_id':ctx['native_attempt_id'],'deleted':True,'pending':mode=='pending'})
    original_http=httpx.Client
    monkeypatch.setattr(client.httpx,'Client',lambda *args,**kwargs:original_http(*args,transport=httpx.MockTransport(handler),**kwargs))
    assert client.purge_variant(job)is(mode=='correct')
    assert output.exists()is(mode!='correct')
    if mode in {'wrong_health','other_job'}:assert not any(method=='DELETE'for method,_ in calls)
    assert all('generate'not in path for _,path in calls)


def test_offline_retention_purge_requires_exact_stopped_cell_and_store_lock(tmp_path,monkeypatch,protocol):
    from infra.gpu import two_a100 as gpu
    from .story_video_server import StoryVideoStore
    from contextlib import contextmanager
    tmp_path.chmod(0o700);runtime=tmp_path/'cell';runtime.mkdir(mode=0o700)
    inputs=runtime/'inputs';inputs.mkdir(mode=0o700)
    root=runtime/'attempts'
    generator=SimpleNamespace(root=inputs,max_output_bytes=p.story.MAX_BYTES)
    store=StoryVideoStore(root,generator)
    ctx=protocol.body['context'];ident=ctx['native_attempt_id']
    store.save({'request_id':ident,'workspace_id':'workspaceA','job_id':'jobA','state':'completed','body_hash':'synthetic'})
    store.output_path(ident).write_bytes(b'SYNTHETIC_PRIVATE_COPY')
    record={'id':'private-id','image':protocol.launch['runtime_image_digest']}
    state={'Running':False}
    docker=SimpleNamespace(inspect=lambda _: {'Id':'private-id','State':state},client=SimpleNamespace(close=lambda:None))
    @contextmanager
    def exclusive():yield
    monkeypatch.setattr(gpu,'exclusive',exclusive);monkeypatch.setattr(gpu,'Docker',lambda:docker)
    monkeypatch.setattr(gpu,'applied',lambda _: {'cells':{p.CELL:record}})
    monkeypatch.setattr(gpu,'attest_clone',lambda *_:None)
    job={'id':'jobA','workspace_id':'workspaceA'};config={'runtime_profile_file':str(tmp_path/'profile.json')}
    stage={'container_id':'private-id'}
    # A surviving server owner prevents offline mutation, even if Docker claims stopped.
    try:
        with pytest.raises(MediaError)as error:
            client._offline_purge(config,protocol.launch,stage,job,ctx)
        assert error.value.code=='STORE_OWNED'
    finally:store.owner.close()
    state['Running']=True
    assert client._offline_purge(config,protocol.launch,stage,job,ctx)is False
    state['Running']=False
    assert client._offline_purge(config,protocol.launch,stage,job,ctx)is True
    assert not store.output_path(ident).exists()
    assert p.load(store.file(ident))['artifact_purged']is True
