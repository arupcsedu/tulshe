"""Temporal execution carries opaque job IDs; payloads remain in the control DB."""
import argparse
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from temporalio import activity,workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.exceptions import WorkflowAlreadyStartedError,ActivityError,is_cancelled_exception
from temporalio.worker import Worker

WAITING_FOR_CAPACITY='waiting_for_capacity'
QUEUE_DEADLINE_EXPIRED='queue_deadline_expired'
NATIVE_QUEUE_SECONDS=3600
NATIVE_QUEUE_POLL_SECONDS=5
CALCULATOR_RECOVERY_PENDING='calculator_recovery_pending'
CALCULATOR_SAFETY_HELD='calculator_safety_held'
CALCULATOR_DEADLINE_EXPIRED='calculator_deadline_expired'
CALCULATOR_FINALIZATION_REQUIRED='calculator_finalization_required'

@workflow.defn
class TulsheJob:
    @workflow.run
    async def run(self,job_id:str,max_execution_seconds:int=600,native_no_retry:bool=False,calculator_recovery:bool=False)->str:
        if type(max_execution_seconds)is not int or max_execution_seconds not in {600,900,1800,3000} or type(native_no_retry)is not bool or type(calculator_recovery)is not bool:raise ValueError('Invalid server execution policy')
        try:
            if calculator_recovery:return await self._run_calculator(job_id,max_execution_seconds)
            return await self._run(job_id,max_execution_seconds,native_no_retry)
        except asyncio.CancelledError:
            if calculator_recovery:
                await asyncio.shield(self._finalize_calculator(job_id,'calculator_cancelled'))
            elif native_no_retry:
                await asyncio.shield(workflow.execute_activity('fail_native_job',args=[job_id,'native_cancelled'],start_to_close_timeout=timedelta(seconds=30),schedule_to_close_timeout=timedelta(minutes=5),retry_policy=RetryPolicy(maximum_attempts=3)))
            raise

    async def _run(self,job_id,max_execution_seconds,native_no_retry):
        queue_deadline=None
        while True:
            if queue_deadline is not None and workflow.now()>=queue_deadline:
                return await workflow.execute_activity('fail_native_job',args=[job_id,'native_queue_timeout'],start_to_close_timeout=timedelta(seconds=30),schedule_to_close_timeout=timedelta(minutes=5),retry_policy=RetryPolicy(maximum_attempts=3))
            try:
                options={'start_to_close_timeout':timedelta(seconds=max_execution_seconds+(60 if native_no_retry else 0)),'schedule_to_close_timeout':timedelta(seconds=max_execution_seconds+300),'heartbeat_timeout':timedelta(seconds=15),'retry_policy':RetryPolicy(initial_interval=timedelta(seconds=1),maximum_interval=timedelta(seconds=10),maximum_attempts=1 if native_no_retry else 0)}
                if native_no_retry:result=await workflow.execute_activity('execute_existing_job',args=[job_id,True],**options)
                else:result=await workflow.execute_activity('execute_existing_job',job_id,**options)
            except ActivityError:
                if not native_no_retry:raise
                return await workflow.execute_activity('fail_native_job',job_id,start_to_close_timeout=timedelta(seconds=30),schedule_to_close_timeout=timedelta(minutes=5),retry_policy=RetryPolicy(maximum_attempts=3))
            if native_no_retry and result==QUEUE_DEADLINE_EXPIRED:
                return await workflow.execute_activity('fail_native_job',args=[job_id,'native_queue_timeout'],start_to_close_timeout=timedelta(seconds=30),schedule_to_close_timeout=timedelta(minutes=5),retry_policy=RetryPolicy(maximum_attempts=3))
            if not native_no_retry or result!=WAITING_FOR_CAPACITY:return result
            # This marker can be returned only before acquiring an execution
            # lease. A durable queue timer does not spend the inference budget
            # and never repeats a claimed native inference activity.
            if queue_deadline is None:queue_deadline=workflow.now()+timedelta(seconds=NATIVE_QUEUE_SECONDS)
            await workflow.sleep(timedelta(seconds=NATIVE_QUEUE_POLL_SECONDS))

    async def _finalize_calculator(self,job_id,reason):
        # Financial-writer unavailability must remain a durable retry, not a
        # completed workflow with an abandoned hold. This never runs inference.
        return await workflow.execute_activity('finalize_calculator_job',args=[job_id,reason],
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1),maximum_interval=timedelta(seconds=30),maximum_attempts=0))

    async def _run_calculator(self,job_id,max_execution_seconds):
        while True:
            try:
                result=await workflow.execute_activity('execute_existing_job',args=[job_id,True,True],
                    start_to_close_timeout=timedelta(seconds=max_execution_seconds+60),
                    schedule_to_close_timeout=timedelta(seconds=max_execution_seconds+300),
                    heartbeat_timeout=timedelta(seconds=15),retry_policy=RetryPolicy(maximum_attempts=1))
            except ActivityError as error:
                if is_cancelled_exception(error):raise asyncio.CancelledError() from error
                # The next activity observes/claims the durable checkpoint; it
                # cannot repeat an accepted or uncertain model phase.
                result=CALCULATOR_RECOVERY_PENDING
            if result in {'completed','partial','failed','cancelled'}:return result
            if result==CALCULATOR_SAFETY_HELD:return 'validating'
            if result in {CALCULATOR_DEADLINE_EXPIRED,QUEUE_DEADLINE_EXPIRED,CALCULATOR_FINALIZATION_REQUIRED}:
                reason={CALCULATOR_DEADLINE_EXPIRED:'calculator_deadline_expired',QUEUE_DEADLINE_EXPIRED:'calculator_queue_timeout',
                        CALCULATOR_FINALIZATION_REQUIRED:'calculator_activity_lost'}[result]
                finalized=await self._finalize_calculator(job_id,reason)
                if finalized in {'completed','partial','failed','cancelled'}:return finalized
            # Any active/unknown state stays durable rather than completing.
            await workflow.sleep(timedelta(seconds=NATIVE_QUEUE_POLL_SECONDS))


