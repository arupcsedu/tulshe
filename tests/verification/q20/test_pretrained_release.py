"""Pinned local model evaluation, no-network containers and copied private routing."""
import base64,json,os,shutil,subprocess
from pathlib import Path
from uuid import uuid4
import httpx
import pytest
from ml.pipeline import TrainingError,packed,write_json,digest,file_digest
from ml.pretrained_registry import Registry
from services.api import worker
from q0.test_ledger_integration import reconcile

ROOT=Path(__file__).resolve().parents[3]
EXPERIMENT=ROOT/'.data/pretrained-smoke/verified/full'
BASE=Path('/raid/arup/.cache/tulshe-models/SmolLM2-135M')
IMAGE='vllm/vllm-openai@sha256:0d152595cd940ea1e0890fa190a37b7a86e3f7f0f5048ac3e2e4c14529fea833'


def test_registered_historical_code_bundle_matches_its_signed_release_without_ambient_source():
    registry=Registry(ROOT/'.data/pretrained-registry');checked=[]
    for ident in registry.state()['warm']:
        manifest=registry.read(ident,allow_retired=True)
        if not manifest.get('runtime_code_digest'):continue
        code=registry.path(ident)/'code/ml'
        assert (code/'__init__.py').is_file()
        actual=digest({name:file_digest(code/name) for name in ['serve_pretrained.py','pretrained.py','pipeline.py']})
        assert actual==manifest['runtime_code_digest']
        checked.append(ident)
    assert len(checked)>=2,'Two signed historical release code bundles are required'


def cpu_container(script,mounts=()):
    command=['docker','run','--rm','--network','none','--cpus','2','--memory','5g','--pids-limit','128','--read-only','--tmpfs','/tmp:rw,size=1g','--user',f'{os.getuid()}:{os.getgid()}']
    for key,value in {'HF_HOME':'/tmp/hf','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','NVIDIA_VISIBLE_DEVICES':'void','PYTHONPATH':'/workspace','USER':'qa-evaluation','LOGNAME':'qa-evaluation'}.items():command+=['-e',key+'='+value]
    for source,target in [(ROOT/'ml','/workspace/ml'),(BASE,'/model'),*mounts]:command+=['-v',str(source)+':'+target+':ro']
    command+=['-w','/workspace','--entrypoint','/usr/bin/python3',IMAGE,'-c',script]
    result=subprocess.run(command,capture_output=True,text=True,timeout=75)
    assert result.returncode==0,result.stdout+'\n'+result.stderr[-3000:]
    return result.stdout


@pytest.fixture
def candidate(tmp_path):
    assert (EXPERIMENT/'metrics.json').is_file(),'Real local pretrained experiment prerequisite is absent'
    return Path(shutil.copytree(EXPERIMENT,tmp_path/'candidate'))


def test_registry_recomputes_actual_evaluation_before_signing_and_detects_corruption(candidate,tmp_path):
    registry=Registry(tmp_path/'registry');manifest=registry.register(candidate)
    assert manifest['evaluation']['independently_recomputed'] is True
    assert manifest['evaluation']['after']['loss']<=manifest['evaluation']['before']['loss']
    assert manifest['quality_qualified'] is False and manifest['production_eligible'] is False and manifest['runtime_code_digest']
    signed_path=registry.path(manifest['release_id'])/'manifest.json';original=signed_path.read_bytes();value=json.loads(original);value['manifest']['evaluation']['after']['loss']=.000001;signed_path.write_text(json.dumps(value))
    with pytest.raises(TrainingError) as failure:registry.read(manifest['release_id'])
    assert failure.value.code=='BAD_SIGNATURE';signed_path.write_bytes(original)
    artifact=registry.path(manifest['release_id'])/'adapter.safetensors';raw=bytearray(artifact.read_bytes());raw[-1]^=1;artifact.write_bytes(raw)
    with pytest.raises(TrainingError) as failure:registry.read(manifest['release_id'])
    assert failure.value.code=='CORRUPT_ARTIFACT'


def test_forged_metrics_do_not_mint_a_signed_release(candidate,tmp_path):
    metrics=candidate/'metrics.json';value=json.loads(metrics.read_text());value['after']['loss']=.000001;metrics.write_text(json.dumps(value))
    registry=Registry(tmp_path/'registry')
    with pytest.raises(TrainingError) as failure:registry.register(candidate)
    assert failure.value.code=='EVALUATION_MISMATCH'
    assert not list((registry.root/'releases').glob('*'))


