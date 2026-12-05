"""Capture Temporal scheduling options without a server or activity execution."""
import pytest
from datetime import datetime,timezone
from temporalio.exceptions import ActivityError
from services.worker_control import temporal_worker as temporal
from services.api.db import transaction

@pytest.fixture(autouse=True)
def workflow_time(monkeypatch):
    monkeypatch.setattr(temporal.workflow,'now',lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    # These capture the original history commands; v2 has separate pure tests.
    monkeypatch.setattr(temporal.workflow,'patched',lambda _patch:False)

@pytest.mark.asyncio
async def test_legacy_one_argument_workflow_still_schedules_opaque_job_id(monkeypatch):
    calls=[]
    async def activity(*args,**kwargs):calls.append((args,kwargs));return 'completed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    assert await temporal.TulsheJob().run('public-synthetic-job')=='completed'
    args,options=calls[0];assert args==('execute_existing_job','public-synthetic-job')
    assert 600<=options['start_to_close_timeout'].total_seconds()<=900
    assert options['heartbeat_timeout'].total_seconds()<=30

@pytest.mark.asyncio
async def test_declared_long_native_activity_has_bounded_margin_and_no_retry(monkeypatch):
    calls=[]
    async def activity(*args,**kwargs):calls.append((args,kwargs));return 'completed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    assert await temporal.TulsheJob().run('public-synthetic-wan',3000,True)=='completed'
    args,options=calls[0];assert args==('execute_existing_job',) and options['args']==['public-synthetic-wan',True]
    start=options['start_to_close_timeout'].total_seconds();schedule=options['schedule_to_close_timeout'].total_seconds()
    assert 3000<=start<=3900 and start<=schedule<=4800
    assert options['retry_policy'].maximum_attempts==1
    assert options['heartbeat_timeout'].total_seconds()<=30

@pytest.mark.asyncio
@pytest.mark.parametrize('native',[True,False])
async def test_failed_activity_never_schedules_a_second_native_execution(monkeypatch,native):
    calls=[]
    async def activity(*args,**kwargs):
        calls.append((args,kwargs))
        if args[0]=='execute_existing_job':raise ActivityError('Synthetic lost worker',scheduled_event_id=1,started_event_id=2,identity='synthetic',activity_type='execute_existing_job',activity_id='opaque',retry_state=None)
        assert args==('fail_native_job','synthetic-failed-job');return 'failed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    if native:
        assert await temporal.TulsheJob().run('synthetic-failed-job',3000,True)=='failed'
        assert [args[0] for args,_ in calls]==['execute_existing_job','fail_native_job']
        assert calls[1][1]['retry_policy'].maximum_attempts==3
    else:
        with pytest.raises(ActivityError):await temporal.TulsheJob().run('synthetic-failed-job')
        assert len(calls)==1

@pytest.mark.asyncio
@pytest.mark.parametrize('budget',[True,0,-1,3001,'3000',float('inf')])
async def test_invalid_workflow_budget_refuses_before_activity_io(monkeypatch,budget):
    async def activity(*args,**kwargs):pytest.fail('Invalid workflow input scheduled an activity')
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    with pytest.raises((ValueError,TypeError)):await temporal.TulsheJob().run('synthetic-job',budget,True)

@pytest.mark.asyncio
async def test_relay_uses_server_frozen_long_budget_once_without_payloads(long_world):
    admitted=long_world['admit'](long_world['quote'](),'temporal-long');calls=[]
    class Client:
        async def start_workflow(self,*args,**kwargs):calls.append((args,kwargs))
    assert await temporal.relay_once(Client(),admitted['id']) is True
    assert await temporal.relay_once(Client(),admitted['id']) is False
    assert len(calls)==1
    args,options=calls[0];inputs=options.get('args',list(args[1:]))
    assert list(inputs)==[admitted['id'],3000,True]
    assert options['id']=='tulshe-'+admitted['id'] and options['task_queue']=='tulshe-long-media'
    assert 'Public synthetic long-running request.' not in repr(calls)
    with transaction() as conn:
        row=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert row['dispatched_at']is not None and row['attempts']==0
