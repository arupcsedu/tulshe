"""Independent signed lineage, private import and public policy replay; no inference."""
from datetime import datetime,timedelta,timezone
import copy,hashlib,json,struct
from pathlib import Path
from uuid import uuid4
import pytest
from ml.lineage import LineageStore,LineageError,scan_safetensors
from ml.pretrained import MODEL,BASE_DIGEST
from ml.pipeline import digest,TrainingError
from services.api import jobs,rights,worker
from services.api.db import jsonb
from q19.test_publication_controls import upload

ROOT=Path(__file__).resolve().parents[3]
TARGET='model.layers.0.self_attn.q_proj'


def provenance(manifest,source,account):
    raw='\n'.join(manifest['train']+manifest['evaluation']).encode()
    return [{'object_id':'qa-object-'+uuid4().hex,'source_id':source,'account_id':account,
      'sha256':hashlib.sha256(raw).hexdigest(),'sample_sha256':[hashlib.sha256(row.encode()).hexdigest() for row in manifest['train']+manifest['evaluation']],
      'workspace_namespace':manifest['workspace_namespace'],'region':'us','retain_until':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat(),
      'license':'CC0-1.0','rights_approved':True,'rights_evidence':'qa-original-rights','training_consent':True,'consent_required':True,'consent_evidence':'qa-explicit-consent'}]


def private_dataset(store,namespace='qa-private-workspace',account='qa-private-author'):
    manifest={'dataset_id':'qa-private-original','version':'1.0.0','license':'CC0-1.0','purpose':'training','rights_approved':True,'consent_required':True,'consent_granted':True,'region':'us','retention':'explicit-object-window','workspace_namespace':namespace,'train':['Independent private synthetic training sentence.'],'evaluation':['Independent private synthetic held-out sentence.']}
    objects=provenance(manifest,'qa-private-source',account);return manifest,objects,store.register_dataset(manifest,objects)


def adapter(value=.01,duplicate=False):
    count=2*576;data=struct.pack('<f',value)*(count*2)
    header={TARGET+'.lora_A':{'dtype':'F32','shape':[2,576],'data_offsets':[0,count*4]},TARGET+'.lora_B':{'dtype':'F32','shape':[576,2],'data_offsets':[count*4,count*8]}}
    encoded=json.dumps(header,separators=(',',':')).encode()
    if duplicate:encoded=encoded[:-1]+b',"'+(TARGET+'.lora_A').encode()+b'":'+json.dumps(header[TARGET+'.lora_A']).encode()+b'}'
    return struct.pack('<Q',len(encoded))+encoded+data


@pytest.fixture
def linked(isolated,copied_registry,monkeypatch,tmp_path):
    h=isolated;registry,a,b=copied_registry;lineage=LineageStore(tmp_path/'linked-lineage');monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(lineage.root))
    manifest=json.loads((ROOT/'.data/pretrained-smoke/verified/full/checkpoint.json').read_text())['dataset_manifest']
    asset=upload(h,'\n'.join(manifest['train']+manifest['evaluation']).encode())
    objects=provenance(manifest,asset['id'],h.user_id);dataset=lineage.register_dataset(manifest,objects)
    assert registry.read(a)['dataset_digest']==dataset
    lineage.index_release(registry,a,dataset,'public-synthetic')
    project=h.project();quoted=h.client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-trained-smollm','input':{'prompt':'Independent controlled synthetic worker output fixture.'},'parameters':{'max_output_tokens':8}})
    assert quoted.status_code==201,quoted.text
    quote=quoted.json();key='q26-'+uuid4().hex;submitted=h.client.post('/v1/jobs',json={'quote_id':quote['id']},headers={'Idempotency-Key':key});assert submitted.status_code==202,submitted.text
    job=worker.claim(job_id=submitted.json()['id']);assert job
    # A transparent worker result double exercises publication/accounting without
    # calling any real language model during the reserved qualification window.
    text='Independent synthetic worker-result fixture.';worker._token(job['id'],text,job)
    with h.db() as conn:worker._finish(conn,job,{'text':text,'provenance':{'synthetic':True,'environment_profile':'independent-policy-test'}})
    pending=h.client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-trained-smollm','input':{'prompt':'Independent second quote must remain blocked after rights withdrawal.'},'parameters':{'max_output_tokens':8}})
    assert pending.status_code==201,pending.text
    return h,registry,lineage,a,b,asset,quote,key,job,pending.json()


