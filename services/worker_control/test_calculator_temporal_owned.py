"""Owned PostgreSQL/Temporal calculator recovery, scripted CPU phases only."""
import asyncio
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import os
import uuid

import pytest
from temporalio.client import Client
from temporalio.exceptions import ActivityError,CancelledError as TemporalCancelledError
from temporalio.worker import Worker,Replayer
from temporalio.api.enums.v1 import EventType

from services.worker_control import temporal_worker as temporal
from services.api import worker,jobs,fixed_tools,calculator_checkpoints as checkpoints,safety,operations
from services.api.db import transaction
from services.api.test_publication_safety import actor
from services.api.test_calculator_api_owned import studio


def admit(studio,parameters=None):
    q=studio[2](parameters);assert q.status_code==201,q.text
    result=studio[3](q.json());assert result.status_code==202,result.text
    return result.json()

def expire(job):
    with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s",(job['id'],))

def public(studio,job):return studio[0].get('/v1/jobs/'+job['id']).json()

@pytest.fixture
def manual_activity(monkeypatch):monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_:None)

def interrupt_after(monkeypatch,target,*,expire_inline=False):
    original=checkpoints.open_session;seen=[];phases=[];dispatch=fixed_tools.fixture_dispatch
    def phase(*args,**kwargs):phases.append(args[0]);return dispatch(*args,**kwargs)
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',phase)
    def session(job):
        deadline,intent,complete=original(job)
        def result(stage,*args):
            complete(stage,*args)
            if stage==target and not seen:
                seen.append(stage)
                if expire_inline:expire(job)
                raise worker.LeaseLost('Synthetic loss after committed checkpoint')
        return deadline,intent,result
    monkeypatch.setattr(checkpoints,'open_session',session)
    return phases


@pytest.mark.asyncio
@pytest.mark.parametrize('stage',[checkpoints.CALL,checkpoints.FINAL])
async def test_actual_activity_reclaims_completed_checkpoints_same_origin_once(studio,monkeypatch,manual_activity,stage):
    phases=interrupt_after(monkeypatch,stage);job=admit(studio)
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_RECOVERY_PENDING
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_RECOVERY_PENDING
    with transaction() as conn:origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['created_at']
    expire(job)
    assert await temporal.execute_existing_job(job['id'],True,True)=='completed'
    assert phases==list(checkpoints.STAGES)
    row=public(studio,job);assert row['charged_credits']==20 and row['released_credits']==0
    with transaction() as conn:
        assert conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['created_at']==origin
        assert conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['attempts']==2
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1

@pytest.mark.asyncio
@pytest.mark.parametrize('stage',[checkpoints.CALL,checkpoints.FINAL])
async def test_unknown_phase_after_claim_is_refunded_without_another_model_phase(studio,monkeypatch,manual_activity,stage):
    original=checkpoints.open_session;seen=[];calls=[];dispatch=fixed_tools.fixture_dispatch
    def phase(*args,**kwargs):calls.append(args[0]);return dispatch(*args,**kwargs)
    monkeypatch.setattr(fixed_tools,'fixture_dispatch',phase)
    def session(job):
        deadline,intent,result=original(job)
        def unknown(at,*args):
            value=intent(at,*args)
            if at==stage and not seen:seen.append(at);raise worker.LeaseLost('Synthetic loss after committed dispatch intent')
            return value
        return deadline,unknown,result
    monkeypatch.setattr(checkpoints,'open_session',session);job=admit(studio)
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_RECOVERY_PENDING
    expire(job)
    assert await temporal.execute_existing_job(job['id'],True,True)=='failed'
    assert calls==([] if stage==checkpoints.CALL else [checkpoints.CALL])
    assert public(studio,job)['released_credits']==20

@pytest.mark.asyncio
@pytest.mark.parametrize('reason',['calculator_cancelled','calculator_deadline_expired','calculator_queue_timeout','calculator_activity_lost'])
async def test_controller_finalization_handles_cpu_fixture_and_repeats_once(studio,reason):
    job=admit(studio);assert temporal.execution_options(job['parameters'] if 'parameters' in job else {'route':'fixture-vllm'})[1] is False
    if reason=='calculator_deadline_expired':
        checkpoints.open_session(worker.claim(job_id=job['id']))
        with transaction() as conn:conn.execute("UPDATE inference_attempts SET created_at=clock_timestamp()-interval '181 seconds' WHERE job_id=%s",(job['id'],))
    elif reason=='calculator_queue_timeout':
        with transaction() as conn:conn.execute("UPDATE jobs SET created_at=clock_timestamp()-interval '3601 seconds' WHERE id=%s",(job['id'],))
    expected='cancelled' if reason=='calculator_cancelled' else 'failed'
    assert await temporal.finalize_calculator_job(job['id'],reason)==expected
    assert await temporal.finalize_calculator_job(job['id'],reason)==expected
    result=public(studio,job);assert result['charged_credits']==0 and result['released_credits']==20
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==(1 if reason=='calculator_deadline_expired' else 0)
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1

