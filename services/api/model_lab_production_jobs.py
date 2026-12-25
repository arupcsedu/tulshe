"""Canonical, billed media children of an approved private paired experiment.

Only the trusted coordinator creates these quotes. No HTTP body can establish
this context, choose a native path, skip moderation or activate a private model.
The ordinary worker owns the inference intent, lease, artifact and settlement.
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import re

from fastapi import HTTPException
from . import config, jobs
from .db import audit, digest, jsonb, now, transaction, uid
from .errors import fail
from services.workers.media.native import story_video_spec as spec

PURPOSE = 'model_lab_production'
VARIANTS = ('baseline', 'candidate')
CONTEXT_FIELDS = {'experiment_id','config_sha256','campaign_id','head_epoch','pair_digest','variant',
                  'native_action_id','native_attempt_id','parent_lease_token','parent_worker_id'}
SHA = re.compile(r'^[0-9a-f]{64}$')
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$')


def expected_variants(pair):
    if type(pair)is dict and pair.get('safety_scope')is not None:
        scope=pair['safety_scope']
        if(type(scope)is not dict or set(scope)!={'schema_version','case_intent_id','case_id','case_digest','batch_id','run_id','candidate_digest'}
            or scope['schema_version']!='ltx-campaign-scoped-safety-v1'
            or any(type(scope[k])is not str or not SHA.fullmatch(scope[k])for k in('case_digest','candidate_digest'))
            or any(type(scope[k])is not str or not ID.fullmatch(scope[k])for k in('case_intent_id','case_id','batch_id','run_id'))
            or pair.get('campaign_scope',{}).get('run_id')!=scope['run_id']
            or pair['campaign_scope'].get('sample_id')!=scope['case_id']or pair['campaign_scope'].get('control_kind')!='adapter-pair'
            or pair.get('adapter_sha256')!=scope['candidate_digest']):raise ValueError('PRODUCTION_SAFETY_SCOPE')
        from services.workers.media.native.private_ltx_profile import campaign_scope
        campaign_scope(pair['campaign_scope'],seed=pair['parameters']['seed'],variant='candidate')
        return ('candidate',)
    scope=pair.get('campaign_scope')if type(pair)is dict else None
    if scope is not None:
        from services.workers.media.native.private_ltx_profile import campaign_scope
        campaign_scope(scope,seed=pair['parameters']['seed'])
        if scope['control_kind']=='base-only':return ('baseline',)
    return VARIANTS


def estimated_pair_credits(pair=None):
    return len(expected_variants(pair))*spec.PRICE_CREDITS


def selected(value):
    return type(value) is dict and value.get('internal_purpose') == PURPOSE


def _context(value):
    ctx = value.get('model_lab_production_context')
    if (not selected(value) or type(ctx) is not dict or set(ctx) not in (CONTEXT_FIELDS,CONTEXT_FIELDS|{'physical_device'})
        or ctx['variant'] not in VARIANTS or type(ctx['head_epoch']) is not int or ctx['head_epoch'] < 1
        or any(type(ctx[k]) is not str or not SHA.fullmatch(ctx[k]) for k in ('config_sha256','pair_digest'))
        or any(type(ctx[k]) is not str or not ID.fullmatch(ctx[k]) for k in
               ('experiment_id','campaign_id','native_action_id','native_attempt_id','parent_lease_token','parent_worker_id'))):
        fail(409, 'model_lab_production_binding', 'The private media child context is invalid.')
    if 'physical_device'in ctx and(type(ctx['physical_device'])is not int or ctx['physical_device']not in{0,4}):
        fail(409,'model_lab_production_binding','The private media child device is invalid.')
    return ctx


def _device(pair):
    from .model_lab_production import runtime_device
    return runtime_device(pair['runtime'])


def _device_metadata(pair):
    value={}
    if 'physical_device'in pair['runtime']:value.update(physical_device=_device(pair),physical_uuid=pair['runtime']['gpu_uuid'])
    if 'campaign_scope'in pair:value['campaign_scope']=deepcopy(pair['campaign_scope'])
    if 'preview_scope'in pair:value['preview_scope']=deepcopy(pair['preview_scope'])
    return value


def _context_device(ctx):
    value=ctx.get('physical_device',4)
    if type(value)is not int or value not in{0,4}:raise ValueError('PRODUCTION_CONTEXT_DEVICE')
    return value


def _pair(conn, row):
    from . import model_lab_production as production
    pair = production.get_pair(conn, row)
    scope=pair.get('campaign_scope')
    if scope is not None:
        from services.workers.media.native.private_ltx_profile import campaign_scope
        campaign_scope(scope,seed=pair['parameters']['seed'])
        if not row['config'].get('campaign_pair')and not row['config'].get('campaign_safety')and not row['config'].get('engineering_comparison')and not row['config'].get('engineering_qualification')and not pair.get('evaluation_sample'):
            fail(409,'model_lab_production_binding','An explicit frozen evaluation scope is required.')
    preview='private_video_preview'in row['config']
    if ('preview_scope'in pair)!=preview:
        fail(409,'model_lab_production_binding','The custom comparison scope does not match its original parent.')
    duration=5
    if preview:
        from . import model_lab_private_video_preview
        try:duration=model_lab_private_video_preview.validate_pair(row,pair)['duration_seconds']
        except(ValueError,KeyError,TypeError):fail(409,'model_lab_production_binding','The original custom comparison controls changed.')
    seed=pair['parameters']['seed']if scope is not None else 42
    if (row['config'].get('operation') != 'production_evaluation' or digest(row['config']) != row['config_sha256']
        or type(pair) is not dict
        or any(_parameters(pair).get(k) != v for k,v in
               {'duration_seconds':duration,'resolution':'480p','aspect_ratio':'16:9','seed':seed,'num_inference_steps':30}.items())):
        fail(409, 'model_lab_production_binding', 'Only the approved paired production settings may execute.')
    return pair


def _parameters(pair):
    return spec.settings('video-ltx25',pair['prompt'],pair['parameters'])


def _cap(row, pair, variant):
    profile = spec.profile('video-ltx25')
    # Capacity uses the existing conservative story-video execution ceiling.
    # The native bridge additionally enforces the narrower approved parent budget.
    return {'id':'video-ltx25','capability_id':'video-ltx25','mode':'video','route':spec.ROUTE,
        'model_id':profile['model_id'], 'release_id':profile['release_id'],
        'checkpoint_revision':profile['revision'],'upstream_revision':profile['revision'],
        'checkpoint_digest':profile['checkpoint_digest'],
        'runtime_image_digest':pair['runtime']['runtime_image_digest'],
        'adapter_digest':pair['runtime']['executor_digest'],
        'conditioning_adapter_digest':pair['runtime']['executor_digest'],
        'resource_pool_id':'gpu-image'if _device(pair)==0 else'gpu-media','environment_profile':'gpu-staging','provider':None,
        'price_credits':spec.PRICE_CREDITS,'retention_days':row['config']['retention_days']if row['config'].get('campaign_pair')or row['config'].get('campaign_safety')or row['config'].get('engineering_comparison')or row['config'].get('engineering_qualification')else 1,
        'limits':{'max_input_characters':2000,'max_execution_seconds':spec.MAX_EXECUTION_SECONDS,
                  'max_output_bytes':min(spec.MAX_BYTES,row['config']['parameters']['max_storage_bytes']//2)},
        'conditioning':{'target':profile['target'],'reference_image':'optional','master_audio':'unavailable',
                        'performer_consent_required':False,'model_conditions_on_audio':False}}


def _inputs(pair):
    value = {'prompt':pair['prompt'],'asset_ids':[]}
    if pair.get('reference_asset_id'): value['reference_asset_id'] = pair['reference_asset_id']
    return value


def _sources(conn, row, pair, cap):
    from .story_video import resolve
    refs = resolve(conn, row['workspace_id'], row['config']['project_id'], _inputs(pair),
                   {**cap,'parameters':_parameters(pair)})
    if (refs.get('reference',{}).get('sha256') != pair.get('reference_digest')
        or ('reference' in refs) != bool(pair.get('reference_asset_id'))):
        fail(409,'model_lab_production_source_changed','The approved reference no longer matches this pair.')
    return refs


def _source_lineage(payload):
    """Only accepted asset metadata; native paths and uploaded fields are absent."""
    refs=payload.get('conditioning_refs');duration=5
    if 'private_video_preview_scope'in payload:
        from services.workers.media.native import private_ltx_profile as native
        scope=native.preview_scope(payload['private_video_preview_scope'],
            prompt_digest=hashlib.sha256(payload['input']['prompt'].encode()).hexdigest(),
            duration_seconds=payload['parameters']['duration_seconds'])
        native.parameters(payload['input']['prompt'],payload['parameters'],preview=scope)
        duration=scope['duration_seconds']
    if (type(refs)is not dict or set(refs)-{'reference','duration_ms','master_offset_ms'}
        or type(refs.get('duration_ms'))is not int or refs['duration_ms']!=duration*1000
        or type(refs.get('master_offset_ms'))is not int or refs['master_offset_ms']!=0):
        raise ValueError('PRODUCTION_SOURCE_LINEAGE')
    source=refs.get('reference');items=[]
    if source is not None:
        fields={'asset_id','workspace_id','project_id','sha256','mime_type','size_bytes','expires_at'}
        if (type(source)is not dict or set(source)!=fields
            or source['workspace_id']!=payload['workspace_id']or source['project_id']!=payload['project_id']
            or type(source['asset_id'])is not str or not ID.fullmatch(source['asset_id'])
            or not SHA.fullmatch(str(source['sha256']))or source['mime_type']not in {'image/png','image/jpeg'}
            or type(source['size_bytes'])is not int or not 0<source['size_bytes']<=spec.MAX_SOURCE_BYTES
            or type(source['expires_at'])is not str):
            raise ValueError('PRODUCTION_SOURCE_LINEAGE')
        items=[{'role':'reference',**{k:source[k]for k in ('asset_id','workspace_id','project_id','sha256','mime_type','size_bytes')}}]
    return {'conditioning_refs':deepcopy(refs),'source_assets':items,'original_sources_unchanged':True}


def canonical_metadata(job,metadata):
    """Attach server-bound lineage after native signature verification."""
    lineage=_source_lineage(job['payload'])
    for name,value in lineage.items():
        if name in metadata and metadata[name]!=value:raise ValueError('PRODUCTION_SOURCE_LINEAGE_CHANGED')
    return {**metadata,**lineage}


def _retained_sources_live(conn,job,pair):
    """Historical delivery follows original source rights, never new admission."""
    from . import assets
    lineage=_source_lineage(job['payload']);ref=lineage['conditioning_refs'].get('reference')
    if (ref is None)!=(pair.get('reference_asset_id')is None):raise ValueError('PRODUCTION_RETAINED_SOURCE')
    if ref is None:return lineage
    if ref['asset_id']!=pair['reference_asset_id']or ref['sha256']!=pair.get('reference_digest'):raise ValueError('PRODUCTION_RETAINED_SOURCE')
    source=assets.get_asset(conn,job['workspace_id'],ref['asset_id'])
    if (source['status']!='ready'or source['workspace_id']!=ref['workspace_id']or source['project_id']!=ref['project_id']
        or source['mime_type']!=ref['mime_type']or source['checksum']!=ref['sha256']or source['size_bytes']!=ref['size_bytes']
        or source['expires_at'].isoformat()!=ref['expires_at']):
        raise ValueError('PRODUCTION_RETAINED_SOURCE_CHANGED')
    # The normal encrypted/local store verifies the bounded original bytes.
    with assets.plaintext(source)as path:
        if path.stat().st_size!=ref['size_bytes']:raise ValueError('PRODUCTION_RETAINED_SOURCE_CHANGED')
    return lineage


def _parent_readonly(conn, payload, *, allow_cancel=False):
    """Read-only fence; never acquire parent locks after a canonical child lock."""
    ctx = _context(payload)
    row = conn.execute("""SELECT e.*,p.expires_at AS child_stepup_expiry
      FROM model_lab_experiments e JOIN users u ON u.id=e.operator_id
      JOIN sessions s ON s.token_hash=e.session_hash AND s.user_id=u.id
      JOIN session_stepups p ON p.token_hash=s.token_hash
      JOIN memberships m ON m.workspace_id=e.workspace_id AND m.user_id=u.id
      WHERE e.id=%s AND e.lease_token IS NOT NULL AND e.lease_until>clock_timestamp()
      AND e.status IN ('running','cancel_requested') AND u.is_staff=true AND u.deleted_at IS NULL
      AND s.revoked_at IS NULL AND (s.expires_at>clock_timestamp() OR e.config ? 'engineering_comparison' OR e.config ? 'engineering_qualification')
      AND m.role IN ('owner','admin','editor')""",(ctx['experiment_id'],)).fetchone()
    from . import model_lab as lab, model_lab_production as production
    if (not row or row['cleanup_only'] or (not allow_cancel and (row['cancel_requested'] or row['status'] != 'running'))
        or row['config_sha256'] != ctx['config_sha256'] or row['workspace_id'] != payload.get('workspace_id')
        or digest(row['config']) != row['config_sha256']
        or not lab.execution_delegation_valid(conn,row,row['child_stepup_expiry'],max_seconds=7200)
        or not production.authority_readonly(conn,row)):
        fail(409,'model_lab_production_parent_changed','The private evaluation parent is unavailable or superseded.')
    owners=conn.execute("SELECT u.id FROM memberships m JOIN users u ON u.id=m.user_id WHERE m.workspace_id=%s AND m.role='owner' AND u.deleted_at IS NULL ORDER BY u.id",(row['workspace_id'],)).fetchall()
    if (len(owners)!=1 or owners[0]['id']!=row['owner_id']
        or conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='account' AND subject_id=%s",(row['owner_id'],)).fetchone()):
        fail(409,'model_lab_production_parent_changed','The experiment owner or source rights changed.')
    pair = _pair(conn,row)
    if ctx['variant']not in expected_variants(pair)or any(ctx[k] != pair[k] for k in ('campaign_id','head_epoch','pair_digest')):
        fail(409,'model_lab_production_binding','The private child does not match the approved pair.')
    if _context_device(ctx)!=_device(pair):fail(409,'model_lab_production_binding','The private child device differs from its approved runtime.')
    return row, pair


def validate_accepted(conn, payload):
    from .operations import assert_route
    assert_route(conn,payload,accepted=True)
    row,pair = _parent_readonly(conn,payload)
    ctx = _context(payload); cap = _cap(row,pair,ctx['variant'])
    expected = {k:cap[k] for k in ('capability_id','mode','route','model_id','release_id','checkpoint_digest',
        'runtime_image_digest','adapter_digest','conditioning_adapter_digest','resource_pool_id','environment_profile','limits','conditioning')}
    if (any(type(payload.get(k)) is not type(v) or payload[k] != v for k,v in expected.items())
        or payload.get('project_id') != row['config']['project_id'] or payload.get('input') != _inputs(pair)
        or payload.get('parameters') != _parameters(pair) or payload.get('max_credits') != spec.PRICE_CREDITS
        or payload.get('conditioning_refs') != _sources(conn,row,pair,cap)):
        fail(409,'model_lab_production_binding','The immutable media quote differs from its approved pair.')
    if row['config'].get('campaign_safety'):
        from .model_lab_campaign_safety import approved_input
        approved_input(conn,row,{'project_id':payload['project_id'],'capability_id':payload['capability_id'],
            'input':payload['input'],'parameters':payload['parameters'],'consent':payload['consent']},cap)
    if payload.get('scoped_safety_case_intent_id')!=pair.get('safety_scope',{}).get('case_intent_id'):
        fail(409,'model_lab_production_binding','The protected safety case scope changed.')
    action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(ctx['native_action_id'],)).fetchone()
    if (not action or action['experiment_id']!=row['id'] or action['workspace_id']!=row['workspace_id']
        or action['attempt_id']!=ctx['native_attempt_id'] or action['device']!=_device(pair)):
        fail(409,'model_lab_production_binding','The private media intent is unavailable.')
    return cap


def child_live(conn, job_id, payload):
    try:
        from .operations import assert_route
        assert_route(conn,payload,accepted=True)
        parent,_=_parent_readonly(conn,payload)
        stored=conn.execute('SELECT payload,workspace_id,user_id FROM jobs WHERE id=%s',(job_id,)).fetchone()
        return bool(stored and stored['payload']==payload and stored['workspace_id']==payload['workspace_id'] and stored['user_id']==parent['operator_id'])
    except (HTTPException,ValueError,OSError,KeyError,TypeError):return False


def _children(conn,row):
    return conn.execute("SELECT * FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'=%s AND payload->'model_lab_production_context'->>'experiment_id'=%s ORDER BY created_at,id",
                        (row['workspace_id'],PURPOSE,row['id'])).fetchall()


def create_children(conn,row):
    from . import model_lab as lab, capacity, billing, safety, operations
    row=lab.authority(conn,row); pair=_pair(conn,row)
    lab.require_perceived_plan(conn,row)
    from .model_lab_phase_timing import before_media_admission
    before_media_admission(row,conn=conn)
    previous=_children(conn,row)
    if previous:
        variants=[_context(j['payload'])['variant']for j in previous]
        if len(previous)>len(expected_variants(pair))or len(set(variants))!=len(variants)or expected_variants(pair)[0]not in variants:
            fail(409,'model_lab_production_children_conflict','Observe the original immutable media admissions.')
        if set(variants)==set(expected_variants(pair)):return public_children(conn,row)
        baseline=previous[0]
        if baseline['state']!='completed':return public_children(conn,row)
        validate_result(conn,baseline,baseline['result'])
        next_variant='candidate'
    else:next_variant=expected_variants(pair)[0]
    used=conn.execute('SELECT coalesce(sum(credits),0)n FROM model_lab_agent_calls WHERE experiment_id=%s',(row['id'],)).fetchone()['n']
    if used+estimated_pair_credits(pair)>row['config']['parameters']['max_credits']:
        fail(402,'model_lab_production_budget','The paired media admissions exceed the experiment credit ceiling.')
    capacity.lock(conn)
    workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(row['workspace_id'],)).fetchone()
    conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT(id)DO NOTHING',
                 (row['config']['project_id'],row['workspace_id'],'Private paired model evaluation'))
    jobs.project(conn,row['workspace_id'],row['config']['project_id'])
    for variant in [next_variant]:
        action_id=uid('lprod_native');attempt_id=uid('lprod_attempt')
        conn.execute('INSERT INTO model_lab_native_actions(action_id,experiment_id,attempt_id,workspace_id,device,lease_token)VALUES(%s,%s,%s,%s,%s,%s)',
            (action_id,row['id'],attempt_id,row['workspace_id'],_device(pair),row['lease_token']))
        ctx={'experiment_id':row['id'],'config_sha256':row['config_sha256'],'campaign_id':pair['campaign_id'],
            'head_epoch':pair['head_epoch'],'pair_digest':pair['pair_digest'],'variant':variant,
            'native_action_id':action_id,'native_attempt_id':attempt_id,
            'parent_lease_token':row['lease_token'],'parent_worker_id':row['worker_id']}
        if 'physical_device'in pair['runtime']:ctx['physical_device']=_device(pair)
        cap=_cap(row,pair,variant);inputs=_inputs(pair)
        body={'project_id':row['config']['project_id'],'capability_id':'video-ltx25','input':inputs,'parameters':_parameters(pair),'consent':None}
        operations.assert_route(conn,cap)
        if row['config'].get('campaign_safety'):
            from .model_lab_campaign_safety import approved_input
            decision=approved_input(conn,row,body,cap)
        else:decision=safety.check_input(conn,row['workspace_id'],body,cap)
        if decision.status!='allow':raise jobs.SafetyInputDenied(decision)
        credits=billing.credits(conn,workspace['id'],workspace['plan'])
        funding='allowance' if credits['allowance_credits']>=spec.PRICE_CREDITS else 'mixed' if credits['allowance_credits'] else 'paid'
        quote_id=uid('quote');payload={'id':quote_id,'workspace_id':workspace['id'],'project_id':body['project_id'],
            **{k:v for k,v in cap.items() if k not in {'id','price_credits','retention_days'}},
            'capability_id':'video-ltx25','price_version':config.PRICE_VERSION,'max_credits':spec.PRICE_CREDITS,
            'funding_source':funding,'expires_at':(now()+timedelta(minutes=5)).isoformat(),'created_at':now().isoformat(),
            'input':inputs,'parameters':_parameters(pair),'consent':None,'input_digest':digest(body),'region':'us',
            'retention_days':jobs._retention_days(workspace,cap),'cancel_terms':'Incomplete media releases the hold.',
            'partial_terms':'No partial private evaluation output is publishable.','routing':{'selection':'explicit'},
            'internal_purpose':PURPOSE,'model_lab_production_context':ctx,'conditioning_refs':_sources(conn,row,pair,cap)}
        if 'preview_scope'in pair:payload['private_video_preview_scope']=deepcopy(pair['preview_scope'])
        if row['config'].get('campaign_safety'):payload['scoped_safety_case_intent_id']=row['config']['campaign_safety']['case_intent_id']
        if 'budget_calibration_scope_digest'in pair:
            scope=pair['budget_calibration_scope_digest']
            if type(scope)is not str or not SHA.fullmatch(scope):raise ValueError('PRODUCTION_CALIBRATION_SCOPE')
            payload['model_lab_campaign_budget_scope_digest']=scope
        conn.execute('INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at)VALUES(%s,%s,%s,%s,%s,%s)',
            (quote_id,workspace['id'],row['operator_id'],body['project_id'],jsonb(payload),payload['expires_at']))
        jobs.admit(conn,workspace,{'user_id':row['operator_id']},quote_id,'model-lab-production:'+row['id']+':'+variant)
    audit(conn,row['workspace_id'],row['operator_id'],'model_lab.production_children_admitted',row['id'],{'pair_digest':pair['pair_digest'],'variant':next_variant})
    return public_children(conn,row)


def public_children(conn,row):
    if row.get('operation')!='production_evaluation':
        return {'jobs':{},'engineering_completed':False,'quality_qualified':False,'release_qualified':False}
    items={}
    for job in _children(conn,row):
        variant=job['payload'].get('model_lab_production_context',{}).get('variant')
        if variant not in VARIANTS:continue
        assets=(job.get('result')or{}).get('assets',[])
        item={k:job[k]for k in ('id','state','charge_state','charged_credits','released_credits')}
        if job['state']=='completed' and len(assets)==1:
            manifest=assets[0]
            item.update(asset_id=manifest['asset_id'],output_sha256=manifest['sha256'])
            timeline_receipt=manifest.get('timeline_conditioning', {}).get('receipt', {})
            if timeline_receipt.get('completed') is True:
                item['timeline_windows_applied']=len(timeline_receipt['windows'])
        items[variant]=item
    expected=expected_variants(_pair(conn,row))
    return {'jobs':items,'engineering_completed':set(items)==set(expected)and all(j['state']=='completed'for j in items.values()),
            'quality_qualified':False,'release_qualified':False}


def observe(conn,row):
    from . import model_lab as lab
    lab.authority(conn,row,allow_cancel=True)
    if row['config'].get('campaign_safety'):
        from .model_lab_campaign_safety import observe_parent
        return observe_parent(conn,row)
    result=public_children(conn,row);states=[v['state']for v in result['jobs'].values()]
    for child in _children(conn,row):
        if child['state']=='completed':validate_result(conn,child,child['result'])
    state='completed' if result['engineering_completed'] else 'failed' if any(s in {'failed','partial'}for s in states) else 'cancelled' if states and all(s=='cancelled'for s in states) else 'pending'
    pair = _pair(conn, row)
    variants = expected_variants(pair)
    timeline = pair.get('settings', {}).get('timeline')
    timeline_proof = {}
    if timeline is not None:
        from services.workers.media.native.ltx_timeline import window_prompts
        windows = len(window_prompts(timeline))
        timeline_proof['timeline_applied'] = result['engineering_completed'] and all(
            child.get('timeline_windows_applied') == windows for child in result['jobs'].values())
    return {**result,'state':state,'evidence':{'canonical_job_ids':{v:j['id']for v,j in result['jobs'].items()},
        'variant_assets':{v:{k:j[k]for k in ('asset_id','output_sha256')if k in j}for v,j in result['jobs'].items()},
        'paired_native_completed':result['engineering_completed']and len(variants)==2,
        'baseline_control_completed':result['engineering_completed']and len(variants)==1,
        'quality_qualified':False,'release_qualified':False,**timeline_proof}}


def cancel(conn,row):
    from . import model_lab as lab
    if row.get('cleanup_only'):lab.cleanup_authority(conn,row)
    else:lab.authority(conn,row,allow_cancel=True)
    return cancel_for_experiment(conn,row['id'])


def cancel_for_experiment(conn,experiment_id):
    """Private cancellation hook; never grants admission or native authority."""
    row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(experiment_id,)).fetchone()
    if not row:return {'jobs':{},'engineering_completed':False,'quality_qualified':False,'release_qualified':False}
    for job in _children(conn,row):
        if job['state']in config.TERMINAL:continue
        conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
        if job['state']=='queued':jobs.terminal(conn,row['workspace_id'],job['id'],'cancelled')
    return public_children(conn,row)


def cleanup_children(conn,row):
    """Cancel original jobs; never replace/replay an uncertain native attempt."""
    cancel(conn,row)
    for job in _children(conn,row):
        ctx=_context(job['payload'])
        if job['state']in config.TERMINAL and not conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone():
            conn.execute("UPDATE model_lab_native_actions SET execution_state='done',evidence=evidence||%s WHERE action_id=%s AND execution_state='planned'",
                         (jsonb({'never_dispatched':True}),ctx['native_action_id']))
    unresolved=conn.execute("SELECT action_id,execution_state FROM model_lab_native_actions WHERE experiment_id=%s AND execution_state<>'done'ORDER BY action_id",(row['id'],)).fetchall()
    result=public_children(conn,row)
    return {**result,'done':not unresolved and all(j['state']in config.TERMINAL for j in result['jobs'].values()),
            'unresolved_native_actions':[dict(item)for item in unresolved]}


def guard(job):
    from .worker import _owns, LeaseLost
    with transaction()as conn:
        if not job.get('_lease_token') or not _owns(conn,job):raise LeaseLost('The canonical production worker lease changed')
        current=jobs.internal_job(conn,job['workspace_id'],job['id'])
        if current['state']in config.TERMINAL or current['cancel_requested']:raise InterruptedError('Private production media cancelled')
        if current['payload']!=job['payload']:raise ValueError('PRODUCTION_ACCEPTED_INPUT_CHANGED')
        validate_accepted(conn,current['payload'])
    return True


def native_context(job):
    guard(job)
    with transaction()as conn:
        row,pair=_parent_readonly(conn,job['payload'])
        return {'context':{**deepcopy(_context(job['payload'])),'canonical_job_id':job['id']},
                'pair':deepcopy(pair),'pins':deepcopy(pair['runtime'])}


@contextmanager
def local_sources(job):
    guard(job)
    from . import assets
    from services.workers.media.native.conditioned import LocalAsset
    refs=job['payload']['conditioning_refs']
    if 'reference' not in refs:
        yield {};return
    ref=refs['reference']
    with transaction()as conn:
        row=conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s',(ref['asset_id'],job['workspace_id'])).fetchone()
    with assets.plaintext(row)as path:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=ref['sha256']:raise ValueError('PRODUCTION_REFERENCE_CHANGED')
        yield {'reference':LocalAsset(row['id'],row['workspace_id'],path,row['mime_type'],row['checksum'])}


def native_state(job,state,evidence=None):
    """Canonical-worker fenced native lifecycle; cleanup never grants generation."""
    if state not in {'preparing','running','uncertain','restoring','done'}:raise ValueError('PRODUCTION_NATIVE_STATE')
    from .worker import _owns,LeaseLost
    from . import capacity
    ctx=_context(job['payload'])
    selected_device=_context_device(ctx)
    with transaction()as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
        current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
        if not job.get('_lease_token')or not _owns(conn,job):raise LeaseLost('Native production lifecycle worker lease changed')
        if current['payload']!=job['payload']:raise ValueError('PRODUCTION_ACCEPTED_INPUT_CHANGED')
        capacity.lock(conn)
        if state in {'preparing','running'}:
            if current['cancel_requested']or current['state']in config.TERMINAL:raise InterruptedError('Private production cancelled')
            validate_accepted(conn,current['payload'])
            if conn.execute("SELECT 1 FROM model_lab_native_actions WHERE device=%s AND action_id<>%s AND execution_state IN('preparing','running','uncertain','restoring')LIMIT 1",(selected_device,ctx['native_action_id'])).fetchone() or conn.execute("SELECT 1 FROM native_training_actions WHERE device=%s AND execution_state IN('preparing','running','uncertain')LIMIT 1",(selected_device,)).fetchone():
                fail(409,'model_lab_production_busy','Another native action owns the selected physical GPU.')
            from services.workers.gpu_policy import physical_device
            for accepted in conn.execute("SELECT id,payload,state FROM jobs WHERE state NOT IN('completed','partial','failed','cancelled')AND id<>%s",(job['id'],)).fetchall():
                try:device=physical_device(accepted['payload'])
                except ValueError:device=selected_device
                if device==selected_device:
                    fail(409,'model_lab_production_busy','An unrelated admitted workload owns the selected physical GPU.')
        action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s FOR UPDATE',(ctx['native_action_id'],)).fetchone()
        if not action or action['experiment_id']!=ctx['experiment_id']or action['attempt_id']!=ctx['native_attempt_id']or action['workspace_id']!=job['workspace_id']or action['device']!=selected_device:raise ValueError('PRODUCTION_NATIVE_INTENT')
        allowed={'planned':{'preparing','done','uncertain'},'preparing':{'running','uncertain','restoring'},
                 'running':{'uncertain','restoring'},'uncertain':{'uncertain','restoring'},'restoring':{'restoring','uncertain','done'},'done':{'done'}}
        if state not in allowed[action['execution_state']]:raise ValueError('PRODUCTION_NATIVE_TRANSITION')
        if type(evidence or{})is not dict or len(str(evidence or{}))>16000:raise ValueError('PRODUCTION_NATIVE_EVIDENCE')
        conn.execute('UPDATE model_lab_native_actions SET execution_state=%s,evidence=evidence||%s,updated_at=now()WHERE action_id=%s',
                     (state,jsonb(evidence or{}),action['action_id']))
    return True


def validate_switch_scope(conn,active_job_id,training_action_id):
    """Controller's exact own-job exception; no sibling/seat exemptions."""
    job=conn.execute('SELECT * FROM jobs WHERE id=%s',(active_job_id,)).fetchone()
    if not job or not selected(job['payload'])or job['state']not in {'processing','validating'}or job['cancel_requested']:
        raise ValueError('PRODUCTION_SWITCH_SCOPE')
    ctx=_context(job['payload'])
    if training_action_id!=ctx['native_action_id']:raise ValueError('PRODUCTION_SWITCH_ACTION')
    validate_accepted(conn,job['payload'])
    action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(training_action_id,)).fetchone()
    attempt=conn.execute('SELECT lease_token FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()
    lease=conn.execute('SELECT lease_token FROM outbox WHERE job_id=%s AND done=false AND lease_until>clock_timestamp()',(job['id'],)).fetchone()
    if (not action or action['execution_state']not in {'preparing','running'}
        or action['experiment_id']!=ctx['experiment_id']or action['attempt_id']!=ctx['native_attempt_id']
        or not attempt or not lease or attempt['lease_token']!=lease['lease_token']):
        raise ValueError('PRODUCTION_SWITCH_LEASE')
    return True


def validate_cleanup_scope(conn,active_job_id,training_action_id):
    """Only status/drain/restoration of this recorded attempt after revocation."""
    job=conn.execute('SELECT * FROM jobs WHERE id=%s',(active_job_id,)).fetchone()
    if not job or not selected(job['payload'])or job['state']in config.TERMINAL:raise ValueError('PRODUCTION_CLEANUP_SCOPE')
    ctx=_context(job['payload'])
    action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(training_action_id,)).fetchone()
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(ctx['experiment_id'],job['workspace_id'])).fetchone()
    if (training_action_id!=ctx['native_action_id']or not action or action['execution_state']not in {'planned','preparing','running','uncertain','restoring'}
        or action['experiment_id']!=ctx['experiment_id']or action['attempt_id']!=ctx['native_attempt_id']or action['device']!=_context_device(ctx)
        or not parent or parent.get('operation')!='production_evaluation'or parent['config_sha256']!=ctx['config_sha256']or digest(parent['config'])!=parent['config_sha256']
        or not conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s AND workspace_id=%s',(job['id'],job['workspace_id'])).fetchone()
        or not conn.execute('SELECT 1 FROM outbox WHERE job_id=%s AND done=false AND lease_token IS NOT NULL AND lease_until>clock_timestamp()',(job['id'],)).fetchone()):
        raise ValueError('PRODUCTION_CLEANUP_SCOPE')
    return True