def test_pending_source_withdrawal_masks_history_idempotent_retry_and_new_admission_before_file_consumer(linked):
    h,registry,lineage,release,unrelated,source,quote,key,job,pending=linked
    before=h.client.get('/v1/billing/credits').json();assert h.client.get('/v1/jobs/'+job['id']).json()['output_text']
    assert h.client.delete('/v1/assets/'+source['id']).status_code==200
    assert not lineage.is_withdrawn(release),'The test must prove the durable database boundary before file cleanup'
    with h.db() as conn:
        event=conn.execute('SELECT * FROM rights_withdrawals WHERE subject_id=%s',(source['id'],)).fetchone();assert event['state']=='pending'
        assert rights.withdrawn(conn,job['payload']) and not rights.withdrawn(conn,{**job['payload'],'release_id':unrelated})
    for path in ['/v1/jobs/'+job['id'],'/v1/jobs']:
        response=h.client.get(path);assert response.status_code==200,response.text
        value=response.json() if path.endswith(job['id']) else next(row for row in response.json()['items'] if row['id']==job['id'])
        assert value['result'] is None and value['output_text']=='' and value['error']['code']=='result_withdrawn'
    repeated=h.client.post('/v1/jobs',json={'quote_id':quote['id']},headers={'Idempotency-Key':key})
    assert repeated.status_code==202 and repeated.json()['id']==job['id'] and repeated.json()['result'] is None
    assert h.client.get('/v1/jobs/'+job['id']+'/events?follow=false').status_code==503
    fresh=h.client.post('/v1/quotes',json={'project_id':job['project_id'],'capability_id':'text-trained-smollm','input':{'prompt':'A withdrawn source cannot authorize fresh model work.'},'parameters':{'max_output_tokens':8}})
    assert fresh.status_code in {403,409,503},fresh.text
    rejected=h.client.post('/v1/jobs',json={'quote_id':pending['id']},headers={'Idempotency-Key':'q26-after-withdrawal'})
    assert rejected.status_code in {409,503},rejected.text
    assert h.client.get('/v1/billing/credits').json()==before
    assert rights.cleanup()>=1 and rights.cleanup()==0
    assert lineage.is_withdrawn(release) and release in registry.state()['retired']
    with pytest.raises(TrainingError):registry.read(release)
    with h.db() as conn:assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1


def test_deleted_account_dependency_is_blocked_even_before_registry_retry(linked):
    h,registry,lineage,release,_,source,quote,key,job,pending=linked
    assert h.client.delete('/v1/account').status_code==200
    with h.db() as conn:
        assert conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account' AND subject_id=%s",(h.user_id,)).fetchone()
        assert rights.withdrawn(conn,job['payload'])
    assert not lineage.is_withdrawn(release)
    assert rights.cleanup()>=1 and lineage.is_withdrawn(release)
    assert release in registry.state()['retired']


def test_admission_rechecks_withdrawal_of_the_accepted_release_after_catalog_promotion(linked):
    h,registry,lineage,release,current,source,quote,key,job,pending=linked
    registry.rollout(current,100)
    assert registry.resolve(h.workspace_id)['release_id']==current and pending['release_id']==release
    before=h.client.get('/v1/billing/credits').json()
    assert h.client.delete('/v1/assets/'+source['id']).status_code==200
    response=h.client.post('/v1/jobs',json={'quote_id':pending['id']},headers={'Idempotency-Key':'q26-retired-old-release-after-promotion'})
    assert response.status_code in {409,503},response.text
    assert h.client.get('/v1/billing/credits').json()==before


