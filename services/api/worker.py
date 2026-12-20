"""Durable dispatcher for explicit fixture and pinned private engine routes."""
import argparse
from copy import deepcopy
import hashlib
import shutil
import time
import threading
import os
import json
import re
from datetime import datetime,timedelta,timezone
from . import config,jobs,assets,object_store,capacity,activity
from .db import transaction,now,uid,jsonb

def cancelled(ident):
    with transaction() as conn:
        row=conn.execute("SELECT state,cancel_requested,payload FROM jobs WHERE id=%s",(ident,)).fetchone()
        if not row or row["cancel_requested"] or row["state"] in config.TERMINAL:return True
        if row['payload'].get('internal_purpose')=='model_lab':
            from .model_lab import child_live
            return not child_live(conn,ident,row['payload'])
        if row['payload'].get('internal_purpose')=='model_lab_campaign':
            from .model_lab_campaigns import child_live
            return not child_live(conn,ident,row['payload'])
        if row['payload'].get('internal_purpose')=='model_lab_production':
            from .model_lab_production_jobs import child_live
            return not child_live(conn,ident,row['payload'])
        if row['payload'].get('chat')or 'private_chat_ids'in row['payload']:
            from .chat_jobs import runtime_live
            return not runtime_live(conn,row['payload'])
        return False

class LeaseLost(RuntimeError):pass
class _ClaimWindowClosed(Exception):pass

PROGRESS_PHASES={'preparing':0,'text_encoding':1,'denoising':2,'encoding':3,'completed':4,'failed':4,'cancelled':4}

def _progress(job,value):
    """Project measured native work through the same scoped execution fence."""
    if not job.get('_lease_token') or not isinstance(value,dict) or set(value)!={'phase','completed_units','total_units'}:return False
    phase=value['phase'];completed=value['completed_units'];total=value['total_units']
    if not isinstance(phase,str) or phase not in PROGRESS_PHASES or type(completed)is not int or type(total)is not int or not 0<=completed<=total or not 1<=total<=1000000:return False
    with transaction() as conn:
        workspace=conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],)).fetchone()
        if not workspace:return False
        row=conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s FOR UPDATE',(job['id'],job['workspace_id'])).fetchone()
        if not row or row['state'] not in {'processing','validating'} or row['cancel_requested'] or not _owns(conn,job):return False
        accepted=row['payload']
        if accepted.get('route')!='native-conditioned-video' or accepted.get('conditioning',{}).get('target')!='wan22-performer' or total!=2*accepted.get('parameters',{}).get('num_inference_steps',40):return False
        from .operations import control
        from .rights import withdrawn
        if control(conn,accepted,accepted=True) or withdrawn(conn,accepted):return False
        previous=jobs.last_progress(conn,job['id'])
        if previous is not None:
            if value==previous:return True
            if total!=previous['total_units'] or completed<previous['completed_units'] or PROGRESS_PHASES[phase]<PROGRESS_PHASES.get(previous['phase'],100):return False
        jobs.emit(conn,job['id'],'progress',{'progress':dict(value)})
        return True

def failure_details(error):
    """Keep a bounded native status code after private payload cleanup."""
    from services.workers.media.native.validation import MediaError
    details={'class':type(error).__name__}
    if isinstance(error,MediaError) and isinstance(error.code,str) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,79}',error.code):
        details['reason_code']=error.code
    return details

def _terminal_options(job):
    from .fixed_tools import selected
    payload=job.get('payload',{})
    return {'expected_worker_lease':job.get('_lease_token')} if payload.get('internal_purpose')in{'model_lab','model_lab_campaign'}or payload.get('chat')or 'private_chat_ids'in payload or selected(payload) or payload.get('route','').startswith('live-provider-text-') or payload.get('route') in {'native-private-adapter','native-maya-tts','native-diffusers-pair-image','native-story-video'} or payload.get('mode') in {'research_brief','deep_research'} else {}


def _text_intent(job, *, structured=False):
    """Freeze the accepted profile into the existing no-repeat inference intent."""
    q=job['payload']
    with transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
        current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
        if not _owns(conn,job):raise LeaseLost('Text dispatch lease was superseded')
        request_hash=q['input_digest']
        sglang=jobs.public_text_profile(q)
        if sglang:
            if current['state'] in config.TERMINAL or current['cancel_requested']:raise InterruptedError('Text work was cancelled before dispatch')
            sglang.assert_current(current['payload'])
            if (current['payload'].get('text_profile_sha256')!=q.get('text_profile_sha256')
                    or current['payload']['input_digest']!=q['input_digest']):
                raise ValueError('The accepted text profile or input changed before dispatch')
        if structured:
            from . import fixed_json
            if current['state'] in config.TERMINAL or current['cancel_requested']:raise InterruptedError('JSON work was cancelled before dispatch')
            fixed_json.assert_current(current['payload'])
            if (fixed_json.protocol.digest(current['payload'].get('output_profile'))!=fixed_json.protocol.digest(q.get('output_profile'))
                    or current['payload']['input_digest']!=q['input_digest']):
                raise fixed_json.protocol.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
            from .db import digest
            request_hash=digest({'input_digest':q['input_digest'],'output_profile':q['output_profile']})
        if sglang:
            from .db import digest
            request_hash=digest({'input_digest':q['input_digest'],'text_profile_sha256':q['text_profile_sha256'],
                                 **({'output_profile':q['output_profile']} if structured else {})})
        inserted=conn.execute("INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id",(job['id'],job['workspace_id'],q['route'],request_hash,job.get('_lease_token'))).fetchone()
        if not inserted:raise ValueError('A durable inference intent already exists; never dispatch a second inference after lease failover')

def attempt_folder(job):
    return config.DATA_ROOT/'scratch'/job['id']/job.get('_lease_token','controlled-direct')

def _owns(conn,job):
    token=job.get('_lease_token')
    if not token:return True # Direct, explicitly controlled owner tests.
    return bool(conn.execute('SELECT 1 FROM outbox WHERE job_id=%s AND lease_token=%s AND done=false AND lease_until>clock_timestamp()',(job['id'],token)).fetchone())

def claim(queue=None,job_id=None,*,start_before=None):
    if start_before is not None:
        if not isinstance(start_before,datetime) or start_before.utcoffset() is None:raise ValueError('Claim cutoff must be an aware absolute datetime')
        start_before=start_before.astimezone(timezone.utc)
    try:return _claim(queue,job_id,start_before)
    except _ClaimWindowClosed:return None

def _claim(queue,job_id,start_before):
    with transaction() as conn:
        from .operations import assert_writer
        assert_writer(conn)
        # The generic dispatcher must inspect the full bounded admission set:
        # a saturated pool cannot hide another pool behind its first50 rows.
        candidates=conn.execute("SELECT o.job_id,j.workspace_id FROM outbox o JOIN jobs j ON j.id=o.job_id WHERE o.done=false AND (o.workflow_id IS NULL OR o.job_id=%s) AND (%s::text IS NULL OR o.job_id=%s) AND (%s::text IS NULL OR o.task_queue=%s) AND (o.lease_until IS NULL OR o.lease_until<=clock_timestamp()) AND j.state NOT IN ('completed','partial','failed','cancelled') ORDER BY o.virtual_finish,o.attempts,o.created_at LIMIT %s",(job_id,job_id,job_id,queue,queue,capacity.MAX_ADMITTED_JOBS)).fetchall()
        for item in candidates:
            # Match admission/cancel/settlement order. Locking outbox before job
            # can deadlock a queued cancellation which already owns the job.
            workspace=conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE SKIP LOCKED",(item["workspace_id"],)).fetchone()
            if not workspace:continue
            job=conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE",(item["job_id"],)).fetchone()
            outbox=conn.execute("SELECT * FROM outbox WHERE job_id=%s FOR UPDATE",(item["job_id"],)).fetchone()
            from . import execution_accounting
            instant=execution_accounting.db_clock(conn)
            if job["state"] in config.TERMINAL or outbox["done"] or (outbox["workflow_id"] is not None and job_id!=job['id']) or (outbox["lease_until"] is not None and outbox["lease_until"]>instant):continue
            if start_before is not None and not conn.execute('SELECT clock_timestamp()<%s AS open',(start_before,)).fetchone()['open']:raise _ClaimWindowClosed()
            from . import model_lab_production_jobs as production_jobs
            if not production_jobs.recovery_claimable(conn,job,outbox) and not capacity.claimable(conn,job,outbox):continue
            updated=execution_accounting.grant(conn,job,outbox,start_before=start_before)
            # claimable advances the fair-share clock and may lazily create a
            # capacity row. Crossing the cutoff must roll those changes back,
            # not merely skip the processing transition below.
            if not updated:raise _ClaimWindowClosed()
            if job["state"]=="queued":
                conn.execute("UPDATE jobs SET state='processing' WHERE id=%s",(job["id"],))
                jobs.emit(conn,job["id"],"state",{"state":"processing","step":"Starting the pinned worker"})
            job['_lease_token']=updated['lease_token']
            return job
        return None