def test_exact_truncated_token_sequences_cannot_cross_or_duplicate_splits():
    script="""
from transformers import AutoTokenizer
from ml.pretrained import encoded_splits
from ml.pipeline import TrainingError
tokenizer=AutoTokenizer.from_pretrained('/model',local_files_only=True,trust_remote_code=False)
prefix='Identical public prefix for a controlled truncation test. '*30
for data in [{'train':[prefix+'train suffix'],'evaluation':[prefix+'heldout suffix']},{'train':[prefix+'first',prefix+'second'],'evaluation':['A completely distinct evaluation sentence.']}]:
    try:encoded_splits(tokenizer,data,16)
    except TrainingError as error:assert error.code=='SPLIT_LEAKAGE'
    else:raise AssertionError('Identical effective token sequences were accepted')
print('TRUNCATED_SPLITS_DENIED')
"""
    assert 'TRUNCATED_SPLITS_DENIED' in cpu_container(script)


@pytest.fixture
def copied_registry(tmp_path,monkeypatch):
    source=ROOT/'.data/pretrained-registry';target=tmp_path/'copied-registry';target.mkdir()
    for name in ['.signing-key.pem','.service-token']:
        shutil.copyfile(source/name,target/name);(target/name).chmod(0o600)
    shutil.copytree(source/'releases',target/'releases')
    original=json.loads((source/'routing.json').read_text());healthy=[]
    token=(source/'.service-token').read_text().strip()
    for ident,port in original['warm'].items():
        manifest=json.loads((target/'releases'/ident/'manifest.json').read_text())['manifest']
        # A running immutable older code version may drain. Its health must
        # match its signed manifest; fresh startup checks current mounted code.
        code_digest=manifest.get('runtime_code_digest')
        if not code_digest:continue
        try:response=httpx.get(f'http://127.0.0.1:{port}/healthz',headers={'Authorization':'Bearer '+token},timeout=2)
        except httpx.HTTPError:continue
        if response.status_code==200 and response.json().get('release_id')==ident and response.json().get('runtime_code_digest')==code_digest:healthy.append((ident,port))
    assert len(healthy)>=2,'Two actual warm pretrained CPU release cells are required'
    healthy=sorted(healthy,key=lambda item:item[0]);a,b=healthy[:2]
    state={'current':a[0],'previous':b[0],'canary':None,'percentage':0,'paused':False,'retired':[],'warm':dict(healthy)}
    write_json(target/'routing.json',state);monkeypatch.setenv('TULSHE_TRAINED_REGISTRY',str(target));monkeypatch.setenv('TULSHE_TRAINED_ENABLED','1')
    yield Registry(target),a[0],b[0]


def quote(harness):
    response=harness.client.post('/v1/quotes',json={'project_id':harness.project()['id'],'capability_id':'text-trained-smollm','mode_group':'text','task_type':'text','selection':'explicit','difficulty':'standard','input':{'prompt':'A friendly greeting is'},'parameters':{'max_output_tokens':8}})
    assert response.status_code==201,response.text
    return response.json()


def admit_and_execute(harness,accepted):
    response=harness.client.post('/v1/jobs',json={'quote_id':accepted['id']},headers={'Idempotency-Key':'q20-'+uuid4().hex});assert response.status_code==202,response.text
    job=worker.claim(job_id=response.json()['id']);assert job and job['id']==response.json()['id'];worker.execute(job)
    current=harness.client.get('/v1/jobs/'+job['id']).json();assert current['state']=='completed',current
    return current


def test_public_old_quote_remains_pinned_through_promotion_and_rollback(isolated,copied_registry):
    h=isolated;registry,a,b=copied_registry
    first=quote(h);assert first['release_id']==a
    registry.rollout(b,100)
    second=quote(h);assert second['release_id']==b
    registry.rollback();assert registry.resolve(h.workspace_id)['release_id']==a
    for accepted in [first,second]:
        current=admit_and_execute(h,accepted)
        assert current['release_id']==accepted['release_id']==current['result']['provenance']['release_id']
        assert current['result']['provenance']['checkpoint_digest']==accepted['checkpoint_digest']
        assert current['result']['provenance']['runtime_code_digest']==registry.read(accepted['release_id'])['runtime_code_digest']
        assert current['result']['provenance']['synthetic'] is False and current['charged_credits']==20
        assert current['result']['usage']['output_tokens']<=8
    reconcile(h.dsn,h.workspace_id)


