"""Real CPU job/accounting fences with explicit synthetic parent/native proofs.

These tests qualify no model, adapter, moderation service or generated video.
Native byte decoding is tested separately; mocked output is never claimed real.
"""
from copy import deepcopy
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
import hashlib
import pytest
from fastapi import HTTPException

from . import assets,config,db,billing,jobs,model_lab as lab,model_lab_production as production
from . import model_lab_production_jobs as bridge,safety,worker
from .test_operations import environment
from .test_model_lab_owned import owned_boundary
from services.workers.media.native import story_video_spec as spec


@pytest.fixture
def world(environment,monkeypatch,request):
    env=environment
    monkeypatch.setenv('TULSHE_GPU_PROFILE','two-a100')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1');monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local');monkeypatch.setenv('TULSHE_STORAGE_BACKEND','local')
    roles=[{'id':'synthetic-test-only','skill_sha256':'a'*64}]
    monkeypatch.setattr(lab,'role_manifest',lambda **_:roles)
    monkeypatch.setattr(production,'authority',lambda conn,row:row)
    env['approval_live']=True
    monkeypatch.setattr(production,'authority_readonly',lambda conn,row:env['approval_live'])
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','synthetic-owned-production','policy-v1','scanner-v1',True))
    pair={'approved_pair_id':'synthetic-pair','campaign_id':'synthetic-campaign','head_epoch':1,
        'pair_digest':'b'*64,'dataset_digest':'c'*64,'adapter_sha256':'d'*64,'approval_digest':'e'*64,
        'prompt':'An original blue geometric object moves slowly to the left on a plain background.',
        'reference_asset_id':None,'reference_digest':None,
        'parameters':{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':42},
        'settings_digest':'f'*64,'command_digests':{'baseline':'1'*64,'candidate':'2'*64},
        'runtime':{'runtime_image_digest':'sha256:'+'3'*64,'executor_digest':'4'*64,'source_digest':'5'*64}}
    pair['prompt_digest']=hashlib.sha256(pair['prompt'].encode()).hexdigest()
    with db.transaction()as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role)VALUES('workspaceA','operator','editor')")
        billing.grant(conn,'workspaceA','allowance',3000,'synthetic-production-funding')
        session=__import__('services.api.identity',fromlist=['token_hash']).token_hash(env['sessions']['operator']['token'])
        stepup=conn.execute('SELECT expires_at FROM session_stepups WHERE token_hash=%s',(session,)).fetchone()['expires_at']
        options=getattr(request,'param',{})
        if isinstance(options,dict)and 'physical_device'in options:
            pair['runtime'].update(physical_device=options['physical_device'],gpu_uuid='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f')
        if isinstance(options,dict)and options.get('calibration_scope'):pair['budget_calibration_scope_digest']=options['calibration_scope']
        if isinstance(options,dict)and options.get('reference'):
            from PIL import Image
            conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('synthetic-production-project','workspaceA','Reference fixture')")
            path=env['tmp']/'original.png';Image.new('RGB',(64,64),(40,80,120)).save(path);raw=path.read_bytes()
            pair['reference_asset_id']='original-reference';pair['reference_digest']=hashlib.sha256(raw).hexdigest()
            source={'id':'original-reference','workspace_id':'workspaceA','project_id':'synthetic-production-project',
                'object_key':'workspaceA/original-reference','mime_type':'image/png','size_bytes':len(raw),'checksum':pair['reference_digest'],'metadata':{}}
            _,key,meta=assets.persist_validated(source,path)
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at)VALUES(%s,%s,%s,'ready','original.png','image/png',%s,%s,%s,%s,now()+interval '1 day')",
                (source['id'],source['workspace_id'],source['project_id'],source['size_bytes'],source['checksum'],key,db.jsonb(meta)))
        admitted=db.now();cfg={'operation':'production_evaluation','runtime':deepcopy(pair['runtime']),'project_id':'synthetic-production-project','production':pair,
            'parameters':{'max_credits':options if type(options)is int else options.get('budget',2000),'max_storage_bytes':32*1024**2,'max_execution_seconds':3600},
            'agents':{'digest':db.digest(roles)},'authorization':{'admitted_at':admitted.isoformat(),
            'admitted_stepup_expires_at':stepup.isoformat(),'execution_expires_at':(admitted+timedelta(hours=1)).isoformat()}}
        row=conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,status,worker_id,lease_token,lease_until,operation)VALUES('synthetic-parent','workspaceA','owner','operator',%s,'synthetic-parent','synthetic-parent','sha',%s,%s,'running','synthetic-coordinator','synthetic-parent-lease',now()+interval '1 hour','production_evaluation')RETURNING *",
            (session,db.jsonb(cfg),db.digest(cfg))).fetchone()
    env['parent']=row;env['pair']=pair
    return env


