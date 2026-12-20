"""Canonical post-training approval and private paired inference schedule.

A scientific receipt is verified as its own schema, never converted to a probe.
No browser supplies a path, approval, prompt, completion flag or runtime here.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
from pathlib import Path
import secrets
import shutil

from services.api import model_lab as lab, model_lab_campaigns as campaigns
from services.api import model_lab_production as api, model_lab_curriculum as core
from services.api.db import digest,jsonb,now,uid,transaction
from . import production, campaign_native


def require(value,code):
    if not value:raise ValueError(code)



ADAPTER_COPY_RESERVATION=517*1024**2
REFERENCE_RESERVATION=33*1024**2


def _committed_storage(run,scope,amount,detail):
    # A different connection cannot see an uncommitted reservation inserted by
    # the caller. This check has no effect on the running authority/lease.
    with transaction()as receipt_conn:
        record=receipt_conn.execute('SELECT * FROM model_lab_campaign_storage_reservations WHERE run_id=%s AND scope=%s',
            (run['id'],scope)).fetchone()
        require(record and record['bytes']==amount and record['detail']==detail
            and record['detail_sha256']==digest(detail),'CAMPAIGN_STORAGE_COMMIT_REQUIRED')
    return record


def prepare_storage(run,attempt,sample_id,seed):
    """Commit every bounded write reservation before creating a pair."""
    with transaction()as conn:
        campaigns.authority(conn,run)
        require((sample_id,seed)in _schedule(attempt),'CAMPAIGN_PAIR_NOT_FROZEN')
        source_attempt=attempt;native=attempt['config'].get('native_config')
        if run['config'].get('operation')=='final_heldout':
            from services.api.model_lab_campaign_final import source_training
            _,source_attempt=source_training(conn,run);native=source_attempt['config']['native_config']
        base_control=attempt['comparison_id'].startswith('B-')
        if not base_control:
            campaigns.reserve_storage(conn,run,'adapter:'+source_attempt['id'],ADAPTER_COPY_RESERVATION,
                {'kind':'private-adapter-copy-upper-bound','source_attempt_id':source_attempt['id'],'source_config_sha256':source_attempt['config_sha256']})
        pair_id='campaign_pair_'+digest({'attempt':attempt['id'],'sample':sample_id,'seed':seed})[:32]
        scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':run['id'],'attempt_id':attempt['id'],
            'campaign_pair_id':pair_id,'comparison_id':attempt['comparison_id'],'sample_id':sample_id,
            'seed':seed,'matrix_digest':run['config']['matrix_digest'],'control_kind':'base-only'if base_control else'adapter-pair'}
        campaigns.reserve_storage(conn,run,'pair:'+pair_id,4*run['config']['pair_budget']['max_storage_bytes']+2*1024**2,
            {'kind':'native-retained-and-delivered-media','sample_id':sample_id,'seed':seed,'scope_digest':digest(scope),
                'copies_upper_bound':4,'pair_output_ceiling':run['config']['pair_budget']['max_storage_bytes']})
        if base_control:
            from ml.ltx_lab import campaign
            conditioning=next(v for v in campaign.matrix()['baseline_controls']if v['id']==attempt['comparison_id'])['conditioning']
        else:conditioning=native['recipe']['conditioning']
        if conditioning=='first_frame':
            sample=_sample(conn,run,sample_id);checksum=sample['provenance']['reference_sha256']
            ident='campaign_ref_'+digest({'campaign':run['campaign_id'],'head':run['head_epoch'],'sample':sample_id,'sha256':checksum})[:32]
            campaigns.reserve_storage(conn,run,'reference:'+ident,REFERENCE_RESERVATION,
                {'kind':'validated-encrypted-reference','sha256':checksum,'source_sample_id':sample_id})

def approve_from_dispatch(conn,run,attempt,*,store,serving_runtime,authority_run=None):
    """Approve only canonical completed scientific training for private serving."""
    authority_run=authority_run or run
    campaigns.authority(conn,authority_run)
    require(run['campaign_id']==authority_run['campaign_id']and run['workspace_id']==authority_run['workspace_id']
        and run['head_epoch']==authority_run['head_epoch']and run['config']['matrix_digest']==authority_run['config']['matrix_digest'],'CAMPAIGN_PAIR_HISTORICAL_SCOPE')
    dispatch=conn.execute("SELECT * FROM model_lab_campaign_dispatches WHERE action_id=%s AND run_id=%s AND attempt_id=%s",(attempt['native_action_id'],run['id'],attempt['id'])).fetchone()
    require(dispatch and dispatch['status']=='completed'and digest(dispatch['receipt'])==dispatch['receipt_sha256'],
            'CAMPAIGN_PAIR_TRAINING_NOT_CANONICAL')
    proof=dispatch['receipt'];claims=campaign_native.verify_host_receipt(proof,run,attempt)
    require(claims['dataset_digest']==run['config']['dataset_digest']
            and claims['campaign_matrix_digest']==run['config']['matrix_digest']
            and claims['recipe_digest']==attempt['config']['recipe_digest']
            and production.runtime_device(serving_runtime)==run['config']['device'], 'CAMPAIGN_PAIR_LINEAGE')
    training=production._directory(proof['training_directory'])
    manifest,manifest_sha=production._json(training/'adapter.json')
    result,result_sha=production._json(training/'result.json')
    inspected=production.inspect_adapter(training/'adapter_model.safetensors',manifest)
    require(result_sha==claims['result_sha256']and manifest_sha==claims['adapter_manifest_sha256']
            and inspected['sha256']==claims['adapter_sha256']and manifest['config_digest']==claims['config_digest']
            and manifest['recipe_digest']==claims['recipe_digest']and manifest['dataset_digest']==claims['dataset_digest'],
            'CAMPAIGN_PAIR_ADAPTER_CHANGED')
    record={'schema_version':production.SCHEMA+'-adapter','workspace_id':run['workspace_id'],
        'campaign_id':run['campaign_id'],'adapter':inspected,'base':lab.base_pins(),
        'dataset_digest':claims['dataset_digest'],'config_digest':claims['config_digest'],
        'records_digest':manifest['records_digest'],'recipe_digest':claims['recipe_digest'],
        'training_result_sha256':result_sha,'native_intent_sha256':claims['intent_sha256'],
        'native_receipt_sha256':proof['receipt_sha256'],'adapter_manifest_sha256':manifest_sha,
        'runtime_image_digest':serving_runtime['runtime_image_digest'],'training_image_digest':claims['image_digest'],
        'training_executor_digest':claims['executor_digest'],'training_engine_digest':claims['engine_digest'],
        'binding_source_digest':production.source_digest(),'adapter_strength':1.,
        'application':'additional-LoRA-in-both-stages','private_evaluation_only':True,
        'native_serving_qualified':False,'quality_qualified':False,'public_release_approved':False,
        'source_kind':'scientific_campaign','scientific_lineage':{'run_id':run['id'],'attempt_id':attempt['id'],
            'native_action_id':attempt['native_action_id'],'head_epoch':run['head_epoch'],
            'campaign_matrix_digest':run['config']['matrix_digest'],
            'cohort_digest':run['config']['scientific_scope']['cohort_digest'],
            'canonical_dispatch_receipt_sha256':dispatch['receipt_sha256']}}
    # Private registry expects the exact base snapshot, not the API's extra
    # descriptive native-source/license fields.
    from services.workers.media.native import conditioned_ltx_profile as base
    record['base']=base.snapshot_manifest();record['digest']=production.digest(record)
    _committed_storage(authority_run,'adapter:'+attempt['id'],ADAPTER_COPY_RESERVATION,
        {'kind':'private-adapter-copy-upper-bound','source_attempt_id':attempt['id'],'source_config_sha256':attempt['config_sha256']})
    root=production._scope(store,run['workspace_id'],run['campaign_id'],create=True)
    parent=production._directory(root/'adapters',create=True);destination=parent/inspected['sha256']
    if destination.exists():
        existing,_=production._json(destination/'approval.json')
        require(existing==record,'CAMPAIGN_PAIR_APPROVAL_CONFLICT')
        production.resolve_private_adapter(store,inspected['sha256'],workspace_id=run['workspace_id'],campaign_id=run['campaign_id'])
        return record
    staging=production._directory(parent/('.new-'+secrets.token_hex(12)),create=True)
    try:
        for source,target in [('adapter_model.safetensors','adapter.safetensors'),('adapter.json','adapter.json')]:
            shutil.copyfile(training/source,staging/target);(staging/target).chmod(0o600)
        require(production._file(staging/'adapter.safetensors',limit=production.MAX_ADAPTER_BYTES)[1]==inspected['sha256']
                and production._json(staging/'adapter.json')[1]==manifest_sha,'CAMPAIGN_PAIR_COPY_CHANGED')
        production._write(staging/'approval.json',production.packed(record))
        require(campaign_native.verify_host_receipt(proof,run,attempt)==claims,'CAMPAIGN_PAIR_SOURCE_CHANGED')
        staging.rename(destination)
    except BaseException:
        shutil.rmtree(staging);raise
    return record


def _sample(conn,run,sample_id):
    if run['config'].get('operation')=='final_heldout':
        from services.api.model_lab_campaign_final import resolve_sample
        return resolve_sample(conn,run,sample_id)
    """Read only frozen training/validation metadata, never sealed test media."""
    from services.api import model_lab_campaign_evidence as evidence
    from ml.ltx_lab import kubric_official as official
    import json
    authority,_=evidence._authority()
    current=core._find(conn,run['campaign_id'],run['workspace_id'])
    cohort=run['config']['validation_cohort']
    require(sample_id in cohort['sample_ids'],'CAMPAIGN_PAIR_VALIDATION_SAMPLE')
    record=evidence._ref(conn,current,cohort['official_import'],kinds={'official_evaluation_import'})
    require(record['content']['official_split']=='validation','CAMPAIGN_PAIR_NO_SEALED_TEST')
    root=Path(authority['dataset_roots']['official_evaluation']);entry=record['content']
    manifest=official.verify_manifest(root,entry['import_id'],expected_manifest_digest=entry['manifest_digest'])
    rows=[json.loads(line)for line in official.read_private(root/manifest['evaluation']['records_file']).splitlines()]
    candidates=[row for row in rows if row['sample_id']==sample_id and row['split']=='validation']
    require(len(candidates)==1,'CAMPAIGN_PAIR_VALIDATION_SAMPLE')
    return {**candidates[0],'_source_root':str(root)}


def _schedule(attempt):
    groups={}
    for case in attempt['config']['inference_schedule']:
        key=(case['sample_id'],case['seed']);groups.setdefault(key,{})
        require(case['variant']not in groups[key],'CAMPAIGN_PAIR_DUPLICATE_VARIANT')
        groups[key][case['variant']]=case
    variants={'baseline'}if attempt['comparison_id'].startswith('B-')else{'baseline','candidate'}
    require(groups and all(set(value)==variants for value in groups.values()),'CAMPAIGN_PAIR_PARITY')
    return sorted(groups)


def create_pair(conn,run,attempt,sample_id,seed):
    """Create a genuine existing production-evaluation parent, bound to matrix."""
    campaigns.authority(conn,run)
    require((sample_id,seed)in _schedule(attempt),'CAMPAIGN_PAIR_NOT_FROZEN')
    previous=conn.execute('SELECT * FROM model_lab_campaign_pairs WHERE attempt_id=%s AND sample_id=%s AND seed=%s',
                          (attempt['id'],sample_id,seed)).fetchone()
    if previous:return previous
    doc,authority_sha,license_sha=api._document();runtime=doc['runtime']
    require(runtime==run['config']['serving_runtime']and authority_sha==run['config']['serving_authority_sha256'],'CAMPAIGN_PAIR_SERVING_SNAPSHOT_CHANGED')
    require(api.runtime_device(runtime)==run['config']['device'],'CAMPAIGN_PAIR_SERVING_DEVICE')
    sample=_sample(conn,run,sample_id);native=attempt['config']['native_config']
    base_control=attempt['comparison_id'].startswith('B-')
    source_campaign=run['campaign_id']
    if base_control:
        from ml.ltx_lab import campaign
        control=next(value for value in campaign.matrix()['baseline_controls']if value['id']==attempt['comparison_id'])
        # An existing verified engineering adapter is an authorization handle
        # only. The signed base-only scope and native baseline argv prohibit
        # applying this LoRA or calling it newly trained.
        handles=[value for value in doc['approved_pairs']if value['workspace_id']==run['workspace_id']]
        require(handles,'CAMPAIGN_BASE_APPROVAL_HANDLE_REQUIRED')
        handle=handles[0];source_campaign=handle['source_adapter_campaign_id']
        _,approval=production.resolve_private_adapter(doc['adapter_store'],handle['adapter_sha256'],
            workspace_id=run['workspace_id'],campaign_id=source_campaign)
        require(approval['runtime_image_digest']==runtime['runtime_image_digest'],'CAMPAIGN_BASE_HANDLE_RUNTIME')
        caption_kind=control['caption_style'];conditioning=control['conditioning']
    else:
        source_run,source_attempt=run,attempt
        if run['config'].get('operation')=='final_heldout':
            from services.api.model_lab_campaign_final import source_training
            source_run,source_attempt=source_training(conn,run)
            native=source_attempt['config']['native_config']
        approval=approve_from_dispatch(conn,source_run,source_attempt,store=doc['adapter_store'],serving_runtime=runtime,authority_run=run)
        caption_kind=native['recipe']['caption_style'];conditioning=native['recipe']['conditioning']
    prompt=sample['caption_'+caption_kind]
    require(type(prompt)is str and 1<=len(prompt)<=2000,'CAMPAIGN_PAIR_PROMPT_BUDGET')
    from services.workers.media.native import private_ltx_client
    _,private,_=private_ltx_client._configuration();profile=private['story_profile']
    # Command construction verifies real host paths and pinned upstream source,
    # separately from the service's container-local equivalents.
    native_profile=campaign_native.load_profile(__import__('os').environ[campaign_native.CONFIG_ENV])['value']
    profile={**profile,'model_path':native_profile['weights']}
    if 'physical_device'in runtime:
        profile.update(private_physical_device=api.runtime_device(runtime),private_gpu_uuid=runtime['gpu_uuid'])
    from services.workers.media.native import conditioned_ltx_profile as source_pins
    source_root=__import__('os').environ.get('TULSHE_LTX_SOURCE_ROOT')
    if source_root:profile['source_path']=source_root
    require(Path(profile['model_path']).is_dir()and Path(profile['source_path']).is_dir(),'CAMPAIGN_PAIR_HOST_SOURCE_PATHS')
    approved_id='cpair_'+digest({'attempt':attempt['id'],'sample':sample_id,'seed':seed})[:40]
    pair_id='campaign_pair_'+digest({'attempt':attempt['id'],'sample':sample_id,'seed':seed})[:32]
    scope={'schema_version':'ltx-scientific-pair-scope-v1','run_id':run['id'],'attempt_id':attempt['id'],
        'campaign_pair_id':pair_id,'comparison_id':attempt['comparison_id'],'sample_id':sample_id,
        'seed':seed,'matrix_digest':run['config']['matrix_digest'],'control_kind':'base-only'if base_control else'adapter-pair'}
    _committed_storage(run,'pair:'+pair_id,4*run['config']['pair_budget']['max_storage_bytes']+2*1024**2,
        {'kind':'native-retained-and-delivered-media','sample_id':sample_id,'seed':seed,'scope_digest':digest(scope),'copies_upper_bound':4,'pair_output_ceiling':run['config']['pair_budget']['max_storage_bytes']})
    output=production._directory(Path(doc['adapter_store'])/'campaign-pairs',create=True)
    parameters={'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':seed}
    reference_asset=_reference_asset(conn,run,sample)if conditioning=='first_frame'else None
    from contextlib import nullcontext
    from services.api import assets
    with assets.plaintext(reference_asset)if reference_asset else nullcontext(None)as reference:
        prepared=production.build_pair(doc['adapter_store'],approval['adapter']['sha256'],workspace_id=run['workspace_id'],
            campaign_id=run['campaign_id'],profile=profile,prompt=prompt,parameters=parameters,
            output_root=production._directory(output/approved_id,create=True),
            reference_path=reference,reference_sha256=reference_asset['checksum']if reference_asset else None,
            command_schema_version=2,approved_pair_id=approved_id,head_epoch=run['head_epoch'],
            campaign_dataset_digest=run['config']['dataset_digest'],source_adapter_campaign_id=source_campaign,campaign_scope=scope)
    from services.api import model_lab_campaign_evidence as evidence
    from services.api.model_lab_power_registration import _case_settings
    current=core._find(conn,run['campaign_id'],run['workspace_id'])
    settings=evidence._ref(conn,current,run['config']['inference_settings'],kinds={'inference_settings'})
    require(prepared['settings_digest']==_case_settings(settings,seed),'CAMPAIGN_PAIR_FROZEN_SETTINGS_CHANGED')
    pair={'approved_pair_id':approved_id,'id':approved_id,'label':'Frozen '+attempt['comparison_id']+' '+sample_id,
        'workspace_id':run['workspace_id'],'campaign_id':run['campaign_id'],'head_epoch':run['head_epoch'],
        'dataset_digest':run['config']['dataset_digest'],'source_adapter_campaign_id':source_campaign,
        'source_adapter_dataset_digest':approval['dataset_digest'],'adapter_sha256':approval['adapter']['sha256'],
        'approval_digest':approval['digest'],'pair_digest':prepared['digest'],'prompt':prompt,
        'prompt_digest':hashlib.sha256(prompt.encode()).hexdigest(),'reference_asset_id':reference_asset['id']if reference_asset else None,'reference_digest':reference_asset['checksum']if reference_asset else None,
        'parameters':parameters,'settings':prepared['settings'],'settings_digest':prepared['settings_digest'],
        'command_schema_version':2,'command_digests':prepared['command_digests'],
        'budgets':{'max_credits':min(run['config']['budget']['max_credits'],(1 if base_control else 2)*__import__('services.workers.media.native.story_video_spec',fromlist=['PRICE_CREDITS']).PRICE_CREDITS+9*20),'max_execution_seconds':run['config']['pair_budget']['max_execution_seconds'],'max_storage_bytes':run['config']['pair_budget']['max_storage_bytes']},
        'runtime':deepcopy(runtime),'base':lab.base_pins(),'adapter_training_dataset_digest':approval['dataset_digest'],
        'adapter_training_config_digest':approval['config_digest'],'adapter_training_result_sha256':approval['training_result_sha256'],
        'quality_qualified':False,'release_qualified':False,'agent_capability_id':run['config']['agent_capability_id'],'campaign_scope':scope,
        'baseline_authorization_handle_only':base_control}
    require(pair['agent_capability_id']=='text-qwen35-9b','CAMPAIGN_PAIR_PLANNING_LANE')
    pair.pop('id');return _create_parent(conn,run,attempt,sample_id,seed,pair,authority_sha,license_sha)


def _create_parent(conn,run,attempt,sample_id,seed,pair,authority_sha,license_sha):
    from services.api.admin import private_workspace_owner
    from services.api import model_lab_production_jobs as media
    require(pair['budgets']['max_credits']>=media.estimated_pair_credits(pair)+9*20,'CAMPAIGN_PAIR_CREDIT_BUDGET')
    spent=conn.execute('SELECT coalesce(sum((e.config->\'parameters\'->>\'max_credits\')::numeric),0)n FROM model_lab_campaign_pairs p JOIN model_lab_experiments e ON e.id=p.experiment_id WHERE p.run_id=%s',(run['id'],)).fetchone()['n']
    agents=conn.execute('SELECT coalesce(sum(credits),0)n FROM model_lab_campaign_agent_calls WHERE run_id=%s',(run['id'],)).fetchone()['n']
    require(spent+agents+pair['budgets']['max_credits']<=run['config']['budget']['max_credits'],'CAMPAIGN_PAIR_CREDIT_BUDGET')
    user={'user_id':run['operator_id']};workspace=conn.execute('SELECT * FROM workspaces WHERE id=%s',(run['workspace_id'],)).fetchone()
    api._check_affordability(conn,workspace,user,pair)
    from services.api import config as server_config
    retention=run['config']['pair_budget']['retention_days']
    allowed=min(server_config.PLANS[workspace['plan']]['retention_days'],workspace.get('retention_days')or 30,30)
    require(type(retention)is int and 1<=retention<=allowed,'CAMPAIGN_PAIR_RETENTION_POLICY')
    require(campaigns._timestamp(run['config']['execution_expires_at'])<=now()+timedelta(days=retention),'CAMPAIGN_PAIR_RETENTION_HORIZON')
    admitted=now();stepup=conn.execute('SELECT expires_at FROM session_stepups WHERE token_hash=%s',(run['session_hash'],)).fetchone()
    require(stepup and stepup['expires_at']>admitted,'CAMPAIGN_PAIR_STEPUP_REQUIRED')
    prior_native=conn.execute('SELECT count(*)n FROM model_lab_campaign_dispatches WHERE run_id=%s',(run['id'],)).fetchone()['n']
    prior_pairs=conn.execute('SELECT pair FROM model_lab_campaign_pairs WHERE run_id=%s',(run['id'],)).fetchall()
    require(prior_native+sum(len(media.expected_variants(value['pair']))for value in prior_pairs)+len(media.expected_variants(pair))<=run['config']['budget']['max_native_operations'],'CAMPAIGN_PAIR_NATIVE_BUDGET')
    roles=lab.role_manifest(required=True,scope='campaign-v1');pair_id=pair['campaign_scope']['campaign_pair_id'];ident=uid('lab')
    request={'request_id':pair_id,'approved_pair_id':pair['approved_pair_id'],'expected_head_epoch':run['head_epoch']}
    config={'schema_version':'ltx-model-lab-production-evaluation-v1','operation':'production_evaluation',
        'project_id':'campaign_pair_'+digest({'workspace':run['workspace_id'],'operator':run['operator_id']})[:24],
        'parameters':{**pair['budgets'],'mode':'production_evaluation','sample_count':1},'production':pair,
        'production_authority_sha256':authority_sha,'license_attestation_digest':license_sha,
        'baseline_version_id':lab.BASE_VERSION,'base':lab.base_pins(),'runtime':pair['runtime'],
        'agents':{'manifest':roles,'digest':digest(roles),'scope':'campaign-v1'},'dataset':{'id':'kubric5d-tiny-v1','digest':pair['dataset_digest']},
        'evaluation':{'samples':[{'id':sample_id,'source_sample_id':sample_id,'seed':seed,'prompt_digest':pair['prompt_digest']}],
            'settings':pair['settings'],'settings_digest':pair['settings_digest'],'cohort_digest':run['config']['scientific_scope']['cohort_digest']},
        'request':{**request,'request_body_digest':digest(request)},'agent_capability_id':run['config']['agent_capability_id'],
        'policy':{'purpose':'noncommercial_research','production_eligible':False,'agent_call_limit':9,'max_agent_output_tokens':512,
            'feedback_round_limit':0,'max_wall_seconds':pair['budgets']['max_execution_seconds'],'devices':[0,4],'full_state_resume_supported':False,'quality_qualified':False,'release_qualified':False},
        'retention_days':retention,'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':stepup['expires_at'].isoformat(),
            'execution_expires_at':min(admitted+timedelta(seconds=pair['budgets']['max_execution_seconds']),campaigns._timestamp(run['config']['execution_expires_at'])).isoformat()},
        'campaign_pair':{'id':pair_id,'run_id':run['id'],'attempt_id':attempt['id'],'matrix_digest':run['config']['matrix_digest']}}
    if 'endpoint_protocol'in run['config']:
        from services.api.model_lab_endpoint_protocol import validate_selection
        config['endpoint_protocol']=validate_selection(run['config']['endpoint_protocol'])
        config['perceived_plan_required']=True
    conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT DO NOTHING',(config['project_id'],run['workspace_id'],'Frozen campaign paired evaluation'))
    conn.execute('INSERT INTO model_lab_experiments(id,workspace_id,owner_id,operator_id,session_hash,request_id,idempotency_key,request_hash,config,config_sha256,operation)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (ident,run['workspace_id'],private_workspace_owner(conn,run['workspace_id']),run['operator_id'],run['session_hash'],pair_id,pair_id,digest(request),jsonb(config),digest(config),'production_evaluation'))
    conn.execute('INSERT INTO model_lab_production_evaluations(experiment_id,workspace_id,campaign_id,head_epoch,approved_pair_id,pair_digest,request_body_digest,authority_sha256,source_adapter_campaign_id)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (ident,run['workspace_id'],run['campaign_id'],run['head_epoch'],pair['approved_pair_id'],pair['pair_digest'],digest(request),authority_sha,pair['source_adapter_campaign_id']))
    for role in lab.ROLES:conn.execute('INSERT INTO model_lab_tasks(experiment_id,role)VALUES(%s,%s)',(ident,role['id']))
    if config.get('perceived_plan_required')is True:
        lab.event(conn,ident,'master','prospective_plan_waiting',
            {'reason':'Original request-plan custody is required before agent or video work.',
             'native_started':False,'agent_jobs_started':False})
    return conn.execute('INSERT INTO model_lab_campaign_pairs(id,run_id,attempt_id,sample_id,seed,experiment_id,pair,pair_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s)RETURNING *',
        (pair_id,run['id'],attempt['id'],sample_id,seed,ident,jsonb(pair),digest(pair))).fetchone()


def authority(conn,parent,*,lock=True):
    """Actual production parent lineage, current campaign and native proof."""
    context=parent['config']['campaign_pair']
    stored=conn.execute('SELECT * FROM model_lab_campaign_pairs WHERE id=%s AND experiment_id=%s',(context['id'],parent['id'])).fetchone()
    require(stored and digest(stored['pair'])==stored['pair_sha256']and stored['pair']==parent['config']['production'],
            'CAMPAIGN_PAIR_CANONICAL_PARENT')
    run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(stored['run_id'],)).fetchone()
    campaigns.authority(conn,run,lock=lock)
    if 'endpoint_protocol'in run['config']:
        require(parent['config'].get('perceived_plan_required')is True
            and parent['config'].get('endpoint_protocol')==run['config']['endpoint_protocol'],'CAMPAIGN_PAIR_PROSPECTIVE_PLAN_MARKER')
    else:
        require('perceived_plan_required'not in parent['config']and'endpoint_protocol'not in parent['config'],
            'CAMPAIGN_PAIR_LEGACY_PROTOCOL_CHANGED')
    require(run['head_epoch']==parent['config']['production']['head_epoch']and context['matrix_digest']==run['config']['matrix_digest'],
            'CAMPAIGN_PAIR_HEAD_CHANGED')
    doc,authority_sha,license_sha=api._document()
    require(authority_sha==parent['config']['production_authority_sha256']and license_sha==parent['config']['license_attestation_digest']
            and doc['runtime']==parent['config']['runtime'],'CAMPAIGN_PAIR_RUNTIME_CHANGED')
    api._binding(conn,parent,parent['config']['production'])
    return parent


def execute_schedule(run,attempt,guard,*,sleep=None):
    """Admit frozen pairs sequentially through real seven-role media parents."""
    import time
    sleep=sleep or time.sleep;results=[];children=[]
    for sample_id,seed in _schedule(attempt):
        guard()
        # The reservation transaction commits before any private filesystem or
        # asset write. Failed and uncertain creation never refunds it.
        prepare_storage(run,attempt,sample_id,seed)
        with transaction()as conn:pair=create_pair(conn,run,attempt,sample_id,seed)
        while True:
            guard()
            with transaction()as conn:
                row=conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s',(pair['experiment_id'],)).fetchone()
                if row['status']=='completed':
                    parent=api.canonical_parent_receipt(conn,row['id'],run['workspace_id']);results.append(parent)
                    from services.api.model_lab_production_jobs import canonical_child_receipt
                    jobs=conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s ORDER BY id",(run['workspace_id'],row['id'])).fetchall()
                    children.extend(canonical_child_receipt(conn,job['id'],run['workspace_id'])for job in jobs)
                    break
                require(row['status']not in{'failed','blocked','cancelled'},'CAMPAIGN_PAIR_NATIVE_FAILED')
            sleep(.5)
    return {'schema_version':'ltx-campaign-inference-schedule-v1','canonical_parents':results,
            'matched_pairs':len(results),'canonical_children':children,'failed_cases_retained':0,'quality_qualified':False,'release_qualified':False}


def _reference_asset(conn,run,sample):
    import hashlib,shutil,tempfile
    from services.api import assets,config,safety
    from ml.ltx_lab import kubric_official as official
    checksum=sample['provenance']['reference_sha256']
    ident='campaign_ref_'+digest({'campaign':run['campaign_id'],'head':run['head_epoch'],'sample':sample['sample_id'],'sha256':checksum})[:32]
    previous=conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s',(ident,run['workspace_id'])).fetchone()
    if previous:
        require(previous['status']=='ready'and previous['checksum']==checksum and previous['expires_at']>now(),'CAMPAIGN_REFERENCE_RETAINED_ASSET_CHANGED')
        return previous
    root=Path(sample['_source_root']);source=root/sample['reference']
    require(source.resolve()==source and source.is_relative_to(root),'CAMPAIGN_REFERENCE_SOURCE_PATH')
    raw=official.read_private(source,16*1024**2);require(hashlib.sha256(raw).hexdigest()==checksum,'CAMPAIGN_REFERENCE_SOURCE_CHANGED')
    _committed_storage(run,'reference:'+ident,REFERENCE_RESERVATION,
        {'kind':'validated-encrypted-reference','sha256':checksum,'source_sample_id':sample['sample_id']})
    project='campaign_pair_'+digest({'workspace':run['workspace_id'],'operator':run['operator_id']})[:24]
    conn.execute('INSERT INTO projects(id,workspace_id,name)VALUES(%s,%s,%s)ON CONFLICT DO NOTHING',(project,run['workspace_id'],'Frozen campaign paired evaluation'))
    parent=config.DATA_ROOT/'scratch'/'campaign-references';parent.mkdir(parents=True,mode=0o700,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix=ident+'-',dir=parent));folder.chmod(0o700);path=folder/'reference.png';path.write_bytes(raw);path.chmod(0o600)
    row={'id':ident,'workspace_id':run['workspace_id'],'project_id':project,'filename':'reference.png',
        'mime_type':'image/png','size_bytes':len(raw),'checksum':checksum,'object_key':run['workspace_id']+'/'+ident,
        'metadata':{'campaign_id':run['campaign_id'],'head_epoch':run['head_epoch'],'source_sample_id':sample['sample_id'],
                    'source_reference_sha256':checksum,'source_frame_index':0}}
    try:
        metadata=assets.validate_content(row,path)
        decision=safety.scan(checksum,workspace_id=run['workspace_id'],phase='upload',artifact_path=path,metadata={**row,**metadata})
        require(decision.status=='allow'and decision.qualified is True,'CAMPAIGN_REFERENCE_QUALIFIED_SAFETY_REQUIRED')
        _,key,stored=assets.persist_validated({**row,'metadata':{**row['metadata'],**metadata}},path)
        inserted=conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at)VALUES(%s,%s,%s,'ready',%s,%s,%s,%s,%s,%s,now()+%s*interval '1 day')RETURNING *",
            (ident,run['workspace_id'],project,row['filename'],row['mime_type'],row['size_bytes'],checksum,key,jsonb(stored),run['config']['pair_budget']['retention_days'])).fetchone()
        safety.record(conn,decision,workspace_id=run['workspace_id'],phase='upload',subject_digest=checksum,asset_id=ident)
        return inserted
    finally:shutil.rmtree(folder)


def manifest_path_size(path):
    _,_,size=production._file(path,limit=production.MAX_JSON_BYTES)
    return size