def test_registry_pause_denies_new_quotes_and_admissions_without_reserving(isolated,copied_registry):
    h=isolated;registry,a,b=copied_registry;accepted=quote(h);before=h.client.get('/v1/billing/credits').json();registry.pause(True)
    caps=h.client.get('/v1/capabilities').json()['capabilities'];entry=next(c for c in caps if c['id']=='text-trained-smollm')
    assert entry['available'] is False and registry.resolve(h.workspace_id) is None
    response=h.client.post('/v1/jobs',json={'quote_id':accepted['id']},headers={'Idempotency-Key':'q20-pause-'+uuid4().hex});assert response.status_code in {403,409,503},response.text
    assert h.client.get('/v1/billing/credits').json()==before
    assert h.client.get('/v1/jobs').json()['items']==[]


def test_dataset_withdrawal_denies_accepted_release_without_substitution(isolated,copied_registry):
    h=isolated;registry,a,b=copied_registry;accepted=quote(h);dataset=registry.read(a)['dataset_digest'];retired=registry.retire_dataset(dataset);assert a in retired
    response=h.client.post('/v1/jobs',json={'quote_id':accepted['id']},headers={'Idempotency-Key':'q20-retired-'+uuid4().hex})
    assert response.status_code==409 and response.json()['error']['code']=='release_withdrawn',response.text
    assert h.client.get('/v1/billing/credits').json()['held_credits']==0


@pytest.mark.parametrize('binding',['mismatched','missing'])
def test_fresh_cell_rejects_unsigned_or_changed_serving_code_binding(tmp_path,binding):
    from cryptography.hazmat.primitives import serialization
    source=ROOT/'.data/pretrained-registry'
    signed_path=next((source/'releases').glob('pretrained-release-*/manifest.json'))
    signed=json.loads(signed_path.read_text());manifest=signed['manifest']
    if binding=='mismatched':manifest['runtime_code_digest']='0'*64
    else:manifest.pop('runtime_code_digest',None)
    registry=Registry(tmp_path/'synthetic-registry');release=tmp_path/'release';release.mkdir()
    signed['signature']=base64.b64encode(registry.key.sign(packed(manifest))).decode();(release/'manifest.json').write_text(json.dumps(signed))
    shutil.copyfile(signed_path.parent/'adapter.safetensors',release/'adapter.safetensors')
    public=tmp_path/'public.pem';public.write_bytes(registry.key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    token=tmp_path/'token';token.write_text('synthetic-independent-cell-auth-token-32characters');token.chmod(0o600)
    script="""
from ml.serve_pretrained import Cell
from ml.pipeline import TrainingError
try:Cell('/model','/release','/public.pem','/token','/tmp/state')
except TrainingError as error:assert error.code=='CORRUPT_ARTIFACT'
else:raise AssertionError('Fresh cell accepted missing or changed code binding')
print('CODE_BINDING_REJECTED')
"""
    assert 'CODE_BINDING_REJECTED' in cpu_container(script,[(release,'/release'),(public,'/public.pem'),(token,'/token')])


def test_actual_pretrained_optimizer_rng_and_cursor_resume_match_five_vs_two_plus_three(candidate):
    script="""
import json
from pathlib import Path
from ml.pretrained import train
checkpoint=json.loads(Path('/candidate/checkpoint.json').read_text())
Path('/tmp/dataset.json').write_text(json.dumps(checkpoint['dataset_manifest']))
full=train('/tmp/dataset.json','/model','/tmp/full',steps=5,seed=47,max_sequence_tokens=48)
first=train('/tmp/dataset.json','/model','/tmp/first',steps=2,seed=47,max_sequence_tokens=48)
resumed=train('/tmp/dataset.json','/model','/tmp/resumed',steps=3,seed=47,max_sequence_tokens=48,resume='/tmp/first/checkpoint.json')
a=json.loads(Path('/tmp/full/checkpoint.json').read_text());b=json.loads(Path('/tmp/resumed/checkpoint.json').read_text())
assert full['adapter_sha256']==resumed['adapter_sha256']
assert a['tensor_sha256']==b['tensor_sha256'] and a['data_cursor']==b['data_cursor']==5
assert full['after']==resumed['after'] and full['gpu_seconds']==resumed['gpu_seconds']==0
print('EXACT_FIVE_VS_TWO_PLUS_THREE_RESUME')
"""
    assert 'EXACT_FIVE_VS_TWO_PLUS_THREE_RESUME' in cpu_container(script,[(candidate,'/candidate')])