def children(env):
    with db.transaction()as conn:return bridge.create_children(conn,env['parent'])


def claim_base(env):
    listing=children(env);job=worker.claim(job_id=listing['jobs']['baseline']['id'])
    assert job and job['_lease_token']
    return job


def metadata(env,job):
    ctx=job['payload']['model_lab_production_context'];pair=env['pair'];raw=b'Explicit synthetic owned test bytes'*100
    value={'canonical_job_id':job['id'],'pair_digest':pair['pair_digest'],'variant':ctx['variant'],
        'settings_digest':pair['settings_digest'],'prompt_digest':pair['prompt_digest'],'reference_digest':pair.get('reference_digest'),
        'adapter_sha256':pair['adapter_sha256']if ctx['variant']=='candidate'else None,
        'runtime_image_digest':pair['runtime']['runtime_image_digest'],'native_execution_verified':True,
        'executor_digest':pair['runtime']['executor_digest'],'prior_profile_restored':True,'native_receipt_sha256':'6'*64,
        'native_process_drained':True,'synthetic':False,'duration_ms':5000,'frame_count':120,'frame_rate':24,
        'codec':'h264+aac','decode_sandbox':{'full_decode':True},'command_digest':pair['command_digests'][ctx['variant']],
        'size_bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),**spec.geometry('video-ltx25',pair['parameters']),**bridge._device_metadata(pair)}
    return bridge.canonical_metadata(job,value)


def complete_native(env,job):
    with db.transaction()as conn:
        conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token)VALUES(%s,%s,%s,%s,%s)ON CONFLICT DO NOTHING',
            (job['id'],job['workspace_id'],job['payload']['route'],'a'*64,job['_lease_token']))
    bridge.native_state(job,'preparing');bridge.native_state(job,'running')
    bridge.native_state(job,'restoring');meta=metadata(env,job)
    bridge.native_state(job,'done',{'native_process_drained':True,'output_sha256':meta['sha256'],'native_receipt_sha256':'6'*64,'prior_profile_restored':True})
    return meta


