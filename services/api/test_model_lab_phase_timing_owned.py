"""Nonce-owned PostgreSQL only; all native bytes/ACKs are labelled CPU fixtures.

Real SQL, holds, leases, terminal accounting, encrypted artifacts and immutable
proofs are exercised. No model, provider, GPU, human approval or science result
is produced by these tests.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import pytest
import psycopg

from . import db,crypto,worker,model_lab_phase_timing as timing,model_lab_production_jobs as media
from . import billing,capacity,jobs,model_lab as lab
from .test_operations import environment
from .test_model_lab_owned import owned_boundary
from .test_model_lab_production_jobs_owned import world,children,complete_native
from .test_model_lab_curriculum_owned import owned
from .test_model_lab_production_owned import approved,create as create_approved_pair


def activate(env,*,max_jobs=11,max_credits=630,wait=0):
    row=env['parent']
    data={'schema_version':timing.PROFILE_SCHEMA,'scope':timing._scope(row),
        'source_sha256':timing.source_digest(),'expires_at':(db.now()+timedelta(hours=1)).isoformat(),
        'max_jobs':max_jobs,'max_quoted_credits':max_credits,'max_phase_wall_seconds':3600,'cleanup_wait_seconds':wait}
    path=env['tmp']/'phase-profile.json';raw=json.dumps(data,sort_keys=True).encode();path.write_bytes(raw);path.chmod(0o600)
    env['monkeypatch'].setenv('TULSHE_MODEL_LAB_PHASE_PROFILE',str(path))
    env['monkeypatch'].setenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256',hashlib.sha256(raw).hexdigest())
    return data


def finish_checked(ticket,job_id):
    result=timing.finish(ticket,job_id,lambda:None)
    if result is None:
        record=read_phase(ticket)
        pytest.fail(str(timing._open(record,'phase',ticket.id)))
    return result


def execute_synthetic_media(env,job,*,leave_scratch=False):
    """Run the actual execute/finally handoff; only the model body is CPU fake."""
    env['monkeypatch'].setattr(media,'validate_file',lambda *_:None)
    def fake_body(current,lost):
        metadata=complete_native(env,current)
        path=worker.attempt_folder(current)/'video.mp4';path.parent.mkdir(parents=True);path.write_bytes(b'Explicit synthetic owned test bytes'*100)
        result={'provenance':{'environment_profile':'gpu-staging','synthetic':False,'engine':'native-story-video',
            **{k:current['payload'][k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}}}
        worker._publish(current,result,path,'video/mp4',metadata)
        if leave_scratch:worker.attempt_folder(current).mkdir(parents=True)
    env['monkeypatch'].setattr(worker,'_execute',fake_body)
    worker.execute(job)


def acknowledge_fixture_purge(job_id):
    # Explicit mock of external ACK, not an actual purge or producer claim.
    with db.transaction()as conn:
        conn.execute("UPDATE runtime_purges SET state='done',attempts=attempts+1,last_error_class=NULL,updated_at=clock_timestamp() WHERE job_id=%s",(job_id,))


def read_phase(ticket):
    with db.transaction()as conn:return conn.execute('SELECT * FROM model_lab_phase_intents WHERE id=%s',(ticket.id,)).fetchone()


def test_full_original_media_interval_and_worker_with_profile_unset(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);assert ticket
    base=children(env)['jobs']['baseline'];job=worker.claim(job_id=base['id'])
    # The worker authenticates the durable parent profile, not its own env file.
    path=str(env['tmp']/'phase-profile.json');pin=hashlib.sha256((env['tmp']/'phase-profile.json').read_bytes()).hexdigest()
    env['monkeypatch'].delenv('TULSHE_MODEL_LAB_PHASE_PROFILE');env['monkeypatch'].delenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256')
    execute_synthetic_media(env,job);acknowledge_fixture_purge(job['id'])
    env['monkeypatch'].setenv('TULSHE_MODEL_LAB_PHASE_PROFILE',path);env['monkeypatch'].setenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256',pin)
    receipt=finish_checked(ticket,job['id'])
    assert receipt and receipt['pipeline_wall_seconds']>0 and receipt['evidence']['runtime_purge_acknowledged']
    assert receipt['gpu_seconds']is None and not receipt['quality_qualified']and not receipt['release_qualified']
    with db.transaction()as conn:
        ack=conn.execute('SELECT * FROM model_lab_phase_worker_receipts WHERE job_id=%s',(job['id'],)).fetchone()
        assert ack['status']=='completed'
        assert conn.execute('SELECT count(*)n FROM execution_leases WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT * FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['lease_token']is None
        assert conn.execute('SELECT count(*)n FROM model_lab_phase_collections').fetchone()['n']==1
    assert timing.begin_media(env['parent'])is not None # candidate gets a distinct prospective interval


def test_runtime_cleanup_pending_is_permanently_unqualified_not_backfilled(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job)
    assert timing.finish(ticket,job['id'],lambda:None)is None
    phase=read_phase(ticket);assert phase['status']=='incomplete'
    before=phase['receipt_sha256'];acknowledge_fixture_purge(job['id'])
    assert timing.finish(ticket,job['id'],lambda:None)is None
    assert read_phase(ticket)['receipt_sha256']==before
    with db.transaction()as conn:assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='completed'


@pytest.mark.parametrize('profile_unset',[False,True])
def test_resumed_parent_cannot_skip_original_profiled_cleanup_with_empty_tickets(world,profile_unset):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job) # original parent vanishes before purge/final timer ACK
    if profile_unset:
        env['monkeypatch'].delenv('TULSHE_MODEL_LAB_PHASE_PROFILE');env['monkeypatch'].delenv('TULSHE_MODEL_LAB_PHASE_PROFILE_SHA256')
    # The lower-level admission producer has the same persisted fence, even
    # without the coordinator wrapper or its in-memory tickets.
    with pytest.raises(ValueError,match='PRIOR_VARIANT_STATUS_ONLY'):children(env)
    from services.model_lab.production_orchestrator import ProductionOrchestrator
    parent=ProductionOrchestrator(env['parent'],lambda:None,pause=lambda _:None)
    with pytest.raises(ValueError,match='PRIOR_VARIANT_STATUS_ONLY'):parent.observe()
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==1
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='completed'
        assert conn.execute('SELECT status FROM model_lab_phase_intents WHERE id=%s',(ticket.id,)).fetchone()['status']=='started'


def test_missing_local_scratch_cleanup_does_not_qualify(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job,leave_scratch=True);acknowledge_fixture_purge(job['id'])
    assert timing.finish(ticket,job['id'],lambda:None)is None
    with db.transaction()as conn:
        ack=conn.execute('SELECT * FROM model_lab_phase_worker_receipts WHERE job_id=%s',(job['id'],)).fetchone()
    assert ack['status']=='incomplete'
    assert timing._open(ack,'worker',job['id'])['reason']=='PHASE_WORKER_SCRATCH_REMAINS'


def test_existing_original_job_never_gets_retrospective_timer(world):
    env=world;children(env);activate(env)
    assert timing.begin_media(env['parent'])is None
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_phase_intents').fetchone()['n']==0


def test_once_identity_and_profile_counter_cannot_be_reset_or_extended(world):
    env=world;activate(env,max_jobs=1,max_credits=225);first=timing.begin_media(env['parent']);assert first
    assert timing.begin_media(env['parent'])is None
    with db.transaction()as conn:
        collection=conn.execute('SELECT * FROM model_lab_phase_collections').fetchone()
        assert collection['reserved_jobs']==1 and collection['reserved_credits']==225
    # An independently scoped second unit cannot exceed the declared allowance.
    assert timing.begin_agent(env['parent'],'master-plan','master',0,'a'*64)is None
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM model_lab_phase_intents').fetchone()['n']==1
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute('UPDATE model_lab_phase_collections SET reserved_jobs=0')


def test_schema_preserves_intent_job_and_terminal_immutability(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent'])
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute("UPDATE model_lab_phase_intents SET intent='{}'::jsonb WHERE id=%s",(ticket.id,))
    timing.incomplete(ticket)
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute("UPDATE model_lab_phase_intents SET status='started',receipt=NULL,receipt_sha256=NULL WHERE id=%s",(ticket.id,))
    with pytest.raises(psycopg.Error),db.transaction()as conn:
        conn.execute('DELETE FROM model_lab_phase_intents WHERE id=%s',(ticket.id,))


def test_budget_phase_needs_actual_accepted_scope_and_current_canonical_bytes(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job);acknowledge_fixture_purge(job['id']);assert finish_checked(ticket,job['id'])
    with pytest.raises(ValueError,match='ACCEPTED_CALIBRATION_SCOPE'),db.transaction()as conn:
        timing.resolve(conn,job['id'],phase='media',scope_digest='f'*64)


@pytest.mark.parametrize('world',[{'calibration_scope':'a'*64}],indirect=True)
def test_real_phase_reference_resolves_and_rejects_other_role_or_campaign(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job);acknowledge_fixture_purge(job['id']);receipt=finish_checked(ticket,job['id']);assert receipt
    with db.transaction()as conn:
        result=timing.resolve(conn,job['id'],phase='media',scope_digest='a'*64,campaign_id='synthetic-campaign',head_epoch=1)
    assert result['value']==receipt['pipeline_wall_seconds']and result['context']['experiment_id']==env['parent']['id']
    with pytest.raises(ValueError,match='RECEIPT_REQUIRED'),db.transaction()as conn:
        timing.resolve(conn,job['id'],phase='agent',scope_digest='a'*64)
    with pytest.raises(ValueError,match='CAMPAIGN_CHANGED'),db.transaction()as conn:
        timing.resolve(conn,job['id'],phase='media',scope_digest='a'*64,campaign_id='other')
    with db.transaction()as conn:
        # Retrieve the actual original asset without fabricating a replacement.
        jobrow=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
        asset=conn.execute('SELECT * FROM assets WHERE id=%s',(jobrow['result']['assets'][0]['asset_id'],)).fetchone()
    from .assets import path_for
    path_for(asset).write_bytes(b'tampered encrypted fixture bytes')
    with pytest.raises((ValueError,crypto.EncryptionError)),db.transaction()as conn:
        timing.resolve(conn,job['id'],phase='media',scope_digest='a'*64)


def synthetic_agent(env,slot='master-plan'):
    """Actual ledger/lease plumbing with explicit synthetic CPU model output."""
    row=env['parent'];role='master';quote=db.uid('phasequote');ident=db.uid('phasejob')
    # No actual SGLang/provider profile is mounted into an owned CPU fixture.
    env['monkeypatch'].setattr(jobs,'public_text_profile',lambda _:None)
    context={'experiment_id':row['id'],'slot':slot,'role':role,'round':0,'config_sha256':row['config_sha256']}
    payload={'internal_purpose':'model_lab','model_lab_context':context,'capability_id':'text-qwen38-27b-64k-bf16',
        'mode':'text','route':'native-sglang-text-64k-bf16','environment_profile':'gpu-staging-64k-bf16',
        'parameters':{'max_output_tokens':512},'limits':{'max_input_tokens':512,'max_output_tokens':512},
        'input':{'prompt':'Explicit CPU-only synthetic agent fixture','asset_ids':[]},'retention_days':1,
        'model_id':'synthetic-text-model','release_id':'synthetic-release','price_version':'synthetic-price',
        'input_digest':'a'*64,'model_lab_campaign_budget_scope_digest':'b'*64}
    with db.transaction()as conn:
        lab.agent_call_intent(conn,row,slot,role,0,'a'*64)
        conn.execute("INSERT INTO projects(id,workspace_id,name)VALUES('phase-agent','workspaceA','Explicit synthetic phase agent')ON CONFLICT DO NOTHING")
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)VALUES(%s,'workspaceA','operator','phase-agent',%s,now()+interval '1 hour')",(quote,db.jsonb(payload)))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits)VALUES(%s,'workspaceA','operator','phase-agent',%s,%s,'sha',%s,'queued','reserved',20)",(ident,quote,ident,db.jsonb(payload)))
        billing.reserve(conn,'workspaceA',ident,20)
        conn.execute("INSERT INTO outbox(job_id,task_queue)VALUES(%s,'research')",(ident,))
        req=capacity.requirements(payload);policy=conn.execute('SELECT * FROM resource_pools WHERE id=%s',(req['pool_id'],)).fetchone()
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        capacity.reserve(conn,ident,workspace,req,policy)
        lab.agent_call_bind(conn,row,slot,quote,ident,20)
    job=worker.claim(job_id=ident);assert job
    decision={'role':role,'summary':'Explicit synthetic CPU decision','verdict':'accept','feedback':[],'next_task':'complete'}
    def fake_body(current,lost):
        with db.transaction()as conn:
            conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token)VALUES(%s,%s,%s,%s,%s)',(ident,'workspaceA',payload['route'],'a'*64,current['_lease_token']))
            conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s',(json.dumps(decision),ident))
            jobs.terminal(conn,'workspaceA',ident,'completed',charged=20,result={'synthetic_cpu_fixture':True},expected_worker_lease=current['_lease_token'])
    env['monkeypatch'].setattr(worker,'_execute',fake_body);worker.execute(job)
    lab.record_task(row,role,'completed',decision['summary'],evidence={'canonical_job_id':ident,'decision_sha256':db.digest(decision)},round=0)
    return job,decision


def agent_parent(env):
    # The shared fixture deliberately has no real agent-policy producer. Use a
    # separately inserted immutable parent with an explicit CPU-fixture policy.
    original=env['parent'];config=deepcopy(original['config']);config['policy']={'agent_call_limit':9}
    with db.transaction()as conn:
        env['parent']=conn.execute("INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,status,worker_id,lease_token,lease_until,operation)SELECT 'synthetic-agent-parent',workspace_id,owner_id,operator_id,session_hash,'synthetic-agent-parent','synthetic-agent-parent',request_hash,%s,%s,status,worker_id,lease_token,lease_until,operation FROM model_lab_experiments WHERE id=%s RETURNING *",(db.jsonb(config),db.digest(config),original['id'])).fetchone()
    return env


def test_agent_phase_has_real_context_and_decision_commit_not_fake_media_coordinates(world):
    env=agent_parent(world)
    activate(env);ticket=timing.begin_agent(env['parent'],'master-plan','master',0,'a'*64);assert ticket
    job,decision=synthetic_agent(env)
    result=finish_checked(ticket,job['id']);assert result
    assert result['evidence']['decision_sha256']==db.digest(decision)
    assert result['evidence']['planning_lane_cleanup_included']is False
    with db.transaction()as conn:
        resolved=timing.resolve(conn,job['id'],phase='agent',scope_digest='b'*64,campaign_id='synthetic-campaign',head_epoch=1)
    assert resolved['context']['experiment_id']=='synthetic-agent-parent'
    assert 'sample_id'not in resolved and 'variant'not in resolved
    assert timing.begin_agent(env['parent'],'master-plan','master',0,'a'*64)is None


def test_expired_but_not_yet_erased_agent_cannot_qualify_budget(world):
    env=agent_parent(world);activate(env);ticket=timing.begin_agent(env['parent'],'master-plan','master',0,'a'*64)
    job,_=synthetic_agent(env);assert finish_checked(ticket,job['id'])
    from . import retention
    future=db.now()+timedelta(days=3)
    env['monkeypatch'].setattr(retention,'now',lambda:future)
    with db.transaction()as conn:
        current=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
        assert current['output_text']and current['result']is not None # expiry precedes erasure
    with pytest.raises(ValueError,match='CONTENT_EXPIRED'),db.transaction()as conn:
        timing.resolve(conn,job['id'],phase='agent',scope_digest='b'*64)


@pytest.mark.parametrize('world',[{'calibration_scope':'a'*64}],indirect=True)
def test_normal_content_erasure_preserves_metadata_but_invalidates_calibration(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job);acknowledge_fixture_purge(job['id']);assert finish_checked(ticket,job['id'])
    before=read_phase(ticket)['receipt_sha256']
    with db.transaction()as conn:conn.execute("UPDATE projects SET archived=true WHERE id=%s",(job['project_id'],))
    from . import retention
    retention.cleanup()
    with db.transaction()as conn:
        current=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
        assert current['state']=='completed'and current['result']is None and current['payload']['content_removed']
        assert conn.execute('SELECT count(*)n FROM execution_leases WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
    assert read_phase(ticket)['receipt_sha256']==before
    with pytest.raises((ValueError,KeyError)),db.transaction()as conn:
        timing.resolve(conn,job['id'],phase='media',scope_digest='a'*64)


@pytest.mark.parametrize('damage',['workspace','route','attempts','timestamp','last_error'])
def test_real_purge_ack_lineage_must_match_original_job_and_interval(world,damage):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job);acknowledge_fixture_purge(job['id'])
    changes={'workspace':"workspace_id='workspaceB'",'route':"route='synthetic-wrong-route'",'attempts':'attempts=0',
        'timestamp':"updated_at='2000-01-01T00:00:00Z'",'last_error':"last_error_class='SyntheticUnacknowledged'"}
    with db.transaction()as conn:conn.execute('UPDATE runtime_purges SET '+changes[damage]+' WHERE job_id=%s',(job['id'],))
    assert timing.finish(ticket,job['id'],lambda:None)is None
    record=read_phase(ticket)
    assert timing._open(record,'phase',ticket.id)['reason']=='PHASE_RUNTIME_PURGE_ACK_LINEAGE_CHANGED'
    with db.transaction()as conn:assert conn.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='completed'


def test_public_projection_reads_current_metadata_and_never_asset_bytes(world):
    env=world;activate(env);ticket=timing.begin_media(env['parent']);job=worker.claim(job_id=children(env)['jobs']['baseline']['id'])
    execute_synthetic_media(env,job);acknowledge_fixture_purge(job['id']);assert finish_checked(ticket,job['id'])
    env['monkeypatch'].setattr(timing,'_verify_retained_output',lambda *_:pytest.fail('Public projection cannot read asset bytes'))
    with db.transaction()as conn:
        summary=timing.public_summary(conn,env['parent'])
    assert len(summary['records'])==1 and summary['records'][0]['status']=='measured'
    assert summary['records'][0]['role']is None and summary['records'][0]['variant']=='baseline'
    assert summary['records'][0]['wall_seconds']>0 and not summary['records'][0]['budget_qualified']
    assert 'source_sha256'not in json.dumps(summary)and 'lease'not in json.dumps(summary)


def test_authenticated_http_experiment_get_exposes_unrecorded_collection_without_creating_work(approved):
    env=approved['env'];created=create_approved_pair(approved);assert created.status_code==201,created.text
    ident=created.json()['id']
    response=env['client'].get('/v1/model-lab/experiments/'+ident,headers=env['headers']('operator'))
    assert response.status_code==200,response.text
    summary=response.json()['phase_timings']
    assert summary['schema_version']=='tulshe-model-lab-phase-summary-v1'and summary['status']=='unrecorded'
    assert summary['records']==[]and not summary['quality_qualified']and not summary['gpu_busy_measured']
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM model_lab_phase_intents').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
