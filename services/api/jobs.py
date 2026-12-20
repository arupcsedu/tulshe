from datetime import datetime,timedelta
from copy import deepcopy
from .db import now, uid, jsonb, digest, audit
from .errors import fail
from . import config, billing, routing
from .catalog import capabilities, PUBLIC_TEXT_IDS
from services.workers import sglang_text
from services.workers.text_adapter import TextAdapterError

def public_text_profile(value):return sglang_text.profile_for_route(value.get('route'))

TEXT_PROFILE_ERRORS=(TextAdapterError,OSError,ValueError,TypeError,KeyError,AttributeError)

def text_profile_current(accepted):
    """Fresh operator eligibility only; health never withdraws saved history."""
    profile=public_text_profile(accepted)
    if profile is None:return True
    try:profile.assert_current(accepted);return True
    except TEXT_PROFILE_ERRORS:return False

def text_events_allowed(row):
    if row['payload'].get('route')=='native-private-adapter':return row['state']=='completed'
    from . import fixed_tools
    if fixed_tools.selected(row['payload']):return row['state']=='completed'
    if public_text_profile(row['payload']) is None:return True
    if row['state'] in {'completed','partial'}:return True # Already validated safe history.
    if row['state'] in {'failed','cancelled'}:return False
    return text_profile_current(row['payload'])

def assert_text_quote(capability,expected=None):
    profile=public_text_profile(capability)
    if profile is None:return
    try:
        profile.assert_current(capability)
        if expected is not None and capability.get('text_profile_sha256')!=expected:
            raise TextAdapterError('TEXT_PROFILE_MISMATCH','The accepted text profile changed.')
    except TEXT_PROFILE_ERRORS:
        fail(409 if expected is not None else 503,'release_withdrawn' if expected is not None else 'text_profile_unavailable',
             'The accepted SGLang text profile is unavailable or changed. Request a fresh quote.')

class SafetyInputDenied(Exception):
    def __init__(self,decision):self.decision=decision
    def response(self):
        from fastapi.responses import JSONResponse
        decision=self.decision
        return JSONResponse({'error':{'code':'safety_review_required' if decision.status in {'review','appealed'} else 'safety_blocked','message':'This request needs a safety decision before generation can begin. No credits were reserved.','details':decision.public()}},status_code=422)

def project(conn, workspace, ident):
    row=conn.execute("SELECT * FROM projects WHERE workspace_id=%s AND id=%s AND archived=false",(workspace,ident)).fetchone()
    if not row: fail(404,"not_found","Project is unavailable.")
    return row

def get_job(conn,workspace,ident,lock=False):
    row=conn.execute("SELECT j.* FROM jobs j JOIN projects p ON p.id=j.project_id AND p.workspace_id=j.workspace_id WHERE j.workspace_id=%s AND j.id=%s AND p.archived=false"+(" FOR UPDATE OF j" if lock else ""),(workspace,ident)).fetchone()
    if not row: fail(404,"not_found","Job is unavailable.")
    return row

def internal_job(conn,workspace,ident,lock=False):
    """Private worker accounting lookup survives authorized project deletion."""
    row=conn.execute('SELECT * FROM jobs WHERE workspace_id=%s AND id=%s'+(' FOR UPDATE' if lock else ''),(workspace,ident)).fetchone()
    if not row:fail(404,'not_found','Job is unavailable.')
    return row

def public_job(row,*,conn=None,chat_context=True):
    quote=row["payload"]
    from . import fixed_tools
    result={k:v for k,v in row.items() if k not in {"payload","idempotency_key","request_hash","user_id"}}
    result.update({k:quote[k] for k in ("capability_id","mode","model_id","route","release_id","price_version","limits")})
    if "routing" in quote: result["routing"]=quote["routing"]
    if quote.get('parent_job_id'):result['parent_job_id']=quote['parent_job_id']
    if quote.get('chat'):
        result.update(chat_id=quote['chat']['chat_id'],chat_turn_id=quote['chat']['turn_id'])
    if quote.get('chat_context_expires_at'):result['chat_context_expires_at']=quote['chat_context_expires_at']
    if quote.get('output_profile') is not None:result['output_profile']=deepcopy(quote['output_profile'])
    for key in ('tool_profile','tool_profile_sha256'):
        if quote.get(key) is not None:result[key]=deepcopy(quote[key])
    if quote.get('text_profile_sha256') is not None:result['text_profile_sha256']=quote['text_profile_sha256']
    if quote.get('document_source_expires_at'):result['document_source_expires_at']=quote['document_source_expires_at']
    result["event_cursor"]=f"{row['id']}:{row['event_cursor']}"
    from . import activity
    result['agent_activity']=[]
    activity_allowed=activity.visible(row)
    from .retention import expired
    if quote.get('content_removed') or expired(row):
        activity_allowed=False
        result.update(result=None,output_text='',error={'code':'job_content_expired','message':'Hosted job content has expired. Charge history remains available.'})
    elif fixed_tools.selected(quote) and row['state']!='completed':
        result.update(result=None,output_text='')
    elif not text_events_allowed(row):
        result.update(result=None,output_text='')
        if row['state'] not in config.TERMINAL and quote.get('route')!='native-private-adapter':
            result['error']={'code':'text_profile_withdrawn','message':'The accepted text profile is no longer eligible. Pending output is unavailable.'}
    from . import document_lifecycle
    if document_lifecycle.selected(quote) and (conn is None or not document_lifecycle.live(conn,quote)):
        activity_allowed=False
        result.update(result=None,output_text='',error={'code':'result_withdrawn','message':'A referenced workspace document is no longer available. Charge history remains visible.'})
    if conn:
        if (chat_context and quote.get('chat',{}).get('context')or 'private_chat_ids'in quote) and not quote.get('content_removed') and not expired(row):
            from .chat_jobs import context_live
            from .chat_access import lineage_live
            if not (context_live(conn,quote)if chat_context else lineage_live(conn,quote)):
                activity_allowed=False
                result.update(result=None,output_text='',error={'code':'chat_context_unavailable','message':'Earlier conversation output expired or became unavailable. Charge history remains visible.'})
        from .operations import control
        from .rights import withdrawn
        if withdrawn(conn,quote) or control(conn,quote,accepted=True):
            activity_allowed=False
            result.update(result=None,output_text='',error={'code':'result_withdrawn','message':'This output is unavailable because its model or source eligibility changed. Your charge history remains visible.'})
        elif not quote.get('content_removed') and not expired(row) and row['state'] in {'processing','validating'} and quote.get('conditioning',{}).get('target')=='wan22-performer':
            progress=last_progress(conn,row['id'])
            if progress is not None:result['progress']=progress
        if activity_allowed:result['agent_activity']=activity.snapshot(conn,row['id'])
    return result

def last_progress(conn,ident):
    row=conn.execute("SELECT data FROM job_events WHERE job_id=%s AND type='progress' AND data ? 'progress' ORDER BY sequence DESC LIMIT 1",(ident,)).fetchone()
    value=row['data']['progress'] if row else None
    if not isinstance(value,dict) or set(value)!={'phase','completed_units','total_units'}:return None
    if not isinstance(value['phase'],str) or value['phase'] not in {'preparing','text_encoding','denoising','encoding','completed','failed','cancelled'}:return None
    done=value['completed_units'];total=value['total_units']
    return value if type(done)is int and type(total)is int and 0<=done<=total and 1<=total<=1000000 else None