def test_sequential_admission_reserves_real_hold_and_one_native_intent(world):
    env=world;first=children(env);assert set(first['jobs'])=={'baseline'}
    assert children(env)==first
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==1
        assert conn.execute('SELECT count(*)n FROM model_lab_native_actions').fetchone()['n']==1
        job=jobs.internal_job(conn,'workspaceA',first['jobs']['baseline']['id'])
        assert job['charge_state']=='reserved'and job['max_credits']==spec.PRICE_CREDITS
        assert conn.execute('SELECT pool_id FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()['pool_id']=='gpu-media'
        assert bridge.observe(conn,env['parent'])['state']=='pending'
    base=worker.claim(job_id=job['id']);meta=complete_native(env,base)
    env['monkeypatch'].setattr(bridge,'validate_file',lambda *args:None)
    from . import config
    path=worker.attempt_folder(base)/'video.mp4';path.parent.mkdir(parents=True);path.write_bytes(b'Explicit synthetic owned test bytes'*100)
    result={'provenance':{'environment_profile':'gpu-staging','synthetic':False,'engine':'native-story-video',
            **{k:base['payload'][k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}}}
    worker._publish(base,result,path,'video/mp4',meta)
    with db.transaction()as conn:
        conn.execute("UPDATE assets SET status='scanning'WHERE id=%s",(result['assets'][0]['asset_id'],))
    with pytest.raises(HTTPException):children(env)
    with db.transaction()as conn:
        conn.execute("UPDATE assets SET status='ready'WHERE id=%s",(result['assets'][0]['asset_id'],))
    second=children(env);assert set(second['jobs'])=={'baseline','candidate'}
    assert children(env)==second
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_native_actions').fetchone()['n']==2


def test_concurrent_coordinator_calls_do_not_duplicate_base(world):
    with ThreadPoolExecutor(max_workers=3)as pool:results=list(pool.map(lambda _:children(world),range(3)))
    assert len({r['jobs']['baseline']['id']for r in results})==1
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==1


@pytest.mark.parametrize('damage',['parent_cancel','parent_expiry','identity','membership','approval','route_pause'])
def test_parent_revocation_stops_child_and_publication(world,damage):
    job=claim_base(world)
    with db.transaction()as conn:
        if damage=='parent_cancel':conn.execute("UPDATE model_lab_experiments SET cancel_requested=true WHERE id='synthetic-parent'")
        if damage=='parent_expiry':conn.execute("UPDATE model_lab_experiments SET lease_until=now()-interval '1 second'WHERE id='synthetic-parent'")
        if damage=='identity':conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
        if damage=='membership':conn.execute("DELETE FROM memberships WHERE user_id='operator'")
        if damage=='route_pause':conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id)VALUES('capability','video-ltx25',true,true,'incident','operator')")
    if damage=='approval':world['approval_live']=False
    assert worker.cancelled(job['id'])is True
    with pytest.raises(HTTPException):bridge.guard(job)
    with pytest.raises(HTTPException),db.transaction()as conn:bridge.validate_publication(conn,job,metadata(world,job))


def test_parent_coordinator_recovery_keeps_original_child_context(world):
    job=claim_base(world)
    with db.transaction()as conn:conn.execute("UPDATE model_lab_experiments SET lease_token='new-parent-lease',worker_id='new-coordinator',lease_until=now()+interval '1 hour'WHERE id='synthetic-parent'")
    assert bridge.guard(job)
    context=bridge.native_context(job)['context'];assert context['parent_lease_token']=='synthetic-parent-lease'
    assert context['canonical_job_id']==job['id']


def test_worker_lease_and_exact_switch_scope(world):
    job=claim_base(world);ctx=job['payload']['model_lab_production_context']
    with db.transaction()as conn:
        conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token)VALUES(%s,%s,%s,%s,%s)',
            (job['id'],job['workspace_id'],job['payload']['route'],'a'*64,job['_lease_token']))
    bridge.native_state(job,'preparing')
    with db.transaction()as conn:assert bridge.validate_switch_scope(conn,job['id'],ctx['native_action_id'])
    with pytest.raises(ValueError),db.transaction()as conn:bridge.validate_switch_scope(conn,job['id'],'unrelated-action')
    with db.transaction()as conn:conn.execute("UPDATE outbox SET lease_token='replacement',lease_until=now()+interval '1 hour'WHERE job_id=%s",(job['id'],))
    with pytest.raises(worker.LeaseLost):bridge.guard(job)
    with pytest.raises(worker.LeaseLost):bridge.native_state(job,'running')
    with pytest.raises(ValueError),db.transaction()as conn:bridge.validate_switch_scope(conn,job['id'],ctx['native_action_id'])


@pytest.mark.parametrize('damage',['variant','adapter','command','decode','canonical_job','native_drain','geometry'])
def test_publication_needs_exact_completed_restored_native_proof(world,damage):
    job=claim_base(world);meta=complete_native(world,job)
    with db.transaction()as conn:assert bridge.validate_publication(conn,job,meta)==meta
    if damage=='variant':meta['variant']='candidate'
    if damage=='adapter':meta['adapter_sha256']='d'*64
    if damage=='command':meta['command_digest']='0'*64
    if damage=='decode':meta['decode_sandbox']['full_decode']=False
    if damage=='canonical_job':meta['canonical_job_id']='another-job'
    if damage=='native_drain':meta['native_process_drained']=False
    if damage=='geometry':meta['width']+=64
    with pytest.raises(HTTPException),db.transaction()as conn:bridge.validate_publication(conn,job,meta)


def test_unrestored_action_cannot_publish_and_failed_base_never_queues_candidate(world):
    job=claim_base(world);meta=metadata(world,job)
    with pytest.raises(HTTPException),db.transaction()as conn:bridge.validate_publication(conn,job,meta)
    with db.transaction()as conn:jobs.terminal(conn,'workspaceA',job['id'],'failed',error={'code':'synthetic-test-only'},expected_worker_lease=job['_lease_token'])
    assert set(children(world)['jobs'])=={'baseline'}
    with db.transaction()as conn:assert bridge.observe(conn,world['parent'])['state']=='failed'


def test_input_moderation_denial_rolls_back_all_admission_and_no_hold(world,monkeypatch):
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('block','synthetic-denial','policy-v1','scanner-v1',True))
    with pytest.raises(jobs.SafetyInputDenied):children(world)
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM model_lab_native_actions').fetchone()['n']==0


@pytest.mark.parametrize('world',[449],indirect=True)
def test_budget_failure_happens_before_admission(world):
    with pytest.raises(HTTPException)as error:children(world)
    assert error.value.detail['code']=='model_lab_production_budget'
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0