def _calculator_payload(payload):
    """Recognize immutable accepted identity without requiring current serving rights."""
    from services.workers import fixed_tools
    if (not isinstance(payload,dict) or payload.get('mode')!='text'
        or payload.get('route') not in {'native-vllm-text','native-sglang-text','fixture-vllm'}
        or not isinstance(payload.get('parameters'),dict)
        or payload['parameters'].get('tool_preset')!=fixed_tools.PRESET_ID
        or 'output_preset' in payload['parameters']):return False
    try:
        profile=fixed_tools.validate_profile(payload.get('tool_profile'))
        if payload.get('tool_profile_sha256')!=fixed_tools.digest(profile):return False
        caps=payload.get('limits',{})
        if caps.get('max_input_tokens')!=8000 or type(caps.get('max_input_tokens')) is not int:return False
        fixed_tools.parameters(payload['parameters'],{'input_tokens':8000,'output_tokens':caps.get('max_output_tokens')})
        if profile['synthetic']:
            return (payload.get('capability_id',payload.get('id')),payload['route'],payload.get('model_id'),
                    payload.get('release_id'),payload.get('environment_profile'))==(
                    'text-standard','fixture-vllm','text-standard','fixture-text-v1','cpu-dev')
        if payload.get('environment_profile')!='gpu-staging' or profile['engine']!=('sglang' if payload['route']=='native-sglang-text' else 'vllm'):return False
        return all(payload.get('runtime_image_digest' if key=='image_digest' else key)==profile[key]
                   for key in fixed_tools.PINS if key!='engine')
    except (ValueError,TypeError,KeyError,AttributeError):return False


def _calculator_observation(job_id):
    from services.api.db import transaction
    from services.api import jobs,config
    with transaction() as conn:
        scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(job_id,)).fetchone()
        if not scope:raise ValueError('Job does not exist')
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
        job=jobs.internal_job(conn,scope['workspace_id'],job_id,True)
        if not _calculator_payload(job['payload']):raise ValueError('Calculator recovery requires an accepted fixed calculator identity')
        if job['state'] in config.TERMINAL:return job['state']
        outbox=conn.execute('SELECT done FROM outbox WHERE job_id=%s FOR UPDATE',(job_id,)).fetchone()
        if outbox and outbox['done']:
            return CALCULATOR_SAFETY_HELD if _calculator_held_proof(conn,job) else CALCULATOR_FINALIZATION_REQUIRED
        origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(job_id,)).fetchone()
        if origin:
            now=conn.execute('SELECT clock_timestamp() AS at').fetchone()['at']
            if not origin['created_at']<=now<origin['created_at']+timedelta(seconds=180):return CALCULATOR_DEADLINE_EXPIRED
        return CALCULATOR_RECOVERY_PENDING