def _token(ident,piece,job=None):
    with transaction() as conn:
        # Stream writes participate in the same workspace -> job order as stop,
        # cancel and settlement. A job-first token write can deadlock a stop
        # which already owns the workspace mutation lock.
        workspace=job.get('workspace_id') if job else None
        if not workspace:
            scope=conn.execute('SELECT workspace_id FROM jobs WHERE id=%s',(ident,)).fetchone()
            if not scope:return False
            workspace=scope['workspace_id']
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
        row=conn.execute("SELECT state,payload FROM jobs WHERE id=%s AND workspace_id=%s FOR UPDATE",(ident,workspace)).fetchone()
        if not row or row["state"] in config.TERMINAL:return False
        if row['payload'].get('chat')or 'private_chat_ids'in row['payload']:
            from .chat_jobs import runtime_live
            if not runtime_live(conn,row['payload']):
                conn.execute("UPDATE jobs SET output_text='',result=NULL WHERE id=%s",(ident,))
                if job:job['_held_chunks']=[]
                return False
        if job and not _owns(conn,job):raise LeaseLost('A newer worker owns this attempt')
        if not jobs.text_profile_current(row['payload']):
            if job:job['_held_chunks']=[]
            _withdrawn_text(conn,job or {'id':ident,'workspace_id':workspace})
            return False
        if job:
            from .operations import control
            from .rights import withdrawn
            if control(conn,job['payload'],accepted=True) or withdrawn(conn,job['payload']):
                conn.execute("UPDATE jobs SET output_text='',result=NULL WHERE id=%s",(ident,))
                job['_held_chunks']=[]
                return False
        if job and job.get('_hold_text'):
            job.setdefault('_held_chunks',[]).append(piece)
            return True
        conn.execute("UPDATE jobs SET output_text=output_text||%s WHERE id=%s",(piece,ident))
        jobs.emit(conn,ident,"token",{"text":piece})
        if job and job.get('_telemetry'):
            from observability.telemetry import token_observed
            token_observed(job['_telemetry'])
        return True

def execute(job):
    """Renew a fenced lease while slow engine or codec calls are in flight."""
    stop=threading.Event();lost=threading.Event()
    from . import model_lab_phase_timing as phase_timing
    phase_intent=None
    try:phase_intent=phase_timing.worker_begin(job)
    except Exception:pass # An unavailable collector never manufactures a receipt or changes job success.
    from . import model_lab_coordinator_timing as coordinator_timing
    coordinator_intent=None
    try:coordinator_intent=coordinator_timing.worker_begin(job)
    except Exception:pass # Collection cannot admit or fail the original job.
    phase_failed=True
    from observability.telemetry import job_started,job_finished
    job['_telemetry']=job_started(job)
    job['_hold_text']=os.getenv('TULSHE_SAFETY_MODE','development' if config.PROFILE=='cpu-dev' else 'required')!='development'
    def renew():
        while not stop.wait(10):
            try:
                with transaction() as conn:
                    from .operations import assert_writer
                    assert_writer(conn)
                    from .execution_accounting import renew as renew_lease
                    updated=renew_lease(conn,job['id'],job.get('_lease_token'))
                if not updated:lost.set();return
            except Exception:lost.set();return
    heartbeat=threading.Thread(target=renew,daemon=True)
    if job.get('_lease_token'):heartbeat.start()
    try:
        value=_execute(job,lost);phase_failed=False
        return value
    except LeaseLost:
        from .fixed_tools import selected
        if not selected(job['payload']) and not job['payload'].get('route','').startswith('live-provider-text-') and job['payload'].get('mode') not in {'research_brief','deep_research'} and job['payload'].get('route') not in {'native-maya-tts','native-diffusers-pair-image','native-story-video'}:raise
        # A worker refund can lose its lease while waiting for a credit lot.
        # The transaction has rolled back; a current owner decides the outcome.
        return
    finally:
        stop.set();heartbeat.join(timeout=1) if heartbeat.is_alive() else None
        try:
            with transaction() as conn:current=jobs.internal_job(conn,job['workspace_id'],job['id'])
            job_finished(job['_telemetry'],current['state'],charged_credits=current['charged_credits'],usage=(current['result'] or {}).get('usage'))
        except Exception:pass # Observability never becomes an alternate financial authority.
        try:coordinator_timing.worker_finish(job,coordinator_intent,lost=lost.is_set(),heartbeat_alive=heartbeat.is_alive(),failed=phase_failed)
        except Exception:pass # Canonical cleanup ACK; other optional clock persistence is excluded.
        try:phase_timing.worker_finish(job,phase_intent,lost=lost.is_set(),heartbeat_alive=heartbeat.is_alive(),failed=phase_failed)
        except Exception:pass # Last finally boundary; a missing ACK is never backfilled.

