"""Independent resource admission races; all jobs stay in an isolated schema.

No model inference occurs. One image test injects *availability only* to exercise
GPU planning reservations without depending on or dispatching a model cell.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier,Event
from contextlib import contextmanager
from uuid import uuid4
import time
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
import pytest


def quote(h,**kwargs):
    response=h.quote(parameters={'max_output_tokens':64},**kwargs)
    assert response.status_code==201,response.text
    return response.json()

def submit(h,q,key=None,headers=None):
    return h.client.post('/v1/jobs',json={'quote_id':q['id']},headers={**(headers or {}),'Idempotency-Key':key or 'q29-'+uuid4().hex})

def accepted(h,q=None):
    q=q or quote(h);response=submit(h,q);assert response.status_code==202,response.text
    return q,response.json()

def set_limits(h,pool='cpu-interactive',**values):
    assert set(values)<=set('max_admitted_jobs max_capability_jobs max_admitted_tokens max_running_jobs max_running_tokens max_admitted_gpu_millis'.split())
    with h.db() as c:
        for key,value in values.items():
            c.execute(sql.SQL('UPDATE resource_pools SET {}=%s WHERE id=%s').format(sql.Identifier(key)),(value,pool))

def capacity(h,job):
    with h.db() as c:return c.execute('SELECT * FROM job_capacity WHERE job_id=%s',(job['id'],)).fetchone()

def credits(h,headers=None):
    response=h.client.get('/v1/billing/credits',headers=headers);assert response.status_code==200,response.text
    return response.json()

def overloaded(response,constraint):
    assert response.status_code==429,response.text
    assert response.headers.get('retry-after')=='2'
    value=response.json()['error'];assert value['code']=='overloaded'
    assert value['details']['constraint']==constraint and value['details']['retry_after_seconds']==2


def test_quote_is_free_and_admission_reserves_full_context_not_prompt_bytes(isolated):
    h=isolated;before=credits(h);q=quote(h)
    with h.db() as c:assert c.execute('SELECT count(*) n FROM job_capacity').fetchone()['n']==0
    assert credits(h)==before
    _,job=accepted(h,q);row=capacity(h,job)
    assert row['context_tokens']==q['limits']['max_input_tokens']+64
    assert row['work_units']==row['context_tokens'] and row['estimated_gpu_millis']==0
    assert row['pool_id']=='cpu-interactive' and row['capability_id']=='text-standard' and row['policy_version']
    assert credits(h)['held_credits']==q['max_credits']


@pytest.mark.parametrize('constraint,field',[('pool_jobs','max_admitted_jobs'),('capability_jobs','max_capability_jobs'),('context_tokens','max_admitted_tokens'),('single_context_tokens','max_running_tokens')])
def test_capacity_denial_has_retry_guidance_and_no_financial_or_idempotency_write(isolated,constraint,field):
    h=isolated;q,job=accepted(h);row=capacity(h,job)
    limit=1 if field.endswith('jobs') else row['context_tokens'] if field=='max_admitted_tokens' else row['context_tokens']-1
    set_limits(h,**{field:limit});before=credits(h);next_quote=quote(h);key='q29-denied-'+uuid4().hex
    denied=submit(h,next_quote,key);overloaded(denied,constraint)
    assert credits(h)==before
    with h.db() as c:
        assert c.execute('SELECT count(*) n FROM jobs').fetchone()['n']==1
        assert c.execute('SELECT count(*) n FROM job_capacity').fetchone()['n']==1
        assert c.execute('SELECT count(*) n FROM jobs WHERE idempotency_key=%s',(key,)).fetchone()['n']==0


def test_same_key_replay_survives_a_full_pool_and_terminal_releases_once(isolated):
    h=isolated;q=quote(h);key='q29-replay-'+uuid4().hex
    first=submit(h,q,key);assert first.status_code==202,first.text
    set_limits(h,max_admitted_jobs=1);before=credits(h)
    again=submit(h,q,key);assert again.status_code==202 and again.json()['id']==first.json()['id']
    assert credits(h)==before
    ident=first.json()['id'];assert h.client.post('/v1/jobs/'+ident+'/cancel').status_code==200
    released=capacity(h,first.json())['released_at'];assert released is not None
    assert h.client.post('/v1/jobs/'+ident+'/cancel').status_code==200
    assert capacity(h,first.json())['released_at']==released
    assert credits(h)['held_credits']==0
    accepted(h)


def test_shared_pool_cross_workspace_race_has_one_winner_then_loser_reuses_quote_and_key(isolated):
    h=isolated;_,other,headers=h.new_actor();suffix=uuid4().hex
    with h.db() as c:
        lot='q29_lot_'+suffix;journal='q29_journal_'+suffix
        c.execute("INSERT INTO credit_lots(id,workspace_id,source,available,origin) VALUES(%s,%s,'allowance',1000,%s)",(lot,other,'q29:'+suffix))
        c.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES(%s,%s,%s,'grant')",(journal,other,'q29:'+suffix))
        c.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES(%s,%s,'available',1000),(%s,%s,'issuance',-1000)",(journal,lot,journal,lot))
    project=h.client.post('/v1/projects',headers=headers,json={'name':'Q29 other synthetic owner'}).json()
    response=h.client.post('/v1/quotes',headers=headers,json={'project_id':project['id'],'capability_id':'text-standard','input':{'prompt':'Other independent synthetic owner.'},'parameters':{'max_output_tokens':64}})
    assert response.status_code==201,response.text
    qs=[quote(h),response.json()];actors=[None,headers];keys=['q29-race-'+uuid4().hex for _ in qs]
    before=[credits(h,a) for a in actors];set_limits(h,max_admitted_jobs=1);barrier=Barrier(2)
    def attempt(index):barrier.wait(timeout=5);return submit(h,qs[index],keys[index],actors[index])
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,range(2)))
    assert sorted(r.status_code for r in results)==[202,429],[r.text for r in results]
    winner=next(i for i,r in enumerate(results) if r.status_code==202);loser=1-winner
    overloaded(results[loser],'pool_jobs');assert credits(h,actors[loser])==before[loser]
    with h.db() as c:assert c.execute('SELECT count(*) n FROM job_capacity WHERE released_at IS NULL').fetchone()['n']==1
    assert h.client.post('/v1/jobs/'+results[winner].json()['id']+'/cancel',headers=actors[winner]).status_code==200
    retried=submit(h,qs[loser],keys[loser],actors[loser]);assert retried.status_code==202,retried.text


def test_gpu_millis_are_separate_planning_units_and_do_not_charge_or_dispatch(isolated,monkeypatch):
    from services.workers.image import registry
    h=isolated;model=registry.MODELS['image-flux-klein']
    # A complete, internally consistent readiness double. No health request,
    # inference or fake output is used as model qualification evidence.
    monkeypatch.setattr(registry,'runtime_status',lambda:{'ready':True,'model_id':model['model_id'],'release_id':model['release_id'],'upstream_revision':model['revision'],'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'1'*64})
    def image():
        response=h.quote(capability='image-flux-klein',parameters={'width':256,'height':256,'seed':7})
        assert response.status_code==201,response.text
        return response.json()
    q,job=accepted(h,image());row=capacity(h,job)
    assert row['pool_id']=='gpu-image' and row['context_tokens']==0 and row['estimated_gpu_millis']==120000
    assert row['work_units']==120000 and row['released_at'] is None
    set_limits(h,pool='gpu-image',max_admitted_gpu_millis=120000);before=credits(h)
    overloaded(submit(h,image()),'estimated_gpu_millis');assert credits(h)==before
    with h.db() as c:
        assert c.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0
        assert c.execute('SELECT count(*) n FROM assets').fetchone()['n']==0
        assert c.execute('SELECT state FROM jobs WHERE id=%s',(job['id'],)).fetchone()['state']=='queued'


def test_live_lease_budget_and_virtual_finish_stop_a_new_worker_from_jumping_the_head(isolated):
    from services.api import worker
    h=isolated;q,first=accepted(h);_,second=accepted(h);set_limits(h,max_running_jobs=1)
    # Two fixture lanes share one resource pool, matching the cross-lane
    # scheduler invariant without dispatching a model or changing route pins.
    with h.db() as c:
        c.execute("UPDATE outbox SET task_queue='qa-shared-lane' WHERE job_id=%s",(first['id'],))
        c.execute("UPDATE job_capacity SET task_queue='qa-shared-lane' WHERE job_id=%s",(first['id'],))
    assert worker.claim(queue='interactive',job_id=second['id']) is None
    one=worker.claim(queue='qa-shared-lane',job_id=first['id']);assert one['id']==first['id']
    assert worker.claim(queue='interactive',job_id=second['id']) is None
    assert h.client.post('/v1/jobs/'+first['id']+'/cancel').status_code==200
    with h.db() as c:
        # A running cancel requests interruption; make the stopped attempt's
        # canonical acknowledgement explicit, without executing any worker code.
        from services.api import jobs
        jobs.terminal(c,h.workspace_id,first['id'],'cancelled')
    two=worker.claim(queue='interactive',job_id=second['id']);assert two['id']==second['id']
    assert capacity(h,first)['released_at'] is not None


@pytest.mark.parametrize('kind',['legacy-writer','held-review'])
def test_legacy_and_held_jobs_cannot_disappear_from_operational_reservations(isolated,kind):
    h=isolated;_,job=accepted(h);set_limits(h,max_admitted_jobs=1)
    with h.db() as c:
        if kind=='legacy-writer':c.execute('DELETE FROM job_capacity WHERE job_id=%s',(job['id'],))
        else:
            c.execute("UPDATE jobs SET state='validating' WHERE id=%s",(job['id'],))
            c.execute('UPDATE outbox SET done=true WHERE job_id=%s',(job['id'],))
    before=credits(h);overloaded(submit(h,quote(h)),'pool_jobs');assert credits(h)==before
    assert h.client.post('/v1/jobs/'+job['id']+'/cancel').status_code==200
    accepted(h)


def test_unknown_gpu_profile_cannot_fall_back_to_a_cpu_pool():
    from fastapi import HTTPException
    from services.api.capacity import requirements
    with pytest.raises(HTTPException) as error:
        requirements({'capability_id':'future-gpu','mode':'text','route':'new-gpu-engine','environment_profile':'gpu-staging','limits':{}})
    assert error.value.status_code==503 and error.value.detail['code']=='capacity_unavailable'


def test_continuously_backlogged_free_tenant_gets_bounded_service_at_four_to_one_weight(isolated):
    from services.api import jobs,worker
    h=isolated;_,other,headers=h.new_actor();suffix=uuid4().hex
    with h.db() as c:
        c.execute("UPDATE workspaces SET plan='pro' WHERE id=%s",(h.workspace_id,))
        c.execute("UPDATE workspaces SET plan='free' WHERE id=%s",(other,))
        lot='q29_fair_lot_'+suffix;journal='q29_fair_journal_'+suffix
        c.execute("INSERT INTO credit_lots(id,workspace_id,source,available,origin) VALUES(%s,%s,'allowance',1000,%s)",(lot,other,'q29:'+suffix))
        c.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES(%s,%s,%s,'grant')",(journal,other,'q29:'+suffix))
        c.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES(%s,%s,'available',1000),(%s,%s,'issuance',-1000)",(journal,lot,journal,lot))
    project=h.client.post('/v1/projects',headers=headers,json={'name':'Independent backlogged Free'}).json()
    def enqueue_free():
        response=h.client.post('/v1/quotes',headers=headers,json={'project_id':project['id'],'capability_id':'text-standard','input':{'prompt':'Independent fair scheduling fixture.'},'parameters':{'max_output_tokens':64}})
        assert response.status_code==201,response.text
        response=submit(h,response.json(),headers=headers);assert response.status_code==202,response.text
    accepted(h);enqueue_free();set_limits(h,max_running_jobs=1);order=[]
    for _ in range(25):
        claimed=worker.claim(queue='interactive');assert claimed is not None
        who='pro' if claimed['workspace_id']==h.workspace_id else 'free';order.append(who)
        with h.db() as c:jobs.terminal(c,claimed['workspace_id'],claimed['id'],'cancelled')
        accepted(h) if who=='pro' else enqueue_free()
    assert order.count('pro') in {20,21} and order.count('free') in {4,5},order
    positions=[i for i,value in enumerate(order) if value=='free']
    assert positions[0]<=4 and all(b-a<=6 for a,b in zip(positions,positions[1:])),order
    assert credits(h)['held_credits']==credits(h,headers)['held_credits']==20


def test_public_stop_and_stream_emission_share_workspace_before_job_lock_order(isolated,monkeypatch):
    from services.api import jobs,worker
    h=isolated;_,public=accepted(h);job=worker.claim(queue='interactive',job_id=public['id'])
    prefix='Independent synchronized partial text.'
    assert worker._token(job['id'],prefix,job)
    stopped_at_workspace=Event();allow_stop=Event();original=jobs.get_job
    tag='qa_stop_stream_'+uuid4().hex
    def before_job_lock(conn,workspace,ident,lock=False):
        if ident==job['id'] and lock:
            stopped_at_workspace.set()
            assert allow_stop.wait(timeout=5),'Stop never resumed after its workspace lock'
        return original(conn,workspace,ident,lock)
    @contextmanager
    def token_transaction():
        with psycopg.connect(h.dsn,application_name=tag,row_factory=dict_row) as conn:yield conn
    monkeypatch.setattr(jobs,'get_job',before_job_lock)
    monkeypatch.setattr(worker,'transaction',token_transaction)
    with ThreadPoolExecutor(max_workers=2) as pool:
        stop=pool.submit(h.client.post,'/v1/jobs/'+job['id']+'/stop')
        assert stopped_at_workspace.wait(timeout=5)
        token=pool.submit(worker._token,job['id'],' forbidden late fragment',job)
        blocked=False;deadline=time.monotonic()+3
        try:
            with h.db() as conn:
                while time.monotonic()<deadline:
                    conn.execute('SELECT pg_stat_clear_snapshot()')
                    row=conn.execute('SELECT wait_event_type FROM pg_stat_activity WHERE application_name=%s',(tag,)).fetchone()
                    if row and row['wait_event_type']=='Lock':blocked=True;break
                    time.sleep(.005)
            assert blocked,'Could not synchronize the stream emitter at the held transaction lock'
        finally:allow_stop.set()
        response=stop.result(timeout=5);late=token.result(timeout=5)
    assert response.status_code==200,response.text
    assert response.json()['state']=='partial' and response.json()['output_text']==prefix
    assert late is False
    assert h.client.get('/v1/jobs/'+job['id']).json()['output_text']==prefix
