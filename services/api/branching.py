"""Copy an authorized immutable project revision without generating or charging."""
from datetime import timedelta
from pathlib import Path
import os,shutil,tempfile,time
from fastapi import APIRouter,Request
from pydantic import BaseModel,ConfigDict,Field
from . import assets,config,identity,jobs,object_store
from .db import transaction,jsonb,audit,uid,now
from .errors import fail

router=APIRouter()
class BranchCreate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    name:str=Field(min_length=1,max_length=160)
    revision:int|None=Field(default=None,strict=True,ge=1)

@router.post('/v1/projects/{ident}/branches',status_code=201)
def branch(ident:str,body:BranchCreate,request:Request):
    from .editing import validate_timeline
    if not body.name.strip():fail(422,'invalid_name','Enter a project name.')
    target_files=[];published=False
    try:
        with transaction() as conn:
            user,workspace=identity.scoped(conn,request,write=True)
            source=jobs.project(conn,workspace['id'],ident)
            revision=body.revision or source['revision']
            snapshot=conn.execute('SELECT snapshot FROM project_history WHERE project_id=%s AND revision=%s',(ident,revision)).fetchone()
            if not snapshot:fail(404,'revision_unavailable','This project revision is unavailable.')
            latest_timeline=conn.execute("SELECT snapshot->'timeline' AS timeline FROM project_history WHERE project_id=%s AND revision<=%s AND snapshot?'timeline' ORDER BY revision DESC LIMIT 1",(ident,revision)).fetchone()
            timeline=latest_timeline['timeline'] if latest_timeline else {'clips':[],'captions':[],'master_asset_id':None,'master_offset_ms':0,'width':1280,'height':720}
            validate_timeline(conn,workspace['id'],ident,timeline)
            from .editing import assert_timeline_access
            assert_timeline_access(conn,workspace['id'],user['user_id'],timeline)
            originals=conn.execute("SELECT * FROM assets WHERE workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now() ORDER BY id LIMIT 101",(workspace['id'],ident)).fetchall()
            if len(originals)>100 or sum(row['size_bytes'] for row in originals)>268435456:fail(413,'project_copy_too_large','This bounded project copy supports 100 assets and 256 MiB.')
            new_id=uid('project');mapping={row['id']:uid('asset') for row in originals};started=time.monotonic()
            conn.execute('INSERT INTO projects(id,workspace_id,name,timeline,parent_project_id,parent_revision) VALUES(%s,%s,%s,%s,%s,%s)',(new_id,workspace['id'],body.name.strip(),jsonb(timeline),ident,revision))
            for original in originals:
                from .chat_access import assert_asset
                assert_asset(conn,workspace['id'],user['user_id'],original)
                if time.monotonic()-started>120:fail(503,'project_copy_deadline','The bounded project copy deadline elapsed.')
                assets.assert_safe(conn,original)
                asset_id=mapping[original['id']]
                metadata={key:value for key,value in original['metadata'].items() if key not in {'encryption','quarantine_key','upload_link_expires_at','cleaned','transport_cleaned','previous_object_keys'}}
                old_manifest=metadata.get('manifest') or {}
                expires=min(original['expires_at'],now()+timedelta(days=min(config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days') or 180)))
                metadata['manifest']={**old_manifest,'asset_id':asset_id,'project_id':new_id,'workspace_id':workspace['id'],'created_at':now().isoformat(),'expires_at':expires.isoformat(),'source_assets':[{'asset_id':original['id'],'sha256':original['checksum']}],
                    'copied_from':{'project_id':ident,'revision':revision,'asset_id':original['id'],'sha256':original['checksum'],'generated_at':old_manifest.get('created_at')}}
                row={**original,'id':asset_id,'project_id':new_id,'object_key':workspace['id']+'/'+asset_id,'metadata':metadata}
                memory=Path(os.getenv('TULSHE_PLAINTEXT_TMPDIR','/dev/shm/tulshe'));memory.mkdir(mode=0o700,parents=True,exist_ok=True)
                if memory.stat().st_mode&0o077:raise ValueError('Copy scratch must be private')
                descriptor,temporary=tempfile.mkstemp(prefix='project-copy-',dir=memory);os.close(descriptor);temporary=Path(temporary)
                try:
                    with assets.plaintext(original) as clear:shutil.copyfile(clear,temporary)
                    path,key,stored=assets.persist_validated(row,temporary);target_files.append((path,key,stored.get('storage_backend')=='s3'))
                    conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,%s,%s,%s,%s,%s)",(asset_id,workspace['id'],new_id,original['filename'],original['mime_type'],original['size_bytes'],original['checksum'],key,jsonb(stored),expires))
                finally:temporary.unlink(missing_ok=True)
            copied={**timeline,'clips':[{**clip,'asset_id':mapping[clip['asset_id']]} for clip in timeline['clips']],
                'master_asset_id':mapping[timeline['master_asset_id']] if timeline.get('master_asset_id') else None}
            conn.execute('UPDATE projects SET timeline=%s WHERE id=%s',(jsonb(copied),new_id))
            conn.execute('INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,1,%s)',(new_id,jsonb({'name':body.name.strip(),'timeline':copied,'parent_project_id':ident,'parent_revision':revision})))
            audit(conn,workspace['id'],user['user_id'],'project.branched',new_id,{'parent_project_id':ident,'parent_revision':revision,'asset_count':len(mapping)})
            result=conn.execute('SELECT * FROM projects WHERE id=%s',(new_id,)).fetchone()
        published=True
        return {**result,'asset_mapping':mapping}
    finally:
        if not published:
            for path,key,remote in target_files:
                path.unlink(missing_ok=True)
                if remote:object_store.S3Store().delete(key)
