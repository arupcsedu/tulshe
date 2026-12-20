import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from contextlib import contextmanager
from . import config
from .db import now, uid, jsonb,digest
from .errors import fail
from .jobs import project
from . import object_store

from .limits import ALLOWED_UPLOAD_MIME as ALLOWED_MIME, MAX_UPLOAD_BYTES as MAX_UPLOAD

def binary(name):
    configured=os.getenv(f"TULSHE_{name.upper()}")
    if configured: return configured
    found=shutil.which(name)
    if found: return found
    candidates=sorted((config.ROOT/".tools").glob(f"ffmpeg-*-static/{name}"))
    if candidates: return str(candidates[-1])
    raise RuntimeError(f"{name} is required for real codec validation. Run make tools.")

def public_asset(row):
    result={"id":row["id"],"workspace_id":row["workspace_id"],"project_id":row["project_id"],"filename":row["filename"],"mime_type":row["mime_type"],"size_bytes":row["size_bytes"],"sha256":row["checksum"],"state":row["status"],"created_at":row["created_at"],"expires_at":row["expires_at"],"rejection_reason":row["metadata"].get("rejection_reason"),"manifest":row["metadata"].get("manifest"),'safety_case_id':row['metadata'].get('safety_case_id')}
    metadata=row['metadata'];probe=metadata.get('probe',{});streams=probe.get('streams',[])
    video=next((s for s in streams if s.get('codec_type')=='video'),{})
    result['technical']={key:value for key,value in {'duration_ms':round(float(probe.get('format',{}).get('duration',0))*1000) or None,'width':metadata.get('width',video.get('width')),'height':metadata.get('height',video.get('height'))}.items() if value is not None}
    from .reference_copy import POLICIES,eligible
    result['reference_copy_eligible']=eligible(row)
    if isinstance(result['manifest'],dict) and result['manifest'].get('purpose') in POLICIES:
        result['reference_copy']=result['manifest']
        result['manifest']=None
    return result

def get_asset(conn,workspace,ident):
    row=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s",(ident,workspace)).fetchone()
    if not row or row["status"] in {"deleted","expired"}: fail(404,"not_found","Asset is unavailable.")
    if row["expires_at"]<=now(): fail(410,"asset_expired","This hosted asset expired.")
    assert_safe(conn,row)
    return row

def assert_safe(conn,row):
    from .native_private import assert_asset_current
    assert_asset_current(conn,row)
    manifest=row['metadata'].get('manifest') or {}
    if manifest.get('job_id'):
        origin=conn.execute('SELECT * FROM jobs WHERE id=%s',(manifest['job_id'],)).fetchone()
        if origin and (origin['payload'].get('chat')or 'private_chat_ids'in origin['payload']):
            from .chat_jobs import assert_context
            assert_context(conn,origin['payload'])
            from .retention import expired
            if origin['payload'].get('content_removed')or expired(origin):fail(410,'asset_expired','The original generation content has expired.')
        job=conn.execute('SELECT payload FROM jobs WHERE id=%s AND workspace_id=%s',(manifest['job_id'],row['workspace_id'])).fetchone()
        cap=job['payload'] if job else manifest
    else:cap=manifest
    if isinstance(manifest.get('native_private_pins'),dict):
        # Copy authorization governs this asset row. Model/source eligibility
        # remains attached to the original training workspace after a copy.
        cap={**manifest,'route':'native-private-adapter','workspace_id':manifest['native_private_pins']['workspace_namespace']}
    from .operations import assert_route
    assert_route(conn,cap,accepted=True)
    from .document_lifecycle import assert_asset_live
    assert_asset_live(conn,row)
    from .image_pair import assert_asset_sources
    assert_asset_sources(conn,row)
    from .reference_copy import assert_current
    assert_current(conn,row)


def _production_requires_drain(conn,job):
    """Keep a private worker's custody through reference withdrawal.

    A durable inference intent can precede its private journal or GPU prepare
    acknowledgement. Absence of those later records does not prove no POST.
    Stock Story jobs retain their existing cancellation behavior.
    """
    if job['payload'].get('internal_purpose')!='model_lab_production':return False
    from .model_lab_production_jobs import _context,_context_device,_device
    from fastapi import HTTPException
    try:ctx=_context(job['payload'])
    except HTTPException:return True
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(ctx['experiment_id'],job['workspace_id'])).fetchone()
    action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(ctx['native_action_id'],)).fetchone()
    attempt=conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s AND workspace_id=%s',(job['id'],job['workspace_id'])).fetchone()
    if(not parent or parent.get('operation')!='production_evaluation'or parent['config_sha256']!=ctx['config_sha256']
        or digest(parent['config'])!=ctx['config_sha256']):return True
    try:
        device=_device(parent['config']['production'])
        if _context_device(ctx)!=device:return True
    except (KeyError,TypeError,ValueError):return True
    if(not action or action['experiment_id']!=parent['id']or action['workspace_id']!=job['workspace_id']
        or action['attempt_id']!=ctx['native_attempt_id']or type(action['device'])is not int
        or action['device']!=device):return True
    if action['execution_state']=='done':
        proof=action['evidence']
        return not((proof.get('native_process_drained')is True and proof.get('prior_profile_restored')is True)
                   or(proof.get('never_dispatched')is True and not attempt))
    return bool(attempt or action['execution_state']!='planned')

