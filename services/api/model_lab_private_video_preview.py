"""User-written, bounded private comparisons with original per-request custody.

A static operator profile grants a workspace access to an approved adapter.
Each accepted request freezes its own prompt/commands in the existing immutable
parent plus migration068. No prompt rewrites the singleton serving authority.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import os
from pathlib import Path

from fastapi import HTTPException
from . import model_lab as lab, model_lab_curriculum as curriculum
from .db import audit, digest, jsonb, now, uid
from .errors import fail
from services.workers.media.native import story_video_spec as spec
from services.workers.media.native import conditioned_ltx_profile as base
from services.workers.media.native import ltx_timeline as timeline

SCHEMA = 'ltx-private-video-preview-authority-v1'
PARENT_SCHEMA = 'ltx-private-video-preview-parent-v1'
DECISION_SCHEMA = 'ltx-private-video-preview-decision-profiles-v1'
DECISION_FIELD = 'private_video_preview_decision_profiles'
MAX_SECONDS = 18000
MAX_STORAGE = 512*1024**2
CREDITS = 2*spec.PRICE_CREDITS+9*20
PROFILE_FIELDS = {'id','label','workspace_id','source_approved_pair_id','limits'}
LIMITS = {'min_duration_seconds':20,'max_duration_seconds':30,'max_prompt_characters':2000,
          'max_execution_seconds':MAX_SECONDS,'max_storage_bytes':MAX_STORAGE}
MARKER_FIELDS = {'schema_version','profile_id','profile_sha256','source_pair_identity_sha256','request_id'}
EXCLUDED = {'campaign_pair','campaign_safety','engineering_comparison','engineering_critical','engineering_qualification'}
# Match the portal's ECMAScript trim exactly, including BOM and excluding the
# extra control separators stripped by Python's generic str.strip().
PROMPT_TRIM = ' \t\n\v\f\r\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff'


def require(value, code):
    if not value: raise ValueError('PRIVATE_PREVIEW_'+code)


def _preview_device(runtime):
    """Only the complete server-approved identity selects a preview device.

    Legacy three-field GPU4 defaults are intentionally insufficient here. No
    browser field or environment override can move a registered source pair.
    """
    from . import model_lab_production as production
    require(type(runtime)is dict and set(runtime)==production.RUNTIME_FIELDS|{'physical_device','gpu_uuid'}
            and type(runtime.get('gpu_uuid'))is str,'EXPLICIT_RUNTIME')
    return production.runtime_device(runtime)


def decision_profiles():
    """Read qualified phase metadata without starting or contacting a model.

    Registered schemas and synthetic examples alone grant no authority. Each
    stage needs the ordinary independently qualified parser/tokenizer profile
    for the currently pinned interactive Qwen runtime, even while it is cold.
    Only opaque descriptors enter the immutable comparison configuration.
    """
    from services.model_lab import preview_decisions
    from services.workers import fixed_json, text_registry
    configuration=text_registry.configuration('interactive')
    require(type(configuration)is dict and configuration.get('engine')=='vllm'
            and configuration.get('model_id')==text_registry.MODEL_ID
            and configuration.get('release_id')==text_registry.RELEASE_ID,'DECISION_RUNTIME')
    stages={}
    for action in ['execute','complete']:
        definition=preview_decisions.preset(action)
        preset_id=preview_decisions.registered_preset(definition)
        profile=fixed_json.native_output_profile(configuration,preset_id=preset_id)
        require(profile.get('synthetic')is False and profile.get('preset_id')==definition['preset_id']
                and profile.get('schema_sha256')==definition['schema_sha256']
                and profile.get('tokenizer_policy_sha256')==definition['tokenizer_policy_sha256'],
                'DECISION_PROFILE')
        stages[action]={key:definition[key]for key in ['preset_id','schema_sha256','tokenizer_policy_sha256']}
        stages[action]['output_profile_sha256']=fixed_json.digest(profile)
    return {'schema_version':DECISION_SCHEMA,'stages':stages}


def assert_decision_profiles(accepted):
    """Withdraw new authority on any registered format or native profile drift."""
    require(type(accepted)is dict and accepted==decision_profiles(),'DECISION_PROFILES_CHANGED')
    return deepcopy(accepted)


def source_digest():
    root=Path(__file__).resolve().parents[2]
    names=['services/api/model_lab_private_video_preview.py','services/api/migrations/068_private_video_previews.sql',
           'services/workers/media/native/ltx_timeline.py']
    return digest({name:hashlib.sha256((root/name).read_bytes()).hexdigest()for name in names})


def normalize_request(body):
    require(type(body)is dict and set(body)=={'request_id','profile_id','expected_head_epoch','expected_profile_sha256','prompt','duration_seconds'},'REQUEST')
    require(all(type(body[k])is str and curriculum.ID.fullmatch(body[k])for k in ['request_id','profile_id']), 'REQUEST_ID')
    require(type(body['expected_head_epoch'])is int and 1<=body['expected_head_epoch']<=2**63-1,'REQUEST_HEAD')
    require(type(body['expected_profile_sha256'])is str and lab.SHA.fullmatch(body['expected_profile_sha256']),'REQUEST_PROFILE')
    require(type(body['duration_seconds'])is int and 20<=body['duration_seconds']<=30,'REQUEST_DURATION')
    prompt=body['prompt']
    require(type(prompt)is str and prompt.strip(PROMPT_TRIM)and len(prompt)<=2000 and '\x00'not in prompt,'REQUEST_PROMPT')
    try: require(len(prompt.encode('utf-8',errors='strict'))<=8000,'REQUEST_PROMPT')
    except UnicodeError: raise ValueError('PRIVATE_PREVIEW_REQUEST_PROMPT')from None
    result=deepcopy(body);result['prompt']=prompt.strip(PROMPT_TRIM)
    return result


def _document():
    path=os.getenv('TULSHE_MODEL_LAB_PRIVATE_PREVIEW_CONFIG')
    require(type(path)is str and path,'UNAVAILABLE')
    value,checksum=curriculum._private_record(path)
    require(set(value)=={'schema_version','enabled','authority_source_digest','profiles'}
            and value['schema_version']==SCHEMA and value['enabled']is True
            and value['authority_source_digest']==source_digest()
            and type(value['profiles'])is list and 1<=len(value['profiles'])<=16,'AUTHORITY')
    ids=set()
    for p in value['profiles']:
        require(type(p)is dict and set(p)==PROFILE_FIELDS
                and all(type(p[k])is str and curriculum.ID.fullmatch(p[k])for k in ['id','workspace_id','source_approved_pair_id'])
                and type(p['label'])is str and 1<=len(p['label'])<=160 and p['limits']==LIMITS
                and all(type(p['limits'][k])is int for k in LIMITS)and p['id']not in ids,'PROFILE')
        ids.add(p['id'])
    return value,checksum


def _source(conn,profile,*,lock):
    from . import model_lab_production as production
    document,authority_sha,license_sha=production._document()
    matches=[p for p in document['approved_pairs']if p['id']==profile['source_approved_pair_id']and p['workspace_id']==profile['workspace_id']]
    require(len(matches)==1,'SOURCE_PROFILE')
    source=production._resolved_pair(conn,matches[0],document,lock=lock)
    production._registered_pair(conn,source)
    _preview_device(source['runtime'])
    require(source.get('agent_scope')==production.PRIVATE_AGENT_SCOPE
            and source['reference_asset_id']is None and source['reference_digest']is None
            and not {'campaign_scope','evaluation_sample','preview_scope'}&set(source)
            and document.get('agent_capability_id')=='text-qwen35-9b','SOURCE_SCOPE')
    return source,document,authority_sha,license_sha


def command_digests(prompt,parameters,adapter_sha256,*,timeline_plan=None):
    """Build exact normalized argv; the native worker rechecks the real argv.

    This has no local paths, model imports, filesystem creation or dispatch.
    Source changes cannot silently change the native execution contract.
    """
    values=spec.settings('video-ltx25',prompt,parameters)
    require(values['resolution']=='480p'and values['aspect_ratio']=='16:9'
            and values['seed']==42 and 20<=values['duration_seconds']<=30
            and type(adapter_sha256)is str and lab.SHA.fullmatch(adapter_sha256),'COMMAND')
    geometry=spec.geometry('video-ltx25',values)
    pins={v['path']:v['sha256']for v in base.FILES}
    argv=['/opt/ltx/bin/python','-m','services.workers.media.native.private_ltx_worker','ti2vid']
    for role,flag in [('transformer','--transformer-path'),('text_encoder','--text-encoder-path'),
        ('video_vae','--video-vae-path'),('audio_vae','--audio-vae-path'),
        ('spatial_upsampler','--spatial-upsampler-path'),('distilled_lora','--distilled-lora')]:
        argv.extend([flag,'<base:'+role+':'+pins[base.COMPONENT_FILES[role]]+'>'])
    argv.extend(['--prompt='+prompt,'--num-frames',str(24*values['duration_seconds']+1),
        '--width',str(geometry['native_width']),'--height',str(geometry['native_height']),
        '--frame-rate','24','--num-inference-steps','30','--seed','42','--offload','cpu',
        '--max-batch-size','1','--diffvae-optimization','chunked_eager',
        '--chunk-pixel-frames','121','--chunk-carry-frames','25','--chunk-blend-frames','25'])
    if timeline_plan is not None:
        timeline.validate_timeline(timeline_plan,prompt,values['duration_seconds'])
        argv.append(timeline.window_prompt_argument(timeline_plan))
    argv.extend(['--output-path','<native-output.mp4>'])
    result={}
    for variant in ['baseline','candidate']:
        command=argv+(['--lora','<private-adapter:'+adapter_sha256+'>','1.0']if variant=='candidate'else[])
        result[variant]=digest({'schema_version':'ltx-production-command-v2','variant':variant,
                              'components_digest':base.CHECKPOINT_DIGEST,'argv':command})
    return result


def build_pair(source,profile,profile_sha256,request,*,timeline_enabled=True):
    request=normalize_request(request)
    plan=timeline.compile_timeline(request['prompt'],request['duration_seconds'])if timeline_enabled else None
    _preview_device(source['runtime'])
    require(request['profile_id']==profile['id']and source['workspace_id']==profile['workspace_id']
            and request['expected_head_epoch']==source['head_epoch']and lab.SHA.fullmatch(profile_sha256)
            and request['expected_profile_sha256']==profile_sha256,'PAIR_PROFILE')
    pair=deepcopy(source)
    from . import model_lab_production as production
    pair['agent_scope']=production.PRIVATE_PREVIEW_AGENT_SCOPE
    pair['agent_manifest_digest']=digest(lab.role_manifest(required=True,scope=pair['agent_scope']))
    pair['approved_pair_id']='preview_'+digest({'source':digest(source),'profile':profile_sha256,'request':request})[:48]
    pair['label']='Tulshe private custom comparison · '+str(request['duration_seconds'])+' seconds'
    pair['prompt']=request['prompt'];pair['prompt_digest']=hashlib.sha256(request['prompt'].encode()).hexdigest()
    pair['parameters']=spec.settings('video-ltx25',pair['prompt'],{'duration_seconds':request['duration_seconds'],'resolution':'480p','aspect_ratio':'16:9','seed':42})
    pair['settings']=deepcopy(source['settings'])
    pair['settings'].update(parameters=deepcopy(pair['parameters']),native_frames=24*request['duration_seconds']+1,output_frames=24*request['duration_seconds'],
        refine_audio=False,frame_rate=24,chunk_pixel_frames=121,chunk_carry_frames=25,chunk_blend_frames=25)
    # A source approval cannot smuggle another request's timed instructions.
    pair['settings'].pop('timeline',None)
    if plan is not None:pair['settings']['timeline']=plan
    pair['settings_digest']=digest(pair['settings'])
    pair['budgets']={'max_credits':CREDITS,'max_execution_seconds':MAX_SECONDS,'max_storage_bytes':MAX_STORAGE}
    pair['command_digests']=command_digests(pair['prompt'],pair['parameters'],pair['adapter_sha256'],timeline_plan=plan)
    pair['preview_scope']={'schema_version':'ltx-private-video-preview-scope-v1','profile_id':profile['id'],
        'profile_sha256':profile_sha256,'request_id':request['request_id'],'prompt_digest':pair['prompt_digest'],
        'duration_seconds':request['duration_seconds'],'source_pair_digest':source['pair_digest']}
    if plan is not None:
        pair['preview_scope'].update(schema_version='ltx-private-video-preview-scope-v2',timeline_sha256=timeline.timeline_digest(plan))
    pair['pair_digest']=digest({'schema_version':'ltx-private-video-preview-pair-v1','source_identity':digest(source),
        'scope':pair['preview_scope'],'parameters':pair['parameters'],'settings_digest':pair['settings_digest'],'command_digests':pair['command_digests']})
    return pair


def validate_pair(row,pair):
    from . import model_lab_production as production
    from services.workers.media.native import private_ltx_profile as native
    cfg=row['config'];marker=cfg.get('private_video_preview')
    require(type(marker)is dict and set(marker)==MARKER_FIELDS and marker['schema_version']==PARENT_SCHEMA
            and not EXCLUDED&set(cfg)and cfg.get('operation')=='production_evaluation'and row.get('operation')=='production_evaluation'
            and cfg.get('agents',{}).get('scope')in{production.PRIVATE_AGENT_SCOPE,production.PRIVATE_PREVIEW_AGENT_SCOPE}
            and cfg['agents']['scope']==pair.get('agent_scope'),'PARENT_SCOPE')
    scope=native.preview_scope(pair['preview_scope'],prompt_digest=pair['prompt_digest'],duration_seconds=pair['parameters']['duration_seconds'])
    _preview_device(pair['runtime'])
    require(all(scope[k]==marker[k]for k in ['profile_id','profile_sha256','request_id'])
            and marker['request_id']==row['request_id']and type(marker['source_pair_identity_sha256'])is str
            and lab.SHA.fullmatch(marker['source_pair_identity_sha256'])
            and pair['workspace_id']==row['workspace_id']
            and pair.get('reference_asset_id')is None and pair.get('reference_digest')is None
            and not {'campaign_scope','evaluation_sample'}&set(pair),'PAIR_SCOPE')
    accepted=normalize_request({k:v for k,v in cfg['request'].items()if k!='request_body_digest'})
    require(cfg['request']=={**accepted,'request_body_digest':digest(accepted)}
            and accepted['request_id']==row['request_id']and accepted['profile_id']==scope['profile_id']
            and accepted['expected_profile_sha256']==scope['profile_sha256']
            and accepted['expected_head_epoch']==pair['head_epoch']and type(pair['head_epoch'])is int
            and accepted['prompt']==pair['prompt']and accepted['duration_seconds']==scope['duration_seconds']
            and cfg['runtime']==pair['runtime'],'ORIGINAL_REQUEST_CONTROLS')
    native.parameters(pair['prompt'],pair['parameters'],preview=scope)
    plan=pair['settings'].get('timeline')
    if plan is not None:
        timeline.validate_timeline(plan,pair['prompt'],pair['parameters']['duration_seconds'])
        require(scope['schema_version']=='ltx-private-video-preview-scope-v2'
                and scope.get('timeline_sha256')==timeline.timeline_digest(plan),'TIMELINE_BINDING')
    else:require(scope['schema_version']=='ltx-private-video-preview-scope-v1','TIMELINE_BINDING')
    require(pair['prompt_digest']==hashlib.sha256(pair['prompt'].encode()).hexdigest()
            and pair['command_digests']==command_digests(pair['prompt'],pair['parameters'],pair['adapter_sha256'],timeline_plan=plan)
            and pair['settings_digest']==digest(pair['settings'])
            and pair['settings']['parameters']==pair['parameters']
            and pair.get('command_schema_version')==2 and type(pair['command_schema_version'])is int
            and pair['settings'].get('pipeline')=='ltx_pipelines.ti2vid_two_stages'
            and pair['settings'].get('stage_1')=='joint-av'and pair['settings'].get('stage_1_steps')==30
            and pair['settings'].get('stage_2')=='video-refine-preserve-stage1-audio'
            and pair['settings'].get('precision')=='bfloat16'and pair['settings'].get('refine_audio')is False
            and type(pair['settings'].get('adapter_strength'))is float and pair['settings']['adapter_strength']==1.0
            and pair['settings'].get('frame_rate')==24
            and pair['settings'].get('chunk_pixel_frames')==121 and pair['settings'].get('chunk_carry_frames')==25 and pair['settings'].get('chunk_blend_frames')==25
            and pair['settings']['output_frames']==24*scope['duration_seconds']
            and pair['settings']['native_frames']==24*scope['duration_seconds']+1
            and pair['budgets']=={'max_credits':CREDITS,'max_execution_seconds':MAX_SECONDS,'max_storage_bytes':MAX_STORAGE}
            and pair.get('quality_qualified')is False and pair.get('release_qualified')is False,'PAIR_CONTROLS')
    require(pair['pair_digest']==digest({'schema_version':'ltx-private-video-preview-pair-v1',
        'source_identity':marker['source_pair_identity_sha256'],'scope':scope,'parameters':pair['parameters'],
        'settings_digest':pair['settings_digest'],'command_digests':pair['command_digests']}),'PAIR_COMMITMENT')
    return scope


def _ledger(conn,row,pair):
    marker=row['config']['private_video_preview']
    proof=conn.execute('SELECT * FROM model_lab_private_video_previews WHERE experiment_id=%s',(row['id'],)).fetchone()
    expected={'workspace_id':row['workspace_id'],'profile_id':marker['profile_id'],'profile_sha256':marker['profile_sha256'],
        'source_pair_identity_sha256':marker['source_pair_identity_sha256'],'pair_identity_sha256':digest(pair),
        'request_body_digest':row['config']['request']['request_body_digest']}
    require(proof and all(proof[k]==v for k,v in expected.items()),'ORIGINAL_LEDGER')
    return proof


def binding(conn,row,pair):
    validate_pair(row,pair)
    # Older immutable comparisons predate phase-specific qualification. Keep
    # their original metadata/status/download recovery readable unchanged.
    if DECISION_FIELD in row['config']:assert_decision_profiles(row['config'][DECISION_FIELD])
    proof=_ledger(conn,row,pair)
    original=conn.execute('SELECT * FROM model_lab_production_evaluations WHERE experiment_id=%s',(row['id'],)).fetchone()
    expected={'workspace_id':row['workspace_id'],'campaign_id':pair['campaign_id'],'head_epoch':pair['head_epoch'],
        'approved_pair_id':pair['approved_pair_id'],'pair_digest':pair['pair_digest'],
        'request_body_digest':row['config']['request']['request_body_digest'],'authority_sha256':row['config']['production_authority_sha256'],
        'source_adapter_campaign_id':pair['source_adapter_campaign_id']}
    require(original and all(original[k]==v for k,v in expected.items()),'PARENT_BINDING')
    require(digest(normalize_request({k:row['config']['request'][k]for k in ['request_id','profile_id','expected_head_epoch','expected_profile_sha256','prompt','duration_seconds']}))==expected['request_body_digest'],'REQUEST_BINDING')
    return original


def authority(conn,row,*,lock):
    from . import model_lab_production as production
    pair=production.get_pair(conn,row);binding(conn,row,pair)
    document,checksum=_document();marker=row['config']['private_video_preview']
    require(checksum==marker['profile_sha256'],'PROFILE_CHANGED')
    matches=[p for p in document['profiles']if p['id']==marker['profile_id']and p['workspace_id']==row['workspace_id']]
    require(len(matches)==1,'PROFILE_CHANGED')
    source,serving,authority_sha,license_sha=_source(conn,matches[0],lock=lock)
    require(digest(source)==marker['source_pair_identity_sha256']and pair['preview_scope']['source_pair_digest']==source['pair_digest']
            and row['config']['production_authority_sha256']==authority_sha
            and row['config']['license_attestation_digest']==license_sha,'SOURCE_CHANGED')
    request=normalize_request({k:row['config']['request'][k]for k in ['request_id','profile_id','expected_head_epoch','expected_profile_sha256','prompt','duration_seconds']})
    require(build_pair(source,matches[0],checksum,request,timeline_enabled='timeline'in pair['settings'])==pair,'ORIGINAL_PAIR_CHANGED')
    require(row['config']['agents']==production.agent_configuration(pair),'AGENTS_CHANGED')
    production._registered_pair(conn,pair)
    return row


def child_delegation(conn,row,current_stepup_expiry):
    try:
        pair=row['config']['production'];binding(conn,row,pair)
        value=row['config']['authorization']
        require(type(value)is dict and set(value)=={'admitted_at','admitted_stepup_expires_at','execution_expires_at'},'DELEGATION')
        admitted=datetime.fromisoformat(value['admitted_at']);original=datetime.fromisoformat(value['admitted_stepup_expires_at']);end=datetime.fromisoformat(value['execution_expires_at']);at=now()
        return bool(all(v.tzinfo is not None for v in [admitted,original,end,current_stepup_expiry,at])
            and current_stepup_expiry==original and original>admitted and admitted<=at<end
            and (end-admitted).total_seconds()==MAX_SECONDS
            and row['config']['policy']['max_wall_seconds']==MAX_SECONDS)
    except(HTTPException,ValueError,KeyError,TypeError,AttributeError):return False


def schema(conn,request):
    user,workspace=lab.scope(conn,request)
    auth=curriculum._authorization(conn,user,workspace)
    result={'schema_version':'ltx-private-video-preview-ui-v1','authorization':{'can_create':False,'reason':auth['reason']},
            'profiles':[],'timeline_preview_supported':True,
            'limitations':['Private noncommercial testing. Both models receive the same prompt and controls. Video quality and release remain unqualified.']}
    try:
        document,checksum=_document()
        decisions_available=True
        try:decision_profiles()
        except(HTTPException,OSError,ValueError,KeyError,TypeError,ImportError):decisions_available=False
        for profile in document['profiles']:
            if profile['workspace_id']!=workspace['id']:continue
            try:
                source,serving,_,_=_source(conn,profile,lock=False)
                from . import model_lab_production as production
                production.planning_preflight(conn,workspace,'text-qwen35-9b')
            except(HTTPException,OSError,ValueError,KeyError,TypeError):continue
            result['profiles'].append({'id':profile['id'],'label':profile['label'],'campaign_id':source['campaign_id'],
                'head_epoch':source['head_epoch'],'adapter_sha256':source['adapter_sha256'],'source_adapter_campaign_id':source['source_adapter_campaign_id'],
                'profile_digest':checksum,'parameters':{k:source['parameters'][k]for k in ['resolution','aspect_ratio','seed','num_inference_steps']},
                'limits':deepcopy(profile['limits']),'pricing':{'credits_per_video':spec.PRICE_CREDITS,'agent_credits':9*20},'quality_qualified':False})
        session=conn.execute('SELECT expires_at FROM sessions WHERE token_hash=%s AND revoked_at IS NULL',(user['token_hash'],)).fetchone()
        long_session=bool(session and session['expires_at']>now()+timedelta(seconds=MAX_SECONDS))
        result['authorization']={'can_create':bool(auth['can_setup']and result['profiles']and long_session and decisions_available),
                                 'reason':auth['reason']or('Both planning and closing decision formats need current native parser and tokenizer qualification.'if not decisions_available else'Sign in again before starting a comparison; your current session expires before its execution limit.'if not long_session else None if result['profiles']else'No current custom video comparison profile is installed.')}
    except(HTTPException,OSError,ValueError,KeyError,TypeError,ImportError):
        result['authorization']['reason']=auth['reason']or'The custom comparison profile is not installed or its approval changed.'
    return result


def create(conn,request,body):
    from . import model_lab_production as production
    user,workspace=lab.scope(conn,request,write=True)
    try:body=normalize_request(body)
    except ValueError:fail(422,'model_lab_private_preview_request_invalid','Enter a nonempty prompt of at most 2000 characters and an integer duration from 20 to 30 seconds.')
    key=request.headers.get('idempotency-key','')
    if not curriculum.ID.fullmatch(key):fail(422,'idempotency_key_required','Use one stable Idempotency-Key.')
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('model-lab:'+user['user_id']+':'+key,))
    request_hash=digest({'workspace_id':workspace['id'],'operation':'private_video_preview','body':body})
    prior=conn.execute('SELECT * FROM model_lab_experiments WHERE(operator_id=%s AND idempotency_key=%s)OR(workspace_id=%s AND request_id=%s)FOR UPDATE',(user['user_id'],key,workspace['id'],body['request_id'])).fetchall()
    if prior:
        if len(prior)!=1 or prior[0]['request_hash']!=request_hash or prior[0]['operator_id']!=user['user_id']or prior[0]['idempotency_key']!=key:
            fail(409,'idempotency_conflict','This request belongs to a different immutable model-lab operation.')
        return lab.public(conn,prior[0])
    # Only new requests get the prospective timing rule. Immutable v1 replays
    # above retain their original controls even if their old prose conflicted.
    _compile_timeline_or_fail(body['prompt'],body['duration_seconds'])
    try:
        document,checksum=_document()
        if body['expected_profile_sha256']!=checksum:fail(409,'model_lab_private_preview_profile_changed','The comparison profile changed. Refresh it and review the new controls before submitting.')
        profiles=[p for p in document['profiles']if p['id']==body['profile_id']and p['workspace_id']==workspace['id']]
        if len(profiles)!=1:fail(404,'model_lab_private_preview_unavailable','This custom comparison profile is unavailable in the current workspace.')
        decisions=decision_profiles()
        source,serving,authority_sha,license_sha=_source(conn,profiles[0],lock=True)
        if body['expected_head_epoch']!=source['head_epoch']:fail(409,'campaign_head_changed','The campaign epoch changed. Refresh comparison profiles.')
        pair=build_pair(source,profiles[0],checksum,body)
    except HTTPException:raise
    except(OSError,ValueError,KeyError,TypeError,ImportError):fail(503,'model_lab_private_preview_unavailable','The private adapter, comparison approval or qualified planning and closing decision profiles are unavailable or changed.')
    marker={'schema_version':PARENT_SCHEMA,'profile_id':profiles[0]['id'],'profile_sha256':checksum,
            'source_pair_identity_sha256':digest(source),'request_id':body['request_id']}
    session=conn.execute('SELECT expires_at FROM sessions WHERE token_hash=%s AND revoked_at IS NULL',(user['token_hash'],)).fetchone()
    if not session or session['expires_at']<=now()+timedelta(seconds=MAX_SECONDS):
        fail(403,'model_lab_private_preview_session_short','Sign in again before starting a comparison; your current session expires before its five-hour execution limit.')
    return production.admit_pair(conn,user,workspace,body,key,request_hash,pair,authority_sha,license_sha,serving,
                                 preview_marker=marker,preview_decision_profiles=decisions)


def _compile_timeline_or_fail(prompt,duration_seconds):
    try:return timeline.compile_timeline(prompt,duration_seconds)
    except timeline.TimelineError as exc:
        fail(422,'model_lab_private_preview_timeline_invalid',exc.message,
             timeline_error=exc.code,**exc.details)


def timeline_preview(body):
    """Pure edit/approve preview: no identity, profile, jobs, writes or models."""
    if type(body)is not dict or set(body)!={'prompt','duration_seconds'}:
        fail(422,'model_lab_private_preview_request_invalid','Supply only a prompt and selected duration.')
    prompt=body['prompt'];duration=body['duration_seconds']
    try:
        require(type(prompt)is str and prompt.strip(PROMPT_TRIM)and len(prompt)<=2000
                and '\x00'not in prompt and len(prompt.encode('utf-8',errors='strict'))<=8000,'REQUEST_PROMPT')
        require(type(duration)is int and 20<=duration<=30,'REQUEST_DURATION')
    except(ValueError,UnicodeError):
        fail(422,'model_lab_private_preview_request_invalid','Enter a nonempty prompt of at most 2000 characters and an integer duration from 20 to 30 seconds.')
    plan=_compile_timeline_or_fail(prompt.strip(PROMPT_TRIM),duration)
    return {'schema_version':'ltx-timeline-preview-v1','timed':plan is not None,'timeline':plan,
            'timeline_sha256':timeline.timeline_digest(plan)if plan is not None else None,
            'quality_qualified':False}


def record(conn,row):
    """Called atomically with admission, before the worker can see the parent."""
    pair=row['config']['production'];marker=row['config']['private_video_preview']
    validate_pair(row,pair)
    require(DECISION_FIELD in row['config'],'DECISION_PROFILES_REQUIRED')
    assert_decision_profiles(row['config'][DECISION_FIELD])
    conn.execute('INSERT INTO model_lab_production_pairs(workspace_id,approved_pair_id,identity_sha256,pair_digest,campaign_id,head_epoch,operator_id)VALUES(%s,%s,%s,%s,%s,%s,%s)',
        (row['workspace_id'],pair['approved_pair_id'],digest(pair),pair['pair_digest'],pair['campaign_id'],pair['head_epoch'],row['operator_id']))
    conn.execute('INSERT INTO model_lab_private_video_previews(experiment_id,workspace_id,profile_id,profile_sha256,source_pair_identity_sha256,pair_identity_sha256,request_body_digest)VALUES(%s,%s,%s,%s,%s,%s,%s)',
        (row['id'],row['workspace_id'],marker['profile_id'],marker['profile_sha256'],marker['source_pair_identity_sha256'],digest(pair),row['config']['request']['request_body_digest']))
    audit(conn,row['workspace_id'],row['operator_id'],'model_lab.private_video_preview_created',row['id'],{'profile_id':marker['profile_id'],'duration_seconds':pair['parameters']['duration_seconds'],'prompt_digest':pair['prompt_digest'],'pair_digest':pair['pair_digest']})
