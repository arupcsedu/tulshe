"""Actual PostgreSQL races for capacity, leases and fair shared-resource work."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading
import pytest
from fastapi import HTTPException
from . import capacity,config,jobs,safety,worker
from .billing import grant
from .db import transaction,uid,now,jsonb
from .test_publication_safety import actor

@pytest.fixture
def pool(actor,monkeypatch):
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','synthetic-capacity-v1','synthetic-scanner-v1',True))
    return actor

def account(plan='creator',credits=10000):
    user={'user_id':uid('capacity_user')};wid=uid('capacity_workspace');project=uid('capacity_project')
    with transaction() as conn:
        conn.execute("INSERT INTO users(id,email,name) VALUES(%s,%s,'Synthetic capacity test')",(user['user_id'],user['user_id']+'@example.test'))
        conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Synthetic capacity test',%s)",(wid,plan))
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(wid,user['user_id']))
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,'Synthetic capacity test')",(project,wid))
        if credits:grant(conn,wid,'allowance',credits,uid('capacity_grant'),now()+timedelta(days=1))
    return {'user':user,'workspace_id':wid,'project_id':project}

def quote(owner,capability='text-standard',parameters=None):
    with transaction() as conn:
        workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(owner['workspace_id'],)).fetchone()
        return jobs.quote(conn,workspace,owner['user'],{'project_id':owner['project_id'],'capability_id':capability,'input':{'prompt':'Public synthetic capacity fixture.'},'parameters':parameters or {'max_output_tokens':64}})

def admit(owner,q=None,key=None):
    q=q or quote(owner)
    with transaction() as conn:
        workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(owner['workspace_id'],)).fetchone()
        return jobs.admit(conn,workspace,owner['user'],q['id'],key or uid('capacity_key'))

def finish(job,state='cancelled'):
    with transaction() as conn:return jobs.terminal(conn,job['workspace_id'],job['id'],state)

def test_cross_workspace_admission_limit_serializes_and_rejected_job_has_no_hold(pool):
    owners=[account() for _ in range(6)];quotes=[quote(owner) for owner in owners]
    with transaction() as conn:conn.execute("UPDATE resource_pools SET max_admitted_jobs=2,max_capability_jobs=2 WHERE id='cpu-interactive'")
    barrier=threading.Barrier(6)
    def compete(pair):
        barrier.wait()
        try:return admit(*pair)
        except HTTPException as error:return error
    with ThreadPoolExecutor(max_workers=6) as threads:results=list(threads.map(compete,zip(owners,quotes)))
    accepted=[row for row in results if isinstance(row,dict)];rejected=[row for row in results if isinstance(row,HTTPException)]
    assert len(accepted)==2 and len(rejected)==4
    assert all(row.status_code==429 and row.headers['Retry-After']=='2' and row.detail['code']=='overloaded' for row in rejected)
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==2
        assert conn.execute('SELECT count(*) n FROM job_capacity WHERE released_at IS NULL').fetchone()['n']==2
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==40
    old=accepted[0];released=finish(old);assert released['released_credits']==20
    finish(old)
    assert admit(owners[0],quotes[0],key='new-after-free-capacity')['state']=='queued'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM job_capacity WHERE released_at IS NULL').fetchone()['n']==2

def test_historical_shared_logical_pool_retains_one_execution_slot(pool,monkeypatch):
    # Older immutable image/conditioned quotes retain the same logical pool and
    # its conservative quota, even when the two-GPU policy maps their routes to
    # different physical devices. Separate suites check model/source eligibility.
    owners=[account('team'),account('team')];accepted=[]
    from . import conditioning
    monkeypatch.setattr(conditioning,'validate_accepted',lambda *_a:None)
    original_validate=jobs.validate_quote
    for owner,mode,route in zip(owners,['image','video'],['native-diffusers-image','native-conditioned-video']):
        monkeypatch.setattr(jobs,'validate_quote',original_validate)
        old=quote(owner);q={**old,'id':uid('capacity_quote'),'mode':mode,'capability_id':'capacity-'+mode,'model_id':'synthetic-'+mode,'route':route,'environment_profile':'gpu-staging','resource_pool_id':'gpu-image','parameters':{},'limits':{}}
        if route=='native-conditioned-video':q.update(conditioning={'target':'kandinsky6-master-audio'},limits={'max_execution_seconds':600})
        with transaction() as conn:conn.execute('INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,%s,%s,%s,%s,%s)',(q['id'],owner['workspace_id'],owner['user']['user_id'],owner['project_id'],jsonb(q),q['expires_at']))
        monkeypatch.setattr(jobs,'validate_quote',lambda *_args,_cap=q,**_kwargs:_cap)
        accepted.append(admit(owner,q))
    image,conditioned=accepted
    first=worker.claim(queue='image');assert first['id']==image['id']
    assert worker.claim(queue='long-media') is None
    with transaction() as conn:
        rows=conn.execute('SELECT pool_id,estimated_gpu_millis FROM job_capacity ORDER BY estimated_gpu_millis').fetchall()
        assert [row['pool_id'] for row in rows]==['gpu-image','gpu-image']
        assert [row['estimated_gpu_millis'] for row in rows]==[120000,600000]
    finish(first)
    assert worker.claim(queue='long-media')['id']==conditioned['id']

def test_context_budget_idempotency_and_insufficient_wallet_are_atomic(pool):
    first=account();second=account();empty=account(credits=0)
    with transaction() as conn:conn.execute("UPDATE resource_pools SET max_admitted_tokens=10000 WHERE id='cpu-interactive'")
    q=quote(first);job=admit(first,q,'capacity-stable-key')
    assert admit(first,q,'capacity-stable-key')['id']==job['id']
    with pytest.raises(HTTPException) as denied:admit(second)
    assert denied.value.detail['details']['constraint']=='context_tokens'
    finish(job)
    with pytest.raises(HTTPException) as insufficient:admit(empty)
    assert insufficient.value.detail['code']=='insufficient_credits'
    with transaction() as conn:assert conn.execute('SELECT count(*) n FROM job_capacity').fetchone()['n']==1
    assert admit(second)['state']=='queued'

def test_live_execution_lease_pool_cap_and_fenced_recovery(pool):
    created=[admit(account()) for _ in range(4)]
    with transaction() as conn:
        conn.execute("UPDATE resource_pools SET max_running_jobs=1,max_running_tokens=10000 WHERE id='cpu-interactive'")
        conn.execute("UPDATE outbox SET task_queue='capacity-test'")
    with ThreadPoolExecutor(max_workers=4) as threads:claims=list(threads.map(lambda _:worker.claim(queue='capacity-test'),range(4)))
    claimed=[row for row in claims if row];assert len(claimed)==1
    old=claimed[0]
    assert worker.claim(queue='capacity-test') is None
    with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(old['id'],))
    recovered=worker.claim(queue='capacity-test');assert recovered['id']==old['id'] and recovered['_lease_token']!=old['_lease_token']
    with transaction() as conn:assert not worker._owns(conn,old)
    finish(recovered)
    assert worker.claim(queue='capacity-test')['id'] in {row['id'] for row in created if row['id']!=old['id']}

def test_weighted_fair_share_uses_resources_and_retains_virtual_clock(pool):
    free=account('free');pro=account('pro');owners=[free,pro];waiting={}
    def fill(owner):
        count=1 if owner is free else 4
        existing=sum(row['workspace_id']==owner['workspace_id'] for row in waiting.values())
        for _ in range(count-existing):
            job=admit(owner);waiting[job['id']]=job
            with transaction() as conn:conn.execute("UPDATE outbox SET task_queue='capacity-fair-test' WHERE job_id=%s",(job['id'],))
    with transaction() as conn:conn.execute("UPDATE resource_pools SET max_running_jobs=1 WHERE id='cpu-interactive'")
    for owner in owners:fill(owner)
    served=[]
    for _ in range(25):
        current=worker.claim(queue='capacity-fair-test');assert current
        served.append(current['workspace_id']);waiting.pop(current['id']);finish(current)
        fill(free if current['workspace_id']==free['workspace_id'] else pro)
    assert served.count(free['workspace_id'])==5
    assert served.count(pro['workspace_id'])==20
    assert all(free['workspace_id'] in served[i:i+5] for i in range(0,25,5))
    with transaction() as conn:
        assert conn.execute("SELECT virtual_time FROM resource_pools WHERE id='cpu-interactive'").fetchone()['virtual_time']>0

def test_safety_hold_retains_capacity_terminal_release_and_legacy_jobs_count(pool):
    first=admit(account());other=account()
    with transaction() as conn:
        conn.execute("UPDATE resource_pools SET max_admitted_jobs=1 WHERE id='cpu-interactive'")
        conn.execute("UPDATE jobs SET state='validating' WHERE id=%s",(first['id'],))
        conn.execute('UPDATE outbox SET done=true WHERE job_id=%s',(first['id'],))
        conn.execute('DELETE FROM job_capacity WHERE job_id=%s',(first['id'],))
    with pytest.raises(HTTPException) as denied:admit(other)
    assert denied.value.status_code==429
    finish(first)
    assert admit(other)['state']=='queued'

def test_unscoped_claim_reaches_available_pool_beyond_fifty_blocked_candidates(pool):
    # Valid independent pool backlog: the first four text leases saturate their
    # execution pool. Fifty more accepted text jobs must not hide an eligible
    # media job from the default unscoped dispatcher. No worker is executed.
    with transaction() as conn:
        conn.execute("UPDATE resource_pools SET max_capability_jobs=64 WHERE id='cpu-interactive'")
        conn.execute("UPDATE resource_pools SET virtual_time=1000000 WHERE id='cpu-media'")
    owners=[account('team') for _ in range(6)]
    for owner in owners:
        for _ in range(9):admit(owner)
    for _ in range(4):
        claimed=worker.claim()
        assert claimed is not None and claimed['payload']['mode']=='text'
    media_owner=account('team')
    media=admit(media_owner,quote(media_owner,'song-standard',{'duration_seconds':1}))
    with transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM outbox WHERE lease_until IS NULL").fetchone()['n']==51
    claimed=worker.claim()
    if claimed is None:
        # Establish that it is eligible on the same database, not blocked by
        # credits, workspace concurrency, its resource pool or another lane.
        explicit=worker.claim(queue='long-media')
        assert explicit is not None and explicit['id']==media['id']
    assert claimed is not None and claimed['id']==media['id'], 'Default claim hid available media capacity behind 50 saturated text candidates'