def validate_publication(conn,job,metadata):
    payload=job['payload'];validate_accepted(conn,payload)
    ctx=_context(payload);row,pair=_parent_readonly(conn,payload)
    expected={'canonical_job_id':job['id'],'pair_digest':pair['pair_digest'],'variant':ctx['variant'],'settings_digest':pair['settings_digest'],
        'prompt_digest':pair['prompt_digest'],'reference_digest':pair.get('reference_digest'),
        'adapter_sha256':pair['adapter_sha256']if ctx['variant']=='candidate'else None,
        'runtime_image_digest':pair['runtime']['runtime_image_digest'],
        'executor_digest':pair['runtime']['executor_digest'],'prior_profile_restored':True,
        'native_execution_verified':True,'native_process_drained':True,'synthetic':False,
        'duration_ms':pair['parameters']['duration_seconds']*1000,'frame_count':pair['parameters']['duration_seconds']*24,'frame_rate':24,'codec':'h264+aac',
        **spec.geometry('video-ltx25',pair['parameters']),**_source_lineage(payload),**_device_metadata(pair)}
    if (any(type(metadata.get(k))is not type(v)or metadata[k]!=v for k,v in expected.items())
        or metadata.get('decode_sandbox',{}).get('full_decode')is not True
        or metadata.get('command_digest')!=pair['command_digests'][ctx['variant']]
        or type(metadata.get('size_bytes'))is not int or not 1024<=metadata['size_bytes']<=payload['limits']['max_output_bytes']
        or not SHA.fullmatch(str(metadata.get('sha256')))):
        fail(409,'model_lab_production_output_invalid','The native paired video lacks its exact execution and decoded MP4 proof.')
    try:
        _validate_timeline_output(pair, metadata)
    except (ValueError, TypeError, KeyError):
        fail(409,'model_lab_production_output_invalid','The native video lacks its accepted timeline execution proof.')
    action=conn.execute('SELECT execution_state,evidence FROM model_lab_native_actions WHERE action_id=%s',(ctx['native_action_id'],)).fetchone()
    if (not action or action['execution_state']!='done' or action['evidence'].get('native_process_drained')is not True
        or action['evidence'].get('prior_profile_restored')is not True
        or action['evidence'].get('output_sha256')!=metadata['sha256']
        or not SHA.fullmatch(str(action['evidence'].get('native_receipt_sha256')))
        or metadata.get('native_receipt_sha256')!=action['evidence']['native_receipt_sha256']):
        fail(409,'model_lab_production_output_invalid','The native action has not restored and verified the original profile.')
    return metadata