@pytest.mark.asyncio
async def test_controller_refund_requires_current_financial_writer(studio,monkeypatch):
    job=admit(studio);original=operations.assert_writer
    def fenced(_conn):raise ValueError('Synthetic financial writer unavailable')
    monkeypatch.setattr(operations,'assert_writer',fenced)
    with pytest.raises(ValueError):await temporal.finalize_calculator_job(job['id'])
    assert public(studio,job)['charge_state']=='reserved'
    monkeypatch.setattr(operations,'assert_writer',original)
    assert await temporal.finalize_calculator_job(job['id'])=='failed'

@pytest.mark.asyncio
async def test_only_genuine_held_quarantine_is_an_intentional_workflow_handoff(studio,monkeypatch,manual_activity):
    monkeypatch.setattr(safety,'scan',lambda *_a,phase,**_k:safety.Decision('allow' if phase=='input' else 'review','synthetic','policy','scanner',True))
    job=admit(studio)
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_SAFETY_HELD
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_SAFETY_HELD
    with transaction() as conn:conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    assert temporal._calculator_observation(job['id'])==temporal.CALCULATOR_FINALIZATION_REQUIRED
    assert await temporal.finalize_calculator_job(job['id'],'calculator_cancelled')=='cancelled'

@pytest.mark.asyncio
async def test_stale_queue_timeout_never_closes_an_open_original_execution_budget(studio):
    job=admit(studio)
    with transaction() as conn:conn.execute("UPDATE jobs SET created_at=clock_timestamp()-interval '3601 seconds' WHERE id=%s",(job['id'],))
    claimed=worker.claim(job_id=job['id']);deadline,_intent,_result=checkpoints.open_session(claimed)
    assert deadline>datetime.now(timezone.utc)
    assert await temporal.finalize_calculator_job(job['id'],'calculator_queue_timeout')==temporal.CALCULATOR_RECOVERY_PENDING
    assert public(studio,job)['charge_state']=='reserved'

@pytest.mark.asyncio
async def test_original_deadline_marker_finalizes_without_restarting_model(studio,monkeypatch,manual_activity):
    phases=interrupt_after(monkeypatch,checkpoints.CALL);job=admit(studio)
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_RECOVERY_PENDING
    with transaction() as conn:conn.execute("UPDATE inference_attempts SET created_at=clock_timestamp()-interval '181 seconds' WHERE job_id=%s",(job['id'],))
    assert await temporal.execute_existing_job(job['id'],True,True)==temporal.CALCULATOR_DEADLINE_EXPIRED
    assert phases==[checkpoints.CALL]
    assert await temporal.finalize_calculator_job(job['id'],'calculator_deadline_expired')=='failed'

@pytest.mark.asyncio
async def test_relay_appends_only_server_validated_calculator_opt_in(studio):
    job=admit(studio);plain=admit(studio,{})
    calls=[]
    class Recorder:
        async def start_workflow(self,*args,**kwargs):calls.append(kwargs['args'])
    assert await temporal.relay_once(Recorder(),job['id'])
    assert await temporal.relay_once(Recorder(),plain['id'])
    assert calls==[[job['id'],600,False,True],[plain['id'],600,False]]
    with transaction() as conn:payload=conn.execute('SELECT payload FROM jobs WHERE id=%s',(job['id'],)).fetchone()['payload']
    for mutate in [lambda q:q.update(tool_profile_sha256='0'*64),lambda q:q['tool_profile'].update(synthetic=False),
                   lambda q:q.update(route='native-dedicated-text'),lambda q:q.update(model_id='unaccepted-model')]:
        changed=deepcopy(payload);mutate(changed);assert not temporal._calculator_payload(changed)

@pytest.mark.asyncio
async def test_wrong_payload_or_numeric_opt_in_is_rejected_before_execution(studio,manual_activity):
    plain=admit(studio,{})
    with pytest.raises(ValueError):await temporal.execute_existing_job(plain['id'],True,True)
    with pytest.raises(ValueError):await temporal.finalize_calculator_job(plain['id'])
    with pytest.raises(ValueError):await temporal.execute_existing_job(plain['id'],True,1)
    with pytest.raises(ValueError):await temporal.TulsheJob().run(plain['id'],600,False,1)
    assert public(studio,plain)['charge_state']=='reserved'

