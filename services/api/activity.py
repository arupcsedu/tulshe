"""Durable public action summaries, never model reasoning or untrusted tool output."""
from copy import deepcopy
import os
from . import config

FIELDS={'id','sequence','agent','label','status','summary','tool_name','source_ids','decision_summary'}
REQUIRED={'id','sequence','agent','label','status','summary'}
STATUSES={'planned','running','completed','failed'}

def validate(value,*,sequence=None):
    if not isinstance(value,dict):raise ValueError('Invalid agent activity')
    value=deepcopy(value)
    if sequence is not None:value['sequence']=sequence
    if set(value)-FIELDS or not REQUIRED<=set(value):raise ValueError('Invalid agent activity fields')
    for field,maximum in [('id',80),('agent',64),('label',80),('summary',800),('tool_name',80),('decision_summary',800)]:
        if field in value and (not isinstance(value[field],str) or not value[field].strip() or len(value[field])>maximum or any(ord(c)<32 and c not in '\n\t' for c in value[field])):raise ValueError('Invalid agent activity text')
    if type(value['sequence']) is not int or value['sequence']<1 or not isinstance(value['status'],str) or value['status'] not in STATUSES:raise ValueError('Invalid agent activity state')
    if 'source_ids' in value:
        refs=value['source_ids']
        if not isinstance(refs,list) or len(refs)>10 or any(not isinstance(v,str) or not v.strip() or len(v)>160 for v in refs) or len(set(refs))!=len(refs):raise ValueError('Invalid activity evidence references')
    return value

def emit(conn,job_id,value):
    from . import jobs
    validate(value,sequence=1)
    return jobs.emit(conn,job_id,'activity',{'activity':value})

def snapshot(conn,job_id):
    rows=conn.execute("""SELECT sequence,data FROM (
      SELECT DISTINCT ON (data->'activity'->>'id') sequence,data FROM job_events
      WHERE job_id=%s AND type='activity' ORDER BY data->'activity'->>'id',sequence DESC
      ) latest ORDER BY sequence DESC LIMIT 64""",(job_id,)).fetchall()
    result=[]
    for row in reversed(rows):
        try:
            value=validate(row['data']['activity'])
            if value['sequence']==row['sequence'] and set(row['data'])=={'activity'}:result.append(value)
        except (ValueError,KeyError,TypeError):continue
    return result

def valid_event(event):
    try:
        return (isinstance(event['data'],dict) and set(event['data'])=={'activity'}
                and validate(event['data']['activity'])['sequence']==event['sequence'])
    except (ValueError,KeyError,TypeError):return False

def visible(row):
    from . import jobs
    if not jobs.text_events_allowed(row):return False
    if row['state'] in {'failed','cancelled'}:return False
    if (row.get('error') or {}).get('code') in {'job_content_expired','result_withdrawn','text_profile_withdrawn','safety_blocked','safety_review_required','safety_not_released'}:return False
    # Summaries may include accepted source text. Required-safety deployments
    # release these only with a successfully published output.
    mode=os.getenv('TULSHE_SAFETY_MODE','development' if config.PROFILE=='cpu-dev' else 'required')
    return mode=='development' or row['state'] in {'completed','partial'}

def record(job,value):
    """Fence an execution-stage update with the original workspace and lease."""
    from .db import transaction
    from . import jobs
    from .worker import _owns,LeaseLost
    from .operations import assert_writer,control
    from .rights import withdrawn
    validate(value,sequence=1)
    with transaction() as conn:
        assert_writer(conn)
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
        current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
        if not _owns(conn,job):raise LeaseLost('Agent activity lease was superseded')
        if current['state'] in config.TERMINAL or current['cancel_requested']:raise InterruptedError('Job ended before the next action')
        if control(conn,current['payload'],accepted=True) or withdrawn(conn,current['payload']):raise InterruptedError('Accepted route was withdrawn')
        return emit(conn,job['id'],value)

def row(ident,agent,label,status,summary,**extra):
    return {'id':ident,'agent':agent,'label':label,'status':status,'summary':summary,**extra}