def _validate_timeline_output(pair, metadata):
    from services.workers.media.native import private_ltx_profile as native
    timeline = pair.get('settings', {}).get('timeline')
    prompts = None
    if timeline is not None:
        from services.workers.media.native.ltx_timeline import window_prompts
        prompts = window_prompts(timeline)
    native.timeline_evidence(metadata, pair.get('preview_scope'),
                             prompts=prompts)


def validate_file(job,path,metadata):
    """Re-decode actual returned bytes before any object-store publication."""
    from pathlib import Path
    from services.workers.media.native.story_video_runtime import validate_output
    path=Path(path)
    if not path.is_file()or path.is_symlink():raise ValueError('PRODUCTION_MP4_FILE')
    payload=job['payload'];duration=payload['parameters'].get('duration_seconds')
    if 'private_video_preview_scope'in payload:
        from services.workers.media.native import private_ltx_profile as native
        native.preview_scope(payload['private_video_preview_scope'],
            prompt_digest=hashlib.sha256(payload['input']['prompt'].encode()).hexdigest(),duration_seconds=duration)
        native.parameters(payload['input']['prompt'],payload['parameters'],preview=payload['private_video_preview_scope'])
    elif type(duration)is not int or duration!=5:
        raise ValueError('PRODUCTION_MP4_UNBOUND_DURATION')
    decoded=validate_output(path,'video-ltx25',job['payload']['parameters'],has_master=False)
    if (decoded.get('sha256')!=metadata.get('sha256') or decoded.get('size_bytes')!=metadata.get('size_bytes')
        or decoded.get('codec')!='h264+aac' or decoded.get('frame_count')!=job['payload']['parameters']['duration_seconds']*24
        or decoded.get('decode_sandbox',{}).get('full_decode')is not True):
        raise ValueError('PRODUCTION_MP4_BYTES_CHANGED')
    return decoded


