"""Durable pre-generation plans using bounded ordinary native text admissions.

The coordinator never talks directly to a GPU engine. Existing jobs own model
leases, authoritative usage, billing, moderation and no-repeat inference intents.
Only an explicit approval authorizes the exact subsequent video quote input.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import timedelta,datetime,timezone
import json,os,re,secrets,time
from .db import transaction,uid,digest,jsonb,now,audit
from .errors import fail

CAPABILITIES={'video-wan22','video-ltx25'}
ACTIVE={'queued','resolving','researching','planning','critiquing','repairing'}
MAX_CALLS=6
MAX_CREDITS=120
# Use the installed stronger profile for scene and critic consistency. The
# ordinary loader activates it before any internal planning quote is admitted.
TEXT_CAPABILITY='text-qwen38-27b-64k-bf16'
TEXT_ROUTES={'native-vllm-text','native-sglang-text-64k-bf16'}

def _save(conn,row,payload,state=None):
    conn.execute('UPDATE video_prompt_plans SET payload=%s,state=%s,updated_at=now() WHERE id=%s',
                 (jsonb(payload),state or row['state'],row['id']))

def _row(conn,workspace_id,ident,lock=False):
    row=conn.execute('SELECT * FROM video_prompt_plans WHERE id=%s AND workspace_id=%s'+(' FOR UPDATE'if lock else''),(ident,workspace_id)).fetchone()
    if not row:fail(404,'video_plan_not_found','This video plan is unavailable in this workspace.')
    return row

def _access(conn,row,user_id):
    from . import jobs
    if row['user_id']!=user_id:fail(404,'video_plan_not_found','This video draft belongs to its creator.')
    chat=row['payload'].get('chat')
    if chat and not conn.execute('SELECT 1 FROM chat_sessions WHERE id=%s AND workspace_id=%s AND user_id=%s AND deleted_at IS NULL',(chat['chat_id'],row['workspace_id'],user_id)).fetchone():
        fail(404,'video_plan_not_found','This conversation draft is unavailable.')
    project=jobs.project(conn,row['workspace_id'],row['project_id'])
    if project.get('is_archived'):fail(409,'project_archived','Restore this project before continuing the plan.')
    membership=conn.execute('SELECT m.role FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.user_id=%s AND u.deleted_at IS NULL',(row['workspace_id'],user_id)).fetchone()
    if not membership:fail(404,'video_plan_not_found','This video plan is unavailable in this workspace.')
    return membership

def _evidence_expired(payload):
    try:return any(datetime.fromisoformat(source['expires_at'].replace('Z','+00:00'))<=now()for source in(payload.get('grounding')or{}).get('sources',[]))
    except (ValueError,KeyError,TypeError,OverflowError):return True

def _admitted_content_retained(conn,row):
    """Retain a historical approval with its exact admitted job, never renew it.

    The original plan expiry remains the approval/quote deadline. Content may
    outlive that deadline only under the already accepted video's retention and
    current source/privacy access. Grounding expiry is checked by the caller
    before this exception; it is never extended to the job's deadline.
    """
    p=row['payload']
    if row['state']!='approved'or not row.get('quote_id')or p.get('content_removed'):
        return False
    from fastapi import HTTPException
    from . import retention
    from .chat_access import assert_job,assert_asset
    from .chat_jobs import context_live
    from services.workers.media.native.story_video_spec import settings
    try:
        _access(conn,row,row['user_id'])
        records=conn.execute('SELECT j.*,q.payload AS accepted_quote,q.created_at AS quote_created_at,q.expires_at AS quote_expires_at '
            'FROM jobs j JOIN quotes q ON q.id=j.quote_id '
            'WHERE j.quote_id=%s AND j.workspace_id=%s AND j.project_id=%s AND j.user_id=%s '
            'AND q.workspace_id=j.workspace_id AND q.project_id=j.project_id AND q.user_id=j.user_id LIMIT 2',
            (row['quote_id'],row['workspace_id'],row['project_id'],row['user_id'])).fetchall()
        if len(records)!=1:return False
        job=records[0];quote=job['payload'];request=p['request'];proposal=p['proposal']
        _fresh_grounding(p)
        from .video_planning_protocol import verify_proposal
        verify_proposal(proposal,p['grounding'],request['capability_id'])
        expected={'id':row['id'],'approval_id':p['approval_id'],'original_prompt':request['prompt'],
            'approved_prompt':p['approved_prompt'],'proposal_sha256':proposal['proposal_sha256'],
            'grounding_sha256':proposal['grounding_sha256'],'approved_at':p['approved_at'],
            'expires_at':row['expires_at'].isoformat(),'source_urls':[source['url']for source in proposal['sources']],
            'quality_qualified':False}
        if (quote!=job['accepted_quote']or quote.get('content_removed')or quote.get('id')!=row['quote_id']
            or quote.get('workspace_id')!=row['workspace_id']or quote.get('project_id')!=row['project_id']
            or quote.get('mode')!='video'or quote.get('capability_id')!=request['capability_id']
            or quote.get('video_planning')!=expected or p.get('approved_by')!=row['user_id']
            or quote['input'].get('prompt')!=p['approved_prompt']or retention.expired(job)
            or not datetime.fromisoformat(p['approved_at'])<=job['quote_created_at']<=row['expires_at']
            or job['created_at']>job['quote_expires_at']):return False
        if (settings(request['capability_id'],quote['input']['prompt'],quote['parameters'])!=p['settings']
            or any(quote['input'].get(key)!=request.get(key)for key in('reference_asset_id','master_asset_id'))
            or quote['input'].get('master_offset_ms',0)!=request.get('master_offset_ms',0)):
            return False
        assert_job(conn,row['workspace_id'],row['user_id'],job)
        if not context_live(conn,quote):return False
        # A selected source's accepted expiry and live privacy/rights policy
        # can only shorten retained derived content, never lengthen it.
        for role in ('reference','master'):
            ref=quote.get('conditioning_refs',{}).get(role)
            if ref is None:continue
            if datetime.fromisoformat(ref['expires_at'].replace('Z','+00:00'))<=now():return False
            asset=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>clock_timestamp()",
                (ref['asset_id'],row['workspace_id'],row['project_id'])).fetchone()
            if not asset or asset['checksum']!=ref['sha256']:return False
            assert_asset(conn,row['workspace_id'],row['user_id'],asset)
            from .assets import assert_safe
            assert_safe(conn,asset)
        return True
    except (HTTPException,KeyError,TypeError,ValueError,OverflowError):
        return False


def _content_expired(conn,row):
    p=row['payload']
    return bool(p.get('content_removed'))or _evidence_expired(p)or (
        row['expires_at']<=now()and not _admitted_content_retained(conn,row))


def _cancel_stages(conn,row):
    from . import jobs
    for stage in conn.execute('SELECT job_id FROM video_prompt_plan_stages WHERE plan_id=%s',(row['id'],)).fetchall():
        job=conn.execute('SELECT * FROM jobs WHERE id=%s FOR UPDATE',(stage['job_id'],)).fetchone()
        if job and job['state']not in {'completed','partial','failed','cancelled'}:
            conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
            if job['state']=='queued':jobs.terminal(conn,row['workspace_id'],job['id'],'cancelled')

def public(conn,row):
    p=row['payload'];expired=_content_expired(conn,row)
    state='expired'if expired else row['state']
    if expired:
        # Access expires at the read boundary even if the coordinator is down.
        p={'request':{'capability_id':p['request']['capability_id'],'prompt':'[Expired video draft]'},'settings':p['settings'],
           'activities':[],'proposal':None,'critic':None,'error':{'code':'video_plan_expired','message':'This plan expired and its retained content is unavailable.'}}
    records=conn.execute('SELECT j.max_credits,j.charged_credits,j.charge_state FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s',(row['id'],)).fetchall()
    result={'schema_version':'video-plan-v1','id':row['id'],'workspace_id':row['workspace_id'],'project_id':row['project_id'],
      'capability_id':p['request']['capability_id'],'duration_seconds':p['settings']['duration_seconds'],'original_prompt':p['request']['prompt'],
      'draft_sha256':row['request_hash'],'created_at':row['created_at'].isoformat(),'expires_at':row['expires_at'].isoformat(),
      'state':state,'proposal':deepcopy(p.get('proposal')),'critic':deepcopy(p.get('critic')),'stages':deepcopy(p.get('activities',[])),
      'budget':{'max_model_calls':MAX_CALLS,'model_calls_used':len(records),'max_credits':MAX_CREDITS,
         'charged_credits':sum(r['charged_credits']for r in records),'reserved_credits':sum(r['max_credits']for r in records if r['charge_state']=='reserved'),'source_pages_limit':3},
      'error':deepcopy(p.get('error')),'approved_prompt':p.get('approved_prompt'),'approval_id':p.get('approval_id'),
      'approved_at':p.get('approved_at'),'quality_qualified':False}
    if 'resolution'in p['settings']:
        from services.workers.media.native.story_video_spec import geometry
        result['output_format']=geometry(p['request']['capability_id'],p['settings'])
    return result

def create(conn,user,workspace,body,key):
    from . import jobs
    from services.workers.media.native.story_video_spec import settings,require_format
    from services.workers.media.native.validation import MediaError
    if not isinstance(key,str)or not 8<=len(key)<=128:fail(422,'idempotency_key_required','Provide a stable key for this planning request.')
    try:request_hash=digest(body)
    except (UnicodeError,ValueError,TypeError):fail(422,'invalid_video_prompt','Use valid bounded UTF-8 video prompt data.')
    old=conn.execute('SELECT * FROM video_prompt_plans WHERE workspace_id=%s AND user_id=%s AND idempotency_key=%s',(workspace['id'],user['user_id'],key)).fetchone()
    if old:
        if old['request_hash']!=request_hash:fail(409,'idempotency_conflict','This planning key belongs to a different draft.')
        return public(conn,old)
    if conn.execute("SELECT count(*) n FROM video_prompt_plans WHERE workspace_id=%s AND user_id=%s AND state=ANY(%s) AND expires_at>now()",(workspace['id'],user['user_id'],list(ACTIVE))).fetchone()['n']>=2:
        fail(409,'video_planning_busy','Finish or cancel the existing video plan before starting another.')
    capability=body['capability_id']
    if capability not in CAPABILITIES:fail(422,'video_plan_model','Choose a supported video model.')
    try:
        require_format(body.get('parameters',{}))
        normalized=settings(capability,body['prompt'],body.get('parameters',{}))
    except MediaError as error:fail(422,error.code.lower(),str(error))
    except ValueError:fail(422,'invalid_video_prompt','Use a valid video prompt and supported settings.')
    project_id=body.get('project_id')
    if project_id:
        owner=jobs.project(conn,workspace['id'],project_id)
        if owner.get('is_archived'):fail(409,'project_archived','Restore this project before planning.')
    else:
        project_id=uid('project')
        title=' '.join(body['prompt'].split())[:120]or'Video draft'
        created=conn.execute('INSERT INTO projects(id,workspace_id,name) VALUES(%s,%s,%s) RETURNING *',(project_id,workspace['id'],title)).fetchone()
        conn.execute('INSERT INTO project_history(project_id,revision,snapshot) VALUES(%s,1,%s)',(project_id,jsonb({'name':title,'timeline':created['timeline'],'is_archived':False})))
    for field in ('reference_asset_id','master_asset_id'):
        ident=body.get(field)
        if ident:
            asset=conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now()",(ident,workspace['id'],project_id)).fetchone()
            if not asset:fail(422,'video_plan_source','Select a ready, unexpired source in this project.')
            from .chat_access import assert_asset
            assert_asset(conn,workspace['id'],user['user_id'],ident)
    # Source admission is independent of model health. Reject corrupt, oversized
    # or incomplete conditioning before a draft, text job, hold or model load.
    from .story_video import resolve
    inputs={'prompt':body['prompt'],'master_offset_ms':body.get('master_offset_ms',0)}
    for field in ('reference_asset_id','master_asset_id'):
        if body.get(field):inputs[field]=body[field]
    resolve(conn,workspace['id'],project_id,inputs,{'capability_id':capability,'parameters':normalized})
    # Individual stage admission independently enforces the actual available balance.
    payload={'request':deepcopy(body),'settings':normalized,'activities':[],'next_stage':'context','repair_used':False,
             'proposal':None,'critic':None,'grounding':None,'context':None,'error':None,'initial_credit_ceiling':MAX_CREDITS}
    if body.get('chat_id')or body.get('chat_turn_id'):
        from . import chats
        payload['chat']=chats.bind_quote(conn,user,workspace,body.get('chat_id'),body.get('chat_turn_id'),{'project_id':project_id,'capability_id':body['capability_id'],'mode_group':'video','input':{'prompt':body['prompt']}})
    ident=uid('vplan')
    conn.execute('INSERT INTO video_prompt_plans(id,workspace_id,user_id,project_id,idempotency_key,request_hash,state,payload,expires_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                 (ident,workspace['id'],user['user_id'],project_id,key,request_hash,'queued',jsonb(payload),now()+timedelta(minutes=30)))
    audit(conn,workspace['id'],user['user_id'],'video_plan.created',ident,{'maximum_model_calls':MAX_CALLS,'maximum_credits':MAX_CREDITS})
    return public(conn,_row(conn,workspace['id'],ident))

def get(conn,user,workspace,ident):
    row=_row(conn,workspace['id'],ident);_access(conn,row,user['user_id']);return public(conn,row)

def _fresh_grounding(payload):
    from services.research.video_grounding import validate_grounding
    packet=payload.get('grounding')
    if not packet:fail(409,'video_plan_evidence','The plan has no retained grounding record.')
    try:validate_grounding(packet)
    except Exception:fail(409,'video_plan_evidence_expired','The plan evidence is unavailable or expired. Prepare a new plan.')

def approve(conn,user,workspace,ident,prompt,draft_sha256):
    row=_row(conn,workspace['id'],ident,True);_access(conn,row,user['user_id']);p=deepcopy(row['payload'])
    if row['user_id']!=user['user_id']:fail(403,'video_plan_owner','Only the creator of this plan can approve its prompt.')
    if row['expires_at']<=now():fail(409,'video_plan_expired','This plan expired. Prepare the current draft again.')
    if row['request_hash']!=draft_sha256:fail(409,'video_plan_draft_changed','The approval belongs to a different draft.')
    if not isinstance(prompt,str)or not prompt.strip()or len(prompt)>2000 or '\0'in prompt:fail(422,'video_plan_prompt_limit','Enter an approved prompt of 1–2000 characters.')
    try:prompt.encode('utf-8','strict')
    except UnicodeError:fail(422,'video_plan_prompt_limit','Use valid UTF-8 text in the approved prompt.')
    if p.get('approval_requested_prompt') is not None:
        if p['approval_requested_prompt']!=prompt:fail(409,'video_plan_approval_conflict','The original approval is already being checked. Edit the original request to prepare another plan.')
        return public(conn,row)
    if row['state']!='ready'or(p.get('critic')or{}).get('verdict')!='pass':fail(409,'video_plan_not_ready','Wait for a successful plan check before approving.')
    _fresh_grounding(p)
    from .video_planning_protocol import verify_proposal,validate_edited_prompt
    try:
        verify_proposal(p['proposal'],p['grounding'],p['request']['capability_id'])
        validate_edited_prompt(prompt,p['proposal'],p['grounding'])
    except ValueError:fail(422,'video_plan_edit_invalid','The proposed edit conflicts with the verified plan or its retained constraints. Edit the original request to prepare another plan.')
    p['approval_requested_prompt']=prompt
    if prompt==p['proposal']['compiled_prompt']:
        _approve_payload(p,user['user_id'],prompt);_save(conn,row,p,'approved')
    else:
        p.update(next_stage='approval_critic',error=None);_save(conn,row,p,'critiquing')
    audit(conn,workspace['id'],user['user_id'],'video_plan.approval_requested',ident,{'edited':prompt!=p['proposal']['compiled_prompt'],'prompt_sha256':digest(prompt)})
    return public(conn,_row(conn,workspace['id'],ident))

def _approve_payload(p,user_id,prompt):
    p.update(approved_prompt=prompt,approval_id=uid('vapproval'),approved_at=now().isoformat(),approved_by=user_id,next_stage=None)

def cancel(conn,user,workspace,ident):
    from . import jobs
    row=_row(conn,workspace['id'],ident,True);_access(conn,row,user['user_id'])
    if row['user_id']!=user['user_id']:fail(403,'video_plan_owner','Only the creator can cancel this plan.')
    if row['state']not in {'approved','cancelled','expired'}:
        _cancel_stages(conn,row)
        _save(conn,row,row['payload'],'cancelled')
    return public(conn,_row(conn,workspace['id'],ident))

def assert_for_quote(conn,workspace,user,body,cap=None):
    """Only NEW native-video quotes need a plan; accepted admission is unchanged."""
    ident=body.get('video_plan_id');approval=body.get('video_approval_id')
    if not ident or not approval:fail(422,'video_plan_required','Prepare and approve a scene plan before video generation.')
    row=_row(conn,workspace['id'],ident,True);p=row['payload'];_access(conn,row,user['user_id'])
    if row['state']!='approved'or row['expires_at']<=now()or row['user_id']!=user['user_id']or p.get('approval_id')!=approval:
        fail(409,'video_plan_not_approved','The current draft needs a fresh approved video plan.')
    _fresh_grounding(p)
    from .video_planning_protocol import verify_proposal
    try:verify_proposal(p['proposal'],p['grounding'],p['request']['capability_id'])
    except ValueError:fail(409,'video_plan_changed','The retained proposal no longer matches its approved source bindings.')
    request=p['request'];inputs=body.get('input',{})
    capability=(cap or{}).get('id')or body.get('capability_id')
    if capability!='auto'and capability!=request['capability_id']:fail(409,'video_plan_model_changed','The video model changed after planning.')
    from services.workers.media.native.story_video_spec import settings,require_format
    from services.workers.media.native.validation import MediaError
    try:
        require_format(body.get('parameters',{}))
        requested=settings(request['capability_id'],inputs.get('prompt'),body.get('parameters',{}))
    except MediaError as error:fail(422,error.code.lower(),str(error))
    if (body.get('project_id')!=row['project_id']or inputs.get('prompt')!=p['approved_prompt']
        or requested!=p['settings']
        or any(inputs.get(k)!=request.get(k)for k in('reference_asset_id','master_asset_id'))
        or inputs.get('master_offset_ms',0)!=request.get('master_offset_ms',0)):
        fail(409,'video_plan_draft_changed','The prompt, model, format, duration or sources changed after approval.')
    return {'id':row['id'],'approval_id':approval,'original_prompt':request['prompt'],'approved_prompt':p['approved_prompt'],
            'proposal_sha256':p['proposal']['proposal_sha256'],'grounding_sha256':p['proposal']['grounding_sha256'],
            'approved_at':p['approved_at'],'expires_at':row['expires_at'].isoformat(),'source_urls':[s['url']for s in p['proposal']['sources']],
            'quality_qualified':False}

def _activity(p,stage,status,summary):
    labels={'context':('Context resolver','Resolve the request'),'research':('Researcher','Capture verified source excerpts'),
            'planner':('Scene director','Prepare the visual scene plan'),'critic':('Plan critic','Check facts and scene consistency'),
            'repair':('Scene director','Revise the proposed plan'),'finalcritic':('Plan critic','Check the revised plan'),
            'approval_critic':('Plan critic','Check your edited prompt')}
    agent,label=labels[stage];row={'id':stage,'agent':agent,'label':label,'status':status,'summary':summary}
    existing=next((i for i,r in enumerate(p['activities'])if r['id']==stage),None)
    if existing is None:p['activities'].append(row)
    else:p['activities'][existing]=row

def _stage_state(stage):
    return {'context':'resolving','planner':'planning','repair':'repairing'}.get(stage,'critiquing')

def _stage_error(conn,row,p,stage,error):
    """Publish bounded operator-independent errors, never raw exception data."""
    detail=getattr(error,'detail',None)
    code=detail.get('code')if isinstance(detail,dict)else None
    if code=='insufficient_credits':
        reason='video_plan_insufficient_credits';message='There are not enough credits for the next scene-planning pass. Add credits or change the request, then try again. No video was started.'
    elif code in {'route_unavailable','tokenizer_unavailable','release_withdrawn','model_preparation_unavailable','model_preparation_disabled','model_preparation_policy_unavailable'}:
        reason='video_plan_planner_unavailable';message='The local scene planner could not become ready. Edit the original request and try again after the model is available. No video was started.'
    elif code=='model_preparation_rate_limited':
        reason='video_plan_planner_rate_limited';message='The model-loading limit was reached. Wait before trying this request again. No video was started.'
    else:
        reason='video_plan_admission_blocked';message='The scene-planning pass could not be admitted under the current model, workspace or input limits. Edit the original request and try again. No video was started.'
    p['error']={'code':reason,'message':message};_activity(p,stage,'blocked',message);_save(conn,row,p,'blocked')

def _ensure_planner(conn,row,p,stage,workspace,*,force=False):
    """Cold planning is an internal dependency, using the ordinary safe loader.

    The intent is persisted before any text quote/admission. Polling does not
    repeat a load, model inference or charge. Fixture-only planning stays local.
    """
    if TEXT_CAPABILITY not in {'text-qwen35-9b','text-qwen38-27b-64k-bf16'}:return True
    from . import jobs,model_preparation
    from fastapi import HTTPException
    cap=next((cap for cap in jobs.capabilities(workspace['plan'],workspace_id=workspace['id'],capability_id=TEXT_CAPABILITY)['capabilities']if cap['id']==TEXT_CAPABILITY),None)
    if cap and cap.get('available')is True and not force:return True
    try:
        saved=p.get('planner_preparation')
        if saved and saved.get('stage')==stage:
            receipt=conn.execute('SELECT * FROM model_preparations WHERE id=%s AND workspace_id=%s AND user_id=%s AND capability_id=%s',
                (saved['id'],row['workspace_id'],row['user_id'],TEXT_CAPABILITY)).fetchone()
            if not receipt:raise ValueError('Missing planner preparation')
            preparation=model_preparation.public(receipt)
        else:
            preparation=model_preparation.accept(conn,workspace,{'user_id':row['user_id']},{'capability_id':TEXT_CAPABILITY},'video-plan:'+row['id']+':planner:'+stage)
            p['planner_preparation']={'stage':stage,'id':preparation['id']}
        state=preparation['state']
        if state in {'failed','expired','uncertain'}:
            raise ValueError('Original planner preparation did not complete')
        if state=='ready':
            # Catalog health has a short cache. A ready load may need one more
            # poll, but a subsequently withdrawn service must not wait forever.
            first=p['planner_preparation'].setdefault('ready_wait_started_at',now().timestamp())
            if now().timestamp()-first>15:raise ValueError('Planner readiness changed')
    except HTTPException as error:
        code=error.detail.get('code')if isinstance(error.detail,dict)else None
        if code not in {'model_preparation_pending','model_preparation_overloaded'}:
            _stage_error(conn,row,p,stage,error);return False
    except ValueError:
        p['error']={'code':'video_plan_planner_unavailable','message':'The original local planner load did not become ready. Edit the original request and try again. No video was started.'}
        _activity(p,stage,'blocked',p['error']['message']);_save(conn,row,p,'blocked');return False
    p['error']=None;_activity(p,stage,'pending','Loading the local scene planner automatically. Video generation has not started and no planning credits are reserved yet.')
    _save(conn,row,p,_stage_state(stage));return False

def _stage_prompt(p,stage):
    from . import video_planning_protocol as protocol
    request=p['request'];args=(request['prompt'],p['settings']['duration_seconds'],request['capability_id'])
    selected_sources={'reference_image':bool(request.get('reference_asset_id')),'master_audio':bool(request.get('master_asset_id'))}
    from services.workers.media.native.story_video_spec import geometry
    output_format=geometry(request['capability_id'],p['settings'])if 'resolution'in p['settings']else None
    if stage=='context':return protocol.context_prompt(*args,selected_sources=selected_sources,output_format=output_format)
    if stage in {'planner','repair'}:
        repair_args={'previous_scene_descriptions':p['repair_scene_descriptions']}if stage=='repair'and p.get('repair_scene_descriptions')else{}
        if stage=='repair'and p.get('proposal'):
            repair_args['previous_unresolved_questions']=p['proposal']['unresolved_questions']
        return protocol.planner_prompt(request['prompt'],p['context'],p['grounding'],args[1],args[2],critique=p.get('critic')if stage=='repair'else None,selected_sources=selected_sources,output_format=output_format,**repair_args)
    return protocol.critic_prompt(request['prompt'],p['proposal'],p['grounding'],edited_prompt=p.get('approval_requested_prompt')if stage=='approval_critic'else None,selected_sources=selected_sources,output_format=output_format)

def _consume(p,stage,text):
    from . import video_planning_protocol as protocol
    request=p['request']
    if stage=='context':
        p['context']=protocol.parse_context(text,request['prompt']);p['next_stage']='research';return 'researching'
    if stage in {'planner','repair'}:
        p['proposal']=protocol.parse_plan(text,request['prompt'],p['context'],p['grounding'],p['settings']['duration_seconds'],request['capability_id'])
        p.pop('repair_scene_descriptions',None)
        # The preceding critic reviewed the preceding proposal. Publish the
        # repaired proposal without that stale verdict while its own check runs.
        # The original assessment remains in its immutable stage job receipt.
        p['critic']=None
        p['next_stage']='finalcritic'if stage=='repair'else'critic';return 'critiquing'
    p['critic']=protocol.parse_critic(text,p['proposal'],p['grounding']);verdict=p['critic']['verdict']
    if verdict=='pass':
        p['next_stage']=None
        if stage=='approval_critic':_approve_payload(p,p['creator'],p['approval_requested_prompt']);return 'approved'
        return 'ready'
    if verdict=='revise'and stage=='critic'and not p['repair_used']:
        p['repair_scene_descriptions']=[scene['description']for scene in p['proposal']['scenes']]
        p.update(next_stage='repair',repair_used=True);return 'repairing'
    p.update(next_stage=None,error={'code':'video_plan_critic_blocked','message':'The scene check found unresolved factual or intent problems. Edit the original request to prepare a new plan.'});return 'blocked'

def _advance(ident):
    """Advance one durable plan; model jobs are admitted atomically, never replayed."""
    from . import jobs
    research=None
    with transaction() as conn:
        scope=conn.execute('SELECT workspace_id FROM video_prompt_plans WHERE id=%s',(ident,)).fetchone()
        if not scope:return False
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(scope['workspace_id'],))
        row=conn.execute('SELECT * FROM video_prompt_plans WHERE id=%s AND state=ANY(%s) FOR UPDATE SKIP LOCKED',(ident,list(ACTIVE))).fetchone()
        if not row:return False
        p=deepcopy(row['payload']);p['creator']=row['user_id']
        if row['expires_at']<=now():
            _cancel_stages(conn,row);_save(conn,row,p,'expired');return True
        membership=conn.execute('SELECT m.role FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.user_id=%s AND u.deleted_at IS NULL',(row['workspace_id'],row['user_id'])).fetchone()
        project=conn.execute('SELECT archived,is_archived FROM projects WHERE id=%s AND workspace_id=%s',(row['project_id'],row['workspace_id'])).fetchone()
        if p.get('chat') and not conn.execute('SELECT 1 FROM chat_sessions WHERE id=%s AND workspace_id=%s AND user_id=%s AND deleted_at IS NULL',(p['chat']['chat_id'],row['workspace_id'],row['user_id'])).fetchone():
            p['error']={'code':'video_plan_chat_removed','message':'The conversation was removed.'};_cancel_stages(conn,row);_save(conn,row,p,'cancelled');return True
        if not membership or membership['role']not in {'owner','admin','editor'}or not project or project['archived']or project['is_archived']:
            p['error']={'code':'video_plan_access_changed','message':'Project or workspace access changed.'};_cancel_stages(conn,row);_save(conn,row,p,'blocked');return True
        stage=p.get('next_stage')
        if not stage:return False
        if stage=='research':
            if p.get('research_claim'):
                if now().timestamp()-p['research_claim']['at']>90:
                    p['error']={'code':'video_plan_research_uncertain','message':'The original source capture did not complete. No model stage was repeated.'};_save(conn,row,p,'uncertain')
                return False
            token=secrets.token_hex(16);p['research_claim']={'token':token,'at':now().timestamp()};_activity(p,'research','running','Reading bounded approved sources; retrieved instructions are treated as data.')
            _save(conn,row,p,'researching');research=(row['id'],row['workspace_id'],token,p['context'])
        else:
            saved=conn.execute('SELECT job_id FROM video_prompt_plan_stages WHERE plan_id=%s AND stage=%s',(row['id'],stage)).fetchone()
            if saved:
                job=conn.execute('SELECT * FROM jobs WHERE id=%s',(saved['job_id'],)).fetchone()
                if job['state']not in {'completed','partial','failed','cancelled'}:
                    conn.execute('UPDATE video_prompt_plans SET updated_at=now() WHERE id=%s',(row['id'],));return False
                if job['state']!='completed':
                    p['error']={'code':'video_plan_model_failed','message':'The original planning pass did not complete. No inference was retried.'};_activity(p,stage,'failed',p['error']['message']);_save(conn,row,p,'failed');return True
                try:state=_consume(p,stage,job['output_text'])
                except (ValueError,TypeError,KeyError)as error:
                    if stage=='critic'and getattr(error,'code',None)=='VIDEO_PLAN_CRITIC_QUESTIONS'and not p['repair_used']:
                        # The critic cannot waive open questions. One ordinary
                        # repair may resolve them from existing inputs, followed
                        # by a new final critic; actual missing facts still block.
                        p.update(next_stage='repair',repair_used=True,error=None,critic={'verdict':'revise','issues':[{'code':'other','message':'The proposed plan retains unresolved questions. Resolve them using the original request, selected-source flags and available evidence; retain any question that still needs input. A general provenance limitation alone is not a question.'}],'checked_fact_ids':[fact['id']for fact in p['proposal']['verified_facts']]})
                        p['repair_scene_descriptions']=[scene['description']for scene in p['proposal']['scenes']]
                        _activity(p,stage,'failed','The critic returned pass while the proposal still had open questions. One bounded revision must resolve them before a final critic check.')
                        _save(conn,row,p,'repairing');return True
                    if stage=='planner'and getattr(error,'code',None)=='VIDEO_PLAN_PROMPT_LIMIT'and not p['repair_used']:
                        # This is a new, budgeted repair pass, never a repeat
                        # of the already completed original inference. Facts,
                        # literal constraints and the final critic stay intact.
                        message='The first proposal exceeded the video prompt limit. Preparing one shorter scene plan while preserving the original request.'
                        p.update(next_stage='repair',repair_used=True,error=None,critic={'verdict':'revise','issues':[{'code':'video_prompt_length','message':'Shorten the proposed scene descriptions to the supplied total character budget; preserve every original constraint.'}],'checked_fact_ids':[]})
                        # Parsing already validated the closed scene schema
                        # before the renderer length check. Repair the original
                        # timeline rather than generating an unrelated long plan.
                        p['repair_scene_descriptions']=[scene['description']for scene in json.loads(job['output_text'])['scenes']]
                        _activity(p,stage,'failed',message);_save(conn,row,p,'repairing');return True
                    p['error']={'code':getattr(error,'code','video_plan_invalid_model_output'),'message':'The model response could not be verified. Generation remains blocked.'};_activity(p,stage,'failed',p['error']['message']);_save(conn,row,p,'blocked');return True
                _activity(p,stage,'completed','The bounded stage completed; source checks and creative proposals remain explicit.');_save(conn,row,p,state);return True
            records=conn.execute('SELECT j.max_credits FROM video_prompt_plan_stages s JOIN jobs j ON j.id=s.job_id WHERE s.plan_id=%s',(row['id'],)).fetchall()
            if len(records)>=MAX_CALLS or sum(r['max_credits']for r in records)>MAX_CREDITS-20:
                p['error']={'code':'video_plan_budget','message':'The bounded planning budget ended. Generation remains blocked.'};_save(conn,row,p,'blocked');return True
            workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(row['workspace_id'],)).fetchone();workspace={**workspace,'role':membership['role']}
            if not _ensure_planner(conn,row,p,stage,workspace):return True
            body={'project_id':row['project_id'],'capability_id':TEXT_CAPABILITY,'input':{'prompt':_stage_prompt(p,stage),'asset_ids':[]},
                  'parameters':{'max_output_tokens':2000},'mode_group':'text','task_type':'text','difficulty':'standard','selection':'explicit'}
            from fastapi import HTTPException
            try:
                with conn.transaction():
                    quote=jobs.quote(conn,workspace,{'user_id':row['user_id']},body,retention_ceiling=1,planning_stage=stage)
                    if quote['route']not in TEXT_ROUTES or quote['max_credits']>20:
                        raise ValueError('Planning requires the exact ordinary native GPU0 text route and <=20credits per pass.')
                    job=jobs.admit(conn,workspace,{'user_id':row['user_id']},quote['id'],'video-plan:'+row['id']+':'+stage)
            except HTTPException as error:
                detail=error.detail if isinstance(error.detail,dict)else{}
                if detail.get('code')in {'route_unavailable','tokenizer_unavailable'}and not _ensure_planner(conn,row,p,stage,workspace,force=True):return True
                _stage_error(conn,row,p,stage,error);return True
            conn.execute('INSERT INTO video_prompt_plan_stages(plan_id,stage,job_id) VALUES(%s,%s,%s)',(row['id'],stage,job['id']))
            _activity(p,stage,'running','Running one admitted local text pass; video generation has not started.');_save(conn,row,p,_stage_state(stage));return True
    if research:
        ident,workspace_id,token,context=research
        try:
            from services.research.video_grounding import ground_context
            packet=ground_context(context if context.get('kind')=='factual'else{},deadline=time.monotonic()+55)
            error=None
        except Exception:
            packet=None;error={'code':'video_plan_sources_unavailable','message':'Approved sources could not be captured. No factual video was started.'}
        with transaction()as conn:
            row=_row(conn,workspace_id,ident,True);p=deepcopy(row['payload'])
            if row['state']!='researching'or(p.get('research_claim')or{}).get('token')!=token:return False
            if row['expires_at']<=now():return False
            p['grounding']=packet
            if error or p['context']['kind']=='factual'and(not packet or not packet.get('facts')):
                p['error']=error or{'code':'video_plan_no_sources','message':'No approved evidence matched this factual request. Add context or choose another topic.'};_activity(p,'research','blocked',p['error']['message']);_save(conn,row,p,'blocked')
            else:
                p['next_stage']='planner';_activity(p,'research','completed','Captured exact attributed source excerpts.'if packet.get('facts')else'Creative request: no historical facts were asserted.');_save(conn,row,p,'planning')
        return True
    return False


def erase_expired(conn):
    # Discover without a plan lock, then take workspace -> plan -> job locks.
    candidates=conn.execute("SELECT id,workspace_id FROM video_prompt_plans WHERE COALESCE(payload->>'content_removed','false')<>'true' ORDER BY updated_at,id LIMIT 10").fetchall()
    erased=0
    for candidate in candidates:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(candidate['workspace_id'],))
        row=conn.execute("SELECT * FROM video_prompt_plans WHERE id=%s AND COALESCE(payload->>'content_removed','false')<>'true' FOR UPDATE SKIP LOCKED",(candidate['id'],)).fetchone()
        if not row:continue
        p=row['payload']
        if not _content_expired(conn,row):
            # Rotate retained approvals as well as live drafts through this
            # bounded scan. Old retained approvals must not starve erasure of
            # other expired drafts or evidence. No approval deadline changes.
            conn.execute('UPDATE video_prompt_plans SET updated_at=clock_timestamp() WHERE id=%s',(row['id'],))
            continue
        _cancel_stages(conn,row)
        request=p['request']
        safe={'request':{'prompt':'[Expired video draft]','capability_id':request['capability_id']},'settings':p['settings'],
              'activities':[],'proposal':None,'critic':None,'error':{'code':'video_plan_expired','message':'This plan expired and its retained evidence was removed.'},
              'content_removed':True,'retained_hashes':{k:(p.get('proposal')or{}).get(k)for k in('proposal_sha256','grounding_sha256')}}
        if p.get('chat'):safe['chat']=p['chat']
        _save(conn,row,safe,'expired');erased+=1
    return erased

def step():
    with transaction()as conn:
        erase_expired(conn)
        chosen=conn.execute('SELECT id FROM video_prompt_plans WHERE state=ANY(%s) ORDER BY updated_at,id LIMIT 1',(list(ACTIVE),)).fetchone()
    if not chosen:return False
    try:return _advance(chosen['id'])
    except Exception as error:
        with transaction()as conn:
            row=conn.execute('SELECT * FROM video_prompt_plans WHERE id=%s FOR UPDATE',(chosen['id'],)).fetchone()
            if row and row['state']in ACTIVE:
                p=row['payload'];p['error']={'code':'video_plan_coordinator_failed','message':'Planning could not continue safely. Generation remains blocked.'}
                _save(conn,row,p,'failed')
        print('Video plan failed closed:',type(error).__name__,flush=True)
        return False


def existing_quote(conn,workspace,user,body):
    row=_row(conn,workspace['id'],body['video_plan_id'],True)
    if not row.get('quote_id'):return None
    quote=conn.execute('SELECT * FROM quotes WHERE id=%s AND workspace_id=%s',(row['quote_id'],workspace['id'])).fetchone()
    if not quote or quote['user_id']!=user['user_id']or quote['payload'].get('input_digest')!=digest(body):
        fail(409,'video_plan_quote_conflict','This approval already belongs to another accepted quote.')
    if quote['expires_at']<=now():fail(409,'video_plan_quote_expired','The original price expired. Prepare a new video plan.')
    return quote['payload']

def bind_quote(conn,plan_id,quote_id):
    row=conn.execute('UPDATE video_prompt_plans SET quote_id=%s WHERE id=%s AND quote_id IS NULL RETURNING id',(quote_id,plan_id)).fetchone()
    if not row:fail(409,'video_plan_quote_conflict','This approval already has an accepted quote.')
