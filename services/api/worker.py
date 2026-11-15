"""Durable dispatcher for explicit fixture and pinned private engine routes."""
import argparse
import shutil
import time
import threading
from datetime import timedelta
from . import config,jobs,assets,object_store
from .db import transaction,now,uid,jsonb

def cancelled(ident):
    with transaction() as conn:
        row=conn.execute("SELECT state,cancel_requested FROM jobs WHERE id=%s",(ident,)).fetchone()
        return not row or row["cancel_requested"] or row["state"] in config.TERMINAL

class LeaseLost(RuntimeError):pass

def attempt_folder(job):
    return config.DATA_ROOT/'scratch'/job['id']/job.get('_lease_token','controlled-direct')

def _owns(conn,job):
    token=job.get('_lease_token')
    if not token:return True # Direct, explicitly controlled owner tests.
    return bool(conn.execute('SELECT 1 FROM outbox WHERE job_id=%s AND lease_token=%s AND done=false AND lease_until>now()',(job['id'],token)).fetchone())

def claim(queue=None,job_id=None):
    with transaction() as conn:
        candidates=conn.execute("SELECT o.job_id,j.workspace_id FROM outbox o JOIN jobs j ON j.id=o.job_id WHERE o.done=false AND (o.workflow_id IS NULL OR o.job_id=%s) AND (%s::text IS NULL OR o.job_id=%s) AND (%s::text IS NULL OR o.task_queue=%s) AND (o.lease_until IS NULL OR o.lease_until<now()) AND j.state NOT IN ('completed','partial','failed','cancelled') ORDER BY o.virtual_finish,o.attempts,o.created_at LIMIT 50",(job_id,job_id,job_id,queue,queue)).fetchall()
        for item in candidates:
            # Match admission/cancel/settlement order. Locking outbox before job
            # can deadlock a queued cancellation which already owns the job.
            workspace=conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE SKIP LOCKED",(item["workspace_id"],)).fetchone()
            if not workspace:continue
            job=conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE",(item["job_id"],)).fetchone()
            outbox=conn.execute("SELECT * FROM outbox WHERE job_id=%s FOR UPDATE",(item["job_id"],)).fetchone()
            if job["state"] in config.TERMINAL or outbox["done"] or (outbox["workflow_id"] is not None and job_id!=job['id']) or (outbox["lease_until"] is not None and outbox["lease_until"]>now()):continue
            token=uid('lease')
            conn.execute("UPDATE outbox SET lease_until=now()+interval '120 seconds',lease_token=%s,attempts=attempts+1 WHERE job_id=%s",(token,item["job_id"]))
            if job["state"]=="queued":
                conn.execute("UPDATE jobs SET state='processing' WHERE id=%s",(job["id"],))
                jobs.emit(conn,job["id"],"state",{"state":"processing","step":"Starting the pinned worker"})
            job['_lease_token']=token
            return job
        return None

def _token(ident,piece,job=None):
    with transaction() as conn:
        row=conn.execute("SELECT state FROM jobs WHERE id=%s FOR UPDATE",(ident,)).fetchone()
        if row["state"] in config.TERMINAL:return False
        if job and not _owns(conn,job):raise LeaseLost('A newer worker owns this attempt')
        conn.execute("UPDATE jobs SET output_text=output_text||%s WHERE id=%s",(piece,ident))
        jobs.emit(conn,ident,"token",{"text":piece})
        return True

def execute(job):
    """Renew a fenced lease while slow engine or codec calls are in flight."""
    stop=threading.Event();lost=threading.Event()
    def renew():
        while not stop.wait(10):
            try:
                with transaction() as conn:
                    updated=conn.execute("UPDATE outbox SET lease_until=now()+interval '120 seconds' WHERE job_id=%s AND lease_token=%s AND lease_until>now() AND done=false RETURNING job_id",(job['id'],job.get('_lease_token'))).fetchone()
                if not updated:lost.set();return
            except Exception:lost.set();return
    heartbeat=threading.Thread(target=renew,daemon=True)
    if job.get('_lease_token'):heartbeat.start()
    try:return _execute(job,lost)
    finally:stop.set();heartbeat.join(timeout=1) if heartbeat.is_alive() else None