def validate_result(conn,job,result):
    if type(result)is not dict or type(result.get('assets'))is not list or len(result['assets'])!=1:
        fail(409,'model_lab_production_output_invalid','A complete paired native MP4 is required before settlement.')
    manifest=result['assets'][0]
    validate_publication(conn,job,manifest)
    asset=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s AND status='ready'AND expires_at>clock_timestamp()",
        (manifest.get('asset_id'),job['workspace_id'],job['project_id'])).fetchone()
    if (not asset or asset['checksum']!=manifest['sha256']or asset['size_bytes']!=manifest['size_bytes']
        or asset['mime_type']!='video/mp4'or asset['metadata'].get('manifest')!=manifest):
        fail(409,'model_lab_production_output_invalid','The complete native MP4 must be retained as this canonical job artifact.')
    return manifest


def recovery_claimable(conn,job,outbox):
    """Grant cleanup a child lease through its own unresolved device fence only."""
    if not selected(job['payload']):return False
    try:ctx=_context(job['payload'])
    except HTTPException:return False
    if (not conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s AND workspace_id=%s',(job['id'],job['workspace_id'])).fetchone()
        or not conn.execute("SELECT 1 FROM job_capacity WHERE job_id=%s AND pool_id=%s",(job['id'],'gpu-image'if _context_device(ctx)==0 else'gpu-media')).fetchone()):return False
    action=conn.execute("SELECT * FROM model_lab_native_actions WHERE action_id=%s AND execution_state IN('planned','preparing','running','uncertain','restoring')",(ctx['native_action_id'],)).fetchone()
    if not action or action['experiment_id']!=ctx['experiment_id']or action['attempt_id']!=ctx['native_attempt_id']or action['workspace_id']!=job['workspace_id']or action['device']!=_context_device(ctx):return False
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(ctx['experiment_id'],job['workspace_id'])).fetchone()
    if not parent or parent.get('operation')!='production_evaluation'or parent['config_sha256']!=ctx['config_sha256']or digest(parent['config'])!=parent['config_sha256']:return False
    from . import capacity
    capacity.lock(conn)
    from services.workers.gpu_policy import physical_device
    for other in conn.execute("SELECT j.payload FROM jobs j JOIN outbox o ON o.job_id=j.id WHERE j.id<>%s AND o.done=false AND o.lease_until>clock_timestamp()AND j.state NOT IN('completed','partial','failed','cancelled')",(job['id'],)).fetchall():
        try:
            if physical_device(other['payload'])==_context_device(ctx):return False
        except ValueError:return False
    return True