def _calculator_held_proof(conn,job):
    """Static ciphertext/checkpoint proof; no inference or renewed serving rights."""
    from services.api import calculator_checkpoints as checkpoints,crypto
    if job['state']!='validating' or not isinstance(job.get('error'),dict) or job['error'].get('code')!='safety_review_required':return False
    details=job['error'].get('details')
    case_id=details.get('case_id') if isinstance(details,dict) else None
    if not isinstance(case_id,str) or not 1<=len(case_id)<=160 or not conn.execute("SELECT 1 FROM safety_cases WHERE id=%s AND job_id=%s AND workspace_id=%s AND phase='output' AND status IN ('review','appealed')",(case_id,job['id'],job['workspace_id'])).fetchone():return False
    held=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s FOR UPDATE',(job['id'],)).fetchone()
    if not held:return False
    try:
        origin=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s FOR UPDATE',(job['id'],)).fetchone()
        if (not origin or origin['workspace_id']!=job['workspace_id'] or origin['route']!=job['payload']['route']
            or origin['request_hash']!=checkpoints._workflow_hash(job['payload'],origin['created_at'])):return False
        call=checkpoints._read_completed(conn,job,checkpoints.CALL)
        final=checkpoints._read_completed(conn,job,checkpoints.FINAL)
        value=crypto.open_json(held['result_ciphertext'],context='quarantined-job:'+job['workspace_id']+':'+job['id'])
        total={key:call['usage'][key]+final['usage'][key] for key in ['input_tokens','output_tokens','cached_tokens']}
        total['authoritative']=True
        return (isinstance(value,dict) and value.get('text')==final['value']['answer']
                and value.get('tool_result')==call['value']['tool_result'] and value.get('usage')==total)
    except (ValueError,TypeError,KeyError,AttributeError,UnicodeError):return False


@activity.defn(name='finalize_calculator_job')
async def finalize_calculator_job(job_id:str,reason_code:str='calculator_activity_lost')->str:
    """Controller-authorized release, independent of a superseded worker token."""
    from services.api.db import transaction
    from services.api import jobs,config,operations
    reasons={'calculator_activity_lost','calculator_queue_timeout','calculator_cancelled','calculator_deadline_expired'}
    if not isinstance(reason_code,str) or reason_code not in reasons:raise ValueError('Invalid calculator finalization reason')
    with transaction() as conn:
        scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(job_id,)).fetchone()
        if not scope:raise ValueError('Job does not exist')
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
        job=jobs.internal_job(conn,scope['workspace_id'],job_id,True)
        if not _calculator_payload(job['payload']):raise ValueError('Only accepted fixed calculator jobs can be finalized')
        if job['state'] in config.TERMINAL:return job['state']
        operations.assert_writer(conn)
        if reason_code in {'calculator_queue_timeout','calculator_deadline_expired'}:
            origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s FOR UPDATE',(job_id,)).fetchone()
            now=conn.execute('SELECT clock_timestamp() AS at').fetchone()['at']
            if origin:
                if origin['created_at']<=now<origin['created_at']+timedelta(seconds=180):return CALCULATOR_RECOVERY_PENDING
                reason_code='calculator_deadline_expired'
            elif reason_code=='calculator_deadline_expired' or now<job['created_at']+timedelta(seconds=NATIVE_QUEUE_SECONDS):
                return CALCULATOR_RECOVERY_PENDING
        if reason_code=='calculator_cancelled':
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job_id,))
            result=jobs.terminal(conn,job['workspace_id'],job_id,'cancelled')
        else:
            result=jobs.terminal(conn,job['workspace_id'],job_id,'failed',error={
                'code':reason_code,'message':'Calculator execution did not finish within its durable workflow. Your hold was released; no model phase was resubmitted.'})
        operations.assert_writer(conn)
        return result['state']

def execution_options(payload):
    route=payload.get('route','')
    if route=='native-maya-tts':
        from services.workers.media.native.maya import CAPABILITY, EXECUTION_SECONDS
        limits=payload.get('limits')
        if payload.get('capability_id')!=CAPABILITY or payload.get('mode')!='speech' or payload.get('environment_profile')!='gpu-staging' or not isinstance(limits,dict) or type(limits.get('max_execution_seconds'))is not int or limits['max_execution_seconds']!=EXECUTION_SECONDS:
            raise ValueError('Invalid accepted Bengali stock-voice execution budget')
        return EXECUTION_SECONDS,True
    if route=='native-kandinsky-video-720':return 900,True
    if route=='native-kandinsky-video-hd':
        from services.workers.media.native.video_hd import profile
        expected=profile(payload.get('capability_id'))['execution_seconds']
        limits=payload.get('limits')
        if not isinstance(limits,dict) or type(limits.get('max_execution_seconds'))is not int or limits['max_execution_seconds']!=expected:
            raise ValueError('Invalid accepted native HD execution budget')
        return expected,True
    if route=='native-conditioned-video':
        from services.api.conditioning import accepted_execution_seconds
        return accepted_execution_seconds(payload),True
    return 600,route.startswith('native-') or route in {'trained-smollm-cpu','trained-private-smollm-cpu'}

