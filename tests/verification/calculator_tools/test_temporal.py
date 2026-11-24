"""Independent actual activity and owned-server calculator workflow recovery.

Only the private phase HTTP transport is synthetic. PostgreSQL leases, encrypted
checkpoints, worker execution, Temporal commands/timers and settlement are real.
"""
import asyncio
from copy import deepcopy
import os
import sqlite3
import threading
import time
from uuid import uuid4

import pytest
from .fixtures import CALL,FINAL,ARGUMENTS,receipt,native_profile
from .test_api import create,read,expire_lease,totals,stages,events,no_output

PENDING='calculator_recovery_pending'
HELD='calculator_safety_held'
EXPIRED='calculator_deadline_expired'


def bound(h,ident):
    queue='qa-calculator-'+uuid4().hex
    with h.db.transaction() as conn:
        conn.execute('UPDATE outbox SET workflow_id=%s,task_queue=%s WHERE job_id=%s',('tulshe-'+ident,queue,ident))
    return 'tulshe-'+queue


def origin(h,ident):
    with h.db.transaction() as conn:return conn.execute('SELECT created_at,request_hash FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()


def journal(h,ident):
    with sqlite3.connect(h.tmp/'attempts.sqlite') as conn:
        return conn.execute('SELECT request_id,state FROM attempts ORDER BY request_id').fetchall()


def break_after_checkpoint(h,phase):
    from services.api.worker import LeaseLost
    fired=threading.Event()
    def interrupt(job,stage,*args):
        if stage==phase and not fired.is_set():fired.set();raise LeaseLost('Independent interruption after committed '+phase)
    h.after_checkpoint=interrupt
    return fired


def lose_intent_ack(h,monkeypatch,phase):
    from services.api import calculator_checkpoints as cp
    from services.api.worker import LeaseLost
    original=cp.open_session;fired=threading.Event()
    def opened(job):
        deadline,intent,result=original(job)
        def uncertain(stage,*args):
            value=intent(stage,*args)
            if stage==phase and value['state']=='new' and not fired.is_set():
                fired.set();raise LeaseLost('Independent unknown dispatch after the durable phase intent')
            return value
        return deadline,uncertain,result
    monkeypatch.setattr(cp,'open_session',opened)
    return fired


def direct(monkeypatch):
    from services.worker_control import temporal_worker as t
    monkeypatch.setattr(t.activity,'heartbeat',lambda *args:None)
    return t


@pytest.mark.parametrize('phase',[CALL,FINAL])
def test_actual_temporal_activity_replays_completed_proof_and_polls_an_unexpired_old_lease(studio,monkeypatch,phase):
    h=studio;t=direct(monkeypatch);fired=break_after_checkpoint(h,phase)
    admitted=create(h);bound(h,admitted['id'])
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))==PENDING
    assert fired.is_set() and read(h,admitted['id'])['state']=='processing'
    before=origin(h,admitted['id']);count=len(h.calls['engine'])
    assert count==(1 if phase==CALL else 2)
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))==PENDING
    assert len(h.calls['engine'])==count and origin(h,admitted['id'])==before
    from services.api import worker
    assert worker.claim(h.queue) is None # workflow-owned work is not generic-claimed.
    expire_lease(h,admitted['id'])
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))=='completed'
    done=read(h,admitted['id']);assert done['result']['tool_result']==receipt(ARGUMENTS,native_profile(h.cfg))
    assert done['charged_credits']==20 and origin(h,admitted['id'])==before
    assert len(h.calls['engine'])==2 and totals(h)=={'jobs':1,'intents':1,'stages':2,'holds':0,'settlements':1}
    assert journal(h,admitted['id'])==[(admitted['id']+':calculator-call-v1','completed'),(admitted['id']+':calculator-final-v1','completed')]


@pytest.mark.parametrize('phase',[CALL,FINAL])
def test_actual_temporal_activity_never_infers_a_durable_unknown_dispatch(studio,monkeypatch,phase):
    h=studio;t=direct(monkeypatch);fired=lose_intent_ack(h,monkeypatch,phase)
    admitted=create(h);bound(h,admitted['id'])
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))==PENDING and fired.is_set()
    before=origin(h,admitted['id']);count=len(h.calls['engine'])
    assert count==(0 if phase==CALL else 1)
    expire_lease(h,admitted['id'])
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))=='failed'
    no_output(h,admitted['id']);assert len(h.calls['engine'])==count and origin(h,admitted['id'])==before
    assert totals(h)['settlements']==1 and totals(h)['holds']==0
    row=next(row for row in stages(h,admitted['id']) if row['stage_id']==phase)
    assert row['state']=='dispatching' and row['result_ciphertext'] is None