def emit(conn,job_id,event_type,data):
    if event_type=='activity':
        from . import activity
        if not isinstance(data,dict) or set(data)!={'activity'}:raise ValueError('Invalid activity event')
        activity.validate(data['activity'],sequence=1)
    row=conn.execute("UPDATE jobs SET event_cursor=event_cursor+1,updated_at=now() WHERE id=%s RETURNING event_cursor",(job_id,)).fetchone()
    seq=row["event_cursor"]
    if event_type=='activity':data={'activity':activity.validate(data['activity'],sequence=seq)}
    conn.execute("INSERT INTO job_events(job_id,sequence,type,data) VALUES(%s,%s,%s,%s)",(job_id,seq,event_type,jsonb(data)))
    return f"{job_id}:{seq}"

def draft_parent(conn,workspace,ident,project_id=None):
    """Authorize retained original inputs independently of old quotes/results."""
    parent=get_job(conn,workspace,ident)
    if project_id is not None and parent['project_id']!=project_id:fail(422,'parent_project_mismatch','Use the source project for this draft, or detach its lineage.')
    owner=project(conn,workspace,parent['project_id'])
    if owner.get('is_archived'):fail(409,'project_archived','Restore the source project before creating a new version.')
    accepted=parent['payload']
    if accepted.get('mode') not in {'text','research_brief','deep_research'}:fail(422,'unsupported_parent','Only text and research jobs can be reused as input drafts.')
    from .retention import expired
    if accepted.get('content_removed') or expired(parent):fail(410,'parent_content_unavailable','The original input is no longer retained.')
    from .chat_jobs import assert_context
    assert_context(conn,accepted)
    from .document_lifecycle import assert_live as assert_document_live
    assert_document_live(conn,accepted)
    from .operations import control
    from .rights import withdrawn
    try:
        unavailable=bool(withdrawn(conn,accepted) or control(conn,accepted,accepted=True))
        if accepted.get('route')=='trained-private-smollm-cpu':
            from ml.private_registry import configured
            if accepted.get('workspace_namespace')!=workspace:raise ValueError('Private namespace changed')
            configured().assert_allowed(accepted['release_id'],workspace,accepted.get('checkpoint_digest'))
        if accepted.get('route')=='trained-smollm-cpu':
            from ml.pretrained_registry import configured
            configured().read(accepted['release_id'])
    except (ValueError,OSError):unavailable=True
    if unavailable:fail(410,'parent_withdrawn','The source job is no longer eligible for reuse.')
    inputs=accepted.get('input')
    if not isinstance(inputs,dict) or not isinstance(inputs.get('prompt'),str) or not inputs['prompt'].strip() or not isinstance(inputs.get('asset_ids',[]),list):fail(410,'parent_content_unavailable','The original input is no longer retained.')
    for asset_id in inputs.get('asset_ids',[]):
        source=conn.execute("SELECT id FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now()",(asset_id,workspace,parent['project_id'])).fetchone()
        if not source:fail(410,'parent_source_unavailable','An original input source is no longer available.')
    return parent

def input_draft(conn,workspace,ident):
    parent=draft_parent(conn,workspace,ident);q=parent['payload'];route=q.get('routing') or {}
    group='text' if q['mode']=='text' else 'research'
    return {'schema_version':'1.0.0','parent_job_id':parent['id'],'project_id':parent['project_id'],'capability_id':q['capability_id'],'mode':q['mode'],'model_id':q['model_id'],'release_id':q['release_id'],'input':deepcopy(q['input']),'parameters':deepcopy(q.get('parameters',{})),'selection':'explicit','difficulty':route.get('difficulty') if route.get('difficulty') in {'simple','standard','advanced'} else 'standard','mode_group':group,'task_type':group}

