"""Durable dispatcher for explicit fixture and pinned private engine routes."""
import argparse
import shutil
import time
from datetime import timedelta
from . import config,jobs,assets,object_store
from .db import transaction,now,uid,jsonb

def cancelled(ident):
    with transaction() as conn:
        row=conn.execute("SELECT state,cancel_requested FROM jobs WHERE id=%s",(ident,)).fetchone()
        return not row or row["cancel_requested"] or row["state"] in config.TERMINAL

def claim():
    with transaction() as conn:
        candidates=conn.execute("SELECT o.job_id,j.workspace_id FROM outbox o JOIN jobs j ON j.id=o.job_id WHERE o.done=false AND o.workflow_id IS NULL AND (o.lease_until IS NULL OR o.lease_until<now()) AND j.state NOT IN ('completed','partial','failed','cancelled') ORDER BY o.attempts,o.created_at LIMIT 20").fetchall()
        for item in candidates:
            # Match admission/cancel/settlement order. Locking outbox before job
            # can deadlock a queued cancellation which already owns the job.
            workspace=conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE SKIP LOCKED",(item["workspace_id"],)).fetchone()
            if not workspace:continue
            job=conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE",(item["job_id"],)).fetchone()
            outbox=conn.execute("SELECT * FROM outbox WHERE job_id=%s FOR UPDATE",(item["job_id"],)).fetchone()
            if job["state"] in config.TERMINAL or outbox["done"] or outbox["workflow_id"] is not None or (outbox["lease_until"] is not None and outbox["lease_until"]>now()):continue
            conn.execute("UPDATE outbox SET lease_until=now()+interval '120 seconds',attempts=attempts+1 WHERE job_id=%s",(item["job_id"],))
            if job["state"]=="queued":
                conn.execute("UPDATE jobs SET state='processing' WHERE id=%s",(job["id"],))
                jobs.emit(conn,job["id"],"state",{"state":"processing","step":"Starting local fixture worker"})
            return job
        return None

def _token(ident,piece):
    with transaction() as conn:
        row=conn.execute("SELECT state FROM jobs WHERE id=%s FOR UPDATE",(ident,)).fetchone()
        if row["state"] in config.TERMINAL:return False
        conn.execute("UPDATE jobs SET output_text=output_text||%s WHERE id=%s",(piece,ident))
        jobs.emit(conn,ident,"token",{"text":piece})
        return True

def execute(job):
    ident=job["id"];workspace=job["workspace_id"];q=job["payload"]
    if cancelled(ident):return
    native_image=q['mode']=='image' and q['route']=='native-diffusers-image' and q['environment_profile']=='gpu-staging'
    result={"provenance":{"environment_profile":q['environment_profile'],"synthetic":not native_image,"release_id":q["release_id"],"model_id":q['model_id'],"engine":q["route"]}}
    try:
        if q['environment_profile']!='cpu-dev' and not native_image:raise ValueError('No qualified adapter for the pinned execution profile')
        if native_image:
            from services.workers.image.client import generate_image
            folder=config.DATA_ROOT/'scratch'/ident
            path=folder/'image.png'
            metadata=generate_image(q['input']['prompt'],q['parameters'],path,capability_id=q['capability_id'],request_id=ident,job_id=ident,workspace_id=workspace,model_id=q['model_id'],release_id=q['release_id'],checkpoint_digest=q.get('checkpoint_digest'),runtime_image_digest=q.get('runtime_image_digest'),cancelled=lambda:cancelled(ident))
            result['provenance'].update({key:metadata[key] for key in ('checkpoint_digest','runtime_image_digest','upstream_revision') if key in metadata})
            _publish(job,result,path,'image/png',metadata)
            return
        elif q['mode']=='export' and q['route']=='editor-export':
            from services.workers.media.editor import export
            path,mime,metadata=export(job,lambda:cancelled(ident))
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
                if cancelled(ident) or not _token(ident,text[pos:pos+16]):return
                time.sleep(.025)
            result["text"]=text
        elif "research" in q["mode"]:
            from services.research.engine import run_research
            limits={**q["limits"],**q["parameters"]}
            result["report"]=run_research(q["input"]["prompt"],q["mode"],limits,cancelled=lambda:cancelled(ident))
        else:
            if q["route"].startswith("fixture-provider"):
                from .provider_bridge import run_provider
                outcome=run_provider(job)
                if outcome is None:return
                result.update(outcome)
            from services.workers.media.codec import generate,describe
            params={**q["parameters"]}
            if q["capability_id"]=="video-quality":params["resolution"]="1080p"
            folder=config.DATA_ROOT/"scratch"/ident
            path,mime,metadata=generate(folder,q["mode"],params,cancelled=lambda:cancelled(ident))
            manifest=describe(path,mime,metadata)
            manifest['license']='Synthetic local codec test; no generated speech, lyrics or model quality claim'
            _publish(job,result,path,mime,manifest)
            return
        with transaction() as conn:_finish(conn,job,result)
    except InterruptedError:
        with transaction() as conn:jobs.terminal(conn,workspace,ident,"cancelled")
    except Exception as exc:
        with transaction() as conn:jobs.terminal(conn,workspace,ident,"failed",error={"code":"worker_failed","message":"The local worker could not validate a usable result. Your hold was released.","details":{"class":type(exc).__name__}})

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
        shutil.rmtree(config.DATA_ROOT/'scratch'/ident,ignore_errors=True)

def _finish(conn,job,result):
    conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(job["workspace_id"],))
    current=jobs.get_job(conn,job["workspace_id"],job["id"],True)
    if current["state"] in config.TERMINAL:return
    if current['cancel_requested']:
        jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled');return
    conn.execute("UPDATE jobs SET state='validating' WHERE id=%s",(job["id"],))
    jobs.emit(conn,job["id"],"state",{"state":"validating","step":"Checking result integrity"})
    state="partial" if result.get("report",{}).get("coverage") in {"partial","none"} else "completed"
    charged=0 if result.get("report",{}).get("coverage")=="none" else current["max_credits"]
    jobs.emit(conn,job["id"],"result",result)
    jobs.terminal(conn,job["workspace_id"],job["id"],state,charged,result)

def run_once():
    job=claim()
    if not job:return False
    execute(job)
    return True

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true");parser.add_argument("--drain",action="store_true")
    args=parser.parse_args()
    if config.PROFILE!="cpu-dev":raise SystemExit("Use the qualified engine-specific runtime for non-fixture execution")
    while True:
        worked=run_once()
        if args.once or (args.drain and not worked):return
        if not worked:time.sleep(.25)

if __name__=="__main__":main()
