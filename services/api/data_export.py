"""Bounded account portability: current authorized content and original bytes."""
import hashlib,json,os,shutil,tempfile,time,zipfile
from pathlib import Path
from fastapi.encoders import jsonable_encoder
from . import assets,identity,jobs
from .db import transaction,audit
from .errors import fail

MAX_ENTRIES=1000
MAX_EVENTS=50000
MAX_BYTES=512*1024*1024
MAX_JSON=16*1024*1024

def snapshot(conn,user,*,workspace_id=None,project_id=None):
    from .chat_access import visible_job_sql,visible_asset_sql
    workspaces=identity.workspaces(conn,user['user_id']);allowed=[w['id'] for w in workspaces]
    if workspace_id:
        if workspace_id not in allowed:fail(404,'workspace_access_removed','Workspace is unavailable.')
        allowed=[workspace_id];workspaces=[w for w in workspaces if w['id']==workspace_id]
    if project_id:
        row=conn.execute('SELECT workspace_id FROM projects WHERE id=%s AND workspace_id=ANY(%s) AND archived=false',(project_id,allowed)).fetchone()
        if not row:fail(404,'not_found','Project is unavailable.')
    projects=conn.execute('SELECT * FROM projects WHERE workspace_id=ANY(%s) AND archived=false AND (%s::text IS NULL OR id=%s) ORDER BY id LIMIT %s',(allowed,project_id,project_id,MAX_ENTRIES+1)).fetchall()
    identifiers=[p['id'] for p in projects]
    rows=conn.execute('SELECT j.* FROM jobs j WHERE j.user_id=%s AND j.workspace_id=ANY(%s) AND j.project_id=ANY(%s) AND '+visible_job_sql('j')+' ORDER BY j.id LIMIT %s',(user['user_id'],allowed,identifiers,user['user_id'],MAX_ENTRIES+1)).fetchall()
    artifact_rows=conn.execute("SELECT a.* FROM assets a WHERE a.workspace_id=ANY(%s) AND a.project_id=ANY(%s) AND a.status='ready' AND a.expires_at>now() AND "+visible_asset_sql('a')+" ORDER BY a.id LIMIT %s",(allowed,identifiers,user['user_id'],MAX_ENTRIES+1)).fetchall()
    if any(len(group)>MAX_ENTRIES for group in (projects,rows,artifact_rows)):fail(413,'data_export_too_large','Export one workspace or project at a time.')
    output=[];events=[]
    for row in rows:
        public=jobs.public_job(row,conn=conn)
        removed=public.get('error',{}).get('code') in {'job_content_expired','result_withdrawn','chat_context_unavailable'} if public.get('error') else False
        output.append({**public,'input':None if removed or row['payload'].get('content_removed') else row['payload'].get('input'),'accepted_terms':{k:v for k,v in row['payload'].items() if k not in {'input','consent'}}})
        if not removed:
            remaining=MAX_EVENTS-len(events)
            group=conn.execute('SELECT sequence,type,data,created_at FROM job_events WHERE job_id=%s ORDER BY sequence LIMIT %s',(row['id'],remaining+1)).fetchall()
            if len(group)>remaining:fail(413,'data_export_too_large','This account has many retained stream events. Export one project at a time.')
            from . import activity
            group=[v for v in group if v['type']!='activity' or (activity.visible(row) and activity.valid_event(v))]
            events.extend({'job_id':row['id'],**v} for v in group)
    visible=[]
    from .document_lifecycle import asset_live
    for row in artifact_rows:
        if not asset_live(conn,row):continue
        assets.assert_safe(conn,row);visible.append(assets.public_asset(row))
    visible_ids={row['id'] for row in visible}
    artifact_rows=[row for row in artifact_rows if row['id'] in visible_ids]
    history=conn.execute('SELECT * FROM project_history WHERE project_id=ANY(%s) ORDER BY project_id,revision LIMIT %s',(identifiers,MAX_ENTRIES+1)).fetchall()
    if len(history)>MAX_ENTRIES:fail(413,'data_export_too_large','Export one project at a time.')
    result={'schema_version':'1.0.0','user':{'id':user['user_id'],**{key:user[key] for key in ['email','name']}},'user_id':user['user_id'],'workspaces':workspaces,'projects':projects,'project_history':history,'jobs':output,'job_events':events,'assets':visible,'training_opt_in':False,'scope':'Currently authorized, unexpired retained content. Financial IDs/charges remain in job metadata. Original asset bytes are included in the ZIP archive.'}
    base_size=len(json.dumps(jsonable_encoder(result),ensure_ascii=False).encode())
    if base_size>MAX_JSON:fail(413,'data_export_too_large','Export one workspace or project at a time to stay within the metadata bound.')
    from .chats import export_chats
    # Loading a cold transcript for portability must not promote it or refresh
    # last_used_at. Bound the additional data before reading the next archive.
    result['chats']=export_chats(conn,user['user_id'],workspace_id=workspace_id,project_id=project_id,
                                 limit=MAX_ENTRIES,max_bytes=max(0,MAX_JSON-base_size-32))
    if len(json.dumps(jsonable_encoder(result),ensure_ascii=False).encode())>MAX_JSON:fail(413,'data_export_too_large','Export one workspace or project at a time to stay within the metadata bound.')
    return result,artifact_rows