def test_actual_temporal_expired_origin_finalization_is_idempotent_after_profile_and_role_loss(studio,monkeypatch):
    from services.api import calculator_checkpoints as cp
    h=studio;t=direct(monkeypatch);break_after_checkpoint(h,CALL);admitted=create(h);bound(h,admitted['id'])
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))==PENDING
    with h.db.transaction() as conn:
        old=conn.execute("SELECT clock_timestamp()-interval '181 seconds' origin").fetchone()['origin']
        conn.execute('UPDATE inference_attempts SET created_at=%s,request_hash=%s WHERE job_id=%s',
            (old,cp._workflow_hash(h.job['payload'],old),admitted['id']))
        conn.execute("UPDATE memberships SET role='viewer' WHERE workspace_id='calculator_alpha' AND user_id='calculator_owner'")
    h.cfg['fixed_tool_profiles'].clear()
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))==EXPIRED
    assert asyncio.run(t.finalize_calculator_job(admitted['id'],'calculator_deadline_expired'))=='failed'
    assert asyncio.run(t.finalize_calculator_job(admitted['id'],'calculator_deadline_expired'))=='failed'
    no_output(h,admitted['id']);assert len(h.calls['engine'])==1 and totals(h)['settlements']==1


def test_actual_relay_adds_recovery_flag_only_for_the_bound_calculator(studio):
    from services.worker_control import temporal_worker as t
    h=studio;admitted=create(h);calls=[]
    class Recorder:
        async def start_workflow(self,target,**kwargs):calls.append((target,deepcopy(kwargs)))
    assert asyncio.run(t.relay_once(Recorder(),admitted['id']))
    assert calls[0][1]['args']==[admitted['id'],600,True,True]
    with h.db.transaction() as conn:assert conn.execute('SELECT workflow_id FROM outbox WHERE job_id=%s',(admitted['id'],)).fetchone()['workflow_id']=='tulshe-'+admitted['id']
    assert not h.calls['engine'] and totals(h)['intents']==0


@pytest.mark.parametrize('damage',['missing_call_ciphertext','changed_quarantine_bytes'])
def test_actual_activity_refuses_a_safety_marker_without_the_matching_complete_proof(studio,monkeypatch,damage):
    from services.api import safety,crypto
    from services.api.db import jsonb
    h=studio;t=direct(monkeypatch)
    monkeypatch.setattr(safety,'scan',lambda *args,phase,**kwargs:safety.Decision(
        'allow' if phase=='input' else 'review','allowed' if phase=='input' else 'manual_review',
        'independent-temporal-proof-fixture','independent-scanner-fixture',True))
    admitted=create(h);bound(h,admitted['id'])
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))==HELD
    with h.db.transaction() as conn:
        if damage=='missing_call_ciphertext':
            conn.execute('UPDATE research_stages SET result_ciphertext=NULL WHERE job_id=%s AND stage_id=%s',(admitted['id'],CALL))
        else:
            row=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(admitted['id'],)).fetchone()
            context='quarantined-job:calculator_alpha:'+admitted['id']
            value=crypto.open_json(row['result_ciphertext'],context=context);value['text']='A different held answer cannot replace completed final proof.'
            conn.execute('UPDATE quarantined_results SET result_ciphertext=%s WHERE job_id=%s',
                (jsonb(crypto.seal_json(value,context=context)),admitted['id']))
    assert asyncio.run(t.execute_existing_job(admitted['id'],True,True))=='calculator_finalization_required'
    assert totals(h)['settlements']==0 and totals(h)['holds']==20
    assert asyncio.run(t.finalize_calculator_job(admitted['id'],'calculator_activity_lost'))=='failed'
    assert asyncio.run(t.finalize_calculator_job(admitted['id'],'calculator_activity_lost'))=='failed'
    no_output(h,admitted['id']);assert len(h.calls['engine'])==2 and totals(h)['settlements']==1


def test_legacy_three_argument_native_workflow_keeps_one_activity_attempt(monkeypatch):
    from services.worker_control import temporal_worker as t
    calls=[]
    async def execute(name,*args,**options):calls.append((name,args,options));return 'completed'
    monkeypatch.setattr(t.workflow,'execute_activity',execute)
    assert asyncio.run(t.TulsheJob().run('independent-old-native-history',600,True))=='completed'
    assert len(calls)==1 and calls[0][0]=='execute_existing_job'
    assert calls[0][2]['args']==['independent-old-native-history',True]
    assert calls[0][2]['retry_policy'].maximum_attempts==1
    assert calls[0][2]['start_to_close_timeout'].total_seconds()==660


async def until(predicate,timeout=12):
    end=time.monotonic()+timeout
    while not predicate():
        assert time.monotonic()<end,'Owned Temporal fixture did not reach its expected checkpoint'
        await asyncio.sleep(.02)


def server_address():
    value=os.getenv('TULSHE_VERIFY_TEMPORAL_ADDRESS')
    if not value:pytest.skip('Explicit root-owned local Temporal verification address required')
    assert value==os.environ['TEMPORAL_ADDRESS']==os.environ['TULSHE_TEMPORAL_ADDRESS']
    assert value.startswith(('127.0.0.1:','localhost:'))
    assert value.rsplit(':',1)[1]!='7233','Never target the serving Temporal instance'
    return value