def tombstone(conn,workspace,ident):
    """Revoke an original and its recorded derivative lineage in one transaction."""
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,))
    rows=conn.execute("""WITH RECURSIVE victims(id) AS (
      SELECT id FROM assets WHERE id=%s AND workspace_id=%s
      UNION
      SELECT a.id FROM assets a JOIN victims v ON
        (a.metadata->'manifest'->'master'->>'asset_id'=v.id OR
         a.metadata->'manifest'->'source_assets' @> jsonb_build_array(jsonb_build_object('asset_id',v.id)))
      WHERE a.workspace_id=%s
    ) UPDATE assets SET status='deleted',metadata=metadata||jsonb_build_object('deleted_at',now()::text)
      WHERE id IN (SELECT id FROM victims) RETURNING *""",(ident,workspace,workspace)).fetchall()

    from .rights import enqueue_asset
    enqueue_asset(conn,workspace,[row['id'] for row in rows])
    from .document_lifecycle import revoke
    revoke(conn,workspace,[row['id'] for row in rows])
    # A source can disappear before a generated output row exists. Revoke those
    # accepted jobs in this controller-owned workspace transaction as well.
    ids=[row['id'] for row in rows]
    if ids:
        from . import image_pair,jobs
        affected=conn.execute("SELECT * FROM jobs WHERE workspace_id=%s AND payload->>'capability_id'=%s "
                              "AND state NOT IN ('completed','partial','failed','cancelled') "
                              "AND (payload->'input'->'asset_ids') ?| %s ORDER BY id FOR UPDATE",
                              (workspace,image_pair.CAPABILITY,ids)).fetchall()
        for job in affected:
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
            jobs.terminal(conn,workspace,job['id'],'cancelled',error={
                'code':'image_pair_source_changed','message':'An original reference was withdrawn. The hold was released.'})
            conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
        # Withdrawal is an authorized workspace action, independent of the
        # current worker lease. Signal its original request before releasing
        # the hold so the polling native client cancels and purges that attempt.
        stories=conn.execute("SELECT * FROM jobs WHERE workspace_id=%s AND payload->>'route'='native-story-video' "
                             "AND state NOT IN ('completed','partial','failed','cancelled') "
                             "AND (payload->'input'->>'reference_asset_id'=ANY(%s) OR payload->'input'->>'master_asset_id'=ANY(%s)) "
                             "ORDER BY id FOR UPDATE",(workspace,ids,ids)).fetchall()
        for job in stories:
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
            if _production_requires_drain(conn,job):
                # The exact original canonical worker keeps its lease, hold and
                # GPU seat until signed terminal status and restoration settle.
                continue
            jobs.terminal(conn,workspace,job['id'],'cancelled',error={
                'code':'story_source_changed','message':'An original video source was withdrawn. The hold was released.'})
            conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
    return rows

def path_for(row):
    # Object keys are generated by the service; filenames never form filesystem paths.
    path=(config.DATA_ROOT/"objects"/row["object_key"]).resolve()
    if not path.is_relative_to((config.DATA_ROOT/"objects").resolve()): raise ValueError("Invalid object key")
    return path

def persist_validated(row,path):
    """Store only validated bytes, encrypting new objects when the profile enables it."""
    from . import crypto
    path=Path(path);metadata=dict(row.get('metadata') or {})
    remote=metadata.get('storage_backend')=='s3' or object_store.enabled()
    metadata['storage_backend']='s3' if remote else 'local'
    original_key=row['object_key'];key=original_key
    stored=path;encryption=None
    if crypto.enabled():
        cipher=config.DATA_ROOT/'scratch-encrypted'/(row['id']+'-'+os.urandom(8).hex())
        encryption=crypto.encrypt_file(path,cipher,context='artifact:'+row['workspace_id']+':'+row['id'])
        if encryption['plaintext_size']!=row['size_bytes'] or encryption['plaintext_sha256']!=row['checksum']:
            cipher.unlink(missing_ok=True);raise ValueError('Validated object changed before encryption')
        stored=cipher;key=f"validated/{row['workspace_id']}/{row['id']}/{row['checksum']}";metadata['encryption']=encryption
    try:
        if remote:
            if encryption:
                store=object_store.S3Store();store.put_file(key,stored,'application/x-tulshe-envelope')
                if original_key!=key:store.delete(original_key)
            else:key=object_store.S3Store().seal(original_key,row['checksum'],stored,row['mime_type'])
        target=path_for({**row,'object_key':key});target.parent.mkdir(parents=True,exist_ok=True)
        if stored.resolve()!=target.resolve():shutil.move(str(stored),str(target))
        if path.resolve()!=target.resolve():path.unlink(missing_ok=True)
        return target,key,metadata
    finally:
        if encryption:stored.unlink(missing_ok=True)