def prepare(request,*,workspace_id=None,project_id=None):
    root=Path(os.getenv('TULSHE_PLAINTEXT_TMPDIR','/dev/shm/tulshe')).resolve()
    if not root.is_relative_to(Path('/dev/shm')):fail(503,'export_storage_unavailable','Private memory-backed export storage is required.')
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.stat().st_mode & 0o077:raise ValueError('Account export scratch must be private')
    directory=Path(tempfile.mkdtemp(prefix='account-export-',dir=root));path=directory/'account.zip';started=time.monotonic()
    try:
        with transaction() as conn:
            user=identity.authenticate(conn,request)
            from .teams import require_stepup
            require_stepup(conn,user)
            # A simultaneous export from this same account gets an explicit retry.
            if not conn.execute('SELECT pg_try_advisory_xact_lock(hashtextextended(%s,9901)) ok',(user['user_id'],)).fetchone()['ok']:fail(429,'export_busy','An account export is already being prepared. Retry shortly.')
            content,rows=snapshot(conn,user,workspace_id=workspace_id,project_id=project_id)
            total=sum(row['size_bytes'] for row in rows)
            if total>MAX_BYTES:fail(413,'data_export_too_large','Export one workspace or project at a time; this archive exceeds 512 MiB.')
            encoded=json.dumps(jsonable_encoder(content),ensure_ascii=False,indent=2).encode()
            total+=len(encoded)
            if total>MAX_BYTES:fail(413,'data_export_too_large','The archive exceeds its 512 MiB limit.')
            with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED,allowZip64=False) as archive:
                archive.writestr('account.json',encoded)
                for row in rows:
                    if time.monotonic()-started>120:fail(503,'export_deadline','The bounded export deadline elapsed. Export one project at a time.')
                    # Canonical decrypt validates the exact reserved hash and size.
                    with assets.plaintext(row) as clear:
                        extension={'image/png':'.png','image/jpeg':'.jpg','audio/wav':'.wav','audio/mpeg':'.mp3','video/mp4':'.mp4','text/plain':'.txt','text/html':'.html','text/markdown':'.md','application/pdf':'.pdf'}.get(row['mime_type'],'.bin')
                        archive.write(clear,'assets/'+row['id']+extension)
            if path.stat().st_size>MAX_BYTES:fail(413,'data_export_too_large','The complete archive exceeds its 512 MiB limit.')
            # Recheck before giving out the archive, after potentially long object reads.
            current=identity.authenticate(conn,request)
            if current['user_id']!=user['user_id']:fail(401,'unauthenticated','Sign in again.')
            allowed={w['id'] for w in identity.workspaces(conn,user['user_id'])}
            if any(workspace['id'] not in allowed for workspace in content['workspaces']):fail(404,'workspace_access_removed','Workspace access changed while preparing the export.')
            expected_projects={project['id'] for project in content['projects']}
            present_projects={project['id'] for project in conn.execute('SELECT id FROM projects WHERE id=ANY(%s) AND archived=false',(list(expected_projects),)).fetchall()}
            if present_projects!=expected_projects:fail(409,'export_resource_changed','A project changed while preparing the export. Try again.')
            chat_versions={entry['chat']['id']:entry['chat']['revision'] for entry in content.get('chats',[])}
            if chat_versions:
                current_chats=conn.execute('''SELECT c.id,c.revision FROM chat_sessions c
                    JOIN users u ON u.id=c.user_id AND u.deleted_at IS NULL
                    JOIN memberships m ON m.user_id=c.user_id AND m.workspace_id=c.workspace_id
                    JOIN projects p ON p.id=c.project_id AND p.workspace_id=c.workspace_id AND p.archived=false
                    WHERE c.id=ANY(%s) AND c.user_id=%s AND c.deleted_at IS NULL''',
                    (list(chat_versions),user['user_id'])).fetchall()
                if {row['id']:row['revision'] for row in current_chats}!=chat_versions:
                    fail(409,'export_resource_changed','A conversation changed while preparing the export. Try again.')
            for row in rows:
                fresh=assets.get_asset(conn,row['workspace_id'],row['id'])
                from .chat_access import assert_asset
                assert_asset(conn,row['workspace_id'],user['user_id'],fresh)
                if fresh['checksum']!=row['checksum'] or fresh['status']!='ready':fail(409,'export_resource_changed','An asset changed while preparing the export. Try again.')
            from .operations import assert_route
            for job in content['jobs']:
                assert_route(conn,job,accepted=True)
                if job.get('result') is not None or job.get('input') is not None or job.get('output_text'):
                    fresh=conn.execute('SELECT payload FROM jobs WHERE id=%s AND workspace_id=%s',(job['id'],job['workspace_id'])).fetchone()
                    if not fresh:fail(409,'export_resource_changed','A report changed while preparing the export. Try again.')
                    from .chat_jobs import assert_context
                    assert_context(conn,fresh['payload'])
                    from .document_lifecycle import assert_live as assert_document_live
                    assert_document_live(conn,fresh['payload'])
            audit(conn,None,user['user_id'],'account.content_exported',detail={'asset_count':len(rows),'size_bytes':path.stat().st_size})
        return path,directory
    except BaseException:shutil.rmtree(directory,ignore_errors=True);raise

def cleanup_stale():
    root=Path(os.getenv('TULSHE_PLAINTEXT_TMPDIR','/dev/shm/tulshe')).resolve()
    if not root.is_relative_to(Path('/dev/shm')):return 0
    count=0
    for path in root.glob('account-export-*'):
        if path.is_dir() and not path.is_symlink() and time.time()-path.stat().st_mtime>600:shutil.rmtree(path);count+=1
    return count
