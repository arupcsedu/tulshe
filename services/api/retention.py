"""Erase expired/deleted content while retaining financial and inference receipts."""
from datetime import timedelta
from .db import transaction,jsonb,audit,now

def expired(job):
    days=job['payload'].get('retention_days',7)
    if type(days) is not int or not 1<=days<=180:days=7
    deadline=job['created_at']+timedelta(days=days)
    from .document_lifecycle import selected,expiry
    if selected(job['payload']):
        document_deadline=expiry(job['payload'])
        if document_deadline is None:return True
        deadline=min(deadline,document_deadline)
    return deadline<=now()

def erased_payload(payload):
    # Accepted route, release, hashes, price and limits remain for accounting.
    return {**{key:value for key,value in payload.items() if key not in {'input','consent','video_planning'}},
            'input':{'prompt':'','asset_ids':[]},'content_removed':True}

def cleanup(limit=100):
    from .document_lifecycle import ROUTE,cleanup as cleanup_documents,erase_report,selected
    processed=cleanup_documents(limit)
    with transaction() as conn:
        rows=conn.execute("""SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id
          WHERE j.state IN ('completed','partial','failed','cancelled')
          AND COALESCE(j.payload->>'content_removed','false')<>'true'
          AND (p.archived OR j.created_at+make_interval(days=>LEAST(180,GREATEST(1,COALESCE((j.payload->>'retention_days')::integer,7))))<=now()
            OR (j.payload->>'route'=%s AND NULLIF(j.payload->>'document_source_expires_at','')::timestamptz<=clock_timestamp()))
          ORDER BY j.created_at LIMIT %s""",(ROUTE,limit)).fetchall()
        for candidate in rows:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(candidate['workspace_id'],))
            job=conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE',(candidate['id'],)).fetchone()
            if job['state'] not in {'completed','partial','failed','cancelled'} or job['payload'].get('content_removed'):continue
            if selected(job['payload']):
                processed+=erase_report(conn,job,reason='document_retention_expired')['jobs']
                continue
            conn.execute("UPDATE jobs SET output_text='',result=NULL,payload=%s WHERE id=%s",(jsonb(erased_payload(job['payload'])),job['id']))
            quote=conn.execute('SELECT payload FROM quotes WHERE id=%s FOR UPDATE',(job['quote_id'],)).fetchone()
            conn.execute("UPDATE quotes SET payload=%s WHERE id=%s",(jsonb(erased_payload(quote['payload'])),job['quote_id']))
            conn.execute('DELETE FROM job_events WHERE job_id=%s',(job['id'],))
            conn.execute('DELETE FROM quarantined_results WHERE job_id=%s',(job['id'],))
            # A hash-only stage tombstone still prevents a lost worker from replaying.
            conn.execute('UPDATE research_stages SET result_ciphertext=NULL WHERE job_id=%s',(job['id'],))
            audit(conn,job['workspace_id'],None,'job.content_erased',job['id'],{'reason':'deleted_project' if not expired(job) else 'retention_expired'})
            processed+=1
        quotes=conn.execute("""SELECT q.* FROM quotes q JOIN projects p ON p.id=q.project_id
          WHERE COALESCE(q.payload->>'content_removed','false')<>'true'
          AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.quote_id=q.id AND j.state NOT IN ('completed','partial','failed','cancelled'))
          AND (NOT EXISTS(SELECT 1 FROM jobs j WHERE j.quote_id=q.id)
            OR EXISTS(SELECT 1 FROM jobs j WHERE j.quote_id=q.id AND j.payload->>'content_removed'='true'))
          AND (p.archived OR q.expires_at<=now()) ORDER BY q.created_at LIMIT %s FOR UPDATE OF q SKIP LOCKED""",(limit,)).fetchall()
        for quote in quotes:conn.execute('UPDATE quotes SET payload=%s WHERE id=%s',(jsonb(erased_payload(quote['payload'])),quote['id']))
        # A reversible archive keeps its content. The permanent deletion flag does not.
        projects=conn.execute("SELECT id,workspace_id FROM projects WHERE archived AND name<>'Deleted project' LIMIT %s FOR UPDATE SKIP LOCKED",(limit,)).fetchall()
        for project in projects:
            conn.execute("UPDATE projects SET name='Deleted project',timeline='{}'::jsonb WHERE id=%s",(project['id'],))
            conn.execute("UPDATE project_history SET snapshot='{\"deleted\":true}'::jsonb WHERE project_id=%s",(project['id'],))
        assets=conn.execute("""SELECT id,metadata FROM assets WHERE status IN ('deleted','expired','rejected')
          AND COALESCE(metadata->>'cleaned','false')='true' AND COALESCE(metadata->>'content_removed','false')<>'true'
          LIMIT %s FOR UPDATE SKIP LOCKED""",(limit,)).fetchall()
        for asset in assets:
            metadata={key:value for key,value in asset['metadata'].items() if key in {'storage_backend','encryption','cleaned','deleted_at','upload_link_expires_at','quarantine_key','transport_cleaned'}}
            metadata['content_removed']=True
            conn.execute("UPDATE assets SET filename='Removed asset',metadata=%s WHERE id=%s",(jsonb(metadata),asset['id']))
        from .execution_reports import expire
        reports=expire(conn,limit=limit)
    return {'execution_reports':reports,'jobs':processed,'quotes':len(quotes),'projects':len(projects),'assets':len(assets)}