def _execute(job,lost):
    ident=job["id"];workspace=job["workspace_id"];q=job["payload"]
    def interrupted():return lost.is_set() or cancelled(ident)
    if interrupted():return
    native_image=q['mode']=='image' and q['route']=='native-diffusers-image' and q['environment_profile']=='gpu-staging'
    native_text=q['mode']=='text' and q['route']=='native-vllm-text' and q['environment_profile']=='gpu-staging'
    live_research='research' in q['mode'] and q['route']=='wikipedia-readonly' and q['environment_profile']=='live-read-only'
    result={"provenance":{"environment_profile":q['environment_profile'],"synthetic":not (native_image or native_text or live_research),"release_id":q["release_id"],"model_id":q['model_id'],"engine":q["route"]}}
    try:
        if q['environment_profile']!='cpu-dev' and not (native_image or native_text or live_research):raise ValueError('No qualified adapter for the pinned execution profile')
        if native_text:
            from services.workers.text_client import generate_text
            with transaction() as conn:
                conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
                jobs.get_job(conn,workspace,ident,True)
                if not _owns(conn,job):raise LeaseLost('Text dispatch lease was superseded')
                inserted=conn.execute("INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id",(ident,workspace,q['route'],q['input_digest'],job.get('_lease_token'))).fetchone()
                if not inserted:raise ValueError('A durable inference intent already exists; never dispatch a second inference after lease failover')
            result.update(generate_text(q['input']['prompt'],q['parameters'],job_id=ident,workspace_id=workspace,request_id=ident,on_token=lambda piece:_token(ident,piece,job),cancelled=interrupted,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),limits={'input_tokens':q['limits']['max_input_tokens'],'output_tokens':q['parameters'].get('max_output_tokens',q['limits']['max_output_tokens'])}))
        elif native_image:
            from services.workers.image.client import generate_image
            folder=attempt_folder(job)
            path=folder/'image.png'
            metadata=generate_image(q['input']['prompt'],q['parameters'],path,capability_id=q['capability_id'],request_id=ident,job_id=ident,workspace_id=workspace,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),cancelled=interrupted)
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision') if key in metadata})
            _publish(job,result,path,'image/png',metadata)
            return
        elif q['mode']=='export' and q['route']=='editor-export':
            from services.workers.media.editor import export
            path,mime,metadata=export(job,interrupted)
            result['provenance'].update(synthetic=False,engine='ffmpeg-editor-v1',license='Source rights and provenance retained in the export manifest')
            _publish(job,result,path,mime,metadata)
            return
        elif q["mode"]=="text":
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
            if live_research:from services.research.live import run_live_research as run_research
            else:from services.research.engine import run_research
            limits={**q["limits"],**q["parameters"]}
            result["report"]=run_research(q["input"]["prompt"],q["mode"],limits,cancelled=interrupted)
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
            jobs.get_job(conn,workspace,ident,True)
            if _owns(conn,job):jobs.terminal(conn,workspace,ident,"cancelled")
    except LeaseLost:pass
    except Exception as exc:
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
            current=jobs.get_job(conn,workspace,ident,True)
            if _owns(conn,job):
                error={"code":"worker_failed","message":"The worker could not validate a complete result. Your hold was released.","details":{"class":type(exc).__name__}}
                if native_text and current['output_text']:jobs.terminal(conn,workspace,ident,'partial',0,{'text':current['output_text'],'provenance':result['provenance'],'notice':'Saved partial text; no automatic inference replay or charge without final usage.'},error)
                else:jobs.terminal(conn,workspace,ident,"failed",error=error)

def _publish(job,result,path,mime,metadata):
    """Commit verified bytes and result together, after cancellation arbitration."""
    q=job['payload'];ident=job['id'];workspace=job['workspace_id'];asset_id=uid('asset')
    manifest={**metadata,**result['provenance'],'schema_version':'1.0.0','asset_id':asset_id,'workspace_id':workspace,'project_id':q['project_id'],'job_id':ident,'created_at':now().isoformat(),'expires_at':(now()+timedelta(days=q['retention_days'])).isoformat()}
    object_key=f'{workspace}/{asset_id}';target=config.DATA_ROOT/'objects'/object_key
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.move(str(path),str(target));published=False
    try:
        if object_store.enabled():object_store.S3Store().put_file(object_key,target,mime)
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
            current=jobs.get_job(conn,workspace,ident,True)
            if not _owns(conn,job):raise LeaseLost('The export lease was superseded')
            if current['state'] in config.TERMINAL:return
            if current['cancel_requested']:
                jobs.terminal(conn,workspace,ident,'cancelled');return
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,%s,%s,%s,%s,%s)",(asset_id,workspace,q['project_id'],f"{q['mode']}-{ident}{path.suffix}",mime,manifest['size_bytes'],manifest['sha256'],object_key,jsonb({'manifest':manifest,'storage_backend':'s3' if object_store.enabled() else 'local'}),manifest['expires_at']))
            result['assets']=[manifest]
            _finish(conn,job,result)
        published=True
    finally:
        if not published:
            target.unlink(missing_ok=True)
            if object_store.enabled():object_store.S3Store().delete(object_key)
        shutil.rmtree(attempt_folder(job),ignore_errors=True)

def _finish(conn,job,result):
    conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(job["workspace_id"],))
    current=jobs.get_job(conn,job["workspace_id"],job["id"],True)
    if not _owns(conn,job):raise LeaseLost('The terminal lease was superseded')
    if current["state"] in config.TERMINAL:return
    if current['cancel_requested']:
        jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled');return
    conn.execute("UPDATE jobs SET state='validating' WHERE id=%s",(job["id"],))
    jobs.emit(conn,job["id"],"state",{"state":"validating","step":"Checking result integrity"})
    state="partial" if result.get("report",{}).get("coverage") in {"partial","none"} else "completed"
    charged=0 if result.get("report",{}).get("coverage")=="none" else current["max_credits"]
    jobs.emit(conn,job["id"],"result",result)
    if result.get('usage'):conn.execute('UPDATE inference_attempts SET usage=%s,updated_at=now() WHERE job_id=%s',(jsonb(result['usage']),job['id']))
    jobs.terminal(conn,job["workspace_id"],job["id"],state,charged,result)

def run_once(queue=None):
    job=claim(queue)
    if not job:return False
    execute(job)
    return True

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true");parser.add_argument("--drain",action="store_true")
    parser.add_argument('--queue',choices=['interactive','research','media','provider','encoding','training'])
    args=parser.parse_args()
    if config.PROFILE!="cpu-dev":raise SystemExit("Use the qualified engine-specific runtime for non-fixture execution")
    while True:
        worked=run_once(args.queue)
        if args.once or (args.drain and not worked):return
        if not worked:time.sleep(.25)

if __name__=="__main__":main()
