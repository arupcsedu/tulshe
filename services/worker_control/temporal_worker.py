"""Temporal execution carries opaque job IDs; payloads remain in the control DB."""
import argparse
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from temporalio import activity,workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError,ActivityError
from temporalio.worker import Worker

@workflow.defn
class TulsheJob:
    @workflow.run
    async def run(self,job_id:str,max_execution_seconds:int=600,native_no_retry:bool=False)->str:
        if type(max_execution_seconds)is not int or max_execution_seconds not in {600,3000} or type(native_no_retry)is not bool:raise ValueError('Invalid server execution policy')
        try:
            return await workflow.execute_activity("execute_existing_job",job_id,start_to_close_timeout=timedelta(seconds=max_execution_seconds+(60 if native_no_retry else 0)),schedule_to_close_timeout=timedelta(seconds=max_execution_seconds+300),heartbeat_timeout=timedelta(seconds=15),retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1),maximum_interval=timedelta(seconds=10),maximum_attempts=1 if native_no_retry else 0))
        except ActivityError:
            if not native_no_retry:raise
            return await workflow.execute_activity('fail_native_job',job_id,start_to_close_timeout=timedelta(seconds=30),schedule_to_close_timeout=timedelta(minutes=5),retry_policy=RetryPolicy(maximum_attempts=3))

def execution_options(payload):
    route=payload.get('route','')
    if route=='native-conditioned-video':
        from services.api.conditioning import accepted_execution_seconds
        return accepted_execution_seconds(payload),True
    return 600,route.startswith('native-') or route=='trained-smollm-cpu'

@activity.defn(name='fail_native_job')
async def fail_native_job(job_id:str)->str:
    """Reconcile a lost native activity without starting another inference."""
    from services.api.db import transaction
    from services.api import jobs,config
    with transaction() as conn:
        scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(job_id,)).fetchone()
        if not scope:raise ValueError('Job does not exist')
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
        job=jobs.internal_job(conn,scope['workspace_id'],job_id,True)
        if job['state'] in config.TERMINAL:return job['state']
        _,native=execution_options(job['payload'])
        if not native:raise ValueError('Only native activity failure is eligible')
        result=jobs.terminal(conn,job['workspace_id'],job_id,'failed',error={'code':'native_activity_lost','message':'The native worker stopped before completing a validated result. Your hold was released; no inference was restarted.'})
        return result['state']

@activity.defn(name="execute_existing_job")
async def execute_existing_job(job_id:str)->str:
    from services.api.db import transaction
    from services.api import config,jobs
    from services.api.worker import execute,claim
    with transaction() as conn:
        row=conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE",(job_id,)).fetchone()
        if not row:raise ValueError("Job does not exist")
        if row["state"] in config.TERMINAL:return row["state"]
    row=claim(job_id=job_id)
    if not row:raise RuntimeError('Another activity still owns the unexpired execution lease')
    task=asyncio.create_task(asyncio.to_thread(execute,row))
    try:
        while not task.done():
            activity.heartbeat("executing")
            await asyncio.wait({task},timeout=2)
        await task
    except asyncio.CancelledError:
        # Persist intent so the synchronous worker observes cancellation at its next checkpoint.
        with transaction() as conn:conn.execute("UPDATE jobs SET cancel_requested=true WHERE id=%s",(job_id,))
        raise
    with transaction() as conn:return conn.execute("SELECT state FROM jobs WHERE id=%s",(job_id,)).fetchone()["state"]

async def relay_once(client,job_id=None):
    from services.api.db import transaction
    from services.api import config
    with transaction() as conn:
        item=conn.execute("SELECT o.*,j.payload FROM outbox o JOIN jobs j ON j.id=o.job_id WHERE o.done=false AND o.dispatched_at IS NULL AND j.state NOT IN ('completed','partial','failed','cancelled') AND (%s::text IS NULL OR o.job_id=%s) ORDER BY o.created_at FOR UPDATE OF o SKIP LOCKED LIMIT 1",(job_id,job_id)).fetchone()
        if not item:return False
        budget,native=execution_options(item['payload'])
        workflow_id=f"tulshe-{item['job_id']}"
        conn.execute("UPDATE outbox SET workflow_id=%s WHERE job_id=%s",(workflow_id,item["job_id"]))
    try:
        await client.start_workflow(TulsheJob.run,args=[item['job_id'],budget,native],id=workflow_id,task_queue=f"tulshe-{item['task_queue']}")
    except WorkflowAlreadyStartedError:pass
    with transaction() as conn:conn.execute("UPDATE outbox SET dispatched_at=now() WHERE job_id=%s",(item["job_id"],))
    return True

async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["worker","relay"])
    parser.add_argument("--queue",default="interactive",choices=["interactive","research","image","short-media","long-media","media","provider","encoding","training"])
    parser.add_argument("--once",action="store_true")
    parser.add_argument("--job-id",default=None)
    args=parser.parse_args()
    client=await Client.connect(os.getenv("TEMPORAL_ADDRESS","127.0.0.1:7233"))
    if args.action=="worker":
        async with Worker(client,task_queue=f"tulshe-{args.queue}",workflows=[TulsheJob],activities=[execute_existing_job,fail_native_job],max_concurrent_activities=4):await asyncio.Event().wait()
    else:
        while True:
            worked=await relay_once(client,args.job_id)
            if args.once:return
            if not worked:await asyncio.sleep(.25)

if __name__=="__main__":asyncio.run(main())