def native_unresolved(conn,job):
    if not selected(job['payload']):return False
    ctx=_context(job['payload'])
    return bool(conn.execute("SELECT 1 FROM model_lab_native_actions a WHERE a.action_id=%s AND a.experiment_id=%s AND(a.execution_state IN('preparing','running','uncertain','restoring')OR(a.execution_state='planned'AND EXISTS(SELECT 1 FROM inference_attempts i WHERE i.job_id=%s AND i.workspace_id=a.workspace_id)))",(ctx['native_action_id'],ctx['experiment_id'],job['id'])).fetchone())


def defer_recovery(conn,job):
    from .worker import _owns
    if not _owns(conn,job):return
    current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
    if current['state']in config.TERMINAL:return
    conn.execute("UPDATE jobs SET reconciling=true,error=%s WHERE id=%s",(jsonb({'code':'private_native_reconciling','message':'The original private native attempt requires status recovery. No replacement generation was submitted.'}),job['id']))
    from .execution_accounting import close
    # The accounting enum's existing deferred external-operation reason closes
    # a logical lease without claiming completion, drain or new inference.
    close(conn,job['id'],'provider_deferred',expected_token=job['_lease_token'])
    conn.execute("UPDATE outbox SET lease_token=NULL,lease_until=clock_timestamp()+interval '5 seconds'WHERE job_id=%s",(job['id'],))


