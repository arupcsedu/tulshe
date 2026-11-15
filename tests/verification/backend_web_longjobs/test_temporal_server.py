"""Explicit real local Temporal queue mechanics with a no-model execute stub."""
import asyncio,json,os,time,uuid
from pathlib import Path
import pytest
from temporalio.client import Client
from temporalio.client import WorkflowFailureError
from temporalio.worker import Worker
from temporalio.api.enums.v1 import EventType
from services.worker_control import temporal_worker as temporal
from services.api import jobs,worker
from services.api.db import transaction

pytestmark=pytest.mark.skipif(os.getenv('TULSHE_VERIFY_TEMPORAL_LONGJOBS')!='1',reason='Explicit local Temporal/disposable-schema synthetic long-job queue lane; no models')

@pytest.mark.asyncio
@pytest.mark.parametrize('outcome',['release_slot','cancel_waiter','cancel_workflow'])
async def test_real_temporal_timer_preserves_native_budget_and_executes_at_most_once(long_world,monkeypatch,outcome):
    first=long_world['admit'](long_world['quote'](),'real-temporal-first');second=long_world['admit'](long_world['quote'](),'real-temporal-second');assert worker.claim(job_id=first['id'])
    calls=[]
    def execute(job):
        calls.append(job['id'])
        # This is a synthetic ledger completion inside a disposable schema.
        # No media/model/native client is invoked or output artifact published.
        with transaction() as conn:jobs.terminal(conn,'workspaceA',job['id'],'completed',charged=20)
    monkeypatch.setattr(worker,'execute',execute)
    address=os.getenv('TULSHE_TEMPORAL_ADDRESS','127.0.0.1:7233');client=await Client.connect(address)
    queue='tulshe-independent-longjobs-'+uuid.uuid4().hex;workflow_id='tulshe-'+second['id'];handle=None;finished=False;started=time.monotonic()
    class ScopedClient:
        async def start_workflow(self,*args,**kwargs):
            assert kwargs['task_queue']=='tulshe-long-media'
            kwargs['task_queue']=queue
            return await client.start_workflow(*args,**kwargs)
    async with Worker(client,task_queue=queue,workflows=[temporal.TulsheJob],activities=[temporal.execute_existing_job,temporal.fail_native_job]):
        try:
            assert await temporal.relay_once(ScopedClient(),second['id'])
            handle=client.get_workflow_handle(workflow_id)
            for _ in range(150):
                history=await handle.fetch_history()
                timers=[event for event in history.events if event.event_type==EventType.EVENT_TYPE_TIMER_STARTED]
                if timers:break
                await asyncio.sleep(.1)
            else:pytest.fail('Real workflow did not enter its durable capacity timer')
            assert calls==[]
            with transaction() as conn:
                row=conn.execute('SELECT state FROM jobs WHERE id=%s',(second['id'],)).fetchone();assert row['state']=='queued'
                assert conn.execute('SELECT attempts FROM outbox WHERE job_id=%s',(second['id'],)).fetchone()['attempts']==0
                assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==40
                if outcome!='cancel_workflow':jobs.terminal(conn,'workspaceA',first['id'] if outcome=='release_slot' else second['id'],'cancelled')
            expected='completed' if outcome=='release_slot' else 'cancelled'
            if outcome=='cancel_workflow':
                await handle.cancel()
                with pytest.raises(WorkflowFailureError):await asyncio.wait_for(handle.result(),30)
            else:assert await asyncio.wait_for(handle.result(),30)==expected
            finished=True
            history=await handle.fetch_history();timers=[event for event in history.events if event.event_type==EventType.EVENT_TYPE_TIMER_STARTED];scheduled=[event.activity_task_scheduled_event_attributes for event in history.events if event.event_type==EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED and event.activity_task_scheduled_event_attributes.activity_type.name=='execute_existing_job']
            assert timers and all(event.timer_started_event_attributes.start_to_fire_timeout.seconds==temporal.NATIVE_QUEUE_POLL_SECONDS for event in timers)
            assert len(scheduled)>=(1 if outcome=='cancel_workflow' else 2) and all(event.start_to_close_timeout.seconds==3060 and event.retry_policy.maximum_attempts==1 for event in scheduled)
            assert calls==([second['id']] if outcome=='release_slot' else [])
            with transaction() as conn:
                row=conn.execute('SELECT state,charged_credits,released_credits FROM jobs WHERE id=%s',(second['id'],)).fetchone()
                assert row['state']==expected and row['charged_credits']==(20 if outcome=='release_slot' else 0) and row['released_credits']==(0 if outcome=='release_slot' else 20)
                assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+second['id'],)).fetchone()['n']==1
            folder=os.getenv('TULSHE_TEMPORAL_LONGJOBS_EVIDENCE_DIR')
            if folder:
                root=Path(folder);root.mkdir(parents=True,exist_ok=True);(root/(outcome+'.json')).write_text(json.dumps({'profile':'Actual local Temporal server, unique worker taskqueue, disposable PostgreSQL schema and synthetic execute stub','outcome':outcome,'real_timer_events':len(timers),'scheduled_execution_activities':len(scheduled),'start_to_close_seconds':[event.start_to_close_timeout.seconds for event in scheduled],'native_maximum_attempts':[event.retry_policy.maximum_attempts for event in scheduled],'synthetic_execute_calls':len(calls),'settlements':1,'charged_fixture_credits':row['charged_credits'],'released_fixture_credits':row['released_credits'],'wall_seconds':round(time.monotonic()-started,3),'real_model_calls':0,'real_gpu_calls':0,'actual_wan_output_qualified':False},indent=2)+'\n')
        finally:
            if handle is not None and not finished:
                await handle.cancel()
                try:await asyncio.wait_for(handle.result(),5)
                except BaseException:pass