def _execute(job,lost):
    ident=job["id"];workspace=job["workspace_id"];q=job["payload"]
    from . import fixed_json,fixed_tools
    structured=fixed_json.selected(q);tool_workflow=fixed_tools.selected(q)
    if structured or tool_workflow:job['_hold_text']=True
    from .provider_runtime import is_live
    from .external_text import selected as external_text_selected
    external_text=external_text_selected(q) and q['environment_profile']=='provider-staging'
    live_provider=is_live(q) and q['environment_profile']=='provider-staging'
    external_provider=live_provider or external_text
    provider_recovery=False
    if external_provider:
        with transaction() as connection:
            provider_recovery=bool(connection.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone())
    def interrupted():return lost.is_set() or cancelled(ident)
    native_image=q['mode']=='image' and q['route']=='native-diffusers-image' and q['environment_profile']=='gpu-staging'
    native_pair=q['mode']=='image' and q['route']=='native-diffusers-pair-image' and q['environment_profile']=='gpu-staging'
    trained_text=q['mode']=='text' and q['route']=='trained-smollm-cpu' and q['environment_profile']=='cpu-pretrained-staging'
    private_text=q['mode']=='text' and q['route']=='trained-private-smollm-cpu' and q['environment_profile']=='cpu-private-pretrained-staging'
    native_private=q['route']=='native-private-adapter'and q['environment_profile']=='gpu-staging'
    if native_private and q['mode']=='text':job['_hold_text']=True
    sglang_text=jobs.public_text_profile(q)
    native_text=(q['mode']=='text' and (q['route'],q['environment_profile']) in {('native-vllm-text','gpu-staging'),('native-sglang-text','gpu-staging'),('native-sglang-text-64k-bf16','gpu-staging-64k-bf16'),('native-dedicated-text','gpu-dedicated-cache')}) or trained_text or private_text
    native_maya=q['mode']=='speech' and q['route']=='native-maya-tts' and q['environment_profile']=='gpu-staging'
    native_speech=q['mode']=='speech' and q['route']=='native-qwen3-tts' and q['environment_profile']=='gpu-staging'
    native_media=q['environment_profile']=='gpu-staging' and (q['mode'],q['route']) in {('song','native-acestep-music'),('video','native-kandinsky6-video'),('effects','native-moss-effects')}
    native_video720=q['environment_profile']=='gpu-staging' and q['route']=='native-kandinsky-video-720' and q['mode']=='video'
    native_video_hd=q['environment_profile']=='gpu-staging' and q['route']=='native-kandinsky-video-hd' and q['mode']=='video'
    native_music120=q['environment_profile']=='gpu-staging' and q['route']=='native-acestep-music-120' and q['mode']=='song'
    native_story=q['environment_profile']=='gpu-staging' and q['route']=='native-story-video' and q['mode']=='video'
    production_recovery=False
    if native_story and q.get('internal_purpose')=='model_lab_production':
        with transaction()as conn:production_recovery=bool(conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone())
    native_conditioned=q['environment_profile']=='gpu-staging' and q['route']=='native-conditioned-video' and q['mode']=='video'
    live_research='research' in q['mode'] and q['route']=='wikipedia-readonly' and q['environment_profile']=='live-read-only'
    model_research='research' in q['mode'] and q['route']=='wikipedia-qwen38-research' and q['environment_profile']=='research-staging'
    original_reasoning=q['mode']=='research_brief' and q['route']=='original-corpus-qwen38-reasoning' and q['environment_profile']=='research-original-staging'
    web_reasoning='research' in q['mode'] and q['route']=='approved-web-qwen38-research' and q['environment_profile']=='research-staging'
    web_research='research' in q['mode'] and q['route']=='approved-web-readonly' and q['environment_profile']=='approved-web-read-only'
    document_research='research' in q['mode'] and q['route']=='workspace-documents-readonly'
    native_export=q['mode']=='export' and q['route']=='editor-export'
    result={"provenance":{"environment_profile":q['environment_profile'],"synthetic":not (native_private or native_maya or native_image or native_pair or native_text or native_speech or native_media or native_music120 or native_video720 or native_video_hd or native_conditioned or native_story or live_research or model_research or web_reasoning or original_reasoning or web_research or document_research or external_provider),"release_id":q["release_id"],"model_id":q['model_id'],"engine":q["route"]}}
    try:
        if interrupted() and not external_provider and not production_recovery:raise InterruptedError('Work was cancelled before worker execution')
        if external_provider and lost.is_set():raise LeaseLost('Provider execution lease was lost')
        from .operations import assert_route
        if not external_provider and not production_recovery:
            with transaction() as conn:assert_route(conn,q,accepted=True)
        if config.PROFILE!='cpu-dev' and q['environment_profile']=='cpu-dev' and not native_export:raise ValueError('Fixture generation is forbidden outside the explicit development profile')
        if document_research and q['environment_profile']!='workspace-documents-local':raise ValueError('The local workspace document profile changed')
        if q['environment_profile']!='cpu-dev' and not (native_private or native_maya or native_image or native_pair or native_text or native_speech or native_media or native_music120 or native_video720 or native_video_hd or native_conditioned or native_story or live_research or model_research or web_reasoning or original_reasoning or web_research or document_research or native_export or external_provider):raise ValueError('No qualified adapter for the pinned execution profile')
        if q['mode']=='text' and not provider_recovery:
            activity.record(job,activity.row('text-generation','Text generator','Generate the requested text','running',
                'The accepted text model is processing this request. Only its public response is streamed.',
                tool_name=q['route'],decision_summary=('Use the explicitly accepted model: '+q['model_id'])[:800]))
        elif q['mode'] in {'research_brief','deep_research'}:
            scope='English Wikipedia summaries' if live_research or model_research else 'the approved primary-source profile' if web_research or web_reasoning else 'the selected workspace documents' if document_research else 'the disclosed frozen corpus'
            activity.record(job,activity.row('research-plan','Research planner','Set source scope and budgets','completed',
                'Research is bounded to '+scope+'. Source citations and coverage limitations will accompany the report.',
                decision_summary='Use the accepted '+q['mode']+' profile; do not substitute an unapproved source or model.'))
            activity.record(job,activity.row('research-retrieval','Evidence retriever','Retrieve authorized evidence','running',
                'Starting retrieval within the accepted source, page and evidence limits.',tool_name=q['route']))
        elif q['mode'] in {'image','song','speech','effects','video'} and not provider_recovery and not production_recovery:
            from services.workers.media.scene_planning import plan_media,activity as scene_activity
            plan=plan_media(q);planned=scene_activity(plan)
            activity.record(job,activity.row('media-scene-plan','Media scene planner','Check the scene and audio brief','completed',planned['summary'],
                tool_name=plan['method'],decision_summary='Retain the selected model, prompt, lyrics, reference inputs and fixed generation settings. Missing scene details remain unspecified.'))
            result['provenance']['scene_planning']={**planned['details'],'method':plan['method']}
            activity.record(job,activity.row('media-generation','Media generator','Generate '+q['mode'],'running',
                'Generating with the accepted media model and the checked original brief.',tool_name=q['route']))
        if structured:
            fixed_json.assert_current(q)
            fixed_json.preflight(q,q['input']['prompt'],q['parameters'],workspace_id=workspace)
        if tool_workflow:
            fixed_tools.assert_current(q)
            fixed_tools.preflight(q,q['input']['prompt'],q['parameters'],workspace_id=workspace)
            result.update(fixed_tools.generate(job,cancelled=interrupted))
            with transaction() as conn:_finish(conn,job,result)
            return
        if sglang_text:
            sglang_text.assert_current(q)
            if not structured:
                from services.workers.text_preflight import input_tokens
                input_tokens(q['input']['prompt'],q,q['parameters'],workspace_id=workspace)
        if external_text:
            from .external_text import run as run_external_text
            from .provider_bridge import ProviderPending,defer
            job['_hold_text']=True
            def external_cancelled():
                if lost.is_set():raise LeaseLost('Hosted text execution lease was lost')
                with transaction() as connection:
                    if not _owns(connection,job):raise LeaseLost('Hosted text execution lease was superseded')
                return interrupted()
            try:outcome=run_external_text(job,external_cancelled)
            except ProviderPending as pending:defer(job,pending.code);return
            with transaction() as conn:
                conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
                if not _owns(conn,job):raise LeaseLost('Hosted text publication lease was superseded')
                current=jobs.internal_job(conn,workspace,ident,True)
                if current['state']in config.TERMINAL:return
                if outcome is None:
                    jobs.terminal(conn,workspace,ident,'cancelled',**_terminal_options(job));return
                conn.execute('UPDATE jobs SET reconciling=false WHERE id=%s',(ident,))
                _finish(conn,job,outcome)
            return
        if live_provider:
            from .provider_bridge import run_live_provider,ProviderPending,defer
            def provider_cancelled():
                if lost.is_set():raise LeaseLost('Provider execution lease was lost')
                with transaction() as conn:
                    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,));current=jobs.internal_job(conn,workspace,ident,True)
                    if not _owns(conn,job):raise LeaseLost('Provider execution lease was superseded')
                    return current['cancel_requested'] or current['state'] in config.TERMINAL
            provider_cancelled()
            try:outcome=run_live_provider(job,provider_cancelled)
            except ProviderPending as pending:defer(job,pending.code);return
            if outcome is None:return
            path,mime,metadata,provider_result=outcome;result.update(provider_result)
            _publish(job,result,path,mime,metadata)
            return
        if native_private:
            from .native_private import generate
            private_result,path,mime,metadata=generate(job,interrupted)
            result.update(private_result)
            if path is not None:_publish(job,result,path,mime,metadata)
            else:
                with transaction()as conn:_finish(conn,job,result)
            return
        if native_text:
            from services.workers.text_client import generate_text
            _text_intent(job,structured=structured)
            if trained_text or private_text:
                if private_text:from ml.private_client import generate
                else:from ml.pretrained_client import generate
                result.update(generate(q['input']['prompt'],q['parameters'],job_id=ident,workspace_id=workspace,release_id=q['release_id'],checkpoint_digest=q['checkpoint_digest'],on_token=lambda piece:_token(ident,piece,job),cancelled=interrupted))
            else:
                cache_args={key:q[key] for key in ('cache_profile_id','cache_profile_digest','deployment_cell_id') if q.get(key)}
                if q['route']=='native-dedicated-text':cache_args['runtime_profile']='dedicated'
                if sglang_text:cache_args.update(runtime_profile=sglang_text.RUNTIME_PROFILE,text_profile_sha256=q['text_profile_sha256'])
                if structured:cache_args['output_profile']=q['output_profile']
                result.update(generate_text(q['input']['prompt'],q['parameters'],job_id=ident,workspace_id=workspace,request_id=ident,on_token=lambda piece:_token(ident,piece,job),cancelled=interrupted,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),tokenizer_digest=q.get('tokenizer_digest'),template_digest=q.get('template_digest'),upstream_revision=q.get('upstream_revision'),limits={'input_tokens':q['limits']['max_input_tokens'],'output_tokens':q['parameters'].get('max_output_tokens',q['limits']['max_output_tokens'])},**cache_args))
        elif native_story and q.get('internal_purpose')=='model_lab_production':
            from . import model_lab_production_jobs as production_jobs
            from services.workers.media.native.private_ltx_client import execute_variant, recover_variant
            with transaction()as conn:
                conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
                current=jobs.internal_job(conn,workspace,ident,True)
                if not _owns(conn,job):raise LeaseLost('Private production dispatch lease changed')
                if current['state']in config.TERMINAL:raise InterruptedError('Private production is already terminal')
                if not production_recovery:
                    if current['cancel_requested']:raise InterruptedError('Private production cancelled')
                    production_jobs.validate_accepted(conn,q)
                from .db import digest
                request_hash=digest({'input_digest':q['input_digest'],'context':q['model_lab_production_context']})
                inserted=conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token)VALUES(%s,%s,%s,%s,%s)ON CONFLICT DO NOTHING RETURNING job_id',
                    (ident,workspace,q['route'],request_hash,job.get('_lease_token'))).fetchone()
            path,mime,metadata=(execute_variant if inserted else recover_variant)(job,cancelled=interrupted)
            if mime!='video/mp4':raise ValueError('Private production requires a complete MP4')
            result['provenance'].update({k:q[k]for k in ('checkpoint_digest','runtime_image_digest','adapter_digest')})
            _publish(job,result,path,mime,metadata)
            return
        elif native_story:
            from . import story_video
            from .db import digest
            from services.workers.media.native.story_video_client import generate_story_video
            folder=attempt_folder(job);folder.mkdir(parents=True,mode=0o700,exist_ok=True);path=folder/'video.mp4'
            try:
                with story_video.local_sources(q)as sources:
                    with transaction()as conn:
                        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
                        current=jobs.internal_job(conn,workspace,ident,True)
                        if not _owns(conn,job):raise LeaseLost('Native video dispatch lease was superseded')
                        if current['state']in config.TERMINAL or current['cancel_requested']:raise InterruptedError('Native video was cancelled before dispatch')
                        if current['payload']!=q:raise ValueError('Accepted native video input changed before dispatch')
                        story_video.validate_accepted(conn,q)
                        request_hash=digest({key:q[key]for key in('input_digest','conditioning_refs','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')})
                        inserted=conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',
                            (ident,workspace,q['route'],request_hash,job.get('_lease_token'))).fetchone()
                        if not inserted:raise ValueError('The original native video inference intent exists; never redispatch')
                    from services.workers.media.native import story_video_spec as story_spec
                    accepted=story_spec.settings(q['capability_id'],q['input']['prompt'],q['parameters'])
                    plan=story_spec.scene_plan(q['input']['prompt'],accepted)
                    continuation=('LTX retains the original prompt and carries native video/audio latents between temporal windows.'if q['capability_id']=='video-ltx25'else'WAN uses explicit Scene/Shot source lines when supplied and composes newly generated shots with last-frame continuity.')
                    activity.record(job,activity.row('video-scene-plan','Video scene planner','Plan selected duration','completed',
                        f"Checked the {accepted['duration_seconds']}-second timeline with {len(plan['shots'])} source-bound segments. "+continuation,
                        decision_summary='Method: source-bound-shot-plan-v1. Model calls:0. No scene details were invented.'))
                    metadata=generate_story_video(q['input']['prompt'],q['parameters'],path,capability_id=q['capability_id'],job_id=ident,workspace_id=workspace,request_id=ident,
                        conditioning_refs=q['conditioning_refs'],reference=sources.get('reference'),master=sources.get('master'),master_offset_ms=q['input'].get('master_offset_ms',0),
                        model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q['checkpoint_digest'],runtime_image_digest=q['runtime_image_digest'],adapter_digest=q['adapter_digest'],cancelled=interrupted)
                result['provenance'].update({key:metadata[key]for key in('checkpoint_digest','runtime_image_digest','adapter_digest')})
                _publish(job,result,path,'video/mp4',metadata)
                return
            finally:shutil.rmtree(folder,ignore_errors=True)
        elif native_conditioned:
            from .conditioning import local_sources
            from services.workers.media.native.conditioned_client import generate_conditioned
            with transaction() as conn:
                conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
                jobs.internal_job(conn,workspace,ident,True)
                if not _owns(conn,job):raise LeaseLost('Conditioned dispatch lease was superseded')
                inserted=conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',(ident,workspace,q['route'],q['input_digest'],job.get('_lease_token'))).fetchone()
                if not inserted:raise ValueError('A durable conditioning intent already exists; never replay inference after failover')
            path=attempt_folder(job)/'video.mp4'
            with local_sources(q) as sources:
                metadata=generate_conditioned(q['input']['prompt'],q['parameters'],path,target=q['conditioning']['target'],job_id=ident,workspace_id=workspace,request_id=ident,reference=sources.get('reference'),master=sources.get('master'),conditioning_refs=q['conditioning_refs'],performer_consent=q['input'].get('performer_consent'),master_offset_ms=q['input'].get('master_offset_ms') or 0,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q['checkpoint_digest'],runtime_image_digest=q['runtime_image_digest'],conditioning_adapter_digest=q['conditioning_adapter_digest'],resource_pool_id=q.get('resource_pool_id'),max_execution_seconds=q['limits'].get('max_execution_seconds'),on_progress=(lambda value:_progress(job,value)) if q['conditioning']['target']=='wan22-performer' else None,cancelled=interrupted)
            metadata['source_assets']=[{'asset_id':ref['asset_id'],'sha256':ref['sha256']} for role,ref in q['conditioning_refs'].items() if role in {'reference','master'}]
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','conditioning_adapter_digest','conditioning_target')})
            _publish(job,result,path,'video/mp4',metadata)
            return
        elif native_pair:
            from . import image_pair
            from .db import digest
            from services.workers.image.pair_client import generate_pair_image
            from services.workers.image.validation import ImageError
            folder=attempt_folder(job)
            folder.mkdir(parents=True,mode=0o700,exist_ok=True)
            path=folder/'image.png'
            try:
                with image_pair.local_references(q) as references:
                    with transaction() as conn:
                        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
                        current=jobs.internal_job(conn,workspace,ident,True)
                        if not _owns(conn,job):raise LeaseLost('Pair-image dispatch lease was superseded')
                        if current['state'] in config.TERMINAL or current['cancel_requested']:
                            raise InterruptedError('Pair-image work was cancelled before native dispatch')
                        if current['payload']!=q:raise ImageError('IMAGE_PROFILE','The accepted pair-image input changed before dispatch')
                        image_pair.validate_accepted(conn,current['payload'])
                        request_hash=digest({'input_digest':q['input_digest'],'conditioning_refs':q['conditioning_refs'],
                                             'conditioning_adapter_digest':q['conditioning_adapter_digest'],
                                             'runtime_image_digest':q['runtime_image_digest'],'release_id':q['release_id']})
                        inserted=conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',
                                              (ident,workspace,q['route'],request_hash,job.get('_lease_token'))).fetchone()
                        if not inserted:raise ImageError('ATTEMPT_EXISTS','The original pair-image intent exists; never redispatch inference')
                    metadata=generate_pair_image(q['input']['prompt'],q['parameters'],path,request_id=ident,job_id=ident,
                        workspace_id=workspace,references=references,conditioning_refs=q['conditioning_refs'],
                        model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q['checkpoint_digest'],
                        runtime_image_digest=q['runtime_image_digest'],conditioning_adapter_digest=q['conditioning_adapter_digest'],
                        cancelled=interrupted)
                image_pair.validate_output_binding(q,metadata)
                result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest',
                    'upstream_revision','conditioning_adapter_digest','upstream_pipeline_sha256')})
                _publish(job,result,path,'image/png',metadata)
                return
            finally:
                shutil.rmtree(folder,ignore_errors=True)
        elif native_image:
            from services.workers.image.client import generate_image
            from . import image_edit
            folder=attempt_folder(job)
            path=folder/'image.png'
            kwargs=dict(capability_id=q['capability_id'],request_id=ident,job_id=ident,workspace_id=workspace,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),cancelled=interrupted)
            if image_edit.selected(q):
                with image_edit.local_reference(q) as reference:
                    metadata=generate_image(q['input']['prompt'],q['parameters'],path,reference=reference,conditioning_refs=q['conditioning_refs'],conditioning_adapter_digest=q['conditioning_adapter_digest'],**kwargs)
                image_edit.validate_output_binding(q,metadata)
            else:metadata=generate_image(q['input']['prompt'],q['parameters'],path,**kwargs)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision') if key in metadata})
            _publish(job,result,path,'image/png',metadata)
            return
        elif native_maya:
            from .maya import generate as generate_maya
            path=attempt_folder(job)/'speech.wav'
            metadata=generate_maya(job,path,cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision','adapter_digest','tokenizer_digest','template_digest','engineering_only','human_reviewed','quality_qualified') if key in metadata})
            _publish(job,result,path,'audio/wav',metadata)
            return
        elif native_speech:
            from services.workers.media.native.client import generate_speech
            path=attempt_folder(job)/'speech.wav'
            metadata=generate_speech(q['input']['prompt'],q['parameters'],path,job_id=ident,workspace_id=workspace,request_id=ident,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision') if key in metadata})
            _publish(job,result,path,'audio/wav',metadata)
            return
        elif native_video720:
            from .video720 import generate
            path=attempt_folder(job)/'video.mp4'
            metadata=generate(job,path,cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision','adapter_digest','native_720_generation','input_training_included') if key in metadata})
            _publish(job,result,path,'video/mp4',metadata)
            return
        elif native_video_hd:
            from .video_hd import generate
            path=attempt_folder(job)/'video.mp4'
            metadata=generate(job,path,cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision','adapter_digest','native_generation','native_720_generation','native_1080_generation','input_training_included') if key in metadata})
            _publish(job,result,path,'video/mp4',metadata)
            return
        elif native_music120:
            from .music120 import generate
            path=attempt_folder(job)/'audio.wav'
            metadata=generate(job,path,cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision','adapter_digest') if key in metadata})
            _publish(job,result,path,'audio/wav',metadata)
            return
        elif native_media:
            from services.workers.media.native import client_media
            generator={'song':client_media.generate_song,'video':client_media.generate_video,'effects':client_media.generate_effects}[q['mode']]
            mime='video/mp4' if q['mode']=='video' else 'audio/wav';path=attempt_folder(job)/('video.mp4' if q['mode']=='video' else 'audio.wav')
            metadata=generator(q['input']['prompt'],q['parameters'],path,job_id=ident,workspace_id=workspace,request_id=ident,lyrics=q['input'].get('lyrics',''),style=q['input'].get('style',''),model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision') if key in metadata})
            _publish(job,result,path,mime,metadata)
            return
        elif q['mode']=='export' and q['route']=='editor-export':
            from services.workers.media.editor import export
            path,mime,metadata=export(job,interrupted)
            result['provenance'].update(synthetic=False,engine='ffmpeg-editor-v1',license='Source rights and provenance retained in the export manifest')
            _publish(job,result,path,mime,metadata)
            return
        elif q["mode"]=="text":
            if structured:
                _text_intent(job,structured=True)
                result.update(fixed_json.fixture_result(q))
                with transaction() as conn:_finish(conn,job,result)
                return
            text="Welcome to Tulshe. This deterministic local response proves streaming, durable job history, and credit settlement. Your project is ready for a connected, qualified model.\n\nPrompt: "+q["input"]["prompt"]
            text=text[:q["parameters"].get("max_output_tokens",2000)]
            # The persisted prefix makes activity redelivery resume without duplicate text.
            with transaction() as conn:
                current=conn.execute("SELECT output_text FROM jobs WHERE id=%s",(ident,)).fetchone()["output_text"]
            if not text.startswith(current):raise ValueError("Stored output is incompatible with pinned fixture release")
            for pos in range(len(current),len(text),16):
                if interrupted() or not _token(ident,text[pos:pos+16],job):return
                time.sleep(.025)
            result["text"]=text
        elif "research" in q["mode"]:
            limits={**q["limits"],**q["parameters"]}
            if document_research:
                from .research_documents import load_documents
                from services.research.documents import run_document_research,component_pins
                if component_pins()!=q.get('research_document_pins'):raise ValueError('The accepted workspace document pipeline changed')
                with transaction() as conn:
                    from .document_lifecycle import live as documents_live
                    if not documents_live(conn,q):raise ValueError('An accepted workspace document is unavailable')
                    with load_documents(conn,workspace,q['project_id'],q.get('document_sources')) as documents:
                        result['report']=run_document_research(q['input']['prompt'],q['mode'],documents,cancelled=interrupted)
            elif original_reasoning:
                from services.research.frozen_reasoning import run_frozen_reasoning
                from .research_checkpoint import callbacks
                intent,complete=callbacks(job)
                report=run_frozen_reasoning(q['input']['prompt'],q['mode'],limits,expected_pins=q.get('research_model_pins'),
                    job_id=ident,workspace_id=workspace,model_intent=intent,model_result=complete,cancelled=interrupted)
                result['report']=report
                stages=report['model_stages'];usage=[s['usage']for s in stages if s.get('usage')]
                unknown=[s['stage']for s in stages if not s.get('usage')]
                result['usage']={k:sum(s[k]for s in usage)for k in ('input_tokens','output_tokens','total_tokens')}
                result['usage'].update(authoritative=not unknown,scope='completed_model_stages'if unknown else'all_model_stages',unknown_stages=unknown)
            elif web_reasoning:
                from services.research.web_reasoning import run_web_reasoning
                from .research_checkpoint import callbacks,tool_budget,budget_snapshot
                intent,complete=callbacks(job)
                report=run_web_reasoning(q['input']['prompt'],q['mode'],limits,expected_pins=q.get('research_model_pins'),
                    job_id=ident,workspace_id=workspace,model_intent=intent,model_result=complete,
                    tool_reserve=tool_budget(job),cancelled=interrupted)
                durable=budget_snapshot(ident);report['budget']['durable_attempts']=durable
                for kind,field in [('search','searches_used'),('page','pages_used'),('evidence_unit','evidence_units_used')]:
                    if kind in durable:report['budget'][field]=durable[kind]['used']
                result['report']=report
                stages=report['model_stages'];usage=[s['usage']for s in stages if s.get('usage')]
                unknown=[s['stage']for s in stages if not s.get('usage')]
                result['usage']={k:sum(s[k]for s in usage)for k in ('input_tokens','output_tokens','total_tokens')}
                result['usage'].update(authoritative=not unknown,scope='completed_model_stages'if unknown else'all_model_stages',unknown_stages=unknown)
            elif web_research:
                from services.research.web import run_web_research
                from .research_checkpoint import tool_budget,budget_snapshot
                if not isinstance(q.get('research_web_pins'),dict):raise ValueError('An accepted immutable research source policy is required')
                report=run_web_research(q['input']['prompt'],q['mode'],limits,expected_pins=q['research_web_pins'],cancelled=interrupted,tool_reserve=tool_budget(job))
                durable=budget_snapshot(ident);report['budget']['durable_attempts']=durable
                for kind,field in [('search','searches_used'),('page','pages_used'),('evidence_unit','evidence_units_used')]:
                    if kind in durable:report['budget'][field]=durable[kind]['used']
                result['report']=report
            elif model_research:
                from services.research.model import run_model_research,component_pins
                from .research_checkpoint import callbacks,tool_budget,budget_snapshot
                if component_pins()!=q.get('research_model_pins'):raise ValueError('Accepted research components differ from this executing pipeline')
                intent,complete=callbacks(job)
                report=run_model_research(q['input']['prompt'],q['mode'],limits,job_id=ident,workspace_id=workspace,cancelled=interrupted,model_intent=intent,model_result=complete,tool_reserve=tool_budget(job))
                durable=budget_snapshot(ident);report['budget']['durable_attempts']=durable
                for kind,field in [('search','searches_used'),('page','pages_used'),('evidence_unit','tokens_used')]:
                    if kind in durable:report['budget'][field]=durable[kind]['used']
                result['report']=report
                model_stages=report.get('model_stages',[])
                stages=[stage['usage'] for stage in model_stages if stage.get('usage')]
                unknown=[stage.get('stage',stage.get('id','unknown')) for stage in model_stages if not stage.get('usage')]
                result['usage']={key:sum(stage[key] for stage in stages) for key in ('input_tokens','output_tokens','total_tokens')}
                result['usage'].update(authoritative=not unknown,scope='completed_model_stages' if unknown else 'all_model_stages',unknown_stages=unknown)
            else:
                if live_research:from services.research.live import run_live_research as run_research
                else:from services.research.engine import run_research
                extra={'_search_intent':lambda _query:activity.record(job,activity.row('research-retrieval','Evidence retriever','Search approved Wikipedia sources','running','A bounded Wikipedia search has started. Captured summaries will be checked before publication.',tool_name='Wikipedia search'))} if live_research else {}
                result["report"]=run_research(q["input"]["prompt"],q["mode"],limits,cancelled=interrupted,**extra)
        else:
            if q["route"].startswith("fixture-provider"):
                from .provider_bridge import run_provider
                outcome=run_provider(job)
                if outcome is None:return
                result.update(outcome)
            from services.workers.media.codec import generate,describe
            params={**q["parameters"]}
            if q["capability_id"]=="video-quality":params["resolution"]="1080p"
            folder=attempt_folder(job)
            path,mime,metadata=generate(folder,q["mode"],params,cancelled=interrupted)
            manifest=describe(path,mime,metadata)
            manifest['license']='Synthetic local codec test; no generated speech, lyrics or model quality claim'
            _publish(job,result,path,mime,manifest)
            return
        with transaction() as conn:_finish(conn,job,result)
    except InterruptedError:
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
            current=jobs.internal_job(conn,workspace,ident,True)
            if _owns(conn,job):
                from . import model_lab_production_jobs as production_jobs
                if production_jobs.native_unresolved(conn,current):production_jobs.defer_recovery(conn,job)
                else:jobs.terminal(conn,workspace,ident,"cancelled",**_terminal_options(job))
    except LeaseLost:pass
    except Exception as exc:
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
            current=jobs.internal_job(conn,workspace,ident,True)
            if _owns(conn,job):
                error={"code":"worker_failed","message":"The worker could not validate a complete result. Your hold was released.","details":failure_details(exc)}
                from . import model_lab_production_jobs as production_jobs
                if production_jobs.native_unresolved(conn,current):production_jobs.defer_recovery(conn,job)
                elif tool_workflow:jobs.terminal(conn,workspace,ident,'failed',error=error,**_terminal_options(job))
                elif sglang_text and not jobs.text_profile_current(current['payload']):_withdrawn_text(conn,job)
                elif native_text and not structured and current['output_text']:jobs.terminal(conn,workspace,ident,'partial',0,{'text':current['output_text'],'provenance':result['provenance'],'notice':'Saved partial text; no automatic inference replay or charge without final usage.'},error)
                else:jobs.terminal(conn,workspace,ident,"failed",error=error,**_terminal_options(job))

def _publish(job,result,path,mime,metadata):
    """Commit verified bytes and result together, after cancellation arbitration."""
    q=job['payload'];ident=job['id'];workspace=job['workspace_id'];asset_id=uid('asset')
    from . import model_lab_production_jobs as production_jobs
    if production_jobs.selected(q):
        metadata=production_jobs.canonical_metadata(job,metadata)
        production_jobs.validate_file(job,path,metadata)
    from . import image_edit,image_pair,native_private
    reference_policy=image_pair if image_pair.selected(q) else image_edit
    manifest={**metadata,**result['provenance'],'schema_version':'1.0.0','asset_id':asset_id,'workspace_id':workspace,'project_id':q['project_id'],'job_id':ident,'capability_id':q['capability_id'],'created_at':now().isoformat(),'expires_at':(now()+timedelta(days=q['retention_days'])).isoformat()}
    object_key=f'{workspace}/{asset_id}';target=None;published=False
    try:
        from . import safety
        prior_scoped_scan=None
        if q.get('scoped_safety_case_intent_id'):
            from .model_lab_campaign_safety import reserve_output_scan
            prior_scoped_scan=reserve_output_scan(job,manifest)
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
            current=jobs.internal_job(conn,workspace,ident,True)
            if not _owns(conn,job):raise LeaseLost('Artifact scan lease was superseded')
            if current['state'] in config.TERMINAL:return
            if q['route']=='native-maya-tts':
                from .maya import validate_publication as validate_maya
                validate_maya(q,{'assets':[manifest]})
            if native_private.selected(q):
                native_private.assert_current(conn,q)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),native_private.source_expiry(q)).isoformat()
                native_private.validate_result(conn,q,{'assets':[manifest]})
            if reference_policy.selected(q):
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),reference_policy.source_expiry(q)).isoformat()
                reference_policy.validate_publication(conn,q,manifest)
            if q['route']=='editor-export':
                from .editing import validate_export,source_expiry
                validate_export(conn,{'id':workspace},q)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),source_expiry(conn,workspace,q)).isoformat()
            if q['route']=='native-story-video':
                from .story_video import validate_publication,source_expiry
                from . import model_lab_production_jobs as production_jobs
                if current['payload']!=q:raise ValueError('Accepted native video input changed before publication')
                if production_jobs.selected(q):production_jobs.validate_publication(conn,current,manifest)
                else:validate_publication(conn,q,manifest)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),source_expiry(q)).isoformat()
            if q['route']=='native-conditioned-video':
                from .conditioning import validate_accepted,source_expiry
                validate_accepted(conn,q)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),source_expiry(q)).isoformat()
            if q.get('chat_context_expires_at'):
                manifest['expires_at']=min(datetime.fromisoformat(manifest['expires_at'].replace('Z','+00:00')),datetime.fromisoformat(q['chat_context_expires_at'].replace('Z','+00:00'))).isoformat()
            decision=prior_scoped_scan or safety.check_output(conn,job,artifact_path=path,metadata=manifest)
            if q.get('internal_purpose')=='model_lab_production'and q.get('scoped_safety_case_intent_id'):
                from .model_lab_campaign_safety import record_output_scan
                scoped_safety=True if prior_scoped_scan else record_output_scan(conn,job,decision,manifest)
                if scoped_safety and(decision.qualified is not True or decision.status not in{'allow','block'}):
                    jobs.terminal(conn,workspace,ident,'failed',error={'code':'scoped_safety_unknown','message':'The original scoped safety scan was unqualified or undecided; output is protected.'},**_terminal_options(job));return
            if decision.status=='block':
                jobs.terminal(conn,workspace,ident,'failed',error={'code':'safety_blocked','message':'The result could not be published. Your hold was released.','details':decision.public()},**_terminal_options(job));return
        row={'id':asset_id,'workspace_id':workspace,'object_key':object_key,'mime_type':mime,'size_bytes':manifest['size_bytes'],'checksum':manifest['sha256'],'metadata':{'manifest':manifest,'storage_backend':'s3' if object_store.enabled() else 'local'}}
        target,object_key,stored_metadata=assets.persist_validated(row,path)
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
            current=jobs.internal_job(conn,workspace,ident,True)
            if not _owns(conn,job):raise LeaseLost('The export lease was superseded')
            if current['state'] in config.TERMINAL:return
            if current['cancel_requested']:
                jobs.terminal(conn,workspace,ident,'cancelled',**_terminal_options(job));return
            from .operations import assert_route
            assert_route(conn,q,accepted=True)
            if q['route']=='native-maya-tts':
                from .maya import validate_publication as validate_maya
                validate_maya(q,{'assets':[manifest]})
            if native_private.selected(q):
                native_private.assert_current(conn,q)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),native_private.source_expiry(q)).isoformat()
                native_private.validate_result(conn,q,{'assets':[manifest]})
                stored_metadata['manifest']=manifest
            if reference_policy.selected(q):
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),reference_policy.source_expiry(q)).isoformat()
                reference_policy.validate_publication(conn,q,manifest)
                stored_metadata['manifest']=manifest
            if q['route']=='editor-export':
                from .editing import validate_export,source_expiry
                validate_export(conn,{'id':workspace},q)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),source_expiry(conn,workspace,q)).isoformat()
            if q['route']=='native-story-video':
                from .story_video import validate_publication,source_expiry
                from . import model_lab_production_jobs as production_jobs
                if current['payload']!=q:raise ValueError('Accepted native video input changed before publication')
                if production_jobs.selected(q):production_jobs.validate_publication(conn,current,manifest)
                else:validate_publication(conn,q,manifest)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),source_expiry(q)).isoformat()
                stored_metadata['manifest']=manifest
            if q['route']=='native-conditioned-video':
                from .conditioning import validate_accepted,source_expiry
                validate_accepted(conn,q)
                manifest['expires_at']=min(now()+timedelta(days=q['retention_days']),source_expiry(q)).isoformat()
            if q.get('chat_context_expires_at'):
                manifest['expires_at']=min(datetime.fromisoformat(manifest['expires_at'].replace('Z','+00:00')),datetime.fromisoformat(q['chat_context_expires_at'].replace('Z','+00:00'))).isoformat()
            stored_metadata['manifest']=manifest
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",(asset_id,workspace,q['project_id'],'ready' if decision.status=='allow' else 'scanning',f"{q['mode']}-{ident}{path.suffix}",mime,manifest['size_bytes'],manifest['sha256'],object_key,jsonb(stored_metadata),manifest['expires_at']))
            result['assets']=[manifest]
            safety.bind_artifact(conn,decision,asset_id)
            if decision.status!='allow':_hold_result(conn,job,result,decision,asset_id)
            else:_finish(conn,job,result,safety_decision=decision)
        published=True
    finally:
        cleanup_ok=False
        try:
            if not published:
                if target:target.unlink(missing_ok=True)
                if target and object_store.enabled():object_store.S3Store().delete(object_key)
            shutil.rmtree(attempt_folder(job),ignore_errors=True)
            cleanup_ok=True
        finally:
            try:
                from .model_lab_scanner_timing import finish_output
                finish_output(job,cleanup_failed=not cleanup_ok)
            except Exception:pass # No clock can replace or mask the original policy/job outcome.