@pytest.mark.asyncio
@pytest.mark.parametrize('first',[temporal.CALCULATOR_RECOVERY_PENDING,'processing','queued'])
async def test_calculator_workflow_never_completes_on_active_activity_result(monkeypatch,first):
    calls=[];sleeps=[];clock=datetime(2026,1,1,tzinfo=timezone.utc)
    async def activity(name,*args,**options):calls.append((name,options));return first if len(calls)==1 else 'completed'
    async def sleep(value):sleeps.append(value)
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'sleep',sleep);monkeypatch.setattr(temporal.workflow,'now',lambda:clock)
    assert await temporal.TulsheJob().run('opaque',600,False,True)=='completed'
    assert len(sleeps)==1 and len(calls)==2
    assert all(options['args']==['opaque',True,True] and options['retry_policy'].maximum_attempts==1 for _name,options in calls)

@pytest.mark.asyncio
@pytest.mark.parametrize('first',[temporal.CALCULATOR_DEADLINE_EXPIRED,temporal.QUEUE_DEADLINE_EXPIRED,'cancel'])
async def test_calculator_workflow_cancellation_and_timeouts_use_controller_finalizer(monkeypatch,first):
    calls=[]
    async def activity(name,*args,**options):
        calls.append((name,options))
        if name=='execute_existing_job':
            if first=='cancel':raise asyncio.CancelledError()
            return first
        assert name=='finalize_calculator_job' and options['retry_policy'].maximum_attempts==0
        return 'cancelled' if first=='cancel' else 'failed'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity);monkeypatch.setattr(temporal.workflow,'now',lambda:datetime(2026,1,1,tzinfo=timezone.utc))
    if first=='cancel':
        with pytest.raises(asyncio.CancelledError):await temporal.TulsheJob().run('opaque',600,False,True)
    else:assert await temporal.TulsheJob().run('opaque',600,True,True)=='failed'
    assert [name for name,_opts in calls]==['execute_existing_job','finalize_calculator_job']

@pytest.mark.asyncio
async def test_cancelled_activity_failure_is_not_swallowed_as_safe_recovery(monkeypatch):
    calls=[]
    async def activity(name,*args,**options):
        calls.append(name)
        if name=='execute_existing_job':
            error=ActivityError('Cancelled activity',scheduled_event_id=1,started_event_id=2,identity='synthetic',activity_type=name,activity_id='opaque',retry_state=None)
            error.__cause__=TemporalCancelledError('Synthetic workflow cancellation')
            raise error
        assert name=='finalize_calculator_job';return 'cancelled'
    monkeypatch.setattr(temporal.workflow,'execute_activity',activity)
    with pytest.raises(asyncio.CancelledError):await temporal.TulsheJob().run('opaque',600,False,True)
    assert calls==['execute_existing_job','finalize_calculator_job']

@pytest.mark.asyncio
@pytest.mark.parametrize('calculator',[False,True])
async def test_actual_owned_temporal_server_history_and_replay(studio,monkeypatch,calculator):
    address=os.environ.get('TULSHE_VERIFY_TEMPORAL_ADDRESS','')
    assert address.startswith('127.0.0.1:') and not address.endswith(':7233'),'Only the explicitly owned CPU Temporal server is authorized'
    client=await Client.connect(address);queue='calculator-owner-'+uuid.uuid4().hex
    phases=interrupt_after(monkeypatch,checkpoints.CALL,expire_inline=True) if calculator else []
    job=admit(studio,None if calculator else {})
    class ScopedClient:
        async def start_workflow(self,*args,**kwargs):kwargs['task_queue']=queue;return await client.start_workflow(*args,**kwargs)
    async with Worker(client,task_queue=queue,workflows=[temporal.TulsheJob],activities=[temporal.execute_existing_job,temporal.fail_native_job,temporal.finalize_calculator_job]):
        assert await temporal.relay_once(ScopedClient(),job['id'])
        handle=client.get_workflow_handle('tulshe-'+job['id']);finished=False
        try:
            assert await asyncio.wait_for(handle.result(),35)=='completed';finished=True
            history=await handle.fetch_history()
            executions=[e.activity_task_scheduled_event_attributes for e in history.events
                if e.event_type==EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED and e.activity_task_scheduled_event_attributes.activity_type.name=='execute_existing_job']
            assert len(executions)==(2 if calculator else 1)
            if calculator:
                assert phases==list(checkpoints.STAGES)
                assert any(e.event_type==EventType.EVENT_TYPE_TIMER_STARTED for e in history.events)
                assert all(e.retry_policy.maximum_attempts==1 for e in executions)
            await Replayer(workflows=[temporal.TulsheJob]).replay_workflow(history)
            assert public(studio,job)['charged_credits']==20
        finally:
            if not finished:
                await handle.cancel()
                try:await asyncio.wait_for(handle.result(),10)
                except BaseException:pass
