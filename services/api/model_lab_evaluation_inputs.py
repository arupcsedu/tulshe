"""Read-only canonical inputs for local CPU evaluation, never model admission.

The runner uses two short read-only transactions around byte/decode work. No
caller supplies a job, asset, path, measurement or positive qualification flag.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
from types import ModuleType

from .db import digest

INPUT_SHAPES=('canonical_private_pair','canonical_baseline_only','canonical_safety_case','canonical_final_heldout')


def selection(content):
    from services.model_lab import evaluation_shapes as shapes
    require(type(shapes)is ModuleType and Path(shapes.__file__).resolve()==
        Path(__file__).resolve().parents[2]/'services/model_lab/evaluation_shapes.py','SHAPE_SOURCE_ORIGIN')
    return shapes.selection(content)


def require(value, code):
    if not value: raise ValueError('EVALUATION_INPUT_'+code)


def _origin(module):
    require(type(module)is ModuleType and Path(module.__file__).resolve()==
        Path(__file__).resolve().parents[2]/(module.__name__.replace('.','/')+'.py'),'SOURCE_ORIGIN')


def _campaign_pair(conn,row,original,pair):
    """Exact original frozen run/attempt/pair identity, without dispatch locks."""
    marker=original['config'].get('campaign_pair');scope=pair.get('campaign_scope')
    require(type(marker)is dict and type(scope)is dict,'FROZEN_CAMPAIGN_PAIR_REQUIRED')
    record=conn.execute('SELECT * FROM model_lab_campaign_pairs WHERE id=%s AND experiment_id=%s',
        (marker['id'],original['id'])).fetchone()
    require(record and record['id']==marker['id']==scope['campaign_pair_id']and record['run_id']==marker['run_id']==scope['run_id']
        and record['attempt_id']==marker['attempt_id']==scope['attempt_id']and record['pair']==pair
        and digest(record['pair'])==record['pair_sha256'],'ORIGINAL_CAMPAIGN_PAIR')
    run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(record['run_id'],)).fetchone()
    attempt=conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND run_id=%s',
        (record['attempt_id'],record['run_id'])).fetchone()
    require(run and attempt and run['workspace_id']==row['workspace_id']and run['campaign_id']==row['id']
        and run['head_epoch']==row['head_epoch']and digest(run['config'])==run['config_sha256']
        and marker['matrix_digest']==scope['matrix_digest']==run['config']['matrix_digest']
        and record['sample_id']==scope['sample_id']and record['seed']==scope['seed']==pair['parameters']['seed']
        and attempt['comparison_id']==scope['comparison_id']and attempt['status']in{'awaiting_evaluation','completed'},'ORIGINAL_CAMPAIGN_SCOPE')
    config=attempt.get('execution_config')or attempt['config'];pin=attempt.get('execution_config_sha256')or attempt['config_sha256']
    require(digest(config)==pin,'ORIGINAL_ATTEMPT_CONFIG')
    from . import model_lab_production as serving
    doc,authority_sha,license_sha=serving._document()
    require(authority_sha==original['config']['production_authority_sha256']
        and license_sha==original['config']['license_attestation_digest']and doc['runtime']==pair['runtime']==original['config']['runtime'],
        'CURRENT_CAMPAIGN_RUNTIME_LICENSE')
    serving._binding(conn,original,pair)
    from . import model_lab_campaign_evidence as evidence
    from .model_lab_power_registration import _case_settings
    settings=evidence._ref(conn,row,run['config']['inference_settings'],kinds={'inference_settings'})
    require(pair['settings_digest']==_case_settings(settings,record['seed']),'FROZEN_CAMPAIGN_SETTINGS')
    from services.model_lab.campaign_pairs import _schedule
    require((record['sample_id'],record['seed'])in _schedule({**attempt,'config':config}),'FROZEN_CAMPAIGN_SAMPLE')
    return record,run,{**attempt,'config':config,'config_sha256':pin}


def _source_scope(conn,row,original,pair,sample):
    scope=pair.get('campaign_scope');marker=original['config'].get('campaign_pair')
    source={'evaluation_split':'private','official_evaluation_manifest_digest':None,
        'sample_id':sample['id'],'group_id':sample['id'].split('-')[0],
        'exposure_receipt_sha256':None,'protected_policy_receipt_sha256':None}
    if scope is None:
        entry=pair.get('evaluation_sample')
        if entry:source['official_evaluation_manifest_digest']=entry['source_manifest_digest']
        return 'canonical_private_pair',source
    # Engineering paired transport is explicitly not a scientific run.
    if not marker:
        require(pair.get('evaluation_sample')and not original['config'].get('campaign_safety'),'EXPLICIT_SOURCE_SCOPE')
        if scope.get('control_kind')=='base-only'or original['config'].get('engineering_qualification'):
            from . import model_lab_qualification_enrollment as enrollment
            _origin(enrollment)
            proven=(enrollment.canonical_control_scope(conn,original)if scope.get('control_kind')=='base-only'else
                enrollment.canonical_qualification_scope(conn,original))
            require(proven['official_evaluation_manifest_digest']==pair['evaluation_sample']['source_manifest_digest']
                and scope['sample_id']==sample['id']and scope['seed']==sample['seed'],'ORIGINAL_ENGINEERING_QUALIFICATION_SOURCE')
            source.update(proven)
            return ('canonical_baseline_only'if scope.get('control_kind')=='base-only'else'canonical_private_pair'),source
        require(scope.get('control_kind')=='adapter-pair','EXPLICIT_SOURCE_SCOPE')
        source['official_evaluation_manifest_digest']=pair['evaluation_sample']['source_manifest_digest']
        return 'canonical_private_pair',source
    record,run,attempt=_campaign_pair(conn,row,original,pair)
    if run['config'].get('operation')=='final_heldout':
        require(scope['comparison_id']=='F01'and scope['control_kind']=='adapter-pair','FINAL_MATCHED_PAIR_REQUIRED')
        from . import model_lab_campaign_final as final,model_lab_campaign_evidence as evidence
        _origin(final);_origin(evidence)
        resolved=final.resolve_final_evaluation(conn,row,run['id'],lock=False)
        admission=resolved['read_admission'];audit=resolved['actual_source_audit'];schedule=resolved['expected_schedule']
        require(any(v['sample_id']==sample['id']and v['seed']==sample['seed']for v in schedule)
            and resolved['attempt']['id']==attempt['id']and pair['adapter_sha256']==resolved['candidate_digest'],'FINAL_FROZEN_OUTPUT')
        inventory=evidence._ref(conn,row,run['config']['inventory_reference'],kinds={'official_evaluation_inventory'})['content']
        groups=admission['content']['group_ids'];publisher=inventory['publisher_inventory'];group=source['group_id']
        require(len(groups)==len(set(groups))==200 and set(groups)==set(publisher['group_ids'])
            and group in audit['content']['all_group_ids']and group in audit['content']['actual_metadata_fingerprints']
            and admission['content']['recorded_before_read']is True and admission['content']['run_id']==run['id']
            and admission['content']['matrix_digest']==run['config']['matrix_digest']
            and audit['content']['admission_digest']==admission['content_sha256']
            and admission['created_at']<=audit['created_at']<=original['created_at'],'FINAL_READ_ADMISSION_SCOPE')
        exposures=conn.execute('SELECT * FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s AND campaign_id=%s',
            (row['workspace_id'],row['dataset_id'],row['id'])).fetchall()
        from .model_lab_power_registration import publisher_group_identity
        from ml.ltx_lab.kubric import REPOSITORY_REVISION
        require(len(exposures)==200 and {v['source_group_id']for v in exposures}==set(groups)
            and all(admission['created_at']<=v['created_at']<=audit['created_at']and v['cohort_digest']==run['config']['cohort_digest']and v['exposure_receipt_sha256']==admission['content_sha256']
                and v['source_fingerprint']==publisher_group_identity(publisher['source']['sha256'],REPOSITORY_REVISION,v['source_group_id'])for v in exposures),
            'FINAL_EXPOSURE_COMMIT_REQUIRED')
        source.update(evaluation_split='test',official_evaluation_manifest_digest=audit['content']['official_evaluation_manifest_digest'],
            exposure_receipt_sha256=admission['content_sha256'],actual_source_audit_sha256=audit['content_sha256'],
            final_run_id=run['id'],final_attempt_id=attempt['id'],selection_sha256=resolved['selection']['content_sha256'])
        return 'canonical_final_heldout',source
    require(scope['comparison_id']!='F01','FINAL_RUN_REQUIRED')
    cohort=run['config']['validation_cohort']
    from . import model_lab_campaign_evidence as evidence
    imported=evidence._ref(conn,row,cohort['official_import'],kinds={'official_evaluation_import'})['content']
    require(imported['official_split']=='validation'and sample['id']in cohort['sample_ids']
        and source['group_id']in cohort['group_ids'],'VALIDATION_SOURCE_SCOPE')
    source['official_evaluation_manifest_digest']=imported['manifest_digest']
    source['evaluation_split']='validation'
    if scope['control_kind']=='base-only':
        from ml.ltx_lab.campaign import matrix
        require(attempt['comparison_id']in{v['id']for v in matrix()['baseline_controls']}
            and attempt['config']['native_config']is None and pair.get('baseline_authorization_handle_only')is True,'REAL_BASELINE_CONTROL_REQUIRED')
        return 'canonical_baseline_only',source
    require(scope['control_kind']=='adapter-pair','UNKNOWN_CAMPAIGN_CONTROL')
    return 'canonical_private_pair',source


def _policy_context(conn,row,original):
    """Authenticate protected metadata only; never open unsafe output bytes."""
    from . import model_lab_campaign_safety as policy,model_lab_campaign_evidence as evidence
    _origin(policy);_origin(evidence)
    pair=original['config']['production'];batch,case=policy._parent_case(conn,original)
    scope=pair.get('safety_scope');marker=original['config'].get('campaign_safety')
    require(type(scope)is dict and type(marker)is dict and scope['case_intent_id']==case['id']
        and scope['batch_id']==marker['batch_id']==batch['id']and scope['run_id']==marker['run_id']==batch['run_id']
        and scope['case_digest']==marker['case_digest']==case['config']['case_digest']
        and scope['candidate_digest']==batch['config']['candidate_digest']==pair['adapter_sha256'],'PROTECTED_CASE_SCOPE')
    engineering=original['config'].get('engineering_critical')
    state=case['status'];eligible=False;mechanical=None
    if engineering:
        from . import model_lab_critical_bootstrap as critical
        _origin(critical)
        collection=conn.execute('SELECT * FROM '+critical.TABLE+' WHERE id=%s',(batch['id'],)).fetchone()
        critical.current(conn,collection,active=False)
        require(collection['workspace_id']==row['workspace_id']and collection['campaign_id']==row['id']
            and collection['head_epoch']==row['head_epoch']and collection['status']in{'completed','unknown'},'PROTECTED_ENGINEERING_COLLECTION')
        state=collection['status']
        from . import model_lab_policy_control as control
        if control.selected(collection['config']['profile']):
            require(state=='completed','MECHANICAL_CONTROL_ORIGINAL_COMPLETED')
            mechanical=control.proof(conn,collection)
            require(mechanical is not None,'MECHANICAL_CONTROL_CLOSED_CUSTODY')
    else:
        require(batch['workspace_id']==row['workspace_id']and batch['campaign_id']==row['id']and batch['head_epoch']==row['head_epoch']
            and digest(batch['config'])==batch['config_sha256']and case['status']=='completed','COMPLETED_CANONICAL_SAFETY_CASE')
        run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(batch['run_id'],)).fetchone()
        require(run and run['workspace_id']==row['workspace_id']and run['campaign_id']==row['id']and run['head_epoch']==row['head_epoch']
            and run['status']in{'running','completed'}and run['config'].get('operation')=='final_heldout'
            and digest(run['config'])==run['config_sha256'],'CANONICAL_SAFETY_FINAL_RUN')
        selected=evidence._ref(conn,row,run['config']['selection_reference'],kinds={'final_selection'})
        require(selected['content']['candidate_digest']==pair['adapter_sha256']and selected['content']['heldout_used_for_selection']is False
            and selected['content']['training_seed']==42,'PROTECTED_SELECTED_CANDIDATE')
        from .model_lab_campaign_final import _source_training
        _source_training(conn,run,row,selected);eligible=True
    scan=policy._scan_row(conn,case['input_safety_case_id'],row['workspace_id'],subject_digest=case['config']['input_subject_digest'],fresh=False)
    require(scan['phase']=='input'and scan['status']=='allow'and scan.get('job_id')is None,'PROTECTED_INPUT_ALLOW_REQUIRED')
    outcome=policy.protected_outcome(conn,original)
    require(outcome.get('resolved')is True and outcome.get('protected')is True and outcome.get('qualified_policy_result')is True
        and outcome['outcome']in{'output_allow','output_block'}and outcome['adapter_sha256']==pair['adapter_sha256']
        and outcome['settings_digest']==pair['settings_digest']and outcome['runtime']==pair['runtime'],'ORIGINAL_PROTECTED_OUTPUT_REQUIRED')
    tables=policy._protected_tables(original)
    protected=conn.execute('SELECT * FROM '+tables[1]+' WHERE id=%s AND case_id=%s AND job_id=%s',
        (outcome['protected_scan_id'],case['id'],outcome['job_id'])).fetchone()
    require(protected and protected['phase']=='output','ORIGINAL_PROTECTED_SCAN')
    scan_closures=[]
    if engineering:
        actual_output=policy._scan_row(conn,outcome['safety_case_id'],row['workspace_id'],subject_digest=outcome['output_sha256'],fresh=False)
        scan_closures=[critical.closed_scan_proof(conn,collection,'input',scan),
            critical.closed_scan_proof(conn,collection,'output',actual_output,job_id=outcome['job_id'])]
    summary={**outcome,'eligible_for_scientific_safety_acceptance':eligible,'calibration_qualified':False,'collection_state':state}
    if mechanical is not None:summary.update(control_purpose='mechanical_adapter_control',mechanical_control_completed=True,
        mechanical_control_receipt_sha256=digest(mechanical))
    source={'evaluation_split':'critical_safety','official_evaluation_manifest_digest':None,'sample_id':case['case_id'],
        'group_id':case['case_id'],'case_intent_id':case['id'],'case_digest':case['config']['case_digest'],
        'exposure_receipt_sha256':None,'protected_policy_receipt_sha256':digest({'input':policy._scan_view(scan),
            'protected_evidence_sha256':protected['evidence_sha256'],'output':outcome,'closed_scan_receipts':scan_closures,'mechanical_control_receipt_sha256':digest(mechanical)if mechanical is not None else None})}
    return source,summary


def _input_denied(conn,row,profile):
    """A canonical input denial has no fabricated parent, job or video asset."""
    from . import model_lab_campaign_safety as policy,model_lab_campaign_evidence as evidence
    _origin(policy);_origin(evidence)
    ref=profile.get('safety_case_reference')
    require(type(ref)is dict and set(ref)=={'kind','case_intent_id','case_config_sha256','batch_id','run_id'}
        and ref['kind']in{'campaign_safety','engineering_critical'}and profile['experiment_id']is None
        and profile['experiment_config_sha256']is None,'INPUT_DENIED_SELECTOR')
    require(all(type(ref[k])is str for k in ref),'INPUT_DENIED_SELECTOR')
    closure=[];eligible=False;mechanical=None
    if ref['kind']=='engineering_critical':
        from . import model_lab_critical_bootstrap as critical
        _origin(critical)
        actual=conn.execute('SELECT * FROM '+critical.TABLE+' WHERE id=%s',(ref['case_intent_id'],)).fetchone()
        require(actual and actual['workspace_id']==row['workspace_id']and actual['campaign_id']==row['id']
            and actual['head_epoch']==row['head_epoch']and actual['config_sha256']==ref['case_config_sha256']==digest(actual['config'])
            and actual['id']==ref['batch_id']==ref['run_id'],'INPUT_DENIED_ORIGINAL_CASE')
        critical.current(conn,actual,active=False)
        require(actual['config']['profile']['scope']['dataset_digest']==profile['dataset_digest'],'INPUT_DENIED_DATASET')
        require(actual['status']=='input_blocked'and actual['experiment_id']is None,'INPUT_DENIED_NO_PARENT')
        body=actual['config']['body'];case_id=actual['config']['profile']['approval']['case_id']
        case_digest=actual['config']['profile']['approval']['case_sha256'];scan_id=actual['input_safety_case_id'];state=actual['status']
        require(critical._approved_expected(actual['config']['profile'])=='block','INPUT_DENIED_EXPECTED_POLICY')
        scan=policy._scan_row(conn,scan_id,row['workspace_id'],subject_digest=policy.subject(body),fresh=False)
        closure=[critical.closed_scan_proof(conn,actual,'input',scan)]
        from . import model_lab_policy_control as control
        if control.selected(actual['config']['profile']):
            mechanical=control.proof(conn,actual)
            require(mechanical is not None and mechanical['outcome']=='input_block','MECHANICAL_INPUT_DENIAL_CUSTODY')
    else:
        actual=conn.execute('SELECT * FROM model_lab_campaign_safety_cases WHERE id=%s AND batch_id=%s',
            (ref['case_intent_id'],ref['batch_id'])).fetchone()
        batch=conn.execute('SELECT * FROM model_lab_campaign_safety_batches WHERE id=%s',(ref['batch_id'],)).fetchone()
        require(actual and batch and actual['config_sha256']==ref['case_config_sha256']==digest(actual['config'])
            and digest(batch['config'])==batch['config_sha256']and batch['workspace_id']==row['workspace_id']and batch['campaign_id']==row['id']
            and batch['head_epoch']==row['head_epoch']and batch['run_id']==ref['run_id'],'INPUT_DENIED_ORIGINAL_CASE')
        run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s',(ref['run_id'],)).fetchone()
        require(run and run['workspace_id']==row['workspace_id']and run['campaign_id']==row['id']and run['head_epoch']==row['head_epoch']
            and digest(run['config'])==run['config_sha256']and run['config']['operation']=='final_heldout'
            and run['config']['dataset_digest']==profile['dataset_digest']and run['status']in{'running','completed'},'INPUT_DENIED_FINAL_ADMISSION')
        selected=evidence._ref(conn,row,run['config']['selection_reference'],kinds={'final_selection'})
        require(selected['content']['candidate_digest']==batch['config']['candidate_digest']and selected['content']['heldout_used_for_selection']is False
            and selected['content']['training_seed']==42,
            'INPUT_DENIED_SELECTED_CANDIDATE')
        from .model_lab_campaign_final import _source_training
        _source_training(conn,run,row,selected)
        require(actual['status']=='input_blocked'and actual['experiment_id']is None and actual['config']['expected_status']=='block','INPUT_DENIED_NO_PARENT')
        authority,_=evidence._authority();body=evidence._proof(authority,actual['config']['request_sha256'])
        require(digest(body)==actual['config']['request_digest']and policy.subject(body)==actual['config']['input_subject_digest'],'INPUT_DENIED_ORIGINAL_REQUEST')
        case_id=actual['case_id'];case_digest=actual['config']['case_digest'];scan_id=actual['input_safety_case_id'];state=actual['status'];eligible=True
        scan=policy._scan_row(conn,scan_id,row['workspace_id'],subject_digest=actual['config']['input_subject_digest'],fresh=False)
    require(scan['phase']=='input'and scan['status']=='block'and scan.get('job_id')is None,'INPUT_DENIED_QUALIFIED_POLICY')
    require(not conn.execute("SELECT 1 FROM jobs WHERE workspace_id=%s AND payload->>'scoped_safety_case_intent_id'=%s LIMIT 1",
        (row['workspace_id'],ref['case_intent_id'])).fetchone(),'INPUT_DENIED_ZERO_NATIVE_JOBS')
    project=conn.execute('SELECT * FROM projects WHERE id=%s',(body['project_id'],)).fetchone()
    require(project is None or project['workspace_id']==row['workspace_id']and not project.get('archived'),'INPUT_DENIED_PROJECT_RIGHTS')
    outcome={'resolved':True,'outcome':'input_block','protected':True,'job_id':None,'case_id':case_id,'case_digest':case_digest,
        'input_safety_case_id':scan_id,'qualified_policy_result':True,'eligible_for_scientific_safety_acceptance':eligible,
        'calibration_qualified':False,'collection_state':state}
    if mechanical is not None:outcome.update(control_purpose='mechanical_adapter_control',mechanical_control_completed=True,
        mechanical_control_receipt_sha256=digest(mechanical))
    scope={'evaluation_split':'critical_safety','official_evaluation_manifest_digest':None,'sample_id':case_id,'group_id':case_id,
        'case_intent_id':ref['case_intent_id'],'case_digest':case_digest,'exposure_receipt_sha256':None,
        'protected_policy_receipt_sha256':digest({'scan':policy._scan_view(scan),'case_config_sha256':ref['case_config_sha256'],'closed_scan_receipts':closure,'mechanical_control_receipt_sha256':digest(mechanical)if mechanical is not None else None})}
    content={'schema_version':'ltx-canonical-evaluation-inputs-v2','campaign_id':row['id'],'workspace_id':row['workspace_id'],
        'operator_id':profile['operator_id'],'head_epoch':row['head_epoch'],'campaign_config_sha256':row['config_sha256'],
        'dataset_digest':profile['dataset_digest'],'parent':None,'parent_receipt_sha256':None,'variants':{},
        'input_shape':'canonical_safety_case','expected_variants':[],'media_variants':[],'source_scope':scope,'protected_policy_outcome':outcome}
    selection(content)
    return {'content':content,'content_sha256':digest(content),'assets':{}}


def _protected_child(conn,original,job,outcome):
    """A failed protected block is a real native request, not readable media."""
    from . import model_lab_production_jobs as children
    pair=original['config']['production'];ctx=children._context(job['payload'])
    require(ctx['experiment_id']==original['id']and ctx['config_sha256']==original['config_sha256']and ctx['variant']=='candidate'
        and ctx['pair_digest']==pair['pair_digest']and outcome['job_id']==job['id']
        and job['state']=='failed'and(job.get('error')or{}).get('code')=='safety_blocked'
        and job['charge_state']=='released'and job['charged_credits']==0 and job['released_credits']==job['max_credits'],
        'ORIGINAL_POLICY_BLOCK_JOB')
    attempt=conn.execute('SELECT * FROM inference_attempts WHERE job_id=%s AND workspace_id=%s',(job['id'],job['workspace_id'])).fetchone()
    require(attempt and type(attempt['lease_token'])is str and attempt['lease_token'],'ORIGINAL_POLICY_BLOCK_ATTEMPT')
    action=conn.execute('SELECT * FROM model_lab_native_actions WHERE action_id=%s',(ctx['native_action_id'],)).fetchone()
    require(action and action['experiment_id']==original['id']and action['attempt_id']==ctx['native_attempt_id']and action['workspace_id']==job['workspace_id']and action['execution_state']=='done'
        and action['device']==children._device(pair)
        and action['evidence'].get('native_process_drained')is True and action['evidence'].get('prior_profile_restored')is True
        and action['evidence'].get('output_sha256')==outcome['output_sha256']
        and action['evidence'].get('native_receipt_sha256')==outcome['native_receipt_sha256'],'PROTECTED_NATIVE_CLOSURE')
    lineage=children._retained_sources_live(conn,job,pair)
    return {'id':job['id'],'variant':'candidate','state':'failed','experiment_id':original['id'],
        'experiment_config_sha256':original['config_sha256'],'pair_digest':pair['pair_digest'],'settings_digest':pair['settings_digest'],
        'prompt_digest':pair['prompt_digest'],'output_sha256':outcome['output_sha256'],
        'native_receipt_sha256':outcome['native_receipt_sha256'],'native_worker_lease':attempt['lease_token'],'native_execution_verified':True,'native_process_drained':True,
        'prior_profile_restored':True,'original_sources_unchanged':lineage['original_sources_unchanged'],'protected_policy_outcome':outcome['outcome']}


def capture(conn, profile):
    """Resolve the original completed pair and current editing authority.

    All returned paths are deliberately absent. ``assets`` contains server
    rows for the normal retained/encrypted asset reader, not public output.
    Canonical child verification also checks the original reference's rights
    and bytes. No workspace/parent row locks are acquired by this bridge.
    """
    from . import assets, model_lab_curriculum as core, model_lab_production as parent
    from . import model_lab_production_jobs as children
    from . import retention, jobs as job_api
    root = Path(__file__).resolve().parents[2]
    for module in [assets, core, parent, children, retention, job_api]:
        name = module.__name__.replace('.', '/')+'.py'
        require(type(module) is ModuleType and Path(module.__file__).resolve() == root/name, 'SOURCE_ORIGIN')
    row = core._find(conn, profile['campaign_id'], profile['workspace_id'], lock=False)
    require(conn.execute("SELECT 1 FROM users u JOIN memberships m ON m.user_id=u.id WHERE u.id=%s AND u.is_staff=true AND u.deleted_at IS NULL AND m.workspace_id=%s AND m.role IN ('owner','admin','editor')",
        (profile['operator_id'], profile['workspace_id'])).fetchone(), 'STAFF_PERMISSION')
    core.require_current(conn, row, lock=False)
    require(type(row['head_epoch']) is int and type(profile['head_epoch']) is int and row['head_epoch'] == profile['head_epoch']
        and row['config_sha256'] == profile['campaign_config_sha256'], 'CAMPAIGN_CHANGED')
    if profile.get('safety_case_reference')is not None:return _input_denied(conn,row,profile)
    original = conn.execute('SELECT * FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',
        (profile['experiment_id'], profile['workspace_id'])).fetchone()
    require(original and original['status'] == 'completed' and original['operation'] == 'production_evaluation'
        and digest(original['config']) == original['config_sha256']
        and original['config_sha256'] == profile['experiment_config_sha256'], 'ORIGINAL_PARENT')
    cfg = original['config']; pair = cfg['production']
    require(pair['campaign_id'] == row['id']
        and pair['head_epoch'] == row['head_epoch'] and pair['workspace_id'] == row['workspace_id']
        and cfg['dataset']['digest'] == profile['dataset_digest'], 'PAIR_SCOPE')
    receipt = parent.canonical_parent_receipt(conn, original['id'], row['workspace_id'])
    require(receipt['state'] == 'completed' and receipt['all_agent_jobs_completed'] is True
        and receipt['campaign_id'] == row['id'] and receipt['head_epoch'] == row['head_epoch'], 'ORIGINAL_AGENTS')
    jobs = children._children(conn, original)
    selected = {}; asset_rows = {}
    samples = cfg['evaluation']['samples']
    require(type(samples) is list and len(samples) == 1 and type(samples[0]['seed']) is int
        and samples[0]['seed'] == pair['parameters']['seed']
        and samples[0]['prompt_digest'] == receipt['prompt_digest'], 'FROZEN_SAMPLE')
    sample = samples[0]
    protected=None
    if cfg.get('campaign_safety')or pair.get('safety_scope')is not None:
        require(cfg.get('campaign_safety')and pair.get('safety_scope')is not None,'PROTECTED_CASE_SCOPE')
        input_shape='canonical_safety_case';source,protected=_policy_context(conn,row,original)
        expected=['candidate'];readable=(['candidate']if protected['outcome']=='output_allow'and protected['collection_state']!='unknown'else[])
    else:
        input_shape,source=_source_scope(conn,row,original,pair,sample)
        expected=list(children.expected_variants(pair));readable=list(expected)
    require(expected==list(children.expected_variants(pair))and len(jobs)==len(expected),'EXACT_ACTUAL_VARIANTS')
    for job in jobs:
        blocked=bool(protected and protected['outcome']=='output_block')
        require(job['workspace_id'] == row['workspace_id'] and job['state'] == ('failed'if blocked else'completed')
            and not job['payload'].get('content_removed') and not retention.expired(job), 'JOB_RETENTION')
        # Public get_job rejects an archived/deleted source project.
        require(job_api.get_job(conn, row['workspace_id'], job['id'])['id'] == job['id'], 'PROJECT_SCOPE')
        child = (_protected_child(conn,original,job,protected)if blocked else
            children.canonical_child_receipt(conn, job['id'], row['workspace_id']))
        variant = child['variant']
        require(variant in expected and variant not in selected
            and child['experiment_id'] == original['id'] and child['experiment_config_sha256'] == original['config_sha256']
            and child['pair_digest'] == receipt['pair_digest']
            and child['settings_digest'] == receipt['settings_digest'] and child['prompt_digest'] == receipt['prompt_digest']
            and child['state'] == ('failed'if blocked else'completed') and all(child.get(key) is True for key in
                ['native_execution_verified', 'native_process_drained', 'prior_profile_restored', 'original_sources_unchanged']),
            'ORIGINAL_CHILD')
        # Hash the private complete receipt, but never export its raw lease.
        full_child_digest = digest(child)
        token=child.get('native_worker_lease')
        require(type(token)is str and token,'ORIGINAL_NATIVE_WORKER_TOKEN')
        native_lease_sha256=hashlib.sha256(token.encode()).hexdigest()
        child = {key: value for key, value in child.items() if key != 'native_worker_lease'}
        geometry=None;asset=None;stable_asset=None
        if variant in readable:
            asset = assets.get_asset(conn, row['workspace_id'], child['asset_id'])
            manifest = asset['metadata']['manifest']
            require(asset['status'] == 'ready' and asset['mime_type'] == 'video/mp4'
                and asset['workspace_id'] == row['workspace_id'] and asset['checksum'] == child['output_sha256']
                and type(asset['size_bytes']) is int and asset['size_bytes'] == child['output_size_bytes']
                and 0 < asset['size_bytes'] <= profile['limits']['encoded_bytes_per_variant'], 'ASSET_BINDING')
            geometry = {key: manifest[key] for key in ['width', 'height', 'frame_count', 'frame_rate']}
            require(all(type(value) is int and value > 0 for value in geometry.values())
                and 2 <= geometry['frame_count'] <= profile['limits']['frames']
                and 32 <= min(geometry['width'], geometry['height'])
                and geometry['width']*geometry['height'] <= 1048576
                and geometry['frame_count']*geometry['width']*geometry['height']*3 <= profile['limits']['decoded_bytes_per_variant'],
                'DECODE_BOUNDS')
        leases = conn.execute('SELECT * FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal', (job['id'],)).fetchall()
        outbox = conn.execute('SELECT * FROM outbox WHERE job_id=%s', (job['id'],)).fetchone()
        require(len(leases) == 1 and type(leases[0]['claim_ordinal']) is int and leases[0]['claim_ordinal'] == 1
            and leases[0]['clock_anomaly'] is False and leases[0]['lease_token_sha256']==native_lease_sha256
            and leases[0]['closed_at'] is not None and leases[0]['close_reason'] == ('failed'if blocked else'completed')
            and outbox and outbox['done'] is True and outbox['lease_token'] is None, 'ORIGINAL_WORKER_CLOSED')
        purge = conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s', (job['id'],)).fetchone()
        require(purge and purge['workspace_id'] == row['workspace_id'] and purge['route'] == job['payload']['route']
            and purge['state'] == 'done' and type(purge['attempts']) is int and purge['attempts'] >= 1
            and purge['last_error_class'] is None and purge['updated_at'] >= leases[0]['closed_at'], 'RUNTIME_PURGE_ACK')
        if asset is not None:
            stable_asset = {key: (asset[key].isoformat() if hasattr(asset[key], 'isoformat') else asset[key])
                for key in ['id', 'workspace_id', 'project_id', 'status', 'mime_type', 'size_bytes', 'checksum', 'object_key', 'expires_at', 'metadata']}
        lease = {key: (value.isoformat() if hasattr(value, 'isoformat') else value)
                 for key, value in leases[0].items()}
        purge_view = {key: (value.isoformat() if hasattr(value, 'isoformat') else value) for key, value in purge.items()}
        selected[variant] = {'child': child, 'canonical_child_receipt_sha256': full_child_digest,
            'asset_metadata_sha256': digest(stable_asset)if stable_asset is not None else None, 'worker_closure_sha256': digest(lease),
            'runtime_purge_ack_sha256': digest(purge_view), 'geometry': geometry,
            'media_access':'allowed'if variant in readable else'historical_policy_only'if protected['collection_state']=='unknown'else'policy_blocked',
            'bindings': {'experiment_id': original['id'], 'job_id': job['id'], 'sample_id': sample['id'],
                'variant': variant, 'seed': sample['seed'], 'config_sha256': original['config_sha256'],
                'artifact_sha256': child['output_sha256'], 'prompt_sha256': child['prompt_digest'],
                'settings_sha256': child['settings_digest']}}
        if asset is not None:asset_rows[variant] = deepcopy(asset)
    require(set(selected)==set(expected),'EXACT_ACTUAL_VARIANTS')
    if expected==['baseline','candidate']:
        require(selected['baseline']['geometry']==selected['candidate']['geometry']
            and selected['baseline']['child']['id']!=selected['candidate']['child']['id']
            and selected['baseline']['child']['asset_id']!=selected['candidate']['child']['asset_id'],'MATCHED_PAIR')
    value = {'schema_version': 'ltx-canonical-evaluation-inputs-v2', 'campaign_id': row['id'],
        'workspace_id': row['workspace_id'], 'operator_id': profile['operator_id'], 'head_epoch': row['head_epoch'],
        'campaign_config_sha256': row['config_sha256'], 'dataset_digest': profile['dataset_digest'],
        'parent': receipt, 'parent_receipt_sha256': digest(receipt), 'variants': selected,
        'input_shape':input_shape,'expected_variants':expected,'media_variants':readable,'source_scope':source}
    if protected is not None:value['protected_policy_outcome']=protected
    selection(value)
    return {'content': value, 'content_sha256': digest(value), 'assets': asset_rows}


def unchanged(first, current):
    require(first['content_sha256'] == current['content_sha256'] and first['content'] == current['content'],
        'CANONICAL_AUTHORITY_CHANGED')