def _cancel_chat_result(conn,job,result):
    if not _owns(conn,job):raise LeaseLost('A stale worker cannot refund a conversation result')
    for manifest in result.get('assets',[]):
        if isinstance(manifest,dict)and manifest.get('asset_id'):
            row=conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND metadata->'manifest'->>'job_id'=%s",(manifest['asset_id'],job['workspace_id'],job['id'])).fetchone()
            if row:assets.tombstone(conn,job['workspace_id'],row['id'])
    conn.execute("UPDATE jobs SET output_text='',result=NULL WHERE id=%s",(job['id'],))
    return jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled',**_terminal_options(job))

def _hold_result(conn,job,result,decision,asset_id=None):
    from .chat_jobs import runtime_live
    if (job['payload'].get('chat')or 'private_chat_ids'in job['payload'])and not runtime_live(conn,job['payload']):
        return _cancel_chat_result(conn,job,result)
    from . import crypto
    from .operations import assert_writer
    assert_writer(conn)
    research=job['payload'].get('mode') in {'research_brief','deep_research'}
    pair_image=job['payload'].get('route')=='native-diffusers-pair-image'
    if (research or pair_image or job['payload'].get('route','').startswith('live-provider-text-')) and not _owns(conn,job):raise LeaseLost('A stale worker cannot quarantine private output')
    sealed=crypto.seal_json(result,context='quarantined-job:'+job['workspace_id']+':'+job['id'])
    conn.execute('INSERT INTO quarantined_results(job_id,asset_id,result_ciphertext) VALUES(%s,%s,%s) ON CONFLICT(job_id) DO NOTHING',(job['id'],asset_id,jsonb(sealed)))
    conn.execute("UPDATE jobs SET state='validating',result=NULL,output_text='',error=%s,updated_at=now() WHERE id=%s",(jsonb({'code':'safety_review_required','message':'The result is held for a safety decision.','details':decision.public()}),job['id']))
    if (research or pair_image) and not _owns(conn,job):raise LeaseLost('The output hold lease expired before retention')
    from .execution_accounting import close as close_lease
    close_lease(conn,job['id'],'safety_hold',expected_token=job.get('_lease_token'))
    conn.execute('UPDATE outbox SET done=true,lease_until=NULL,lease_token=NULL WHERE job_id=%s',(job['id'],))
    from .runtime_cleanup import enqueue
    enqueue(conn,job)
    jobs.emit(conn,job['id'],'state',{'state':'validating','step':'Safety decision pending','case_id':decision.case_id})