@activity.defn(name='fail_native_job')
async def fail_native_job(job_id:str,reason_code:str='native_activity_lost')->str:
    """Reconcile a lost native activity without starting another inference."""
    from services.api.db import transaction
    from services.api import jobs,config
    messages={'native_activity_lost':'Native execution did not finish with a validated result. Your hold was released; no inference was restarted.','native_queue_timeout':'No native execution slot became available within the local queue limit. Your hold was released.','native_cancelled':'Native work was cancelled and its hold was released.'}
    if not isinstance(reason_code,str) or reason_code not in messages:raise ValueError('Invalid native finalization reason')
    with transaction() as conn:
        scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(job_id,)).fetchone()
        if not scope:raise ValueError('Job does not exist')
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
        job=jobs.internal_job(conn,scope['workspace_id'],job_id,True)
        if job['state'] in config.TERMINAL:return job['state']
        _,native=execution_options(job['payload'])
        if not native:raise ValueError('Only native activity failure is eligible')
        if reason_code=='native_cancelled':
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job_id,))
            return jobs.terminal(conn,job['workspace_id'],job_id,'cancelled')['state']
        result=jobs.terminal(conn,job['workspace_id'],job_id,'failed',error={'code':reason_code,'message':messages[reason_code]})
        return result['state']

@activity.defn(name="execute_existing_job")
async def execute_existing_job(job_id:str,wait_for_capacity:bool=False,calculator_recovery:bool=False)->str:
    from services.api.db import transaction
    from services.api import config,jobs
    from services.api.worker import execute,claim
    if type(wait_for_capacity)is not bool or type(calculator_recovery)is not bool:raise ValueError('Invalid activity capacity policy')
    if calculator_recovery:
        observed=_calculator_observation(job_id)
        if observed!=CALCULATOR_RECOVERY_PENDING:return observed
    with transaction() as conn:
        row=conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE",(job_id,)).fetchone()
        if not row:raise ValueError("Job does not exist")
        if row["state"] in config.TERMINAL:return row["state"]
        existing_payload=row['payload']
        if calculator_recovery and not _calculator_payload(existing_payload):raise ValueError('Calculator recovery identity changed')
        if wait_for_capacity and not calculator_recovery and not execution_options(existing_payload)[1]:raise ValueError('Only native work uses explicit capacity waiting')
        start_before=row['created_at']+timedelta(seconds=NATIVE_QUEUE_SECONDS) if wait_for_capacity else None
        if calculator_recovery and conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s',(job_id,)).fetchone():start_before=None
    row=claim(job_id=job_id,start_before=start_before) if wait_for_capacity else claim(job_id=job_id)
    if not row:
        if wait_for_capacity or calculator_recovery:
            with transaction() as conn:expired=start_before is not None and conn.execute('SELECT clock_timestamp()>=%s AS expired',(start_before,)).fetchone()['expired']
            return QUEUE_DEADLINE_EXPIRED if expired else CALCULATOR_RECOVERY_PENDING if calculator_recovery else WAITING_FOR_CAPACITY
        raise RuntimeError('Another activity still owns the unexpired execution lease')
    task=asyncio.create_task(asyncio.to_thread(execute,row))
    try:
        while not task.done():
            activity.heartbeat("executing")
            await asyncio.wait({task},timeout=2)
        await task
    except asyncio.CancelledError:
        if calculator_recovery:await asyncio.shield(finalize_calculator_job(job_id,'calculator_cancelled'))
        elif wait_for_capacity:await asyncio.shield(fail_native_job(job_id,'native_cancelled'))
        else:
            # The synchronous legacy worker settles intent at its checkpoint.
            with transaction() as conn:conn.execute("UPDATE jobs SET cancel_requested=true WHERE id=%s",(job_id,))
        raise
    if calculator_recovery:return _calculator_observation(job_id)
    with transaction() as conn:
        current=conn.execute("SELECT state,reconciling,payload->>'route' AS route FROM jobs WHERE id=%s",(job_id,)).fetchone()
        if current['state'] not in config.TERMINAL and current['reconciling'] and current['route'] in {'live-provider-runway','live-provider-vertex-lyria'}:
            # The next activity reconciles the original durable supplier intent.
            # Returning an active state would complete the workflow and strand
            # its hold after the current lease/backoff expires.
            raise RuntimeError('The original provider operation still requires reconciliation')
        return current['state']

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
        args=[item['job_id'],budget,native]
        if _calculator_payload(item['payload']):args.append(True)
        await client.start_workflow(TulsheJob.run,args=args,id=workflow_id,task_queue=f"tulshe-{item['task_queue']}")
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
        async with Worker(client,task_queue=f"tulshe-{args.queue}",workflows=[TulsheJob],activities=[execute_existing_job,fail_native_job,finalize_calculator_job],max_concurrent_activities=4):await asyncio.Event().wait()
    else:
        while True:
            worked=await relay_once(client,args.job_id)
            if args.once:return
            if not worked:await asyncio.sleep(.25)

if __name__=="__main__":asyncio.run(main())