def test_queued_cancellation_refunds_and_cleanup_closes_only_never_dispatched(world):
    first=children(world)
    with db.transaction()as conn:
        conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,status='cancel_requested',cleanup_only=true WHERE id='synthetic-parent'")
        result=bridge.cancel_for_experiment(conn,'synthetic-parent')
        assert result['jobs']['baseline']['state']=='cancelled'
        assert result['jobs']['baseline']['released_credits']==spec.PRICE_CREDITS
        row=conn.execute("SELECT * FROM model_lab_experiments WHERE id='synthetic-parent'").fetchone()
        result=bridge.cleanup_children(conn,row);assert result['done']is True


def test_uncertain_attempt_keeps_hold_and_reclaims_only_its_original_job_for_cleanup(world,monkeypatch):
    import threading
    from services.workers.media.native import private_ltx_client
    job=claim_base(world);calls={'execute':0,'recover':0}
    def unknown(current,cancelled):
        calls['execute']+=1
        bridge.native_state(current,'preparing');bridge.native_state(current,'uncertain')
        raise private_ltx_client.NativeUncertain()
    monkeypatch.setattr(private_ltx_client,'execute_variant',unknown)
    worker._execute(job,threading.Event())
    with db.transaction()as conn:
        current=jobs.internal_job(conn,'workspaceA',job['id']);assert current['reconciling']and current['charge_state']=='reserved'
        conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second'WHERE job_id=%s",(job['id'],))
        conn.execute("UPDATE model_lab_experiments SET cancel_requested=true,status='cancel_requested',cleanup_only=true WHERE id='synthetic-parent'")
    replacement=worker.claim(job_id=job['id']);assert replacement and replacement['_lease_token']!=job['_lease_token']
    action=job['payload']['model_lab_production_context']['native_action_id']
    with db.transaction()as conn:assert bridge.validate_cleanup_scope(conn,job['id'],action)
    with pytest.raises(HTTPException),db.transaction()as conn:bridge.validate_switch_scope(conn,job['id'],action)
    def recover(current,cancelled):
        calls['recover']+=1;assert cancelled()
        bridge.native_state(current,'restoring');bridge.native_state(current,'done',{'native_process_drained':True,'failed':True,'prior_profile_restored':True})
        raise InterruptedError('Synthetic original attempt cancelled and restored')
    monkeypatch.setattr(private_ltx_client,'recover_variant',recover)
    worker._execute(replacement,threading.Event())
    with db.transaction()as conn:
        current=jobs.internal_job(conn,'workspaceA',job['id']);assert current['state']=='cancelled'and current['released_credits']==spec.PRICE_CREDITS
        assert conn.execute('SELECT count(*)n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT execution_state FROM model_lab_native_actions WHERE action_id=%s',(action,)).fetchone()['execution_state']=='done'
    assert calls=={'execute':1,'recover':1}


def test_cleanup_scope_cannot_authorize_unrelated_job_or_action(world):
    job=claim_base(world);ctx=job['payload']['model_lab_production_context']
    with pytest.raises(ValueError),db.transaction()as conn:bridge.validate_cleanup_scope(conn,job['id'],ctx['native_action_id'])
    with pytest.raises(ValueError),db.transaction()as conn:bridge.validate_cleanup_scope(conn,'not-a-job',ctx['native_action_id'])