def _finish(conn,job,result,*,safety_decision=None):
    from .chat_jobs import ChatContextUnavailable
    try:
        with conn.transaction():
            return _finish_safety(conn,job,result,safety_decision=safety_decision)
    except ChatContextUnavailable:
        return _cancel_chat_result(conn,job,result)

def _finish_safety(conn,job,result,*,safety_decision=None):
    """Rollback a stale automatic publication, then retain the same validated result."""
    # Explicit staff/recheck recovery already has a typed current-policy guard;
    # its 409 must roll back the caller's transaction rather than manufacture a
    # successor case or discard an existing quarantine.
    if job.get('_safety_publication_guard'):
        return _finish_core(conn,job,result,safety_decision=safety_decision)
    from . import safety
    try:
        with conn.transaction():
            return _finish_core(conn,job,result,safety_decision=safety_decision,_automatic=True)
    except safety.OutputDecisionChanged:
        original=job.get('_automatic_validated_result');previous=job.get('_automatic_output_decision')
        if not isinstance(original,dict) or not isinstance(previous,safety.Decision):raise
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
        current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
        if not _owns(conn,job):raise LeaseLost('A stale worker cannot retain a safety result')
        if current['state']in config.TERMINAL:return
        if current['cancel_requested']:
            jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled',**_terminal_options(job));return
        review,asset_id=safety.current_output_review(conn,job,original,previous)
        # Reuse every original profile/cache/research/calculator validator. The
        # supplied review performs neither another scan nor another inference.
        return _finish_core(conn,job,original,safety_decision=review,safety_asset_id=asset_id)
    finally:
        job.pop('_automatic_validated_result',None)
        job.pop('_automatic_output_decision',None)
        job.pop('_safety_publication_guard',None)

