"""CPU-only negative protocol, holdout, frozen-weight and non-replay fixtures."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

from . import bridge, dataset, protocol, spec
from ml.native.profiles import NativeError


def test_fixture_is_original_and_has_independent_identity_and_scene_holdouts():
    manifest=dataset.dataset_manifest();train=[s for s in manifest['scenes']if s['split']=='train'];heldout=[s for s in manifest['scenes']if s['split']=='evaluation']
    assert len(train)==4 and len(heldout)==2
    assert not {s['scene_seed']for s in train}&{s['scene_seed']for s in heldout}
    assert not {s['character_id']for s in train}&{s['character_id']for s in heldout}
    assert manifest['digest']==spec.digest({k:v for k,v in manifest.items()if k!='digest'})
    assert manifest['rights']['license']=='CC0-1.0'and not manifest['rights']['contains_people']
    changed=deepcopy(manifest);changed['scenes'][0]['camera']='locked'
    assert spec.digest({k:v for k,v in changed.items()if k!='digest'})!=manifest['digest']


def test_synthetic_frames_are_rebuildable_and_match_analytic_locked_camera():
    scene=next(s for s in dataset.dataset_manifest()['scenes']if s['camera']=='locked')
    first,positions=dataset.render_frames(scene);second,_=dataset.render_frames(scene)
    assert len(first)==17 and all(f.size==(320,320)for f in first)
    assert [f.tobytes()for f in first]==[f.tobytes()for f in second]
    assert len({p['center_x']for p in positions})==1
    assert first[0].tobytes()==first[-1].tobytes()


def test_fixture_materialization_never_overwrites_an_existing_dataset(tmp_path):
    root=tmp_path/'fixture';value=dataset.materialize(root)
    assert len(value['materialized_scenes'])==6
    for row in value['materialized_scenes']:
        assert len(row['frames'])==17
        for frame in row['frames']:assert spec.file_sha(root/frame['path'])==frame['sha256']
    with pytest.raises(NativeError):dataset.materialize(root)


@pytest.mark.parametrize('patch',[{'steps':True},{'steps':0},{'steps':5},{'rank':8}, {'seed':43},
    {'learning_rate':.01},{'learning_rate':float('nan')},{'mode':'full'},{'width':512},
    {'frame_count':49},{'frame_rate':30},{'max_wall_seconds':1801},{'eval_seeds':[True,43]},
    {'sample_count':9},{'generate_samples':1},{'resume':True}])
def test_budget_cannot_expand_or_enable_full_training(patch):
    with pytest.raises(NativeError):spec.settings(patch)


@pytest.mark.parametrize('mode',['lora','reference_lora'])
@pytest.mark.parametrize('rank',[2,4])
@pytest.mark.parametrize('rate',[5e-5,1e-4])
def test_supported_bounded_settings(mode,rank,rate):
    value=spec.settings({'mode':mode,'rank':rank,'learning_rate':rate,'steps':2})
    assert value['mode']==mode and value['rank']==rank and value['steps']==2
    assert spec.profile()['full_state_resume_supported']is False


def test_small_cpu_backbone_has_real_lora_updates_without_base_changes():
    torch=pytest.importorskip('torch')
    from .engine import attach_lora,adapter_tensors
    class Attention(torch.nn.Module):
        def __init__(self):
            super().__init__();self.to_q=torch.nn.Linear(4,4);self.to_v=torch.nn.Linear(4,4)
        def forward(self,x):return self.to_q(x)+self.to_v(x)
    class Block(torch.nn.Module):
        def __init__(self):super().__init__();self.attn1=Attention();self.attn2=Attention()
        def forward(self,x):return self.attn2(self.attn1(x))
    class Model(torch.nn.Module):
        def __init__(self):super().__init__();self.transformer_blocks=torch.nn.ModuleList([Block()for _ in range(4)])
        def forward(self,x):
            for block in self.transformer_blocks:x=block(x)
            return x
    torch.manual_seed(7);model=Model();base={k:v.detach().clone()for k,v in model.named_parameters()}
    x=torch.randn(2,4);before=model(x).detach().clone();modules=attach_lora(model,2)
    assert torch.equal(before,model(x))
    params=adapter_tensors(modules);opt=torch.optim.AdamW(list(params.values()),lr=.01)
    norms=[]
    for _ in range(2):
        opt.zero_grad();loss=model(x).square().mean();loss.backward()
        norms.append(float(torch.nn.utils.clip_grad_norm_(list(params.values()),1.)));opt.step()
    assert all(n>0 for n in norms)and not torch.equal(before,model(x))
    for name,value in base.items():
        parent,leaf=name.rsplit('.',1)
        assert torch.equal(model.get_submodule(parent).base.get_parameter(leaf),value)
    assert all(name.startswith('diffusion_model.transformer_blocks.')for name in params)
    assert any(bool(v.detach().ne(0).any())for k,v in params.items()if'lora_B'in k)


@pytest.fixture
def signed():
    signer=Ed25519PrivateKey.generate();runtime='sha256:'+'a'*64;executor='b'*64
    body={'schema_version':'ltx-lab-operation-v1','request_id':'request-1','workspace_id':'workspace-1',
        'profile_id':spec.PROFILE_ID,'operation':'train_evaluate','runtime_image_digest':runtime,
        'executor_digest':executor,'response_key':base64.b64encode(b'k'*32).decode(),
        'payload':{'settings':spec.settings({}),'dataset_digest':dataset.dataset_manifest()['digest'],
            'run_id':'run-1','attempt_id':'attempt-1'}}
    def sign(value):
        claims={'subject_id':value['request_id'],'workspace_id':value['workspace_id'],'profile_id':spec.PROFILE_ID,
            'allowed':True,'epoch':1,'expires_at':(datetime.now(timezone.utc)+timedelta(seconds=300)).isoformat(),
            'request_sha256':spec.digest({k:v for k,v in value.items()if k!='authorization'})}
        value['authorization']={'algorithm':'Ed25519','manifest':claims,
            'signature':base64.b64encode(signer.sign(spec.packed(claims))).decode()}
        return value
    return SimpleNamespace(signer=signer,body=sign(body),runtime=runtime,executor=executor,sign=sign)


def test_lab_authority_is_scoped_and_does_not_widen_native_registry(signed):
    claims,checksum=protocol.validate_request(signed.body,signed.runtime,signed.executor,signed.signer.public_key())
    assert claims['request_sha256']==checksum
    from ml.native.profiles import profile
    with pytest.raises(NativeError):profile(spec.PROFILE_ID)
    changed=deepcopy(signed.body);changed['payload']['settings']['steps']=1
    with pytest.raises(NativeError):protocol.validate_request(changed,signed.runtime,signed.executor,signed.signer.public_key())


@pytest.mark.parametrize('patch',[{'profile_id':'qwen35-9b-lora'},{'workspace_id':'other'},
    {'operation':'infer'},{'runtime_image_digest':'sha256:'+'c'*64}])
def test_wrong_request_scope_never_reaches_executor(signed,patch):
    value={**signed.body,**patch}
    with pytest.raises(NativeError):protocol.validate_request(value,signed.runtime,signed.executor,signed.signer.public_key())


def test_policy_revocation_is_monotone_and_checked_after_restart(tmp_path,signed):
    policies=protocol.Policies(tmp_path/'policies',signed.signer.public_key())
    claims=policies.apply(signed.body['authorization']);assert policies.check(claims)
    revoked=deepcopy(signed.body['authorization']);revoked['manifest']['allowed']=False
    revoked['signature']=base64.b64encode(signed.signer.sign(spec.packed(revoked['manifest']))).decode()
    policies.apply(revoked)
    fresh=protocol.Policies(tmp_path/'policies',signed.signer.public_key())
    with pytest.raises(NativeError):fresh.check(claims)
    with pytest.raises(NativeError):fresh.apply(signed.body['authorization'])


def test_durable_worker_replays_completed_receipt_and_never_repeats_execution(tmp_path,signed):
    from .worker import Store
    calls=[]
    class FakeExecutor:
        def health(self):return {'profile_id':spec.PROFILE_ID,'runtime_image_digest':signed.runtime,'executor_digest':signed.executor,'ready':True}
        def run(self,body,claims,event):
            calls.append(body['request_id'])
            return {'result':{'adapter_sha256':'c'*64},'bundle':{},'native_receipt':{
                'cuda_synchronized_before_exit':True}},'completed'
    policies=protocol.Policies(tmp_path/'policies',signed.signer.public_key())
    store=Store(tmp_path/'store',FakeExecutor(),policies);store.submit(signed.body)
    until=time.monotonic()+3
    while store.active and time.monotonic()<until:time.sleep(.01)
    assert store.status('workspace-1','request-1')['state']=='completed'
    assert store.status('workspace-1','request-1')['metadata']['native_confirmed']is True
    fresh=Store(tmp_path/'store',FakeExecutor(),policies);fresh.submit(signed.body)
    assert calls==['request-1']
    changed=signed.sign(deepcopy(signed.body));changed['payload']['settings']['steps']=1;signed.sign(changed)
    with pytest.raises(NativeError):fresh.submit(changed)
    fresh.purge('workspace-1','request-1')
    with pytest.raises(NativeError):fresh.submit(signed.body)


def test_worker_restart_never_claims_unknown_cuda_drain(tmp_path,signed):
    from .worker import Store
    executor=SimpleNamespace(health=lambda:{'profile_id':spec.PROFILE_ID})
    policies=protocol.Policies(tmp_path/'policies',signed.signer.public_key())
    store=Store(tmp_path/'store',executor,policies)
    with store.db()as conn:
        conn.execute('INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?)',('workspace-1','unknown',spec.PROFILE_ID,
            'train_evaluate','d'*64,'processing','{}',None,0,0))
    restarted=Store(tmp_path/'store',executor,policies);value=restarted.status('workspace-1','unknown')
    assert value['state']=='failed'and value['error_code']=='WORKER_RESTART_OR_OPERATION_FAILED'
    assert value['metadata'].get('native_confirmed')is not True


def test_readiness_does_not_contact_or_start_a_model(monkeypatch):
    monkeypatch.setattr(bridge,'stage',lambda:(_ for _ in()).throw(NativeError('LAB_EXECUTOR_NOT_STAGED')))
    value=bridge.readiness()
    assert not value['available']and value['model_starts']==0 and value['generation_calls']==0


def test_settings_translation_keeps_native_budget():
    value=bridge._settings({'parameters':{'mode':'reference_lora','steps':2,'rank':4,'learning_rate':5e-5,
        'num_frames':17,'evaluation_seeds':[42,43],'max_execution_seconds':1800,'max_storage_bytes':1024**3}})
    assert value['frame_count']==17 and value['eval_seeds']==[42,43]and value['max_wall_seconds']==1800


@pytest.fixture
def client_world(tmp_path,monkeypatch):
    monkeypatch.setattr(bridge,'STAGE_DIR',tmp_path)
    staged={'profile_id':spec.PROFILE_ID,'runtime_image_digest':'sha256:'+'a'*64,'executor_digest':'b'*64}
    monkeypatch.setattr(bridge,'stage',lambda **_kw:staged)
    signer=Ed25519PrivateKey.generate()
    contents={'service.token':b't'*48,'transport.key':b'k'*32,
        'signing-private.pem':signer.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())}
    for name,raw in contents.items():path=tmp_path/name;path.write_bytes(raw);path.chmod(0o600)
    calls=[];state={'body':None,'unknown':False,'offline':False,'fail':False,'cleanup':False}
    def handler(request):
        calls.append((request.method,request.url.path))
        if state['offline']:raise AssertionError('A cached terminal operation must not contact the stopped executor')
        if request.method=='POST':
            state['body']=json.loads(request.content)
            if state['unknown']:raise httpx.ReadTimeout('Synthetic lost acknowledgement')
        if state['unknown']and request.method=='GET':raise httpx.ConnectError('Synthetic unknown status')
        body=state['body'];assert body is not None
        metadata={k:body[k]for k in ['workspace_id','profile_id','operation','runtime_image_digest','executor_digest']}
        metadata.update(native_confirmed=True,request_sha256=body['authorization']['manifest']['request_sha256'])
        if state['fail']:return httpx.Response(200,json={'request_id':body['request_id'],'state':'failed','metadata':metadata,'error_code':'LAB_NONFINITE_LOSS'})
        if request.url.path.endswith('/receipt'):
            return httpx.Response(200,json={'request_id':body['request_id'],'state':'completed','metadata':metadata,'body_hash':metadata['request_sha256'],'purged':False,'error_code':None})
        result={'run_id':body['payload']['run_id'],'attempt_id':body['payload']['attempt_id'],
            'runtime_image_digest':staged['runtime_image_digest'],'executor_digest':staged['executor_digest'],
            'dataset_digest':dataset.dataset_manifest()['digest'],'settings_digest':spec.digest(body['payload']['settings']),
            'adapter_sha256':'c'*64,'measurements':[]}
        value={'operation':'train_evaluate','result':result,'bundle':{},'native_receipt':{
            'scope_sha256':'d'*64,'executor_digest':staged['executor_digest'],'cuda_synchronized_before_exit':True,
            'child_reaped':True,'forced_termination':False}}
        cipher=protocol.encrypt_result(value,protocol.b64(body['response_key'],32),body['workspace_id'],body['request_id'],spec.PROFILE_ID)
        return httpx.Response(200,json={'request_id':body['request_id'],'state':'completed','metadata':metadata,'encrypted_result_base64':cipher})
    def client():return bridge.Client(transport=httpx.MockTransport(handler))
    def operation(client,**kw):return client.operation('workspace-1','action-1','run-1','attempt-1',spec.settings({}),
        authority=lambda:None,cancelled=lambda:False,progress=lambda *_:None,**kw)
    return SimpleNamespace(client=client,operation=operation,calls=calls,state=state,stage=staged)


def test_completed_terminal_is_cached_before_stopped_executor_recovery(client_world):
    first=client_world.client()
    try:value=client_world.operation(first)
    finally:first.close()
    assert value['receipt_sha256']and len(client_world.calls)==1
    client_world.state['offline']=True
    restarted=client_world.client()
    try:replayed=client_world.operation(restarted)
    finally:restarted.close()
    assert replayed==value and len(client_world.calls)==1


def test_unknown_acknowledgement_recovers_only_original_get(client_world):
    client_world.state['unknown']=True;first=client_world.client()
    try:
        with pytest.raises(httpx.ConnectError):client_world.operation(first)
    finally:first.close()
    client_world.state['unknown']=False;restarted=client_world.client()
    try:value=client_world.operation(restarted)
    finally:restarted.close()
    assert value['receipt_sha256']and sum(method=='POST'for method,_ in client_world.calls)==1
    assert client_world.calls[-1][0]=='GET'


def test_confirmed_terminal_failure_cached_without_get_or_new_post(client_world):
    client_world.state['fail']=True;first=client_world.client()
    try:
        with pytest.raises(NativeError)as failure:client_world.operation(first)
    finally:first.close()
    assert failure.value.native_terminal and failure.value.receipt_sha256
    client_world.state['offline']=True;restarted=client_world.client()
    try:
        with pytest.raises(NativeError)as replayed:client_world.operation(restarted)
    finally:restarted.close()
    assert replayed.value.receipt_sha256==failure.value.receipt_sha256 and len(client_world.calls)==1


def test_recover_only_missing_intent_never_creates_request_or_contacts_worker(client_world):
    client=client_world.client()
    try:
        with pytest.raises(NativeError,match='rejected')as failure:client_world.operation(client,recover_only=True)
    finally:client.close()
    assert failure.value.code=='LAB_RECOVERY_INTENT_MISSING'and client_world.calls==[]


def test_recover_only_uses_metadata_receipt_without_decrypting_revoked_result(client_world):
    client_world.state['unknown']=True;first=client_world.client()
    try:
        with pytest.raises(httpx.ConnectError):client_world.operation(first)
    finally:first.close()
    client_world.state['unknown']=False;restarted=client_world.client()
    try:value=client_world.operation(restarted,recover_only=True)
    finally:restarted.close()
    assert value['cleanup_only']and value['native_confirmed']and not value['bundle']and not value['result']
    assert client_world.calls[-1]==('GET','/v1/native/action-1/receipt')
    assert sum(method=='POST'for method,_ in client_world.calls)==1


def test_execute_recover_only_missing_intent_cannot_activate_controller(client_world,monkeypatch):
    from infra.gpu import two_a100
    activated=[]
    monkeypatch.setattr(two_a100,'activate',lambda *_a,**_kw:activated.append(True))
    monkeypatch.setattr(bridge,'Client',lambda **_kw:SimpleNamespace(existing=lambda *_:False,close=lambda:None))
    row={'id':'run-1','workspace_id':'workspace-1','native_action_id':'action-1','native_attempt_id':'attempt-1'}
    config={'parameters':{},'runtime':{**client_world.stage,'dataset_digest':dataset.dataset_manifest()['digest']}}
    with pytest.raises(NativeError)as failure:bridge.execute(row,config,lambda:None,recover_only=True)
    assert failure.value.code=='LAB_RECOVERY_INTENT_MISSING'and activated==[]


def _native_measurements_fixture():
    heldout=[s for s in dataset.dataset_manifest()['scenes']if s['split']=='evaluation'];settings=spec.settings({})
    cohort=[{'sample_id':scene['sample_id'],'prompt_digest':scene['prompt_digest'],'seed':seed}
        for scene,seed in zip(heldout,[42,43])]
    native_cohort=spec.digest(cohort);native_settings=spec.digest(settings);rows=[]
    for sample in cohort:
        for variant in ['baseline','candidate']:
            rows.append({**sample,'variant':variant,'metric_id':'heldout_denoising_loss','value':.75,
                'status':'measured','reason':None,'cohort_digest':native_cohort,'settings_digest':native_settings,
                'version_id':spec.base.CHECKPOINT_DIGEST if variant=='baseline'else'c'*64,
                'method_id':'ltx25-video-velocity-mse-sigma0.5-v1','qualified':False,'raw':{'sigma':.5,'loss':.75}})
    samples=[{'id':r['sample_id']+'-seed-'+str(r['seed']),'source_sample_id':r['sample_id'],
        'scene_seed':heldout[index]['scene_seed'],'seed':r['seed'],'prompt_digest':r['prompt_digest']}
        for index,r in enumerate(cohort)]
    config={'parameters':settings,'baseline_version_id':'ltx25-base-49b093a3','evaluation':{
        'samples':samples,'cohort_digest':'e'*64,'settings_digest':'f'*64}}
    value={'result':{'base_checkpoint_digest':spec.base.CHECKPOINT_DIGEST,'adapter_sha256':'c'*64,
        'settings_digest':native_settings,'cohort_digest':native_cohort,'measurements':rows}}
    return value,config


def test_real_engine_shaped_loss_records_validate_with_public_metric_contract():
    from services.api.model_lab_metrics import validate
    value,config=_native_measurements_fixture();row={'id':'experiment-1'}
    records=bridge.canonical_measurements(value,row,config)
    assert len(records)==4 and all(r['reason']==''for r in records)
    for record in records:assert validate(record,config,'ltx25-candidate-experiment-1')==record


@pytest.mark.parametrize('patch',[{'variant':'unrecognized'},{'version_id':'wrong-version'},
    {'prompt_digest':'d'*64},{'settings_digest':'d'*64},{'cohort_digest':'d'*64}])
def test_measurement_mapping_rejects_wrong_native_identity_instead_of_relabeling(patch):
    value,config=_native_measurements_fixture();value['result']['measurements'][0].update(patch)
    with pytest.raises(NativeError):bridge.canonical_measurements(value,{'id':'experiment-1'},config)


def test_measurement_mapping_rejects_duplicate_samples():
    value,config=_native_measurements_fixture();value['result']['measurements'].append(deepcopy(value['result']['measurements'][0]))
    with pytest.raises(NativeError):bridge.canonical_measurements(value,{'id':'experiment-1'},config)


def test_per_sample_performance_preserves_scope_and_never_becomes_operating_cost():
    from services.api.model_lab_metrics import validate
    value,config=_native_measurements_fixture();extra=[]
    for loss in value['result']['measurements']:
        for metric,number,method in [('synchronized_denoising_seconds',1.25,'ltx25-warmed-loss-preview-cuda-synchronized-wall-v2'),
            ('peak_vram_bytes',1024,'ltx25-warmed-loss-preview-peak-allocated-v2')]:
            extra.append({**loss,'metric_id':metric,'value':number,'method_id':method,
                'raw':{'generation_steps':8,'loss_forward_passes':1,'warmup_iterations':1,'reset_peak':True}})
    value['result']['measurements'].extend(extra)
    records=bridge.canonical_measurements(value,{'id':'experiment-1'},config)
    assert len(records)==12 and not any(r['metric_id']in {'operating_cost_usd','gpu_seconds','latency_seconds'}for r in records)
    for record in records:validate(record,config,'ltx25-candidate-experiment-1')


def test_reference_prefix_survives_every_euler_update_including_final_step():
    torch=pytest.importorskip('torch')
    from .engine import preserve_reference_prefix,reference_latent_evidence
    original=torch.arange(40,dtype=torch.float32).reshape(1,10,4);prefix=original[:,:2].clone();state=original.clone()
    for _ in range(8):
        state=preserve_reference_prefix(state-.125,prefix)
        assert torch.equal(state[:,:2],prefix)
    assert torch.equal(state[:,2:],original[:,2:]-1)
    assert torch.equal(original,torch.arange(40,dtype=torch.float32).reshape(1,10,4))
    assert preserve_reference_prefix(state,None)is state
    with pytest.raises(NativeError):preserve_reference_prefix(state,torch.zeros(2,2,4))
    latent=state.reshape(1,5,2,1,4).permute(0,4,1,2,3).contiguous()
    clean=original.reshape(1,5,2,1,4).permute(0,4,1,2,3).contiguous()
    assert reference_latent_evidence(latent,clean,True)=={'reference_prefix_exact':True,
        'reference_latent_planes':1,'reference_prefix_tokens':2,'reference_prefix_elements':8}
    assert reference_latent_evidence(latent,clean,False)['reference_prefix_exact']is None
    changed=latent.clone();changed[:,:,0]+=1
    with pytest.raises(NativeError)as error:reference_latent_evidence(changed,clean,True)
    assert error.value.code=='LAB_REFERENCE_PREFIX_CHANGED'


def test_private_diagnostic_retains_bounded_shape_error_without_paths_or_credentials():
    from .worker import private_diagnostic_message
    raw='Tensor shape mismatch (1, 64, 128) at /raid/private/weights.safetensors; token=short-secret Bearer abc123 https://example.test/?signature=private '+('a'*100)+'\n'
    value=private_diagnostic_message(RuntimeError(raw))
    assert 'Tensor shape mismatch (1, 64, 128)'in value and len(value)<=512
    assert all(secret not in value for secret in ['/raid/','short-secret','abc123','signature=private','https://','a'*40,'\n'])
    assert len(private_diagnostic_message(ValueError('x '*2000)))<=512
    assert private_diagnostic_message(KeyboardInterrupt('private'))=='Diagnostic withheld for this exception type.'