def validate_quote(conn,workspace,body,*,with_routing=False,accepted_output_profile=None,accepted_text_profile_sha256=None,accepted_tool_profile=None,accepted_tool_profile_sha256=None):
    from .prompt_envelope import validate as prompt_transport,PromptEnvelopeError
    try:prompt_transport(body)
    except PromptEnvelopeError as error:fail(422,'input_limit_exceeded',str(error))
    project(conn,workspace["id"],body["project_id"])
    parent=body.get('parent_job_id')
    if parent:draft_parent(conn,workspace['id'],parent,body['project_id'])
    if body.get('capability_id','').startswith('export-'):
        if parent:fail(422,'unsupported_parent','Only text and research jobs can carry input lineage.')
        from .editing import validate_export
        cap,resolution=validate_export(conn,workspace,body)
        from .operations import assert_route
        assert_route(conn,cap)
        return (cap,resolution) if with_routing else cap
    from .operations import filter_capabilities,assert_route
    ident=body.get('capability_id')
    exact_text=isinstance(ident,str) and ident!='auto' and body.get('selection') in {None,'explicit'}
    feed=capabilities(workspace['plan'],workspace_id=workspace['id'],**({'capability_id':ident} if exact_text else {}))
    cap,resolution=routing.resolve(filter_capabilities(conn,feed)["capabilities"],body)
    from .model_preparation import assert_live_for_quote
    assert_live_for_quote(conn,workspace,cap)
    try:prompt_transport(body,resolved=cap)
    except PromptEnvelopeError as error:fail(422,'input_limit_exceeded',str(error))
    assert_text_quote(cap,accepted_text_profile_sha256)
    if 'tool_preset' in body.get('parameters',{}):
        if ('output_preset' in body['parameters'] or cap['mode']!='text' or cap['route'] not in {'native-vllm-text','native-sglang-text','fixture-vllm'}
                or set(body['input'])-{'prompt','asset_ids'} or ('asset_ids' in body['input'] and (type(body['input']['asset_ids']) is not list or body['input']['asset_ids']))):
            fail(422,'tool_preset_unavailable','Calculator accepts a plain prompt without a JSON format or attachments.')
    if ('output_preset' in body.get('parameters', {})
            and (cap['mode'] != 'text' or cap['route'] not in {'native-vllm-text', 'native-sglang-text', 'fixture-vllm'})):
        fail(422,'output_preset_unavailable','The selected route does not support this fixed JSON preset.')
    if parent and cap['mode'] not in {'text','research_brief','deep_research'}:fail(422,'unsupported_parent','Only text and research jobs can carry input lineage.')
    assert_route(conn,cap)
    if cap['route']=='native-private-adapter':
        from .native_private import validate_quote as validate_native_private,ERRORS
        try:validate_native_private(conn,workspace['id'],body,cap)
        except ERRORS:fail(422,'native_private_unavailable','Choose a deployed private fixture and its declared plain-prompt preset.')
        return (cap,resolution) if with_routing else cap
    from .provider_runtime import is_live,validate_quote as validate_provider_quote
    from .external_text import selected as external_text_selected,validate_quote as validate_external_text
    if external_text_selected(cap):
        cap={**cap,**validate_external_text(conn,workspace,body,cap)}
        return (cap,resolution) if with_routing else cap
    if is_live(cap):
        cap={**cap,**validate_provider_quote(conn,workspace,body,cap)}
        return (cap,resolution) if with_routing else cap
    if cap['route']=='trained-private-smollm-cpu':
        from ml.private_registry import configured
        if cap.get('workspace_namespace')!=workspace['id']:fail(403,'private_namespace_denied','This model belongs to another workspace.')
        try:configured().assert_allowed(cap['release_id'],workspace['id'],cap['checkpoint_digest'])
        except (OSError,ValueError):fail(503,'release_retired','The private model is unavailable. No credits were reserved.')
    inputs=body["input"]
    if cap['route']=='workspace-documents-readonly':
        from services.research.engine import ResearchError
        from .research_documents import bind_sources
        question=inputs.get('prompt')
        try:
            if set(inputs)-{'prompt','asset_ids'} or body.get('parameters',{}):raise ResearchError('DOCUMENT_INPUT','Choose a question and ready workspace text files only.')
            if not isinstance(question,str) or not question.strip() or '\x00' in question or len(question.encode('utf-8'))>7872:
                raise ResearchError('DOCUMENT_INPUT','Enter a UTF-8 question within this local document profile.')
            sources=bind_sources(conn,workspace['id'],body['project_id'],inputs.get('asset_ids',[]))
        except (UnicodeError,ResearchError) as error:
            code=getattr(error,'code','DOCUMENT_INPUT')
            message='Enter a nonempty UTF-8 question within the 7,872-byte local limit.' if code=='DOCUMENT_INPUT' else 'Choose ready UTF-8 text files, at most eight files of 256 KiB each and 1 MiB total.'
            fail(422,'document_source_unavailable',message,reason_code=code)
        cap={**cap,'document_sources':sources}
        return (cap,resolution) if with_routing else cap
    if 'research' in cap['mode'] and inputs.get('asset_ids'):
        fail(422,'unsupported_input','Choose workspace-file research to read attached text files. This route accepts a question only.')
    if cap['route']=='native-story-video':
        from .story_video import validate_quote as validate_story_video
        validate_story_video(conn,workspace['id'],body,cap)
        return (cap,resolution) if with_routing else cap
    if cap['route']=='native-conditioned-video':
        from .conditioning import validate_quote as validate_conditioning
        validate_conditioning(conn,workspace['id'],body,cap)
        return (cap,resolution) if with_routing else cap
    from . import image_edit
    if image_edit.selected(cap):
        image_edit.validate_quote(conn,workspace['id'],body,cap)
        return (cap,resolution) if with_routing else cap
    from . import image_pair
    if image_pair.selected(cap):
        image_pair.validate_quote(conn,workspace['id'],body,cap)
        return (cap,resolution) if with_routing else cap
    if cap['route']=='native-maya-tts':
        from .maya import validate_inputs
        validate_inputs(inputs,body.get('parameters',{}))
        return (cap,resolution) if with_routing else cap
    if cap['route']=='native-kandinsky-video-hd':
        from .video_hd import validate_inputs
        validate_inputs(inputs,body.get('parameters',{}),cap['id'])
        return (cap,resolution) if with_routing else cap
    if cap['route']=='native-kandinsky-video-720':
        from .video720 import validate_inputs
        validate_inputs(inputs,body.get('parameters',{}))
        return (cap,resolution) if with_routing else cap
    if cap['route']=='native-acestep-music-120':
        from .music120 import validate_inputs
        validate_inputs(inputs,body.get('parameters',{}))
        return (cap,resolution) if with_routing else cap
    if inputs.get('reference_asset_id') or inputs.get('performer_consent'):
        fail(422,'unsupported_conditioning','This model does not accept a reference image or performer consent.')
    prompt=inputs.get("prompt","")
    if not isinstance(prompt,str) or not prompt.strip(): fail(422,"invalid_input","Enter a prompt or research question.")
    max_input=cap["limits"].get("max_input_tokens",8000)
    # Conservative UTF-8 byte envelope bounds tokenizer overhead for the fixture profile.
    if cap['route'] not in {'native-vllm-text','native-sglang-text','native-dedicated-text','native-sglang-text-64k-bf16'} and len(prompt.encode())>max_input-128: fail(422,"input_limit_exceeded","Prompt exceeds this route's admitted input envelope.")
    if cap['route']!='native-sglang-text-64k-bf16' and len(prompt.encode())>131072:fail(422,'input_limit_exceeded','Prompt exceeds the bounded transport size.')
    for ident in inputs.get("asset_ids",[]):
        asset=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready' AND expires_at>now()",(ident,workspace["id"],body["project_id"])).fetchone()
        if not asset: fail(422,"asset_not_ready","An attached asset is unavailable or is still being checked.")
    if cap['mode']=='image' and inputs.get('asset_ids') and not cap.get('supports_reference_images',False):
        fail(422,'unsupported_conditioning','This image model currently accepts text prompts only.')
    if cap['route'] in {'native-vllm-text','native-sglang-text','native-dedicated-text','trained-smollm-cpu','trained-private-smollm-cpu','native-sglang-text-64k-bf16'} and inputs.get('asset_ids'):fail(422,'unsupported_conditioning','This text profile accepts plain prompts; attachment parsing has not been qualified.')
    research_routes={'wikipedia-readonly','wikipedia-qwen38-research','approved-web-readonly','approved-web-qwen38-research','original-corpus-qwen38-reasoning'}
    if cap['route'] in research_routes:
        if len(prompt)>512:fail(422,'input_limit_exceeded','The selected research service accepts a question of up to 512 characters.')
        if inputs.get('asset_ids') or any(inputs.get(key) for key in ('lyrics','style','master_asset_id','master_offset_ms')):
            fail(422,'unsupported_conditioning','This research service accepts a question only; workspace files are never forwarded.')
    # Model conditioning is gated separately from plain codec fixture generation.
    if inputs.get("master_asset_id"):
        fail(422,"unsupported_conditioning","Master-driven model generation has not been qualified; use the export editor for composition.")
    params=body.get("parameters",{})
    if 'tool_preset' in params:
        from . import fixed_tools
        try:
            cap=fixed_tools.bind(cap,prompt,params,workspace_id=workspace['id'])
            if (accepted_tool_profile is not None and (cap['tool_profile']!=accepted_tool_profile
                    or cap['tool_profile_sha256']!=accepted_tool_profile_sha256)):
                raise fixed_tools.protocol.FixedToolError('TOOL_PROFILE_MISMATCH')
        except fixed_tools.TOOL_ERRORS as error:
            fail(409 if accepted_tool_profile is not None else 422,
                 'release_withdrawn' if accepted_tool_profile is not None else 'tool_preset_unavailable',
                 'The calculator profile or full request budget is unavailable. Request a fresh quote.',
                 reason_code=getattr(error,'code','TOOL_PROFILE_UNAVAILABLE'))
    if 'output_preset' in params:
        from . import fixed_json
        try:
            cap=fixed_json.bind(cap,prompt,params,workspace_id=workspace['id'])
            if accepted_output_profile is not None and fixed_json.protocol.digest(cap['output_profile'])!=fixed_json.protocol.digest(accepted_output_profile):
                raise fixed_json.protocol.FixedJSONError('OUTPUT_PROFILE_MISMATCH')
        except fixed_json.JSON_ERRORS as error:
            fail(409 if accepted_output_profile is not None else 422,
                 'release_withdrawn' if accepted_output_profile is not None else 'output_preset_unavailable',
                 'The fixed JSON output profile is unavailable or changed. Request a fresh quote.',
                 reason_code=getattr(error,'code','OUTPUT_PROFILE_UNAVAILABLE'))
    if cap['route'] in {'native-acestep-music','native-kandinsky6-video','native-moss-effects'}:
        from services.workers.media.native.validation import MediaError
        if inputs.get('asset_ids') or inputs.get('master_asset_id') or inputs.get('master_offset_ms'):fail(422,'unsupported_conditioning','This native profile has no approved reference or master-audio conditioning.')
        try:
            if cap['route']=='native-acestep-music':
                from services.workers.media.native.music import settings
                settings(prompt,params,lyrics=inputs.get('lyrics',''),style=inputs.get('style',''))
            else:
                if inputs.get('lyrics') or inputs.get('style'):fail(422,'unsupported_conditioning','This model accepts a plain descriptive prompt only.')
                if cap['route']=='native-kandinsky6-video':from services.workers.media.native.video import settings
                else:from services.workers.media.native.effects import settings
                settings(prompt,params)
        except MediaError as error:fail(422,error.code.lower(),str(error))
        return (cap,resolution) if with_routing else cap
    if cap['route']=='native-qwen3-tts':
        if inputs.get('asset_ids') or any(inputs.get(key) for key in ('lyrics','style','master_asset_id','master_offset_ms')):fail(422,'unsupported_conditioning','Choose plain text and an approved stock voice; cloned voices and reference audio are not supported.')
        from services.workers.media.native.validation import settings,MediaError
        try:settings(prompt,params)
        except MediaError as error:fail(422,error.code.lower(),str(error))
        return (cap,resolution) if with_routing else cap
    if cap['route'] in {'native-vllm-text','native-sglang-text','native-dedicated-text','trained-smollm-cpu','trained-private-smollm-cpu','native-sglang-text-64k-bf16'}:
        if set(params)-set(cap['parameters']):fail(422,'unsupported_parameter','Choose only the options declared for this text model.')
        if any(inputs.get(key) for key in ('lyrics','style','master_offset_ms')):fail(422,'unsupported_conditioning','This text model accepts a plain text prompt only.')
    if cap['route'] in research_routes and set(params)-set(cap['parameters']):fail(422,'unsupported_parameter','Choose only the declared bounded research budgets.')
    if cap['mode']=='image':
        if any(inputs.get(key) for key in ('lyrics','style','master_offset_ms')):fail(422,'unsupported_conditioning','This image model accepts a plain text prompt only.')
        from services.workers.image.registry import MODELS
        from services.workers.image.validation import settings,ImageError
        try:settings(params,MODELS[cap['id']])
        except ImageError as exc:fail(422,exc.code.lower(),str(exc))
        return (cap,resolution) if with_routing else cap
    allowed={"max_output_tokens","duration_seconds","language","voice","instrumental","aspect_ratio","resolution","max_searches","max_pages"}
    if cap.get('output_profile') is not None:allowed.add('output_preset')
    if cap.get('tool_profile') is not None:allowed.add('tool_preset')
    if set(params)-allowed: fail(422,"unsupported_parameter","This route does not support one or more selected options.",parameters=sorted(set(params)-allowed))
    numeric_limits={"max_output_tokens":cap["limits"].get("max_output_tokens",2000),"duration_seconds":cap["limits"].get("max_duration_seconds",0),"max_searches":cap["limits"].get("max_searches",0),"max_pages":cap["limits"].get("max_pages",0)}
    for key,limit in numeric_limits.items():
        if key in params and (isinstance(params[key],bool) or not isinstance(params[key],int) or not 1<=params[key]<=limit):
            fail(422,"invalid_parameter",f"{key} exceeds the admitted route limit.",maximum=limit)
    if params.get("language","en")!="en": fail(422,"unsupported_language","This development route only declares English fixture support.")
    if params.get("voice","stock")!="stock": fail(422,"unsupported_voice","Only the stock fixture voice is available.")
    if params.get("aspect_ratio","16:9") not in {"16:9","9:16","1:1"}: fail(422,"invalid_parameter","Choose an admitted aspect ratio.")
    if "resolution" in params and params["resolution"]!=cap["limits"].get("resolution"):
        fail(422,"invalid_parameter","Resolution does not match the selected preset.")
    if cap['route'] in {'native-vllm-text','native-sglang-text','native-dedicated-text','native-sglang-text-64k-bf16'} and cap.get('output_profile') is None and cap.get('tool_profile') is None:
        from services.workers.text_preflight import input_tokens
        from services.workers.text_adapter import TextAdapterError
        try:input_tokens(prompt,cap,params,workspace_id=workspace['id'])
        except TextAdapterError as error:fail(422 if error.code=='TOKEN_LIMIT' else 503,'input_limit_exceeded' if error.code=='TOKEN_LIMIT' else 'tokenizer_unavailable','The exact model input envelope could not be admitted.',reason_code=error.code)
    assert_text_quote(cap,accepted_text_profile_sha256)
    external=cap["route"].startswith("fixture-provider")
    consent=body.get("consent")
    if external and not (isinstance(consent,dict) and consent.get("accepted") is True and consent.get("provider")=="fixture-provider" and consent.get("region")=="us" and consent.get("policy_version")=="fixture-consent-v1"):
        fail(422,"provider_consent_required","Review and accept the provider, destination and retention terms.")
    return (cap,resolution) if with_routing else cap