def _finish_core(conn,job,result,*,safety_decision=None,safety_asset_id=None,_automatic=False):
    conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(job["workspace_id"],))
    current=jobs.internal_job(conn,job["workspace_id"],job["id"],True)
    if not _owns(conn,job):raise LeaseLost('The terminal lease was superseded')
    if current["state"] in config.TERMINAL:return
    if current['cancel_requested']:
        jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled',**_terminal_options(job));return
    if current['payload'].get('chat')or 'private_chat_ids'in current['payload']:
        from .chat_jobs import runtime_live
        if not runtime_live(conn,current['payload']):
            jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled',**_terminal_options(job));return
    from . import image_edit,image_pair,native_private
    from fastapi import HTTPException
    from . import external_text as external_text_runtime
    external_model=external_text_runtime.selected(current['payload'])
    def external_guard():
        if not _owns(conn,job):raise LeaseLost('A stale hosted text worker cannot publish or settle')
        external_text_runtime.publication_guard(conn,current['payload'],result,job_id=job['id'])
    def external_withdrawn():
        if not _owns(conn,job):raise LeaseLost('A stale hosted text worker cannot refund')
        conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(job['id'],))
        jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={'code':'external_text_profile_withdrawn',
            'message':'The approved hosted text profile or response changed. Your hold was released.'},**_terminal_options(job))
    if external_model:
        try:external_guard()
        except HTTPException:external_withdrawn();return
    reference_policy=image_pair if image_pair.selected(current['payload']) else image_edit
    reference_edit=reference_policy.selected(current['payload'])
    story_model=current['payload'].get('route')=='native-story-video'
    def story_guard():
        from .story_video import validate_result
        if not _owns(conn,job):raise LeaseLost('A stale native video worker cannot publish or settle')
        from . import model_lab_production_jobs as production_jobs
        if production_jobs.selected(current['payload']):production_jobs.validate_result(conn,current,result)
        else:validate_result(conn,current['payload'],result)
    if story_model:
        try:story_guard()
        except HTTPException:_invalid_story_video(conn,job,result);return
    from services.workers.media.native.validation import MediaError
    maya_model=current['payload'].get('route')=='native-maya-tts'
    def maya_guard():
        from .maya import validate_publication as validate_maya
        if not _owns(conn,job):raise LeaseLost('Bengali speech publication lease was superseded')
        validate_maya(current['payload'],result)
    if maya_model:
        try:maya_guard()
        except MediaError:_invalid_maya(conn,job,result);return
    private_model=native_private.selected(current['payload']);private_result_digest=None
    def private_guard():
        nonlocal private_result_digest
        if not _owns(conn,job):raise LeaseLost('A stale private model worker cannot publish or settle')
        fingerprint=native_private.result_digest(result)
        if private_result_digest is not None and private_result_digest!=fingerprint:raise native_private.NativeError('NATIVE_PRIVATE_RESULT_CHANGED')
        native_private.validate_result(conn,current['payload'],result);private_result_digest=fingerprint
    if private_model:
        try:private_guard()
        except native_private.ERRORS:
            native_private.invalidate(conn,job,result);return
    def reference_guard():
        if not _owns(conn,job):raise LeaseLost('A stale reference-edit worker cannot publish or settle')
        reference_policy.validate_result_publication(conn,current['payload'],result)
    if reference_edit:
        try:reference_guard()
        except HTTPException:
            _invalid_image_edit(conn,job,result);return
    from . import fixed_json,fixed_tools
    structured=fixed_json.selected(current['payload']);tool_workflow=fixed_tools.selected(current['payload'])
    if tool_workflow:
        try:
            from .calculator_checkpoints import validate_publication as validate_calculator
            validate_calculator(conn,current,result)
        except fixed_tools.TOOL_ERRORS:
            _invalid_tool(conn,job);return
    if not jobs.text_profile_current(current['payload']):
        _withdrawn_text(conn,job);return
    if external_model:
        try:external_guard()
        except HTTPException:external_withdrawn();return
    if structured:
        try:fixed_json.validate_publication(current['payload'],result)
        except fixed_json.JSON_ERRORS:
            _invalid_json(conn,job);return
    elif 'structured_output' in result:
        raise ValueError('An undeclared structured output cannot be published')
    dedicated_cache=current['payload']['route']=='native-dedicated-text'
    if dedicated_cache:
        from services.workers.text_registry import dedicated_configuration
        from services.workers.text_adapter import TextAdapterError
        accepted=current['payload']
        def cache_guard():
            # Staff recovery intentionally has no worker token: the execution
            # lease was closed on the safety hold. A live worker still needs its
            # original current lease at every publication/settlement boundary.
            if not _owns(conn,job):raise LeaseLost('A stale cache worker cannot publish or settle')
            dedicated_configuration(job['workspace_id'],accepted['cache_profile_id'],cache_profile_digest=accepted['cache_profile_digest'],deployment_cell_id=accepted['deployment_cell_id'])
        def cache_withdrawn():
            if not _owns(conn,job):raise LeaseLost('A stale cache worker cannot refund')
            conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(job['id'],))
            _withdrawn_text(conn,job)
        try:cache_guard()
        except TextAdapterError:
            cache_withdrawn();return
    if reference_edit:
        try:reference_guard()
        except HTTPException:
            _invalid_image_edit(conn,job,result);return
    if current['payload'].get('route')=='trained-private-smollm-cpu':
        from .private_adapter import publishable
        if not publishable(conn,current):return
    from .operations import assert_route
    assert_route(conn,current['payload'],accepted=True)
    from . import research_report
    from services.research.engine import ResearchError
    organized_research=research_report.selected(current['payload'],result)
    accepted_report_digest=None
    def research_guard():
        nonlocal accepted_report_digest
        if not _owns(conn,job):raise LeaseLost('The research publication lease was superseded')
        fingerprint=research_report.report_digest(result)
        if accepted_report_digest is not None and fingerprint!=accepted_report_digest:
            raise ResearchError('REPORT_POLICY','The scanned report changed before settlement')
        if current['payload'].get('route')in {'approved-web-qwen38-research','original-corpus-qwen38-reasoning'}:
            research_report.validate_publication(current['payload'],result,conn=conn,job_id=current['id'])
        else:research_report.validate_publication(current['payload'],result,conn=conn)
        accepted_report_digest=fingerprint
    if organized_research:
        try:research_guard()
        except ResearchError as exc:
            _invalid_research(conn,job,current,exc);return
    from . import safety
    if _automatic:job['_automatic_validated_result']=deepcopy(result)
    decision=safety_decision or safety.check_output(conn,job,text=result.get('text') if 'text' in result else json.dumps(result.get('report',{}),sort_keys=True,ensure_ascii=False))
    from .chat_jobs import publication_guard as chat_guard
    chat_guard(conn,current['payload'])
    if private_model:
        try:private_guard()
        except native_private.ERRORS:
            native_private.invalidate(conn,job,result);return
    if reference_edit:
        try:reference_guard()
        except HTTPException:
            _invalid_image_edit(conn,job,result);return
    if _automatic and decision.status=='allow':
        job['_automatic_output_decision']=decision
        safety.assert_automatic_output_current(decision)
        job['_safety_publication_guard']=lambda:safety.assert_automatic_output_current(decision)
    if dedicated_cache:
        # A scanner may take up to45s; TTL, deletion or retirement can change the
        # cache authority while that HTTP boundary is in flight.
        try:cache_guard()
        except TextAdapterError:
            cache_withdrawn();return
    if not jobs.text_profile_current(current['payload']):
        _withdrawn_text(conn,job);return
    if organized_research:
        # Recheck before either a safety hold or any terminal output decision.
        try:research_guard()
        except ResearchError as exc:
            _invalid_research(conn,job,current,exc);return
    if external_model:
        try:external_guard()
        except HTTPException:external_withdrawn();return
    if maya_model:
        try:maya_guard()
        except MediaError:_invalid_maya(conn,job,result);return
    if decision.status=='block':
        jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={'code':'safety_blocked','message':'The result could not be published. Your hold was released.','details':decision.public()},**_terminal_options(job));return
    if decision.status!='allow':_hold_result(conn,job,result,decision,safety_asset_id);return
    if current['payload'].get('route')=='trained-private-smollm-cpu' and not publishable(conn,current):return
    result.setdefault('provenance',{})['safety']=decision.public()
    if external_model:
        try:
            with conn.transaction():_complete_text_result(conn,job,current,result,publication_guard=external_guard)
        except HTTPException:external_withdrawn()
        return
    sglang=jobs.public_text_profile(current['payload'])
    if structured or sglang or tool_workflow:
        try:
            # A later profile withdrawal must roll back even result/event writes
            # before the final settlement guard observes it.
            with conn.transaction():
                if tool_workflow:validate_calculator(conn,current,result)
                if structured:fixed_json.validate_publication(current['payload'],result)
                if sglang:
                    sglang.assert_current(current['payload'])
                if not _owns(conn,job):raise LeaseLost('JSON publication lease was superseded')
                _complete_text_result(conn,job,current,result,structured=structured or tool_workflow)
        except fixed_json.JSON_ERRORS:
            if tool_workflow:_invalid_tool(conn,job)
            elif sglang and not jobs.text_profile_current(current['payload']):_withdrawn_text(conn,job)
            else:_invalid_json(conn,job)
        return
    if dedicated_cache:
        try:
            # Include output/event writes and the billing lock wait in the same
            # savepoint. A late withdrawal rolls them back before one refund.
            with conn.transaction():
                _complete_text_result(conn,job,current,result,publication_guard=cache_guard)
        except TextAdapterError:
            cache_withdrawn()
        return
    if organized_research:
        try:
            with conn.transaction():
                _complete_text_result(conn,job,current,result,publication_guard=research_guard)
        except ResearchError as exc:_invalid_research(conn,job,current,exc)
        return
    if story_model:
        try:
            with conn.transaction():_complete_text_result(conn,job,current,result,publication_guard=story_guard)
        except HTTPException:_invalid_story_video(conn,job,result)
        return
    if reference_edit:
        try:
            with conn.transaction():
                _complete_text_result(conn,job,current,result,publication_guard=reference_guard)
        except HTTPException:
            _invalid_image_edit(conn,job,result)
        return
    if maya_model:
        try:
            with conn.transaction():_complete_text_result(conn,job,current,result,publication_guard=maya_guard)
        except MediaError:_invalid_maya(conn,job,result)
        return
    if private_model:
        try:
            with conn.transaction():_complete_text_result(conn,job,current,result,publication_guard=private_guard)
        except native_private.ERRORS:native_private.invalidate(conn,job,result)
        return
    _complete_text_result(conn,job,current,result)