@contextmanager
def plaintext(row):
    """Authorized callers receive temporary plaintext; ciphertext stays canonical."""
    from . import crypto
    path=path_for(row)
    if not path.exists() and (row['metadata'].get('storage_backend')=='s3' or object_store.enabled()):object_store.S3Store().materialize(row,path)
    if not path.exists():raise FileNotFoundError('Artifact content is unavailable')
    if row['metadata'].get('encryption'):
        with crypto.plaintext_temp(path,context='artifact:'+row['workspace_id']+':'+row['id'],max_bytes=max(1,row['size_bytes'])) as clear:
            if hashlib.sha256(clear.read_bytes()).hexdigest()!=row['checksum']:raise ValueError('Decrypted artifact digest changed')
            yield clear
    else:
        if path.stat().st_size!=row['size_bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=row['checksum']:raise ValueError('Artifact integrity failed')
        yield path

def sign(ident,purpose,expires):
    return hmac.new(config.SECRET.encode(),f"{ident}:{purpose}:{expires}".encode(),hashlib.sha256).hexdigest()

def check_signature(ident,purpose,expires,signature):
    if expires<int(now().timestamp()) or expires>int(now().timestamp())+3600 or not hmac.compare_digest(sign(ident,purpose,expires),signature):
        fail(403,"expired_asset_link","This link expired. Request a fresh authorized link.")

def reserve_upload(conn,workspace,body,base_url):
    project(conn,workspace["id"],body["project_id"])
    if body["mime_type"] not in ALLOWED_MIME: fail(422,"unsupported_asset_type","This local profile does not accept that file format.")
    if not 0<body["size_bytes"]<=MAX_UPLOAD: fail(422,"asset_size_limit","Choose a file between 1 byte and 20 MiB.")
    if not re.fullmatch(r"[0-9a-f]{64}",body["sha256"]): fail(422,"invalid_checksum","Provide a lowercase SHA-256 checksum.")
    ident=uid("asset")
    expires=int((now()+timedelta(minutes=15)).timestamp())
    retention_days=config.PLANS[workspace["plan"]]["retention_days"]
    if workspace.get("retention_days") is not None:
        retention_days=min(retention_days,workspace["retention_days"])
    conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at) VALUES(%s,%s,%s,'uploading',%s,%s,%s,%s,%s,%s)",(ident,workspace["id"],body["project_id"],Path(body["filename"]).name[:200],body["mime_type"],body["size_bytes"],body["sha256"],f"{workspace['id']}/{ident}",now()+timedelta(days=retention_days)))
    row=get_asset(conn,workspace["id"],ident)
    conn.execute('UPDATE assets SET metadata=metadata||%s WHERE id=%s',(jsonb({'storage_backend':'s3' if object_store.enabled() else 'local','quarantine_key':row['object_key'],'upload_link_expires_at':(now()+timedelta(minutes=15)).isoformat()}),ident))
    url=f"{base_url}/v1/assets/{ident}/content?expires={expires}&token={sign(ident,'upload',expires)}"
    if object_store.enabled():url=object_store.S3Store().upload_url(row["object_key"],row["mime_type"],row["size_bytes"])
    return {"asset":public_asset(row),"upload_url":url,"method":"PUT","headers":{"Content-Type":row["mime_type"]},"expires_at":(now()+timedelta(minutes=15)).isoformat()}

def probe(path):
    from services.asset_processing.client import probe as isolated_probe
    return isolated_probe(path)

def validate_content(row,path):
    from services.asset_processing.client import validate_content as isolated_validate
    return isolated_validate(row,path)

def download(conn,workspace,ident,base_url,*,user=None):
    row=get_asset(conn,workspace,ident)
    if row["status"]!="ready": fail(409,"asset_not_ready","This asset is not available for download yet.")
    expires=int((now()+timedelta(minutes=5)).timestamp())
    if not user or not user.get('token_hash'):fail(401,'unauthenticated','A current session is required for a revocable download link.')
    sid=user['token_hash'];purpose='download:'+sid
    return {"asset_id":ident,"url":f"{base_url}/v1/assets/{ident}/download-content?expires={expires}&sid={sid}&token={sign(ident,purpose,expires)}","expires_at":(now()+timedelta(minutes=5)).isoformat()}