def _retention_days(workspace,capability):
    plan_days=config.PLANS[workspace['plan']]['retention_days']
    return min(plan_days,workspace.get('retention_days') or plan_days,capability.get('retention_days') or plan_days)

def quote(conn,workspace,user,body,*,retention_ceiling=None,planning_stage=None,lab_context=None,campaign_context=None):
    # Guidance is a NEW-quote boundary only. validate_quote() is also used by
    # admission of immutable accepted quotes and must not acquire this policy.
    from .video_prompt_guidance import explicit_video_request,assert_video_prompt
    video_intent=explicit_video_request(body)
    planning=None
    planned_story=body.get('capability_id')in{'video-wan22','video-ltx25'}or body.get('capability_id')=='auto'and(body.get('mode_group')=='video'or body.get('task_type')=='video')
    if planned_story:
        from .video_planning import assert_for_quote
        planning=assert_for_quote(conn,workspace,user,body)
        from .video_planning import existing_quote
        recovered=existing_quote(conn,workspace,user,body)
        if recovered is not None:
            if body.get('chat_id')or body.get('chat_turn_id'):
                from . import chat_jobs
                linked=chat_jobs.binding(conn,user,workspace,body,approved_original_prompt=planning['original_prompt'])
                if (recovered.get('chat')or{}).get('turn_id')!=linked['turn_id']:fail(409,'chat_turn_submitted','This video approval already belongs to another message.')
            return recovered
    elif video_intent:assert_video_prompt(body)
    cap,resolution=validate_quote(conn,workspace,body,with_routing=True)
    if planning is not None:
        planning=assert_for_quote(conn,workspace,user,body,cap)
    elif cap.get('route')=='native-story-video':
        from .video_planning import assert_for_quote
        planning=assert_for_quote(conn,workspace,user,body,cap)
    elif not video_intent and cap.get('mode')=='video':assert_video_prompt(body)
    from . import chat_jobs
    chat_meta=chat_jobs.binding(conn,user,workspace,body,approved_original_prompt=planning['original_prompt']if planning else None)
    prior=chat_jobs.existing_quote(conn,user,workspace,chat_meta)
    if prior is not None:return prior
    private_chat_ids,private_source_job_ids,private_source_deadline=chat_jobs.private_sources(conn,user,workspace,body,chat_meta)
    original_body=body
    body,chat_meta=chat_jobs.compile_context(conn,user,workspace,body,cap,chat_meta)
    if body is not original_body:
        actual,resolution=validate_quote(conn,workspace,body,with_routing=True)
        if (actual['id'],actual['route'],actual['release_id'])!=(cap['id'],cap['route'],cap['release_id']):fail(409,'chat_model_changed','Conversation context changed the selected route. Choose a fresh message.')
        cap=actual
    if cap['route']!='editor-export':
        from .safety import check_input
        decision=check_input(conn,workspace['id'],body,cap)
        if decision.status!='allow':raise SafetyInputDenied(decision)
    balance=billing.credits(conn,workspace["id"],workspace["plan"])
    from .provider_runtime import is_external,is_live
    premium=is_external(cap)
    source="paid" if premium else "allowance" if balance["allowance_credits"]>=cap["price_credits"] else "mixed" if balance["allowance_credits"] else "paid"
    ident=uid("quote")
    payload={"id":ident,"workspace_id":workspace["id"],"project_id":body["project_id"],"capability_id":cap["id"],"mode":cap["mode"],"model_id":cap["model_id"],"route":cap["route"],"release_id":cap["release_id"],"price_version":config.PRICE_VERSION,"max_credits":cap["price_credits"],"funding_source":source,"expires_at":(now()+timedelta(minutes=5)).isoformat(),"created_at":now().isoformat(),"input":body["input"],"parameters":body.get("parameters",{}),"consent":body.get("consent"),"limits":cap["limits"],"input_digest":digest(body),"region":"us","retention_days":config.PLANS[workspace["plan"]]["retention_days"],"cancel_terms":routing.CANCEL_TERMS,"partial_terms":routing.PARTIAL_TERMS,"routing":resolution,"environment_profile":"cpu-dev"}
    payload['environment_profile']=cap.get('environment_profile','cpu-dev')
    payload['partial_terms']=cap.get('partial_terms',routing.PARTIAL_TERMS)
    payload['cancel_terms']=cap.get('cancel_terms',routing.CANCEL_TERMS)
    payload['retention_days']=_retention_days(workspace,cap)
    if private_chat_ids:payload['private_chat_ids']=private_chat_ids
    if private_source_job_ids:payload['private_source_job_ids']=private_source_job_ids
    if private_source_deadline:payload['chat_context_expires_at']=private_source_deadline.isoformat()
    if chat_meta is not None:
        payload['chat']=chat_meta
        if chat_meta.get('context',{}).get('expires_at'):
            payload['chat_context_expires_at']=min(datetime.fromisoformat(payload.get('chat_context_expires_at',chat_meta['context']['expires_at'])),datetime.fromisoformat(chat_meta['context']['expires_at'])).isoformat()
            payload['expires_at']=min(datetime.fromisoformat(payload['expires_at']),datetime.fromisoformat(payload['chat_context_expires_at'])).isoformat()
    if private_source_deadline:
        payload['expires_at']=min(datetime.fromisoformat(payload['expires_at']),private_source_deadline).isoformat()
    if retention_ceiling is not None:
        if type(retention_ceiling)is not int or not 1<=retention_ceiling<=180:raise ValueError('Invalid server retention ceiling')
        payload['retention_days']=min(payload['retention_days'],retention_ceiling)
    if planning_stage is not None:
        if planning_stage not in {'context','planner','critic','repair','finalcritic','approval_critic'}:raise ValueError('Invalid internal planning stage')
        payload.update(internal_purpose='video_prompt_plan',planning_stage=planning_stage)
    if lab_context is not None:
        # Trusted coordinator argument, never copied from a public request body.
        import re
        from services.model_lab.roles import ROLE_IDS
        if (planning_stage is not None or type(lab_context)is not dict
            or set(lab_context)!={'experiment_id','slot','role','round','config_sha256'}
            or any(not isinstance(lab_context[k],str)or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}',lab_context[k])for k in ('experiment_id','slot'))
            or lab_context['role']not in ROLE_IDS or type(lab_context['round'])is not int or not 0<=lab_context['round']<=2
            or not isinstance(lab_context['config_sha256'],str)or not re.fullmatch('[0-9a-f]{64}',lab_context['config_sha256'])
            or cap['mode']!='text'
            or not 1<=body.get('parameters',{}).get('max_output_tokens',0)<=512
            or chat_meta is not None):raise ValueError('Invalid internal model-lab request')
        from . import model_lab as agent_lab
        agent_parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(lab_context['experiment_id'],)).fetchone()
        if not agent_parent or agent_parent['workspace_id']!=workspace['id']or agent_parent['operator_id']!=user['user_id']or not agent_lab.agent_route_valid(agent_parent,{'capability_id':cap['id'],'mode':cap['mode'],'route':cap['route']}):raise ValueError('Invalid frozen model-lab agent route')
        payload.update(internal_purpose='model_lab',model_lab_context=deepcopy(lab_context))
        calibration_scope=agent_parent['config'].get('production',{}).get('budget_calibration_scope_digest')
        if calibration_scope is not None:
            if agent_parent.get('operation')!='production_evaluation'or type(calibration_scope)is not str or not re.fullmatch('[0-9a-f]{64}',calibration_scope):raise ValueError('Invalid approved calibration scope')
            payload['model_lab_campaign_budget_scope_digest']=calibration_scope
    if campaign_context is not None:
        from . import model_lab_campaigns as campaigns
        if planning_stage is not None or lab_context is not None or chat_meta is not None:
            raise ValueError('Invalid internal campaign context combination')
        campaigns.validate_agent_quote(conn,workspace,user,campaign_context,body,cap)
        payload.update(internal_purpose='model_lab_campaign',model_lab_campaign_context=deepcopy(campaign_context))
    if cap.get('native_private_pins')is not None:payload['native_private_pins']=deepcopy(cap['native_private_pins'])
    if body.get('parent_job_id'):payload['parent_job_id']=body['parent_job_id']
    for key in ('checkpoint_revision','checkpoint_digest','runtime_image_digest','runtime_version','license','tokenizer_digest','template_digest','upstream_revision','cache_profile_id','cache_profile_digest','deployment_cell_id','conditioning','conditioning_adapter_digest','resource_pool_id','provider_profile_id','provider_profile_digest','provider_details','workspace_namespace','adapter_digest','output_profile','text_profile_sha256','tool_profile','tool_profile_sha256'):
        if cap.get(key) is not None:payload[key]=cap[key]
    if is_live(cap):payload['region']=cap['provider_details']['region']
    from .external_text import selected as external_text_selected
    if external_text_selected(cap):payload['region']=cap['provider_details']['region']
    if cap['route']=='native-conditioned-video':
        from .conditioning import validate_quote as validate_conditioning
        payload['conditioning_refs']=validate_conditioning(conn,workspace['id'],body,cap)
    if cap['route']=='native-story-video':
        from .story_video import validate_quote as validate_story_video
        payload['conditioning_refs']=validate_story_video(conn,workspace['id'],body,cap)
    from . import image_edit
    if image_edit.selected(cap):payload['conditioning_refs']=image_edit.validate_quote(conn,workspace['id'],body,cap)
    from . import image_pair
    if image_pair.selected(cap):payload['conditioning_refs']=image_pair.validate_quote(conn,workspace['id'],body,cap)
    if cap.get('data_handling_terms'):payload['data_handling_terms']=cap['data_handling_terms']
    if cap.get('research_model_pins'):payload['research_model_pins']=cap['research_model_pins']
    if cap.get('research_web_pins'):payload['research_web_pins']=cap['research_web_pins']
    if cap.get('research_document_pins'):
        payload['research_document_pins']=cap['research_document_pins']
        payload['document_sources']=cap['document_sources']
        deadlines=[datetime.fromisoformat(source['expires_at'].replace('Z','+00:00')) for source in payload['document_sources']]
        payload['document_source_expires_at']=min([datetime.fromisoformat(payload['created_at'])+timedelta(days=payload['retention_days']),*deadlines]).isoformat()
    if cap['route']=='editor-export':
        from .editing import source_expiry
        payload['export_source_expires_at']=source_expiry(conn,workspace['id'],payload).isoformat()
    if planning is not None:
        payload['video_planning']=planning
        payload['expires_at']=min(datetime.fromisoformat(payload['expires_at']),datetime.fromisoformat(planning['expires_at'])).isoformat()
    assert_text_quote(cap)
    conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,%s,%s,%s,%s,%s)",(ident,workspace["id"],user["user_id"],body["project_id"],jsonb(payload),payload["expires_at"]))
    if planning is not None:
        from .video_planning import bind_quote
        bind_quote(conn,planning['id'],ident)
    return payload