async def real_workflow(h,*,phase=CALL,unknown=False,monkeypatch=None,safety_hold=False,cancel=False):
    from temporalio.client import Client,WorkflowFailureError
    from temporalio.exceptions import CancelledError
    from temporalio.worker import Worker
    from services.worker_control import temporal_worker as t
    from services.api import safety
    address=server_address();queue='qa-calculator-'+uuid4().hex
    if safety_hold:
        monkeypatch.setattr(safety,'scan',lambda *args,phase,**kwargs:safety.Decision(
            'allow' if phase=='input' else 'review','allowed' if phase=='input' else 'manual_review',
            'independent-temporal-safety-fixture','independent-scanner-fixture',True))
    fired=None;release=threading.Event()
    if cancel:
        fired=threading.Event()
        def blocked(job,stage,*args):
            if stage==CALL:fired.set();assert release.wait(20)
        h.after_checkpoint=blocked
    elif not safety_hold:fired=lose_intent_ack(h,monkeypatch,phase) if unknown else break_after_checkpoint(h,phase)
    admitted=create(h)
    with h.db.transaction() as conn:conn.execute('UPDATE outbox SET task_queue=%s WHERE job_id=%s',(queue,admitted['id']))
    client=await Client.connect(address)
    async with Worker(client,task_queue='tulshe-'+queue,workflows=[t.TulsheJob],
                      activities=[t.execute_existing_job,t.fail_native_job,t.finalize_calculator_job]):
        assert await t.relay_once(client,admitted['id'])
        handle=client.get_workflow_handle('tulshe-'+admitted['id'])
        try:
            if fired:
                await until(fired.is_set);before=origin(h,admitted['id'])
                if cancel:
                    await handle.cancel()
                    try:outcome=await asyncio.wait_for(handle.result(),20)
                    except WorkflowFailureError as error:assert isinstance(error.cause,CancelledError)
                    else:
                        description=await handle.describe();current=read(h,admitted['id'])
                        pytest.fail(f'Workflow cancellation returned {outcome!r}; SDK status={description.status.name}; database state={current["state"]}; charged={current["charged_credits"]}; released={current["released_credits"]}')
                    release.set();await until(lambda:read(h,admitted['id'])['state']=='cancelled')
                else:
                    expire_lease(h,admitted['id'])
                    result=await asyncio.wait_for(handle.result(),35)
                    assert result==('failed' if unknown else 'completed')
                    assert origin(h,admitted['id'])==before
            else:assert await asyncio.wait_for(handle.result(),20)=='validating'
        finally:
            release.set()
            if (await handle.describe()).close_time is None:
                await handle.cancel()
                try:await asyncio.wait_for(handle.result(),20)
                except WorkflowFailureError:pass
                except asyncio.TimeoutError:await handle.terminate('Owned independent QA fixture cleanup after an assertion or timeout')
            assert (await handle.describe()).close_time is not None,'An owned test workflow was left open'
    value=read(h,admitted['id'])
    if safety_hold:
        assert value['state']=='validating' and value['charge_state']=='reserved'
        assert value['result'] is None and not value.get('output_text') and len(h.calls['engine'])==2
        assert totals(h)['settlements']==0 and totals(h)['holds']==20
        assert all(row['state']=='completed' for row in stages(h,admitted['id']))
        with h.db.transaction() as conn:
            row=conn.execute('SELECT done,lease_token FROM outbox WHERE job_id=%s',(admitted['id'],)).fetchone()
            assert row['done'] and row['lease_token'] is None
            assert conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert h.client.post('/v1/jobs/'+admitted['id']+'/cancel').status_code==200
        no_output(h,admitted['id'],'cancelled')
    elif cancel:no_output(h,admitted['id'],'cancelled');assert len(h.calls['engine'])==1
    elif unknown:no_output(h,admitted['id']);assert len(h.calls['engine'])==(0 if phase==CALL else 1)
    else:
        assert value['charged_credits']==20 and value['result']['tool_result']==receipt(ARGUMENTS,native_profile(h.cfg))
        assert len(h.calls['engine'])==2 and sum(row['type']=='result' for row in events(h,admitted['id']))==1
    assert totals(h)['intents']==totals(h)['settlements']==1 and totals(h)['holds']==0


@pytest.mark.parametrize('phase',[CALL,FINAL])
@pytest.mark.parametrize('unknown',[False,True])
def test_owned_temporal_server_recovers_proven_stages_and_refunds_unknown_dispatch(studio,monkeypatch,phase,unknown):
    asyncio.run(real_workflow(studio,phase=phase,unknown=unknown,monkeypatch=monkeypatch))


def test_owned_temporal_workflow_cancellation_refunds_without_a_final_model_call(studio,monkeypatch):
    asyncio.run(real_workflow(studio,monkeypatch=monkeypatch,cancel=True))


def test_owned_temporal_workflow_accepts_only_a_genuine_safety_held_result(studio,monkeypatch):
    asyncio.run(real_workflow(studio,monkeypatch=monkeypatch,safety_hold=True))