def canonical_child_receipt(conn,job_id,workspace_id):
    """Trusted retained DB receipt for the operator's paired-proof validator."""
    job=jobs.internal_job(conn,workspace_id,job_id)
    ctx=_context(job['payload'])
    parent=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',(ctx['experiment_id'],workspace_id)).fetchone()
    if (not parent or parent.get('operation')!='production_evaluation'or digest(parent['config'])!=ctx['config_sha256']
        or parent['config_sha256']!=ctx['config_sha256']or job['state']!='completed'):
        raise ValueError('PRODUCTION_CANONICAL_RECEIPT')
    pair=_pair(conn,parent);artifacts=(job['result']or{}).get('assets',[])
    lineage=_retained_sources_live(conn,job,pair)
    if len(artifacts)!=1:raise ValueError('PRODUCTION_CANONICAL_RECEIPT')
    manifest=artifacts[0]
    _validate_timeline_output(pair, manifest)
    asset=conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND status='ready'AND expires_at>clock_timestamp()",(manifest.get('asset_id'),workspace_id)).fetchone()
    attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s',(job_id,)).fetchone()
    action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(ctx['native_action_id'],)).fetchone()
    expected={'pair_digest':pair['pair_digest'],'variant':ctx['variant'],'settings_digest':pair['settings_digest'],
        'prompt_digest':pair['prompt_digest'],'reference_digest':pair.get('reference_digest'),
        'adapter_sha256':pair['adapter_sha256']if ctx['variant']=='candidate'else None,
        'runtime_image_digest':pair['runtime']['runtime_image_digest'],'executor_digest':pair['runtime']['executor_digest'],
        'command_digest':pair['command_digests'][ctx['variant']],'canonical_job_id':job_id,
        'native_execution_verified':True,'native_process_drained':True,'prior_profile_restored':True,**lineage,**_device_metadata(pair)}
    if (any(type(manifest.get(k))is not type(v)or manifest[k]!=v for k,v in expected.items())
        or not asset or asset['checksum']!=manifest['sha256']or asset['metadata'].get('manifest')!=manifest
        or not attempt or not action or action['execution_state']!='done'
        or action['evidence'].get('native_process_drained')is not True or action['evidence'].get('prior_profile_restored')is not True
        or action['evidence'].get('output_sha256')!=manifest['sha256']or action['evidence'].get('native_receipt_sha256')!=manifest.get('native_receipt_sha256')):
        raise ValueError('PRODUCTION_CANONICAL_RECEIPT')
    return {'id':job_id,'workspace_id':workspace_id,'state':job['state'],'internal_purpose':PURPOSE,
        **expected,'request_id':ctx['native_attempt_id'],'request_body_digest':job['payload']['input_digest'],
        'experiment_id':parent['id'],'experiment_config_sha256':parent['config_sha256'],
        'parent_request_id':parent['request_id'],'parent_request_body_digest':parent['config'].get('request',{}).get('request_body_digest'),
        'native_action_id':ctx['native_action_id'],'native_attempt_id':ctx['native_attempt_id'],
        'native_worker_lease':attempt['lease_token'],'command_schema_version':pair.get('command_schema_version'),
        'source_digest':pair['runtime']['source_digest'],'binding_source_digest':manifest.get('binding_source_digest'),
        'native_receipt_sha256':manifest['native_receipt_sha256'],'custody_receipt_sha256':manifest.get('custody_receipt_sha256'),
        'output_sha256':manifest['sha256'],'output_size_bytes':manifest['size_bytes'],'asset_id':manifest['asset_id']}
