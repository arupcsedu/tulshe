"""Retryable asset cleanup; access is revoked before physical removal."""
import argparse
import shutil
from datetime import datetime
from . import assets,object_store,config
from .db import transaction,audit,now

def cleanup():
    from .cache_lifecycle import process_pending as retire_private_caches
    retire_private_caches()
    from .rights import cleanup as retire_withdrawn_sources
    retire_withdrawn_sources()
    from .private_adapter import reconcile as retire_private_candidates
    retire_private_candidates()
    from .native_training import reconcile as retire_native_training_sources
    retire_native_training_sources()
    from .notifications import service as notification_service
    with transaction() as conn:notification_service().store.expire(conn,now())
    from .data_export import cleanup_stale
    cleanup_stale()
    from .rekey_assets import cleanup_previous
    cleanup_previous()
    from .runtime_cleanup import cleanup as purge_runtime_payloads,backfill
    backfill()
    # Compatibility fallback. Do not reserve a 20-row batch away from the
    # independently scheduled canonical purge consumer during remote I/O.
    purge_runtime_payloads(limit=1)
    from . import safety
    from .worker import resolve_quarantined
    safety.set_resolution_handler(resolve_quarantined)
    with transaction() as conn:safety.expire_cases(conn)
    # Revoke copied report content before asset-row locks and physical removal.
    # The document lifecycle consistently takes workspace then job/asset locks.
    from .document_lifecycle import cleanup as cleanup_document_reports
    cleanup_document_reports()
    with transaction() as conn:
        rows=conn.execute("SELECT * FROM assets WHERE (status IN ('deleted','expired','rejected') OR expires_at<=now()) AND COALESCE(metadata->>'cleaned','false')<>'true' FOR UPDATE SKIP LOCKED LIMIT 100").fetchall()
        for row in rows:
            if row["metadata"].get("cleaned"):continue
            conn.execute("UPDATE assets SET status=CASE WHEN status IN ('deleted','rejected') THEN status ELSE 'expired' END WHERE id=%s",(row["id"],))
            from .rights import enqueue_asset
            enqueue_asset(conn,row['workspace_id'],[row['id']])
            assets.path_for(row).unlink(missing_ok=True)
            if row['metadata'].get('storage_backend')=='s3' or object_store.enabled():object_store.S3Store().delete(row["object_key"])
            shutil.rmtree(config.DATA_ROOT/'upload-parts'/row['workspace_id']/row['id'],ignore_errors=True)
            link_expiry=row['metadata'].get('upload_link_expires_at')
            if not link_expiry or datetime.fromisoformat(link_expiry)<=now():conn.execute("UPDATE assets SET metadata=metadata||'{\"cleaned\":true}'::jsonb WHERE id=%s",(row["id"],))
            audit(conn,row["workspace_id"],None,"asset.cleaned",row["id"])
    # Revoke application access immediately. Remote presigns expire independently;
    # repeat transport cleanup until the last issued link has expired, so a late
    # PUT on an S3-compatible implementation cannot leave orphan quarantine bytes.
    with transaction() as conn:
        uploads=conn.execute("SELECT u.*,a.workspace_id,a.object_key FROM upload_sessions u JOIN assets a ON a.id=u.asset_id WHERE u.transport_cleaned=false AND (u.state<>'uploading' OR u.expires_at<=now() OR a.status IN ('deleted','expired','rejected')) FOR UPDATE OF u SKIP LOCKED LIMIT 100").fetchall()
        for upload in uploads:
            if upload['storage_backend']=='s3':
                store=object_store.S3Store();key=f"{upload['workspace_id']}/{upload['asset_id']}"
                try:store.multipart_abort(key,upload['upload_id'])
                except Exception as error:
                    if getattr(error,'response',{}).get('Error',{}).get('Code') not in {'NoSuchUpload','404'}:raise
                store.delete(key)
            shutil.rmtree(config.DATA_ROOT/'upload-parts'/upload['workspace_id']/upload['asset_id'],ignore_errors=True)
            if upload['state']=='uploading':
                conn.execute("UPDATE upload_sessions SET state='aborted' WHERE asset_id=%s",(upload['asset_id'],))
                conn.execute("UPDATE assets SET status='deleted' WHERE id=%s",(upload['asset_id'],))
            if not upload['last_link_expires_at'] or upload['last_link_expires_at']<=now():conn.execute('UPDATE upload_sessions SET transport_cleaned=true WHERE asset_id=%s',(upload['asset_id'],))
        sealed=conn.execute("SELECT id,metadata FROM assets WHERE metadata->>'storage_backend'='s3' AND metadata->>'quarantine_key' IS NOT NULL AND object_key<>metadata->>'quarantine_key' AND COALESCE(metadata->>'transport_cleaned','false')<>'true' LIMIT 100 FOR UPDATE SKIP LOCKED").fetchall()
        for row in sealed:
            object_store.S3Store().delete(row['metadata']['quarantine_key'])
            if datetime.fromisoformat(row['metadata']['upload_link_expires_at'])<=now():conn.execute("UPDATE assets SET metadata=metadata||'{\"transport_cleaned\":true}'::jsonb WHERE id=%s",(row['id'],))
    from .retention import cleanup as erase_retained_content
    erase_retained_content()
    return len(rows)

if __name__=='__main__':
    import time
    parser=argparse.ArgumentParser();parser.add_argument('--watch',action='store_true');args=parser.parse_args()
    while True:
        try:print({'processed':cleanup()},flush=True)
        except Exception as error:
            print({'cleanup_error':type(error).__name__},flush=True)
            if not args.watch:raise
        if not args.watch:break
        time.sleep(30)