def _invalid_maya(conn,job,result):
    if not _owns(conn,job):raise LeaseLost('A stale Bengali speech worker cannot refund')
    for manifest in result.get('assets',[]):
        if isinstance(manifest,dict) and manifest.get('asset_id'):
            row=conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND metadata->'manifest'->>'job_id'=%s",(manifest['asset_id'],job['workspace_id'],job['id'])).fetchone()
            if row:assets.tombstone(conn,job['workspace_id'],row['id'])
    conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={'code':'maya_profile_unavailable','message':'The accepted Bengali stock-voice profile became unavailable. Your hold was released.'},**_terminal_options(job))

def _invalid_story_video(conn,job,result):
    """Revoke a retained native video and refund without re-running inference."""
    if not _owns(conn,job):raise LeaseLost('A stale native video worker cannot refund')
    for manifest in result.get('assets',[]):
        if isinstance(manifest,dict)and manifest.get('asset_id'):
            row=conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND metadata->'manifest'->>'job_id'=%s",(manifest['asset_id'],job['workspace_id'],job['id'])).fetchone()
            if row:assets.tombstone(conn,job['workspace_id'],row['id'])
    conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={
        'code':'story_source_changed','message':'An accepted video source or native profile became unavailable. Your hold was released.'},**_terminal_options(job))

def _invalid_image_edit(conn,job,result):
    """Withdraw the original held artifact and refund once, without inference."""
    if not _owns(conn,job):raise LeaseLost('A stale reference-edit worker cannot refund')
    for manifest in result.get('assets',[]):
        if isinstance(manifest,dict) and manifest.get('asset_id'):
            row=conn.execute('SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND metadata->\'manifest\'->>\'job_id\'=%s',
                             (manifest['asset_id'],job['workspace_id'],job['id'])).fetchone()
            if row:assets.tombstone(conn,job['workspace_id'],row['id'])
    conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={
        'code':'image_reference_changed','message':'The accepted reference or edit profile became unavailable. Your hold was released.'},**_terminal_options(job))

def _invalid_research(conn,job,current,error):
    if not _owns(conn,job):raise LeaseLost('A stale research worker cannot settle or refund after publication validation')
    web=current['payload'].get('route')in {'approved-web-readonly','approved-web-qwen38-research'}
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={
        'code':'research_source_unavailable' if web else 'research_report_invalid',
        'message':'The accepted research source policy is unavailable. Your hold was released.' if web else 'The research report could not be verified. Your hold was released.',
        'details':{'reason_code':error.code}},**_terminal_options(job))

def _invalid_tool(conn,job):
    if job.get('_lease_token') and not _owns(conn,job):
        raise LeaseLost('A stale calculator worker cannot settle or refund after a blocked publication')
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={
        'code':'calculator_result_invalid','message':'A complete calculator answer could not be validated. Your hold was released.','details':{}},**_terminal_options(job))