def test_registry_failure_keeps_tombstone_and_database_retry_without_exposing_exception_text(linked,monkeypatch):
    from ml.pretrained_registry import Registry
    h,registry,lineage,release,_,source,quote,key,job,pending=linked
    assert h.client.delete('/v1/assets/'+source['id']).status_code==200
    original=Registry.retire_dataset
    def unavailable(*args,**kwargs):raise RuntimeError('Synthetic private failure detail must not enter persistent diagnostics')
    monkeypatch.setattr(Registry,'retire_dataset',unavailable)
    with pytest.raises(RuntimeError):rights.cleanup()
    with h.db() as conn:
        row=conn.execute('SELECT * FROM rights_withdrawals WHERE subject_id=%s',(source['id'],)).fetchone()
        assert row['state']=='pending' and row['attempts']==1 and row['last_error_class']=='RuntimeError'
        assert 'private failure detail' not in str(row)
        assert rights.withdrawn(conn,job['payload'])
    monkeypatch.setattr(Registry,'retire_dataset',original)
    assert rights.cleanup()>=1 and rights.cleanup()==0
    assert lineage.is_withdrawn(release)


@pytest.mark.parametrize('change',[{'training_consent':False},{'region':'different-region'},{'retain_until':'2000-01-01T00:00:00Z'},{'sample_sha256':['0'*64]}])
def test_private_provenance_cannot_drop_consent_change_region_expire_or_rebind_samples(tmp_path,change):
    store=LineageStore(tmp_path/'lineage');manifest,objects,_=private_dataset(store)
    changed=copy.deepcopy(objects);changed[0].update(change)
    with pytest.raises(LineageError):store.register_dataset(manifest,changed)


@pytest.mark.parametrize('payload',[adapter(float('nan')),adapter(duplicate=True),adapter()+b'unclaimed-trailing-bytes',b'\x80\x04untrusted-pickle'])
def test_private_adapter_scanner_rejects_nonfinite_duplicate_unclaimed_and_executable_formats(payload):
    with pytest.raises(LineageError):scan_safetensors(payload,rank=2,targets=[TARGET])


def test_private_adapter_remains_encrypted_namespace_bound_and_unservable_after_explicit_promotion(tmp_path,monkeypatch):
    store=LineageStore(tmp_path/'lineage');manifest,objects,dataset=private_dataset(store)
    raw=adapter();path=tmp_path/'adapter.safetensors';path.write_bytes(raw)
    metadata={'schema_version':'1.0.0','workspace_namespace':manifest['workspace_namespace'],'dataset_digest':dataset,'model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,'license':'CC0-1.0','rights_evidence':'qa-original-rights','rank':2,'targets':[TARGET],'adapter_sha256':hashlib.sha256(raw).hexdigest()}
    saved=store.quarantine_adapter(manifest['workspace_namespace'],path,metadata);assert saved['state']=='quarantined'
    assert store.quarantine_adapter(manifest['workspace_namespace'],path,metadata)==saved
    encrypted=list((store.root/'private').rglob('adapter.encrypted'));assert len(encrypted)==1 and raw not in encrypted[0].read_bytes()
    assert not list((store.root/'private').rglob('*.safetensors'))
    with pytest.raises(LineageError):store.promote_private(saved['import_id'],manifest['workspace_namespace'],approved=True)
    monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_PROMOTION','1')
    with pytest.raises(LineageError):store.promote_private(saved['import_id'],'foreign-namespace',approved=True)
    release=store.promote_private(saved['import_id'],manifest['workspace_namespace'],approved=True)
    assert release['serve_enabled'] is release['runtime_qualified'] is release['production_eligible'] is False
    store.withdraw_account('qa-private-author',event_id='qa-account-withdrawal')
    assert store.is_withdrawn(release['release_id'])
    with pytest.raises(LineageError):store.promote_private(saved['import_id'],manifest['workspace_namespace'],approved=True)
    with pytest.raises(LineageError):store.register_dataset(manifest,objects)
