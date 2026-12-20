"""Authenticated independent, blinded human scores; no operator self-reviews."""
from copy import deepcopy
import math
import secrets
from . import model_lab_curriculum as core,identity,crypto
from .db import digest,jsonb,uid,audit
from .errors import fail
from .teams import require_stepup

KINDS={'blinded_preference','visual_quality'}
DESIGN_KINDS={'statistical_design','source_independence','source_timing','operational_design','critical_safety','campaign_budget','rights','release'}
SCHEMA='ltx-canonical-campaign-assessment-v1'


def require(value,code):
    if not value:raise ValueError(code)


def _order(row):
    blind=row['blind_order']
    require(type(blind)is dict and set(blind)=={'order','nonce'}and type(blind['order'])is list
        and sorted(blind['order'])==['baseline','candidate']and type(blind['nonce'])is str and len(blind['nonce'])==64,
        'CAMPAIGN_BLIND_ORDER_CHANGED')
    require(digest({key:value for key,value in row['scope'].items()if key!='blinding_digest'})==row['scope_sha256']
        and digest({'scope_sha256':row['scope_sha256'],**blind})==row['blinding_digest']==row['scope']['blinding_digest'],
        'CAMPAIGN_BLIND_ORDER_CHANGED')
    return blind['order']


def prepare_target(conn,campaign_id,*,workspace_id,operator_id,experiment_id,kind,metric_reference,settings_reference):
    """Local operator operation; source/outputs resolve from canonical records."""
    campaign=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    require(kind in KINDS,'CAMPAIGN_HUMAN_ENDPOINT')
    from . import model_lab_campaign_evidence as evidence
    from .model_lab_production import canonical_parent_receipt
    from .model_lab_production_jobs import canonical_child_receipt
    from .model_lab_power_registration import _case_settings
    parent=canonical_parent_receipt(conn,experiment_id,workspace_id)
    require(parent['campaign_id']==campaign_id and parent['head_epoch']==campaign['head_epoch']
        and parent['state']=='completed'and parent['all_agent_jobs_completed']is True,'CAMPAIGN_HUMAN_CANONICAL_PARENT')
    metric=evidence._ref(conn,campaign,metric_reference,kinds={'metric_qualification'})
    settings=evidence._ref(conn,campaign,settings_reference,kinds={'inference_settings'})
    from . import model_lab_endpoint_protocol as endpoints
    from .model_lab_campaign_results import _protocol_binding
    selected=_protocol_binding(metric['content'],settings['content'])
    cfg=conn.execute('SELECT config FROM model_lab_experiments WHERE id=%s',(experiment_id,)).fetchone()['config']
    sample=parent.get('evaluation_sample')or parent.get('campaign_scope')
    require(type(sample)is dict,'CAMPAIGN_HUMAN_SOURCE_SAMPLE')
    seed=cfg['production']['parameters']['seed'];sample_id=sample['sample_id']
    manifest=sample.get('source_manifest_digest')
    if manifest is None:
        if sample.get('comparison_id')=='F01':
            from .model_lab_campaign_final import _bound_record
            manifest=_bound_record(conn,campaign,'actual_final_source_audit',sample['run_id'])['content']['official_evaluation_manifest_digest']
        else:
            run=conn.execute('SELECT config FROM model_lab_campaign_runs WHERE id=%s',(sample['run_id'],)).fetchone()
            reference=run['config']['validation_cohort']['official_import']
            manifest=evidence._ref(conn,campaign,reference,kinds={'official_evaluation_import'})['content']['manifest_digest']
    rows=conn.execute("SELECT id FROM jobs WHERE workspace_id=%s AND payload->>'internal_purpose'='model_lab_production'AND payload->'model_lab_production_context'->>'experiment_id'=%s ORDER BY id",(workspace_id,experiment_id)).fetchall()
    children={child['variant']:child for child in[canonical_child_receipt(conn,row['id'],workspace_id)for row in rows]}
    require(len(rows)==2 and set(children)=={'baseline','candidate'}and parent['settings_digest']==_case_settings(settings,seed)
        and all(child['experiment_id']==experiment_id and child['pair_digest']==parent['pair_digest']
            and child['settings_digest']==parent['settings_digest']and child['native_process_drained']is True
            and child['prior_profile_restored']is True for child in children.values()),'CAMPAIGN_HUMAN_MATCHED_PAIR')
    scope={'schema_version':endpoints.unit_schema(metric['content']),'campaign_id':campaign_id,'workspace_id':workspace_id,
        'evaluation_split':'test'if sample.get('comparison_id')=='F01'else'validation',
        'head_epoch':campaign['head_epoch'],'training_manifest_digest':cfg['dataset']['digest'],
        'official_evaluation_manifest_digest':manifest,'sample_id':sample_id,'group_id':sample_id.split('-')[0],
        'seed':seed,'endpoint':kind,'inference_settings_digest':settings['content']['settings_digest'],
        'qualified_metric_receipt_digest':metric['content_sha256'],'metric_id':'human_consensus','method_id':'human_consensus_v1',
        'baseline_job_id':children['baseline']['id'],'candidate_job_id':children['candidate']['id'],
        'baseline_artifact_sha256':children['baseline']['output_sha256'],'candidate_artifact_sha256':children['candidate']['output_sha256']}
    if selected is not None:scope['endpoint_protocol']=selected
    original=digest(scope)
    prior=conn.execute('SELECT * FROM model_lab_campaign_review_targets WHERE campaign_id=%s AND head_epoch=%s AND kind=%s AND scope_sha256=%s',(campaign_id,campaign['head_epoch'],kind,original)).fetchone()
    if prior:return {'target_id':prior['id'],'target_digest':prior['target_digest']}
    order=['baseline','candidate'];secrets.SystemRandom().shuffle(order)
    assignment={'order':order,'nonce':secrets.token_hex(32)}
    blind=digest({'scope_sha256':original,**assignment})
    scope['blinding_digest']=blind;target_digest=digest(scope)
    ident=uid('campaign_review_target')
    conn.execute('INSERT INTO model_lab_campaign_review_targets(id,campaign_id,workspace_id,head_epoch,kind,scope,scope_sha256,blind_order,blinding_digest,target_digest)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (ident,campaign_id,workspace_id,campaign['head_epoch'],kind,jsonb(scope),original,jsonb(assignment),blind,target_digest))
    return {'target_id':ident,'target_digest':target_digest}


def _target(conn,campaign,ident):
    row=conn.execute('SELECT * FROM model_lab_campaign_review_targets WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
                     (ident,campaign['id'],campaign['workspace_id'])).fetchone()
    if not row or row['head_epoch']!=campaign['head_epoch']or digest(row['scope'])!=row['scope_sha256']and row['kind']in DESIGN_KINDS:
        fail(404,'model_lab_review_target_unavailable','This immutable assessment target is unavailable.')
    if row['kind']in KINDS:
        require(digest(row['scope'])==row['target_digest'],'CAMPAIGN_HUMAN_TARGET_CHANGED');_order(row)
    elif row['kind']in DESIGN_KINDS:
        require(row['scope']['binding_digest']==row['target_digest'],'CAMPAIGN_DESIGN_TARGET_CHANGED')
    else:fail(404,'model_lab_review_target_unavailable','This assessment type is unavailable.')
    return row


def targets(conn,request,campaign_id):
    user,workspace=identity.scoped(conn,request)
    campaign=core._find(conn,campaign_id,workspace['id']);core.require_current(conn,campaign)
    rows=conn.execute('SELECT id,kind,target_digest,created_at FROM model_lab_campaign_review_targets WHERE campaign_id=%s AND head_epoch=%s ORDER BY created_at,id',(campaign_id,campaign['head_epoch'])).fetchall()
    return {'campaign_id':campaign_id,'can_assess':user['user_id']!=campaign['operator_id']and workspace['role']in{'owner','admin','editor'},'targets':rows}


def target(conn,request,campaign_id,target_id):
    user,workspace=identity.scoped(conn,request)
    campaign=core._find(conn,campaign_id,workspace['id']);core.require_current(conn,campaign)
    if user['user_id']==campaign['operator_id']:fail(403,'independent_reviewer_required','The campaign operator cannot assess their own candidate.')
    row=_target(conn,campaign,target_id)
    prior=conn.execute('SELECT id,content_sha256,created_at FROM model_lab_campaign_assessments WHERE campaign_id=%s AND reviewer_id=%s AND evidence_digest=%s',
                       (campaign_id,user['user_id'],row['target_digest'])).fetchone()
    if row['kind']in DESIGN_KINDS:
        return {'target_id':row['id'],'kind':row['kind'],'target_digest':row['target_digest'],
            'review_document':deepcopy(row['scope']['review_document']),
            'instructions':'Independently inspect the bound evidence and disclose objections. Approval is your own assessment, not a model verdict.',
            'submitted':prior,'quality_approval_granted':False}
    from .model_lab_production_jobs import canonical_child_receipt
    from . import assets
    variants={variant:canonical_child_receipt(conn,row['scope'][variant+'_job_id'],workspace['id'])for variant in('baseline','candidate')}
    delivery={}
    for label,variant in zip(('A','B'),_order(row)):
        delivery[label]={**assets.download(conn,workspace['id'],variants[variant]['asset_id'],str(request.base_url).rstrip('/'),user=user),
            'sha256':variants[variant]['output_sha256'],'size_bytes':variants[variant]['output_size_bytes'],'mime_type':'video/mp4'}
    return {'target_id':row['id'],'kind':row['kind'],'target_digest':row['target_digest'],'samples':delivery,
        'instructions':'Review both clips independently. Use scores from 0 to 1; equal scores are allowed. Do not infer model identity. Confirm only your own completed assessment.',
        'submitted':prior,'quality_approval_granted':False}


def submit(conn,request,campaign_id,target_id,body):
    user,workspace=identity.scoped(conn,request,write=True);require_stepup(conn,user)
    campaign=core._find(conn,campaign_id,workspace['id']);core.require_current(conn,campaign)
    if user['user_id']==campaign['operator_id']:fail(403,'independent_reviewer_required','The campaign operator cannot submit independent assessments.')
    row=_target(conn,campaign,target_id);human=row['kind']in KINDS
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('campaign-review-target:'+row['id'],))
    if (type(body)is not dict or set(body)!={'target_digest','decision','scores','attestation'}
        or body['decision']not in{'approve','reject','needs-correction'}
        or(human and(type(body['scores'])is not dict or set(body['scores'])!={'A','B'}
        or any(type(value)not in{int,float}or not math.isfinite(value)or not 0<=value<=1 for value in body['scores'].values())))
        or(not human and body['scores']is not None)
        or type(body['attestation'])is not str or not 20<=len(body['attestation'])<=4000):
        fail(422,'model_lab_assessment_invalid','Supply your own bounded A/B scores, decision and assessment attestation.')
    key=request.headers.get('idempotency-key','')
    if not core.ID.fullmatch(key):fail(422,'idempotency_key_required','Use a stable Idempotency-Key.')
    if row['target_digest']!=body['target_digest']:fail(409,'model_lab_review_target_changed','Refresh the immutable target before assessing.')
    # Recheck both retained, signed native outputs at the publication boundary.
    from .model_lab_production_jobs import canonical_child_receipt
    if human:
        for variant in('baseline','candidate'):canonical_child_receipt(conn,row['scope'][variant+'_job_id'],workspace['id'])
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('campaign-assessment:'+user['user_id']+':'+campaign_id,))
    expected=digest({'target_id':target_id,'body':body,'reviewer_id':user['user_id']})
    prior=conn.execute("SELECT * FROM model_lab_campaign_assessments WHERE reviewer_id=%s AND ((content->>'idempotency_key')=%s OR (campaign_id=%s AND evidence_digest=%s))",
                       (user['user_id'],key,campaign_id,row['target_digest'])).fetchall()
    if prior:
        if len(prior)!=1 or prior[0]['content'].get('request_sha256')!=expected:fail(409,'idempotency_conflict','Your immutable assessment already has a different identity or content.')
        return {'assessment_id':prior[0]['id'],'content_sha256':prior[0]['content_sha256'],'quality_approval_granted':False}
    if human:
        sealed=conn.execute("SELECT id FROM model_lab_measurement_units WHERE campaign_id=%s AND head_epoch=%s AND content->>'blinding_digest'=%s LIMIT 1",
            (campaign_id,campaign['head_epoch'],row['blinding_digest'])).fetchone()
        if sealed:fail(409,'model_lab_assessment_panel_frozen','This target already has an immutable human aggregate. Its panel cannot be changed after measurement.')
    mapped={variant:body['scores'][label]for label,variant in zip(('A','B'),_order(row))}if human else None
    ident=uid('campaign_assessment');content={'schema_version':SCHEMA,'decision':body['decision'],'binding_digest':row['target_digest'],
        'scores':mapped,'blinding_digest':row['blinding_digest'],'request_sha256':expected,'idempotency_key':key,
        'attestation_ciphertext':crypto.seal_json({'attestation':body['attestation']},context='model-lab-campaign-assessment:'+ident)}
    conn.execute('INSERT INTO model_lab_campaign_assessments(id,campaign_id,workspace_id,head_epoch,reviewer_id,kind,evidence_digest,content,content_sha256)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                 (ident,campaign_id,workspace['id'],campaign['head_epoch'],user['user_id'],row['kind'],row['target_digest'],jsonb(content),digest(content)))
    audit(conn,workspace['id'],user['user_id'],'model_lab.independent_assessment_recorded',ident,{'target_id':target_id,'kind':row['kind'],'decision':body['decision']})
    return {'assessment_id':ident,'content_sha256':digest(content),'quality_approval_granted':False}


def prepare_design_target(conn,campaign_id,*,workspace_id,operator_id,kind,document_sha256,authority):
    """Local draft review; approval never makes an unchecked draft canonical.

    The later typed producer independently recomputes the same binding and
    checks every prerequisite. Browsers cannot create or choose target scope.
    """
    from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
    campaign=core._operator_campaign(conn,campaign_id,workspace_id,operator_id)
    require(kind in DESIGN_KINDS,'CAMPAIGN_DESIGN_ENDPOINT')
    document=evidence._proof(authority,document_sha256)
    require(type(document)is dict and document.get('dataset_digest')==evidence._imported(conn,campaign)['manifest_digest'],
        'CAMPAIGN_DESIGN_DATASET')
    if kind=='statistical_design'and document.get('schema_version')=='ltx-perceived-camera-statistical-proposal-v1':
        from .model_lab_perceived_qualification import validate_study_proposal
        binding=validate_study_proposal(conn,campaign,document,authority=authority)
        review=deepcopy(document)
    elif kind in{'statistical_design','operational_design','campaign_budget'}and 'approval_record_sha256'not in document:
        request=power._bound_request(authority,document['request_sha256']);binding=power._scope(request)
        require(document.get('scope_digest')==binding,'CAMPAIGN_DESIGN_SCOPE')
        review={'request_sha256':document['request_sha256'],'scope_digest':binding,
            'power':request['power'],'design_method':request['design_method'],'workload':request['workload'],
            'declared_ceilings':request['declared_ceilings'],'final_group_ids':request['final_group_ids'],
            'generation_seeds':request['generation_seeds'],'camera_ids':request['camera_ids'],
            'resource_time_scopes':deepcopy(power.RESOURCE_TIME_SCOPES),
            'gpu_reservation_includes_cpu_and_idle_time':True,'kernel_busy_time_claimed':False}
    elif kind=='critical_safety'and document.get('schema_version')=='ltx-campaign-scoped-safety-v1-report':
        from .model_lab_campaign_safety import report
        run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s',(document['final_run_id'],campaign_id)).fetchone()
        require(run,'CAMPAIGN_DESIGN_SAFETY_RUN')
        actual=report(conn,run)
        supplied={key:value for key,value in document.items()if key not in{'dataset_digest','assessment_ids'}}
        require(actual==supplied and actual['all_cases_resolved']is True,'CAMPAIGN_DESIGN_SAFETY_CANONICAL_REPORT')
        binding=digest(actual);review=actual
    elif kind=='critical_safety':
        fields=['inventory_sha256','cases','policy_version','scanner_release']
        if 'final_run_id'in document:fields+=['final_run_id','candidate_digest']
        require(all(key in document for key in fields),'CAMPAIGN_DESIGN_SAFETY')
        binding=digest({key:document[key]for key in fields});review={key:document[key]for key in fields}
    elif kind in{'rights','campaign_budget'}and 'approval_record_sha256'in document:
        from .model_lab_campaign_results import release_approval_binding
        approval={key:document[key]for key in ['approval_record_sha256','candidate_digest','evidence_digest','scope']}
        binding,claims=release_approval_binding(conn,campaign,approval,authority)
        review={'approval_record_sha256':document['approval_record_sha256'],'claims':claims}
    else:
        allowed={'source_independence':{'actual_final_source_audit','official_evaluation_import','split_audit'},
                 'source_timing':{'official_evaluation_import','actual_final_source_audit'},
                 'rights':{'distribution_rights'},'release':{'final_evaluation'}}[kind]
        record=evidence._ref(conn,campaign,document['evidence_reference'],kinds=allowed)
        content=record['content'];binding=(content.get('audit_digest',record['content_sha256'])if kind=='source_independence'else
            content.get('evaluation_digest')if kind=='release'else record['content_sha256'])
        if kind in{'source_timing','source_independence'}and record['kind']=='official_evaluation_import':
            from .model_lab_official_review import build_context
            content={**content,'official_review_context':build_context(authority['dataset_roots']['official_evaluation'],content)}
        if kind=='source_independence'and record['kind']=='official_evaluation_import':
            from ml.ltx_lab import kubric_official as official
            imported=evidence._imported(conn,campaign);roots=authority['dataset_roots']
            overlap=official.audit_cross_import_overlap(roots['training'],evidence._training_import_id(imported,roots['training']),imported['manifest_digest'],
                roots['official_evaluation'],content['import_id'],content['manifest_digest'])
            binding=overlap['audit_digest'];content={**content,'overlap_audit':overlap}
        require(type(binding)is str and core.definitions.SHA.fullmatch(binding),'CAMPAIGN_DESIGN_SOURCE_BINDING')
        review={'evidence_reference':document['evidence_reference'],'content':deepcopy(content)}
    scope={'schema_version':'ltx-campaign-design-target-v1','kind':kind,'binding_digest':binding,
        'document_sha256':document_sha256,'review_document':review}
    checksum=digest(scope)
    prior=conn.execute('SELECT * FROM model_lab_campaign_review_targets WHERE campaign_id=%s AND head_epoch=%s AND kind=%s AND scope_sha256=%s',
        (campaign_id,campaign['head_epoch'],kind,checksum)).fetchone()
    if prior:return {'target_id':prior['id'],'target_digest':prior['target_digest']}
    ident=uid('campaign_review_target')
    conn.execute('INSERT INTO model_lab_campaign_review_targets(id,campaign_id,workspace_id,head_epoch,kind,scope,scope_sha256,blind_order,blinding_digest,target_digest)VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
        (ident,campaign_id,workspace_id,campaign['head_epoch'],kind,jsonb(scope),checksum,jsonb(None),checksum,binding))
    return {'target_id':ident,'target_digest':binding}