def admit(conn,workspace,user,quote_id,key):
    if not key or len(key)>128: fail(422,"idempotency_key_required","Provide a stable Idempotency-Key for this submission.")
    # Authorization snapshots read before a blocked lock can become stale. Re-read
    # both entitlement and membership after serializing admission.
    workspace=conn.execute("SELECT * FROM workspaces WHERE id=%s FOR UPDATE",(workspace["id"],)).fetchone()
    from .purchases import refresh_plan
    workspace=refresh_plan(conn,workspace)
    membership=conn.execute("SELECT role,daily_spend_ceiling FROM memberships WHERE workspace_id=%s AND user_id=%s",(workspace["id"],user["user_id"])).fetchone()
    if not membership or membership["role"] not in {"owner","admin","editor"}:
        fail(403,"permission_denied","Workspace access changed before submission. Refresh and try again.")
    body_hash=digest({"quote_id":quote_id})
    existing=conn.execute("SELECT * FROM jobs WHERE workspace_id=%s AND idempotency_key=%s",(workspace["id"],key)).fetchone()
    if existing:
        if existing["request_hash"]!=body_hash: fail(409,"idempotency_conflict","This submission key already belongs to different inputs.")
        from .chat_access import assert_job
        assert_job(conn,workspace['id'],user['user_id'],existing)
        return public_job(existing,conn=conn)
    from .operations import assert_writer
    assert_writer(conn)
    row=conn.execute("SELECT * FROM quotes WHERE workspace_id=%s AND id=%s AND user_id=%s",(workspace["id"],quote_id,user["user_id"])).fetchone()
    if not row: fail(404,"not_found","Quote is unavailable.")
    if row['payload'].get('chat'):
        from . import chats,chat_jobs
        chats.validate_admission(conn,user,workspace,row['payload'])
        meta=row['payload']['chat'];bound=chats.bound_job(conn,user,workspace,meta['chat_id'],meta['turn_id'])
        if bound:
            original=get_job(conn,workspace['id'],bound)
            if original['payload'].get('chat',{}).get('request_sha256')!=meta.get('request_sha256'):fail(409,'chat_turn_submitted','This message already has a response. Send a new message for different inputs.')
            return public_job(original,conn=conn)
    if row['payload'].get('chat')or 'private_chat_ids'in row['payload']:
        from .chat_jobs import assert_context
        assert_context(conn,row['payload'])
    if row['payload'].get('video_planning'):
        accepted=conn.execute('SELECT * FROM jobs WHERE workspace_id=%s AND quote_id=%s',(workspace['id'],quote_id)).fetchone()
        if accepted:return public_job(accepted,conn=conn)
    if row["expires_at"]<=now(): fail(409,"stale_quote","Your quote expired. Review a fresh quote to continue.")
    q=row["payload"]
    from .chat_access import assert_asset,assert_job
    if q.get('parent_job_id'):assert_job(conn,workspace['id'],user['user_id'],q['parent_job_id'])
    for asset_id in set([*q['input'].get('asset_ids',[]),*(q['input'].get(k)for k in ('reference_asset_id','master_asset_id')if q['input'].get(k))]):assert_asset(conn,workspace['id'],user['user_id'],asset_id)
    if q.get('route')=='editor-export':
        from .editing import assert_timeline_access
        if q['input'].get('report_job_id'):assert_job(conn,workspace['id'],user['user_id'],q['input']['report_job_id'])
        elif q['input'].get('timeline'):assert_timeline_access(conn,workspace['id'],user['user_id'],q['input']['timeline'])
    from . import native_temporal
    temporal_dispatch=native_temporal.admission(q)
    assert_text_quote(q,(q.get('text_profile_sha256') or '') if public_text_profile(q) is not None else None)
    from . import fixed_json,fixed_tools
    if fixed_tools.selected(q):
        try:fixed_tools.assert_current(q)
        except fixed_tools.TOOL_ERRORS:fail(409,'release_withdrawn','The accepted calculator profile changed. Request a fresh quote.')
    if fixed_json.selected(q):
        try:fixed_json.assert_current(q)
        except fixed_json.JSON_ERRORS:
            fail(409,'release_withdrawn','The accepted JSON output profile changed. Request a fresh quote.')
    if q.get('parent_job_id'):draft_parent(conn,workspace['id'],q['parent_job_id'],q['project_id'])
    from . import image_edit
    if image_edit.selected(q):image_edit.validate_accepted(conn,q)
    from . import image_pair
    if image_pair.selected(q):image_pair.validate_accepted(conn,q)
    from .operations import assert_route
    assert_route(conn,q)
    if q['route']=='native-private-adapter':
        from .native_private import assert_current,ERRORS
        try:assert_current(conn,q)
        except ERRORS:fail(409,'native_private_withdrawn','The accepted private release or its source permission changed. No credits were reserved.')
    if q['route']=='trained-private-smollm-cpu':
        from ml.private_registry import configured
        if q.get('workspace_namespace')!=workspace['id']:fail(409,'release_withdrawn','The accepted private namespace changed. Request a fresh quote.')
        try:configured().assert_allowed(q['release_id'],workspace['id'],q['checkpoint_digest'])
        except (OSError,ValueError):fail(409,'release_withdrawn','The accepted private model was withdrawn. Request a fresh quote.')
    if q['route']=='trained-smollm-cpu':
        from ml.pretrained_registry import configured
        from ml.pipeline import TrainingError
        try:configured().read(q['release_id'])
        except (TrainingError,OSError,ValueError):fail(409,'release_withdrawn','The accepted adapter release is unavailable or was withdrawn. Request a fresh quote.')
    if q["price_version"]!=config.PRICE_VERSION: fail(409,"stale_quote","Prices changed; review a fresh quote.")
    immutable={"project_id":q["project_id"],"capability_id":q["capability_id"],"input":q["input"],"parameters":q["parameters"],"consent":q["consent"]}
    if q.get('parent_job_id'):immutable['parent_job_id']=q['parent_job_id']
    for field in ('provider_profile_id','provider_profile_digest'):
        if q.get(field):immutable[field]=q[field]
    from . import model_lab_production_jobs as production_jobs
    production_child=production_jobs.selected(q)
    cap=production_jobs.validate_accepted(conn,q) if production_child else validate_quote(conn,workspace,immutable,accepted_output_profile=q.get('output_profile'),accepted_text_profile_sha256=q.get('text_profile_sha256'),accepted_tool_profile=q.get('tool_profile'),accepted_tool_profile_sha256=q.get('tool_profile_sha256'))
    if q['retention_days']>_retention_days(workspace,cap):
        fail(409,'stale_quote','Workspace or model availability terms changed. Create again to obtain a fresh quote. Your draft is saved.')
    if q['route']!='trained-smollm-cpu':
        for pin in ('model_id','route','release_id','checkpoint_digest','runtime_image_digest','tokenizer_digest','template_digest','upstream_revision','cache_profile_id','cache_profile_digest','deployment_cell_id','conditioning_adapter_digest','resource_pool_id','provider_profile_id','provider_profile_digest','workspace_namespace','adapter_digest','output_profile','text_profile_sha256','tool_profile','tool_profile_sha256'):
            if q.get(pin)!=cap.get(pin):fail(409,'release_withdrawn','An accepted model component changed. Request a fresh quote before starting it.')
    from .provider_runtime import is_live,is_external,validate_accepted as validate_provider_accepted
    if is_live(q):validate_provider_accepted(conn,workspace,q,cap)
    from .external_text import selected as external_text_selected,validate_accepted as validate_external_text
    if external_text_selected(q):validate_external_text(conn,workspace,q,cap)
    if q['route']=='native-conditioned-video':
        from .conditioning import validate_accepted,execution_seconds,accepted_execution_seconds
        if q.get('conditioning',{}).get('target')!=cap.get('conditioning',{}).get('target') or accepted_execution_seconds(q)!=execution_seconds(cap):
            fail(409,'release_withdrawn','The accepted execution budget changed. Request a fresh quote.')
        validate_accepted(conn,q)
    if q['route']=='native-story-video' and not production_child:
        from .story_video import validate_accepted
        if q.get('conditioning')!=cap.get('conditioning')or q.get('limits')!=cap.get('limits'):
            fail(409,'release_withdrawn','The accepted native video policy or limits changed. Request a fresh quote.')
        validate_accepted(conn,q)
    from . import image_edit
    if image_edit.selected(q):
        if q.get('conditioning')!=cap.get('conditioning') or q.get('limits')!=cap.get('limits'):
            fail(409,'release_withdrawn','The accepted image-edit policy changed. Request a fresh quote.')
        image_edit.validate_accepted(conn,q)
    if image_pair.selected(q):
        if q.get('limits')!=cap.get('limits'):
            fail(409,'release_withdrawn','The accepted pair-image policy changed. Request a fresh quote.')
        image_pair.validate_accepted(conn,q)
    if q.get('research_model_pins') and q['research_model_pins']!=cap.get('research_model_pins'):fail(409,'release_withdrawn','The accepted research pipeline changed. Request a fresh quote before starting it.')
    if q['route'] in {'native-kandinsky-video-720','native-kandinsky-video-hd'} and q.get('limits')!=cap.get('limits'):
        fail(409,'release_withdrawn','The accepted video component pins or execution limits changed. Request a fresh quote.')
    if q['route']=='native-maya-tts':
        from .maya import validate_admission
        validate_admission(q,cap)
    if q['route']=='native-kandinsky-video-hd':
        from .video_hd import validate_admission
        validate_admission(q,cap)
    if q.get('research_web_pins')!=cap.get('research_web_pins'):
        fail(409,'release_withdrawn','The accepted research source policy changed. Request a fresh quote before starting it.')
    if q.get('research_document_pins')!=cap.get('research_document_pins') or q.get('document_sources')!=cap.get('document_sources'):
        fail(409,'release_withdrawn','The accepted workspace document snapshot or pipeline changed. Request a fresh quote.')
    if cap['route']!='editor-export':
        from .safety import check_input
        from .model_lab_campaign_safety import input_for_quote
        decision=input_for_quote(conn,q,immutable,cap)if production_child and q.get('scoped_safety_case_intent_id')else None
        if decision is None:decision=check_input(conn,workspace['id'],immutable,cap)
        if decision.status!='allow':raise SafetyInputDenied(decision)
    active=conn.execute("SELECT count(*) AS n FROM jobs WHERE workspace_id=%s AND state NOT IN ('completed','partial','failed','cancelled')",(workspace["id"],)).fetchone()["n"]
    if active>=config.PLANS[workspace["plan"]]["active_jobs"]: fail(429,"concurrency_limit","Your workspace has reached its active-job limit. Wait or cancel an active job.")
    spent=conn.execute("SELECT COALESCE(sum(max_credits-released_credits),0) AS n FROM jobs WHERE workspace_id=%s AND created_at>=date_trunc('day',now())",(workspace["id"],)).fetchone()["n"]
    if spent+q["max_credits"]>workspace["spend_ceiling"]: fail(429,"spend_ceiling","The workspace daily spending limit has been reached.")
    if q['max_credits']>workspace['per_job_spend_ceiling']:fail(429,'spend_ceiling','This job exceeds the workspace per-job spending limit.')
    monthly=conn.execute("SELECT COALESCE(sum(max_credits-released_credits),0) n FROM jobs WHERE workspace_id=%s AND created_at>=date_trunc('month',now())",(workspace['id'],)).fetchone()['n']
    if monthly+q['max_credits']>workspace['monthly_spend_ceiling']:fail(429,'spend_ceiling','The workspace monthly spending limit has been reached.')
    if membership['daily_spend_ceiling'] is not None:
        member_spent=conn.execute("SELECT COALESCE(sum(max_credits-released_credits),0) n FROM jobs WHERE workspace_id=%s AND user_id=%s AND created_at>=date_trunc('day',now())",(workspace['id'],user['user_id'])).fetchone()['n']
        if member_spent+q['max_credits']>membership['daily_spend_ceiling']:fail(429,'member_spend_ceiling','Your daily workspace spending limit has been reached.')
    if q['consent'] and q['consent'].get('provider') not in workspace['provider_allowlist']:fail(403,'provider_not_allowed','This provider is disabled by the workspace administrator.')
    from . import capacity
    resource,policy=capacity.check(conn,q)
    if production_child:production_jobs.validate_accepted(conn,q)
    if q['route']=='approved-web-qwen38-research':
        from services.research.web_reasoning import assert_current as assert_reasoning
        from services.research.engine import ResearchError
        try:assert_reasoning(q.get('research_model_pins'))
        except ResearchError:
            fail(409,'release_withdrawn','The accepted research source or model profile changed. Request a fresh quote.')
    if q['route']=='original-corpus-qwen38-reasoning':
        from services.research.frozen_reasoning import assert_current as assert_original_reasoning
        from services.research.engine import ResearchError
        try:assert_original_reasoning(q.get('research_model_pins'))
        except ResearchError:
            fail(409,'release_withdrawn','The accepted original corpus or local model changed. Request a fresh quote.')
    assert_text_quote(q,(q.get('text_profile_sha256') or '') if public_text_profile(q) is not None else None)
    # Capacity arbitration can wait for another transaction. Qualification may
    # be withdrawn during that wait, before this transaction creates any hold.
    if fixed_json.selected(q):
        try:fixed_json.assert_current(q)
        except fixed_json.JSON_ERRORS:
            fail(409,'release_withdrawn','The accepted JSON output profile changed. Request a fresh quote.')
    if fixed_tools.selected(q):
        from .operations import assert_writer
        assert_writer(conn)
        try:fixed_tools.assert_current(q)
        except fixed_tools.TOOL_ERRORS:fail(409,'release_withdrawn','The accepted calculator profile changed. Request a fresh quote.')
    from .document_lifecycle import assert_live as assert_document_live
    assert_document_live(conn,q)
    # Commit queue ownership with the admission transaction, before ACK. Local
    # workers already skip outboxes bearing a Temporal workflow ID. Recheck
    # after capacity arbitration, which may have waited for another writer.
    temporal_dispatch=native_temporal.recheck(q,temporal_dispatch,resource["task_queue"])
    if image_pair.selected(q):image_pair.validate_accepted(conn,q)
    ident=uid("job")
    conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'queued','reserved',%s)",(ident,workspace["id"],user["user_id"],q["project_id"],quote_id,key,body_hash,jsonb(q),q["max_credits"]))
    if q.get('chat'):
        from . import chats
        chats.bind_job(conn,q,ident)
    billing.reserve(conn,workspace["id"],ident,q["max_credits"],is_external(q))
    queue=resource['task_queue']
    conn.execute("INSERT INTO outbox(job_id,task_queue,workflow_id) VALUES(%s,%s,%s)",(ident,queue,native_temporal.workflow_id(ident,temporal_dispatch)))
    capacity.reserve(conn,ident,workspace,resource,policy)
    if image_pair.selected(q):image_pair.validate_accepted(conn,q)
    assert_document_live(conn,q)
    emit(conn,ident,"state",{"state":"queued","charge_state":"reserved","reserved_credits":q["max_credits"]})
    audit(conn,workspace["id"],user["user_id"],"job.admitted",ident,{"quote_id":quote_id,"max_credits":q["max_credits"]})
    assert_document_live(conn,q)
    if image_pair.selected(q):image_pair.validate_accepted(conn,q)
    if production_child:production_jobs.validate_accepted(conn,q)
    return public_job(get_job(conn,workspace["id"],ident),conn=conn)

