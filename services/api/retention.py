"""Erase expired/deleted content while retaining financial and inference receipts."""
from datetime import timedelta
from .db import transaction,jsonb,audit,now

def expired(job):
    days=job['payload'].get('retention_days',7)
    if type(days) is not int or not 1<=days<=180:days=7
    deadline=job['created_at']+timedelta(days=days)
    if job['payload'].get('chat_context_expires_at'):
        from datetime import datetime
        deadline=min(deadline,datetime.fromisoformat(job['payload']['chat_context_expires_at'].replace('Z','+00:00')))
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


def _removed_chat_sql(alias):
    """Canonical owner-matched deletion links survive ordinary content erasure."""
    return f"""EXISTS(SELECT 1 FROM chat_sessions rc
      LEFT JOIN projects rp ON rp.id=rc.project_id AND rp.workspace_id=rc.workspace_id
      LEFT JOIN users ru ON ru.id=rc.user_id
      WHERE rc.user_id={alias}.user_id
        AND (rc.deleted_at IS NOT NULL OR rp.archived=true OR ru.deleted_at IS NOT NULL)
        AND ((rc.id={alias}.payload->'chat'->>'chat_id' AND rc.workspace_id={alias}.workspace_id)
          OR (jsonb_typeof({alias}.payload->'private_chat_ids')='array'
            AND {alias}.payload->'private_chat_ids' @> jsonb_build_array(rc.id))))"""


def _revoke_chat_assets(limit):
    """Queue origin artifacts and copies for the ordinary retryable byte purge.

    Use one destination-workspace transaction per asset. A copied artifact may
    live outside the deleted chat's workspace, so a source transaction must
    never acquire its destination workspace in reverse order.
    """
    with transaction() as conn:
        candidates=conn.execute("""SELECT a.id,a.workspace_id FROM assets a JOIN jobs j
          ON j.id=a.metadata->'manifest'->>'job_id'
          WHERE a.status NOT IN ('deleted','expired','rejected') AND """+_removed_chat_sql('j')+
          ' ORDER BY a.workspace_id,a.id LIMIT %s',(limit,)).fetchall()
    changed=0
    for candidate in candidates:
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(candidate['workspace_id'],))
            row=conn.execute("""SELECT a.id FROM assets a JOIN jobs j ON j.id=a.metadata->'manifest'->>'job_id'
              WHERE a.id=%s AND a.workspace_id=%s AND a.status NOT IN ('deleted','expired','rejected') AND """
              +_removed_chat_sql('j')+' FOR UPDATE OF a',(candidate['id'],candidate['workspace_id'])).fetchone()
            if not row:continue
            conn.execute("UPDATE assets SET status='deleted',metadata=metadata||jsonb_build_object('deleted_at',now()::text) WHERE id=%s",(row['id'],))
            from .rights import enqueue_asset
            enqueue_asset(conn,candidate['workspace_id'],[row['id']])
            changed+=1
    return changed


def cleanup(limit=100):
    from .document_lifecycle import ROUTE,cleanup as cleanup_documents,erase_report,selected
    processed=cleanup_documents(limit)
    with transaction() as conn:
        rows=conn.execute("""SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id
          WHERE j.state IN ('completed','partial','failed','cancelled')
          AND COALESCE(j.payload->>'content_removed','false')<>'true'
          AND (p.archived OR j.created_at+make_interval(days=>LEAST(180,GREATEST(1,COALESCE((j.payload->>'retention_days')::integer,7))))<=now()
            OR (j.payload->>'route'=%s AND NULLIF(j.payload->>'document_source_expires_at','')::timestamptz<=clock_timestamp())
            OR NULLIF(j.payload->>'chat_context_expires_at','')::timestamptz<=clock_timestamp()
            OR """+_removed_chat_sql('j')+"""
            OR EXISTS(SELECT 1 FROM video_prompt_plan_stages vs JOIN video_prompt_plans vp ON vp.id=vs.plan_id
              JOIN chat_sessions c ON c.id=vp.payload->'chat'->>'chat_id' WHERE vs.job_id=j.id AND c.deleted_at IS NOT NULL))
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
          AND (p.archived OR q.expires_at<=now() OR """+_removed_chat_sql('q')+""")
          ORDER BY q.created_at LIMIT %s FOR UPDATE OF q SKIP LOCKED""",(limit,)).fetchall()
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
    from .chats import cleanup as cleanup_chats
    conversations=cleanup_chats(limit=limit)
    revoked_chat_assets=_revoke_chat_assets(limit)
    return {'chats':conversations,'execution_reports':reports,'jobs':processed,'quotes':len(quotes),'projects':len(projects),'assets':len(assets),'chat_assets_revoked':revoked_chat_assets}
