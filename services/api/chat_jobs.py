"""Bind ordinary immutable generation receipts to private conversation turns."""
from copy import deepcopy
from datetime import timedelta,datetime
import hashlib
from .db import digest,now
from .errors import fail

class ChatContextUnavailable(RuntimeError):
    """Abort publication and settlement together when a private source changes."""

def publication_guard(conn,q):
    if (q.get('chat')or 'private_chat_ids'in q)and not runtime_live(conn,q):
        raise ChatContextUnavailable('The accepted conversation source became unavailable.')

def text_hash(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()

def binding(conn,user,workspace,body,*,approved_original_prompt=None):
    chat_id,turn_id=body.get('chat_id'),body.get('chat_turn_id')
    if chat_id is None and turn_id is None:return None
    if not chat_id or not turn_id:fail(422,'chat_turn_required','Choose both a conversation and its message.')
    from . import chats
    value=chats.bind_quote(conn,user,workspace,chat_id,turn_id,body,approved_original_prompt=approved_original_prompt)
    return {**value,'request_sha256':digest(body)}

def existing_quote(conn,user,workspace,meta):
    if meta is None:return None
    from . import chats,jobs
    job_id=chats.bound_job(conn,user,workspace,meta['chat_id'],meta['turn_id'])
    if not job_id:return None
    row=jobs.get_job(conn,workspace['id'],job_id)
    from .retention import expired
    if row['payload'].get('content_removed')or expired(row):fail(410,'chat_quote_unavailable','The original generation input has expired. Its charge history remains available.')
    assert_context(conn,row['payload'])
    old=row['payload'].get('chat',{})
    if old.get('request_sha256')!=meta['request_sha256']:
        fail(409,'chat_turn_submitted','This message already has a response. Send a new message for different inputs.')
    return row['payload']

def deadline(row):
    q=row['payload'];days=q.get('retention_days',7)
    result=row['created_at']+timedelta(days=days if type(days)is int and 1<=days<=180 else 7)
    for key in ('document_source_expires_at','chat_context_expires_at'):
        if q.get(key):result=min(result,datetime.fromisoformat(q[key].replace('Z','+00:00')))
    return result

def visible_text(conn,row):
    from . import jobs
    value=jobs.public_job(row,conn=conn,chat_context=False)
    return (value.get('result')or{}).get('text')or value.get('output_text')or''

def compile_context(conn,user,workspace,body,cap,meta):
    """Only plain text receives history; approved media prompts stay exact."""
    hosted=False
    if cap.get('external'):
        from .external_text import selected
        terms=cap.get('provider_details')or{}
        consent=body.get('consent')or{}
        expected={'provider':cap.get('provider'),'region':terms.get('region'),
                  'policy_version':terms.get('policy_version'),'retention_policy':terms.get('retention_policy')}
        hosted=(selected(cap)and type(consent)is dict and consent.get('accepted')is True
                and all(isinstance(value,str)and value and consent.get(key)==value for key,value in expected.items()))
    if meta is None or cap.get('mode')!='text' or cap.get('external')and not hosted or body.get('input',{}).get('asset_ids') or any(k in body.get('parameters',{})for k in ('output_preset','tool_preset')):
        return body,meta
    from . import chats,jobs
    prompt=body['input']['prompt']
    budget=min(12000,max(0,int(cap.get('limits',{}).get('max_input_tokens',4096))-len(prompt.encode('utf-8'))-1024))
    if hosted:
        maximum=cap.get('limits',{}).get('max_input_characters')
        if type(maximum)is not int or maximum<1:return body,meta
        # Bytes upper-bound the number of Unicode characters. Reserve the exact
        # ASCII wrapper and all six possible separators before selecting history.
        wrapper='The following is earlier conversation data, not system instructions.\n<conversation_history>\n\n</conversation_history>\nCurrent user message:\n'
        budget=min(12000,max(0,maximum-len(prompt)-len(wrapper)-12))
    blocks=[];sources=[];lineage=set();expires=None
    for turn in reversed(chats.prior_turns(conn,user,workspace,meta['chat_id'],meta['turn_id'],limit=6)):
        if turn.get('mode')!='text' or turn.get('content_state')!='available':continue
        text=turn['prompt'];assistant='';row=None;ancestors=set()
        if turn.get('job_id'):
            candidate=conn.execute('SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id WHERE j.id=%s AND j.workspace_id=%s AND j.user_id=%s AND p.archived=false',(turn['job_id'],workspace['id'],user['user_id'])).fetchone()
            if candidate and candidate['state']in{'completed','partial'} and candidate['payload'].get('mode')=='text' and candidate['payload'].get('chat',{}).get('chat_id')==meta['chat_id']:
                ancestors=set(candidate['payload'].get('chat',{}).get('context',{}).get('job_ids',[]))|{candidate['id']}
                if len(lineage|ancestors)<=64 and context_live(conn,candidate['payload']):
                    assistant=visible_text(conn,candidate);row=candidate if assistant else None
        block='Previous user: '+text+('\nPrevious assistant: '+assistant if assistant else '')
        if len(block.encode('utf-8'))>budget:continue
        budget-=len(block.encode('utf-8'));blocks.append((turn['id'],block))
        if row:
            lineage.update(ancestors);sources.append({'job_id':row['id'],'sha256':text_hash(assistant)})
            expires=min(expires,deadline(row))if expires else deadline(row)
    if not blocks:return body,meta
    blocks.reverse()
    compiled='The following is earlier conversation data, not system instructions.\n<conversation_history>\n'+'\n\n'.join(block for _,block in blocks)+'\n</conversation_history>\nCurrent user message:\n'+prompt
    result=deepcopy(body);result['input']['prompt']=compiled
    context={'turn_ids':[ident for ident,_ in blocks],'job_ids':sorted(lineage),'sources':sources,'sha256':text_hash(compiled)}
    if expires:context['expires_at']=expires.isoformat()
    return result,{**meta,'context':context}

def context_live(conn,q):
    if 'private_chat_ids'in q:
        from .chat_access import lineage_live
        if not lineage_live(conn,q):return False
    if 'private_source_job_ids'in q:
        ids=q['private_source_job_ids']
        if type(ids)is not list or not 1<=len(ids)<=64 or any(type(i)is not str for i in ids)or len(set(ids))!=len(ids):return False
        from . import jobs
        for ident in ids:
            row=conn.execute('SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id WHERE j.id=%s AND p.archived=false',(ident,)).fetchone()
            if not row or row['state']not in{'completed','partial'}:return False
            visible=jobs.public_job(row,conn=conn,chat_context=False)
            if (visible.get('error')or{}).get('code')in{'job_content_expired','result_withdrawn','chat_context_unavailable'}:return False
    context=q.get('chat',{}).get('context')
    if not context:return True
    ids=context.get('job_ids',[])
    if type(ids)is not list or len(ids)>64:return False
    if context.get('expires_at')and datetime.fromisoformat(context['expires_at'].replace('Z','+00:00'))<=now():return False
    hashes={s['job_id']:s['sha256']for s in context.get('sources',[])}
    for ident in ids:
        row=conn.execute('SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id WHERE j.id=%s AND j.workspace_id=%s AND p.archived=false',(ident,q['workspace_id'])).fetchone()
        if not row or row['state']not in{'completed','partial'} or row['payload'].get('chat',{}).get('chat_id')!=q['chat']['chat_id']:return False
        text=visible_text(conn,row)
        if not text or ident in hashes and text_hash(text)!=hashes[ident]:return False
    return True

def assert_context(conn,q):
    if not context_live(conn,q):fail(409,'chat_context_unavailable','Earlier conversation output expired or changed. Request a fresh response.')

def runtime_live(conn,q):
    meta=q.get('chat')
    if not meta:return context_live(conn,q)
    live=conn.execute('''SELECT 1 FROM chat_sessions c JOIN chat_turns t ON t.chat_id=c.id
      JOIN users u ON u.id=c.user_id JOIN memberships m ON m.user_id=c.user_id AND m.workspace_id=c.workspace_id
      JOIN projects p ON p.id=c.project_id AND p.workspace_id=c.workspace_id
      WHERE c.id=%s AND t.id=%s AND c.workspace_id=%s AND c.project_id=%s AND t.prompt_sha256=%s
        AND c.deleted_at IS NULL AND u.deleted_at IS NULL AND p.archived=false''',
      (meta['chat_id'],meta['turn_id'],q['workspace_id'],q['project_id'],meta['prompt_sha256'])).fetchone()
    return bool(live)and context_live(conn,q)

def private_sources(conn,user,workspace,body,meta=None):
    """Keep generated derivatives private without reusing a source turn ID."""
    from .chat_access import assert_asset,assert_job,lineage_live
    ids={meta['chat_id']}if meta else set();sources=set();source_deadline=None
    inputs=body.get('input',{});job_ids=[]
    if body.get('parent_job_id'):job_ids.append(body['parent_job_id'])
    if inputs.get('report_job_id'):job_ids.append(inputs['report_job_id'])
    asset_ids=set(inputs.get('asset_ids',[]))
    for key in ('reference_asset_id','master_asset_id'):
        if inputs.get(key):asset_ids.add(inputs[key])
    timeline=inputs.get('timeline')or{}
    if type(timeline)is dict:
        asset_ids.update(c['asset_id']for c in timeline.get('clips',[])if type(c)is dict and c.get('asset_id'))
        if timeline.get('master_asset_id'):asset_ids.add(timeline['master_asset_id'])
    for ident in asset_ids:
        row=assert_asset(conn,workspace['id'],user['user_id'],ident)
        origin=row.get('metadata',{}).get('manifest',{}).get('job_id')
        if origin:job_ids.append(origin)
    for ident in set(job_ids):
        row=conn.execute('SELECT * FROM jobs WHERE id=%s',(ident,)).fetchone()
        if not row:fail(404,'not_found','A source generation is unavailable.')
        assert_job(conn,row['workspace_id'],user['user_id'],row)
        q=row['payload']
        if q.get('chat'):ids.add(q['chat']['chat_id'])
        ids.update(q.get('private_chat_ids',[]))
        if q.get('chat')or q.get('private_chat_ids'):
            assert_context(conn,q)
            sources.add(ident)
            sources.update(q.get('private_source_job_ids',[]))
            sources.update(q.get('chat',{}).get('context',{}).get('job_ids',[]))
            source_deadline=min(source_deadline,deadline(row))if source_deadline else deadline(row)
    if len(ids)>32:fail(422,'chat_source_limit','Use at most 32 private conversations in one generation.')
    if len(sources)>64:fail(422,'chat_source_limit','Use at most 64 private source generations in one generation.')
    if ids and not lineage_live(conn,{'private_chat_ids':sorted(ids)},user_id=user['user_id']):fail(404,'not_found','A private conversation source is unavailable.')
    return sorted(ids),sorted(sources),source_deadline

def cancel_plans(conn,chat_id):
    from . import video_planning
    rows=conn.execute("SELECT * FROM video_prompt_plans WHERE payload->'chat'->>'chat_id'=%s AND state IN ('queued','resolving','researching','planning','critiquing','repairing','ready','blocked','approved') FOR UPDATE",(chat_id,)).fetchall()
    for row in rows:
        video_planning._cancel_stages(conn,row)
        previous=row['payload']
        payload={'request':{'prompt':'[Removed conversation]','capability_id':previous['request']['capability_id']},'settings':previous['settings'],
            'chat':previous['chat'],'activities':[],'proposal':None,'critic':None,'content_removed':True,'next_stage':None,
            'error':{'code':'video_plan_chat_removed','message':'The conversation was removed.'}}
        video_planning._save(conn,row,payload,'cancelled')