def terminal(conn,workspace,ident,state,charged=0,result=None,error=None,*,expected_worker_lease=None,publication_guard=None):
    from .chat_jobs import ChatContextUnavailable
    try:
        with conn.transaction():
            return _terminal_core(conn,workspace,ident,state,charged,result,error,expected_worker_lease=expected_worker_lease,publication_guard=publication_guard)
    except ChatContextUnavailable:
        # A worker publication guard owns its earlier result/event savepoint.
        # Direct Stop has no publication writes; roll back the debit and cancel.
        if publication_guard:raise
        conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
        return _terminal_core(conn,workspace,ident,'cancelled',expected_worker_lease=expected_worker_lease)

def _terminal_core(conn,workspace,ident,state,charged=0,result=None,error=None,*,expected_worker_lease=None,publication_guard=None):
    conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(workspace,))
    job=internal_job(conn,workspace,ident,True)
    if job["state"] in config.TERMINAL: return public_job(job,conn=conn)
    from .operations import assert_writer
    assert_writer(conn)
    from . import fixed_tools
    worker_refund_fenced=(job['payload'].get('internal_purpose')in{'model_lab','model_lab_campaign'}or job['payload'].get('chat')or 'private_chat_ids'in job['payload']or fixed_tools.selected(job['payload']) or job['payload'].get('route') in {'native-private-adapter','native-maya-tts','native-diffusers-pair-image','native-story-video'} or job['payload'].get('mode') in {'research_brief','deep_research'}) and expected_worker_lease is not None
    def check_worker_lease():
        from .worker import _owns,LeaseLost
        assert_writer(conn)
        if not isinstance(expected_worker_lease,str) or not expected_worker_lease or not _owns(conn,{**job,'_lease_token':expected_worker_lease}):
            raise LeaseLost('A stale worker cannot commit settlement after a blocked credit lot')
    if worker_refund_fenced:check_worker_lease()
    if job["cancel_requested"] and state not in {"cancelled","partial"}: state,charged,result="cancelled",0,None
    if job['payload'].get('internal_purpose')=='model_lab_production' and state=='partial':
        state,charged,result='cancelled',0,None
    if job['payload'].get('internal_purpose')in {'model_lab','model_lab_production','model_lab_campaign'}and state in {'completed','partial'}:
        if job['payload'].get('internal_purpose')=='model_lab_production':
            from .model_lab_production_jobs import child_live
        elif job['payload'].get('internal_purpose')=='model_lab_campaign':
            from .model_lab_campaigns import child_live
        else:from .model_lab import child_live
        if not child_live(conn,ident,job['payload']):
            state,charged,result='cancelled',0,None
            conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
    if job['payload'].get('route')=='native-private-adapter':
        if state=='partial':state='cancelled'
        if state in {'failed','cancelled'}:
            charged=0;result=None
            conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
    profile=public_text_profile(job['payload'])
    if profile is not None:
        if state in {'completed','partial'}:
            try:profile.assert_current(job['payload'])
            except TEXT_PROFILE_ERRORS:
                if state=='completed':raise # Publication savepoint must roll back its events too.
                state,charged,result='failed',0,None
                error={'code':'text_profile_withdrawn','message':'The accepted text profile changed. Your hold was released.','details':{}}
        if state=='partial':
            charged=0
            if result is not None:result['provenance']={**result.get('provenance',{}),'synthetic':False,'engine':'sglang'}
        if state in {'failed','cancelled'}:conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
    from . import fixed_json
    if fixed_json.selected(job['payload']):
        if state=='partial':state='cancelled'
        if state in {'failed','cancelled'}:
            charged=0;result=None
            conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
        elif state=='completed':fixed_json.validate_publication(job['payload'],result)
    from . import fixed_tools
    if fixed_tools.selected(job['payload']):
        if state=='partial':state='cancelled'
        if state in {'failed','cancelled'}:
            charged=0;result=None
            conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
        elif state=='completed':
            from .calculator_checkpoints import validate_publication
            validate_publication(conn,job,result)
    if state in {'failed','cancelled'} and job['payload'].get('mode') in {'text','research_brief','deep_research'}:
        # A held text/report is private original output, never a public partial.
        # Keep input decisions, explicit block history and asset-backed results.
        held_text=conn.execute('SELECT job_id FROM quarantined_results WHERE job_id=%s AND asset_id IS NULL FOR UPDATE',(ident,)).fetchone()
        conn.execute("UPDATE safety_cases SET status='cancelled',updated_at=now() WHERE job_id=%s AND workspace_id=%s AND phase='output' AND asset_id IS NULL AND status IN ('review','appealed')",(ident,workspace))
        conn.execute('DELETE FROM quarantined_results WHERE job_id=%s AND asset_id IS NULL',(ident,))
        if held_text:
            charged,result=0,None
            conn.execute("UPDATE jobs SET output_text='' WHERE id=%s",(ident,))
    from . import image_pair
    if state=='completed' and job['payload'].get('route')=='native-story-video':
        from . import model_lab_production_jobs as production_jobs
        if production_jobs.selected(job['payload']):production_jobs.validate_result(conn,job,result)
        else:
            from .story_video import validate_result
            validate_result(conn,job['payload'],result)
    if state=='completed' and image_pair.selected(job['payload']):image_pair.validate_result_publication(conn,job['payload'],result)
    from .external_text import selected as external_text_selected,publication_guard as external_text_guard
    if state=='completed' and external_text_selected(job['payload']):external_text_guard(conn,job['payload'],result,job_id=ident)
    if state in {'completed','partial'}:
        from .chat_jobs import publication_guard as chat_guard
        chat_guard(conn,job['payload'])
    billing.settle(conn,job,charged)
    if state in {'completed','partial'}:chat_guard(conn,job['payload'])
    if worker_refund_fenced:check_worker_lease()
    if publication_guard:publication_guard()
    if state=='completed' and job['payload'].get('route')=='native-story-video':
        if production_jobs.selected(job['payload']):production_jobs.validate_result(conn,job,result)
        else:
            from .story_video import validate_result
            validate_result(conn,job['payload'],result)
    if state=='completed' and image_pair.selected(job['payload']):image_pair.validate_result_publication(conn,job['payload'],result)
    if state=='completed'and job['payload'].get('route')=='native-private-adapter':
        from .native_private import validate_result
        validate_result(conn,job['payload'],result)
    if state=='completed' and fixed_tools.selected(job['payload']):
        # A reserved credit-lot lock can wait after the earlier proof. The
        # publication savepoint rolls settlement and output back on withdrawal.
        validate_publication(conn,job,result)
    conn.execute("UPDATE jobs SET state=%s,result=%s,error=%s,reconciling=false,updated_at=now() WHERE id=%s",(state,jsonb(result) if result is not None else None,jsonb(error) if error else None,ident))
    from .execution_accounting import close as close_lease
    close_lease(conn,ident,state)
    conn.execute("UPDATE outbox SET done=true,lease_until=NULL,lease_token=NULL WHERE job_id=%s",(ident,))
    from .capacity import release
    release(conn,ident)
    conn.execute('UPDATE inference_attempts SET state=%s,updated_at=now() WHERE job_id=%s',(state,ident))
    from .runtime_cleanup import enqueue
    enqueue(conn,job)
    current=public_job(internal_job(conn,workspace,ident),conn=conn)
    cursor=emit(conn,ident,"terminal",{"state":state,"charge_state":current["charge_state"],"charged_credits":current["charged_credits"],"released_credits":current["released_credits"]})
    from .notifications import service as notification_service
    if job['payload'].get('internal_purpose')not in {'video_prompt_plan','model_lab','model_lab_production','model_lab_campaign'}:
        notification_service().enqueue_job_state(conn,ident,int(cursor.rsplit(':',1)[1]),state)
    return public_job(internal_job(conn,workspace,ident),conn=conn)
