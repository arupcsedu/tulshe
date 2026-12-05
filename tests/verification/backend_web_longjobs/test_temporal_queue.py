"""A busy pool is a pre-inference queue phase, not a native execution failure."""
from datetime import datetime,timedelta,timezone
import asyncio
import pytest
from temporalio.exceptions import ActivityError
from services.worker_control import temporal_worker as temporal
from services.api import jobs,worker
from services.api.db import transaction

@pytest.fixture(autouse=True)
def legacy_history_policy(monkeypatch):
    # Direct method calls replay the original command policy in this module.
    monkeypatch.setattr(temporal.workflow,'patched',lambda _patch:False)
    monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_args:None)

def pair(world):
    first=world['admit'](world['quote'](),'queue-first');second=world['admit'](world['quote'](),'queue-second');assert worker.claim(job_id=first['id']);return first,second

@pytest.mark.asyncio
@pytest.mark.parametrize('outcome',['release_slot','cancel_waiter'])
async def test_two_admitted_native_jobs_wait_then_execute_once_or_cancel_without_execution(long_world,monkeypatch,outcome):
    first,second=pair(long_world);clock=[datetime(2026,1,1,tzinfo=timezone.utc)];calls=[];executions=[];sleeps=[]
    def execute(job):
        executions.append(job['id'])
        # Synthetic financial completion only; no output/model is generated.
        with transaction() as conn:jobs.terminal(conn,'workspaceA',job['id'],'completed',charged=20)
    monkeypatch.setattr(worker,'execute',execute);monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_:None)
    async def activity(name,*args,**options):
        calls.append((name,options))
        assert name=='execute_existing_job','A capacity wait was incorrectly finalized'
        return await temporal.execute_existing_job(*options.get('args',args))
    async def sleep(delay):
        sleeps.append(delay)
        with transaction() as conn:
            row=conn.execute('SELECT state FROM jobs WHERE id=%s',(second['id'],)).fetchone();assert row['state']=='queued'
            assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==40
            assert conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(second['id'],)).fetchone()['attempts']==0
            jobs.terminal(conn,'workspaceA',first['id'] if outcome=='release_slot' else second['id'],'cancelled')
        clock[0]+=timedelta(seconds=2500)
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'sleep',sleep);monkeypatch.setattr(temporal.workflow,'now',lambda:clock[0])
    expected='completed' if outcome=='release_slot' else 'cancelled'
    assert await temporal.TulsheJob().run(second['id'],3000,True)==expected
    assert len(sleeps)==1 and len(calls)==2
    assert all(options['start_to_close_timeout'].total_seconds()==3060 for _,options in calls),'Queue time reduced the actual native execution budget'
    assert executions==([second['id']] if outcome=='release_slot' else [])
    with transaction() as conn:
        row=conn.execute('SELECT state,charged_credits,released_credits FROM jobs WHERE id=%s',(second['id'],)).fetchone()
        assert row['state']==expected and row['charged_credits']==(20 if outcome=='release_slot' else 0)
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+second['id'],)).fetchone()['n']==1

@pytest.mark.asyncio
async def test_queue_deadline_refunds_without_claim_or_inference(long_world,monkeypatch):
    first,second=pair(long_world);clock=[datetime(2026,1,1,tzinfo=timezone.utc)];names=[]
    monkeypatch.setattr(worker,'execute',lambda *_:pytest.fail('Queue timeout started inference'))
    async def activity(name,*args,**options):
        names.append(name);inputs=options.get('args',args)
        if name=='execute_existing_job':return await temporal.execute_existing_job(*inputs)
        assert name=='fail_native_job' and list(inputs)==[second['id'],'native_queue_timeout']
        return await temporal.fail_native_job(*inputs)
    async def sleep(_delay):clock[0]+=timedelta(seconds=3600)
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'sleep',sleep);monkeypatch.setattr(temporal.workflow,'now',lambda:clock[0])
    assert await temporal.TulsheJob().run(second['id'],3000,True)=='failed'
    assert names==['execute_existing_job','fail_native_job']
    with transaction() as conn:
        row=conn.execute('SELECT * FROM jobs WHERE id=%s',(second['id'],)).fetchone()
        assert row['charged_credits']==0 and row['released_credits']==20 and row['error']['code']=='native_queue_timeout'
        assert conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(second['id'],)).fetchone()['attempts']==0
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(first['id'],)).fetchone()['state']=='processing'

@pytest.mark.asyncio
async def test_execution_failure_after_safe_wait_never_loops_generation(monkeypatch):
    clock=[datetime(2026,1,1,tzinfo=timezone.utc)];names=[]
    async def activity(name,*args,**options):
        names.append(name)
        if len(names)==1:return temporal.WAITING_FOR_CAPACITY
        if name=='execute_existing_job':raise ActivityError('Synthetic native loss',scheduled_event_id=1,started_event_id=2,identity='synthetic',activity_type=name,activity_id='opaque',retry_state=None)
        assert name=='fail_native_job';return 'failed'
    async def sleep(delay):clock[0]+=delay
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'sleep',sleep);monkeypatch.setattr(temporal.workflow,'now',lambda:clock[0])
    assert await temporal.TulsheJob().run('synthetic-job',3000,True)=='failed'
    assert names==['execute_existing_job','execute_existing_job','fail_native_job']

@pytest.mark.asyncio
async def test_legacy_one_argument_native_activity_keeps_old_busy_behavior(long_world,monkeypatch):
    _first,second=pair(long_world);monkeypatch.setattr(worker,'execute',lambda *_:pytest.fail('Busy activity started inference'))
    with pytest.raises(RuntimeError):await temporal.execute_existing_job(second['id'])
    assert await temporal.execute_existing_job(second['id'],True)==temporal.WAITING_FOR_CAPACITY
    with transaction() as conn:
        assert conn.execute('SELECT state FROM jobs WHERE id=%s',(second['id'],)).fetchone()['state']=='queued'
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==40

@pytest.mark.asyncio
@pytest.mark.parametrize('stage',['sleep','activity'])
async def test_direct_workflow_cancellation_shields_canonical_native_finalization(monkeypatch,stage):
    names=[]
    async def activity(name,*args,**options):
        names.append(name)
        if name=='execute_existing_job':
            if stage=='activity':raise asyncio.CancelledError()
            return temporal.WAITING_FOR_CAPACITY
        assert name=='fail_native_job' and options['args']==['synthetic-cancelled-job','native_cancelled'];return 'cancelled'
    async def sleep(_delay):raise asyncio.CancelledError()
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'sleep',sleep);monkeypatch.setattr(temporal.workflow,'now',lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    with pytest.raises(asyncio.CancelledError):await temporal.TulsheJob().run('synthetic-cancelled-job',3000,True)
    assert names==['execute_existing_job','fail_native_job']

@pytest.mark.asyncio
async def test_expired_private_marker_finalizes_without_timer_or_another_execution(monkeypatch):
    names=[]
    async def activity(name,*args,**options):
        names.append(name)
        if name=='execute_existing_job':return temporal.QUEUE_DEADLINE_EXPIRED
        assert name=='fail_native_job' and options['args']==['synthetic-expired-job','native_queue_timeout'];return 'failed'
    async def sleep(_delay):pytest.fail('Expired queue entry started another timer')
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'sleep',sleep);monkeypatch.setattr(temporal.workflow,'now',lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    assert await temporal.TulsheJob().run('synthetic-expired-job',3000,True)=='failed'
    assert names==['execute_existing_job','fail_native_job']
