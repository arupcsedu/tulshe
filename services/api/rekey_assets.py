"""Resumable envelope conversion; originals survive until metadata commits."""
import argparse
import os
from . import assets,crypto,object_store
from .db import transaction,jsonb,audit

def convert(limit=100):
    if not crypto.enabled():raise ValueError('Explicit object encryption must be enabled')
    active,_=crypto.configured().read()
    converted=0;failures=[]
    with transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('tulshe-asset-rewrite',0))")
        rows=conn.execute("""SELECT * FROM assets WHERE status='ready' AND expires_at>now()
          AND COALESCE(metadata->'encryption'->>'key_id','')<>%s
          ORDER BY created_at LIMIT %s FOR UPDATE SKIP LOCKED""",(active,limit)).fetchall()
        for row in rows:
            old_key=row['object_key'];new_key=f"encrypted/{row['workspace_id']}/{row['id']}/{row['checksum']}/{active}"
            target=assets.path_for({**row,'object_key':new_key});target.parent.mkdir(parents=True,exist_ok=True)
            temporary=target.with_name(target.name+'.'+os.urandom(8).hex())
            remote=row['metadata'].get('storage_backend')=='s3'
            try:
                with conn.transaction():
                    with assets.plaintext(row) as clear:encryption=crypto.encrypt_file(clear,temporary,context='artifact:'+row['workspace_id']+':'+row['id'])
                    if encryption['plaintext_size']!=row['size_bytes'] or encryption['plaintext_sha256']!=row['checksum']:raise ValueError('Artifact changed during envelope conversion')
                    if remote:object_store.S3Store().put_file(new_key,temporary,'application/x-tulshe-envelope')
                    temporary.replace(target)
                    previous=list(row['metadata'].get('previous_object_keys',[]))
                    if old_key!=new_key and old_key not in previous:previous.append(old_key)
                    metadata={**row['metadata'],'encryption':encryption,'previous_object_keys':previous}
                    conn.execute('UPDATE assets SET object_key=%s,metadata=%s WHERE id=%s',(new_key,jsonb(metadata),row['id']))
                    audit(conn,row['workspace_id'],None,'asset.envelope_converted',row['id'],{'key_id':active})
                converted+=1
            except Exception as error:failures.append({'asset_id':row['id'],'error_class':type(error).__name__})
            finally:temporary.unlink(missing_ok=True)
    # If this phase fails/crashes, metadata retains the cleanup intent for retry.
    cleanup_previous(limit)
    return {'converted':converted,'failed':len(failures),'failures':failures}

def cleanup_previous(limit=100):
    cleaned=0
    with transaction() as conn:
        rows=conn.execute("SELECT * FROM assets WHERE jsonb_array_length(COALESCE(metadata->'previous_object_keys','[]'::jsonb))>0 LIMIT %s FOR UPDATE SKIP LOCKED",(limit,)).fetchall()
        for row in rows:
            for key in row['metadata']['previous_object_keys']:
                if key==row['object_key']:raise ValueError('Refusing to remove the canonical object')
                assets.path_for({**row,'object_key':key}).unlink(missing_ok=True)
                if row['metadata'].get('storage_backend')=='s3':object_store.S3Store().delete(key)
                cleaned+=1
            conn.execute("UPDATE assets SET metadata=metadata-'previous_object_keys' WHERE id=%s",(row['id'],))
    return cleaned

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--limit',type=int,default=100);args=parser.parse_args()
    if not 1<=args.limit<=1000:parser.error('limit must be between 1 and 1000')
    print(convert(args.limit))