def _invalid_json(conn,job):
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={
        'code':'structured_output_invalid',
        'message':'A complete JSON result could not be validated. Your hold was released.',
        'details':{}})

def _withdrawn_text(conn,job):
    jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={
        'code':'text_profile_withdrawn','message':'The accepted text profile changed. Your hold was released.','details':{}},**_terminal_options(job))

def _complete_text_result(conn,job,current,result,*,structured=False,publication_guard=None):
    if current['payload'].get('chat')or 'private_chat_ids'in current['payload']:
        previous_chat_guard=publication_guard
        def publication_guard():
            from .chat_jobs import publication_guard as chat_guard
            if not _owns(conn,job):raise LeaseLost('The conversation publication lease was superseded')
            chat_guard(conn,current['payload'])
            if previous_chat_guard:previous_chat_guard()
    safety_guard=job.get('_safety_publication_guard')
    if safety_guard:
        previous_guard=publication_guard
        def publication_guard():
            safety_guard()
            if previous_guard:previous_guard()
    if publication_guard:publication_guard()
    if structured:
        conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s',(result['text'],job['id']))
    elif job.get('_hold_text') and result.get('text'):
        conn.execute('UPDATE jobs SET output_text=%s WHERE id=%s',(result['text'],job['id']))
        jobs.emit(conn,job['id'],'token',{'text':result['text']})
    conn.execute("UPDATE jobs SET state='validating' WHERE id=%s",(job["id"],))
    jobs.emit(conn,job["id"],"state",{"state":"validating","step":"Checking result integrity"})
    state="partial" if result.get("report",{}).get("coverage") in {"partial","none"} else "completed"
    charged=0 if result.get("report",{}).get("coverage")=="none" else current["max_credits"]
    if current['payload']['mode']=='text' and not result.get('text','').strip():state,charged='failed',0
    if result.get('report'):
        report=result['report'];sources=report.get('sources',[]);claims=report.get('claims',[])
        refs=[s['id'] for s in sources if isinstance(s,dict) and isinstance(s.get('id'),str) and 0<len(s['id'])<=160][:10]
        activity.emit(conn,job['id'],activity.row('research-retrieval','Evidence retriever','Capture authorized evidence','completed',
            f'Captured {len(sources)} sources under the accepted source and retention rules.',source_ids=refs))
        activity.emit(conn,job['id'],activity.row('research-citations','Citation checker','Check citations and coverage','completed',
            f'Validated report structure and source references for {len(claims)} claims. Reported coverage: {report.get("coverage","unknown")}.',source_ids=refs,
            decision_summary='Citation checks establish the declared evidence relationship. They do not establish independent corroboration or complete coverage of the question.'))
    elif current['payload']['mode']=='text':
        activity.emit(conn,job['id'],activity.row('text-generation','Text generator','Generate the requested text','completed',
            'The accepted text response completed and passed its publication checks.',tool_name=current['payload']['route']))
    elif current['payload']['mode'] in {'image','song','speech','effects','video'}:
        activity.emit(conn,job['id'],activity.row('media-generation','Media generator','Generate '+current['payload']['mode'],'completed',
            'Generated media passed the required integrity and publication checks. Human quality assessments are separate.',tool_name=current['payload']['route']))
    activity.emit(conn,job['id'],activity.row('result-validation','Result validator','Validate the public result','completed',
        'The original result passed the accepted profile and safety publication checks. Credit settlement follows the accepted quote.'))
    jobs.emit(conn,job["id"],"result",result)
    if result.get('usage'):conn.execute('UPDATE inference_attempts SET usage=%s,updated_at=now() WHERE job_id=%s',(jsonb(result['usage']),job['id']))
    if publication_guard:publication_guard()
    jobs.terminal(conn,job["workspace_id"],job["id"],state,charged,result,publication_guard=publication_guard,**_terminal_options(job))

def _held_text_subject(case,result):
    """The accepted safety digest binds the retained bytes, not a later rewrite."""
    from .errors import fail
    text=result.get('text') if 'text' in result else json.dumps(result.get('report',{}),sort_keys=True,ensure_ascii=False)
    if not isinstance(text,str) or hashlib.sha256(text.encode()).hexdigest()!=case['subject_digest']:
        fail(409,'safety_subject_changed','The retained output no longer matches its original safety case.')
    return text

def _recheck_quarantined(conn,case):
    from . import crypto,safety,operations
    from .errors import fail
    job=jobs.internal_job(conn,case['workspace_id'],case['job_id'],True)
    if (case.get('asset_id') or job['state']!='validating' or job['cancel_requested']
            or job['payload'].get('mode') not in {'text','research_brief','deep_research'}):
        fail(409,'safety_recheck_unavailable','This job no longer has a recoverable retained text result.')
    operations.assert_route(conn,job['payload'],accepted=True)
    held=conn.execute('SELECT * FROM quarantined_results WHERE job_id=%s FOR UPDATE',(job['id'],)).fetchone()
    if not held:fail(409,'safety_recheck_unavailable','The original retained result is unavailable.')
    result=crypto.open_json(held['result_ciphertext'],context='quarantined-job:'+job['workspace_id']+':'+job['id'])
    text=_held_text_subject(case,result)
    decision=safety.scan(case['subject_digest'],workspace_id=case['workspace_id'],phase='output',text=text)
    decision=safety.record_recheck(conn,case,decision)
    fresh=conn.execute('SELECT * FROM safety_cases WHERE id=%s FOR UPDATE',(decision.case_id,)).fetchone()
    if decision.status=='allow':
        job['_hold_text']=True
        job['_safety_publication_guard']=lambda:safety.assert_case_current(fresh)
        _finish(conn,job,result,safety_decision=decision)
        conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    elif decision.status=='block':
        resolve_quarantined(conn,fresh,{'status':'block','reason_code':decision.reason_code,'policy_version':decision.policy_version})
    else:
        conn.execute("UPDATE jobs SET error=%s,updated_at=now() WHERE id=%s",
                     (jsonb({'code':'safety_review_required','message':'The retained result is waiting for a current safety decision.',
                             'details':decision.public()}),job['id']))
        jobs.emit(conn,job['id'],'state',{'state':'validating','step':'Safety decision pending','case_id':decision.case_id})
    return dict(fresh)

def resolve_quarantined(conn,case,decision):
    """Private staff resolution publishes the original bytes, never another inference."""
    from . import crypto,safety,operations
    if decision['status']=='recheck':return _recheck_quarantined(conn,case)
    if decision['status']=='allow' and case.get('phase') in {'output','upload'}:safety.assert_case_current(case)
    asset=None
    if case.get('asset_id'):asset=conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s FOR UPDATE',(case['asset_id'],case['workspace_id'])).fetchone()
    job=jobs.internal_job(conn,case['workspace_id'],case['job_id'],True) if case.get('job_id') else None
    usable=decision['status']=='allow' and (not job or (job['state'] not in config.TERMINAL and not job['cancel_requested'])) and (not asset or (asset['status']=='scanning' and asset['expires_at']>now()))
    if not usable:
        if asset:conn.execute("UPDATE assets SET status='deleted',metadata=metadata||jsonb_build_object('deleted_at',now()::text) WHERE id=%s",(asset['id'],))
        if job:
            if job['state'] not in config.TERMINAL:jobs.terminal(conn,job['workspace_id'],job['id'],'failed',error={'code':'safety_not_released','message':'The held result was not released. Your credits were refunded.'})
            conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
        return
    if asset:
        if case['subject_digest']!=asset['checksum']:raise ValueError('Quarantined artifact digest differs from the safety case')
        with assets.plaintext(asset) as path:
            if path.stat().st_size!=asset['size_bytes']:raise ValueError('Quarantined artifact size changed')
        conn.execute("UPDATE assets SET status='ready' WHERE id=%s",(asset['id'],))
    if job:
        if job['payload'].get('route')=='native-private-adapter':
            from . import native_private
            try:native_private.assert_current(conn,job['payload'])
            except native_private.ERRORS:
                held=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()
                result=crypto.open_json(held['result_ciphertext'],context='quarantined-job:'+job['workspace_id']+':'+job['id'])if held else{}
                native_private.invalidate(conn,job,result);return
        if job['payload'].get('route')=='trained-private-smollm-cpu':
            from .private_adapter import publishable
            if not publishable(conn,job):
                conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
                return
        operations.assert_route(conn,job['payload'],accepted=True)
        held=conn.execute('SELECT * FROM quarantined_results WHERE job_id=%s FOR UPDATE',(job['id'],)).fetchone()
        if not held:raise ValueError('The quarantined result is unavailable')
        result=crypto.open_json(held['result_ciphertext'],context='quarantined-job:'+job['workspace_id']+':'+job['id'])
        if not asset:_held_text_subject(case,result)
        job['_hold_text']=True
        job['_safety_publication_guard']=lambda:safety.assert_case_current(case)
        approved=safety.Decision('allow',decision.get('reason_code','review_approved'),decision.get('policy_version',case['policy_version']),case.get('scanner_release'),True,case['id'])
        _finish(conn,job,result,safety_decision=approved)
        conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))

def run_once(queue=None):
    job=claim(queue)
    if not job:return False
    execute(job)
    return True

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true");parser.add_argument("--drain",action="store_true")
    parser.add_argument('--queue',choices=['interactive','research','image','short-media','long-media','media','provider','encoding','training'])
    args=parser.parse_args()
    config.assert_profile()
    if config.PROFILE!='cpu-dev':
        if os.getenv('TULSHE_ORCHESTRATOR_ENABLED')!='1':raise SystemExit('Non-development orchestration requires its explicit execution flag')
        from .operations import readiness
        if not readiness()['ready']:raise SystemExit('Non-development orchestration requires all readiness gates')
    while True:
        worked=run_once(args.queue)
        if args.once or (args.drain and not worked):return
        if not worked:time.sleep(.25)

if __name__=="__main__":main()