@pytest.mark.parametrize('world',[{'reference':True}],indirect=True)
@pytest.mark.parametrize('damage',['deleted','expired','replaced_hash','changed_bytes','cross_workspace'])
def test_completed_reference_lineage_is_retained_and_revokes_on_original_change(world,damage):
    job=claim_base(world);meta=complete_native(world,job)
    world['monkeypatch'].setattr(bridge,'validate_file',lambda *args:None)
    path=worker.attempt_folder(job)/'video.mp4';path.parent.mkdir(parents=True);path.write_bytes(b'Explicit synthetic owned test bytes'*100)
    result={'provenance':{'environment_profile':'gpu-staging','synthetic':False,'engine':'native-story-video',
        **{k:job['payload'][k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}}}
    worker._publish(job,result,path,'video/mp4',meta)
    manifest=result['assets'][0]
    assert manifest['conditioning_refs']==job['payload']['conditioning_refs']
    assert manifest['source_assets']==[{'role':'reference',**{k:job['payload']['conditioning_refs']['reference'][k]
        for k in ('asset_id','workspace_id','project_id','sha256','mime_type','size_bytes')}}]
    with db.transaction()as conn:
        original=assets.get_asset(conn,'workspaceA','original-reference')
        assert original['metadata'].get('encryption')
        receipt=bridge.canonical_child_receipt(conn,job['id'],'workspaceA');assert receipt['output_sha256']==manifest['sha256']
        if damage=='deleted':
            victims=assets.tombstone(conn,'workspaceA','original-reference')
            assert manifest['asset_id']in {r['id']for r in victims}
        if damage=='expired':conn.execute("UPDATE assets SET expires_at=now()-interval '1 second'WHERE id='original-reference'")
        if damage=='replaced_hash':conn.execute("UPDATE assets SET checksum=%s WHERE id='original-reference'",('0'*64,))
        if damage=='cross_workspace':
            conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('foreign-reference-project','workspaceB','Foreign reference fixture')")
            conn.execute("UPDATE assets SET workspace_id='workspaceB',project_id='foreign-reference-project'WHERE id='original-reference'")
    if damage=='changed_bytes':assets.path_for(original).write_bytes(b'Replaced original encrypted reference bytes')
    with pytest.raises((HTTPException,ValueError)),db.transaction()as conn:
        bridge.canonical_child_receipt(conn,job['id'],'workspaceA')
    from . import model_lab_artifacts
    parent={**world['parent'],'config':{**world['parent']['config'],'evaluation':{'samples':[{'id':'production-pair-seed-42','seed':42}]}}}
    with db.transaction()as conn:
        assert model_lab_artifacts.public(parent,conn=conn)==[]
        with pytest.raises(HTTPException)as denied:model_lab_artifacts.read(parent,'baseline.mp4',conn=conn)
        assert denied.value.status_code==404


def test_native_cannot_rebind_server_source_lineage(world):
    job=claim_base(world)
    with pytest.raises(ValueError):bridge.canonical_metadata(job,{'source_assets':[{'asset_id':'foreign'}]})
    with pytest.raises(ValueError):bridge.canonical_metadata(job,{'conditioning_refs':{'reference':{'asset_id':'foreign'}}})


@pytest.mark.parametrize('world',[{'physical_device':0}],indirect=True)
def test_private_zero_uses_exact_canonical_device_pool_and_receipt(world):
    env=world;job=claim_base(env)
    assert job['payload']['resource_pool_id']=='gpu-image'
    assert job['payload']['model_lab_production_context']['physical_device']==0
    from services.workers.gpu_policy import physical_device
    assert physical_device(job['payload'])==0
    meta=complete_native(env,job)
    assert meta['physical_device']==0 and meta['physical_uuid']==env['pair']['runtime']['gpu_uuid']
    with db.transaction()as conn:
        action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(job['payload']['model_lab_production_context']['native_action_id'],)).fetchone()
        assert action['device']==0
        assert conn.execute('SELECT pool_id FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()['pool_id']=='gpu-image'
        assert bridge.validate_publication(conn,job,meta)==meta
        for field,value in [('physical_device',4),('physical_device',False),('physical_uuid','GPU-00000000-0000-0000-0000-000000000000')]:
            with pytest.raises(HTTPException):bridge.validate_publication(conn,job,{**meta,field:value})


@pytest.mark.parametrize('world',[{'physical_device':0}],indirect=True)
def test_private_zero_context_cannot_be_relabelled_to_four(world):
    job=claim_base(world)
    bad=deepcopy(job['payload']);bad['model_lab_production_context']['physical_device']=4
    with pytest.raises(HTTPException),db.transaction()as conn:bridge.validate_accepted(conn,bad)
    with db.transaction()as conn:
        conn.execute('UPDATE model_lab_native_actions SET device=4 WHERE action_id=%s',(job['payload']['model_lab_production_context']['native_action_id'],))
    with pytest.raises(HTTPException),db.transaction()as conn:bridge.validate_accepted(conn,job['payload'])


@pytest.mark.parametrize('world',[{'calibration_scope':'9'*64}],indirect=True)
def test_approved_engineering_media_freezes_preregistered_calibration_scope(world):
 listing=children(world)
 with db.transaction()as conn:
  job=jobs.internal_job(conn,'workspaceA',listing['jobs']['baseline']['id'])
  assert job['payload']['model_lab_campaign_budget_scope_digest']=='9'*64
  assert job['payload']['internal_purpose']=='model_lab_production'
  assert job['charge_state']=='reserved'
