"""Separately named apparent-camera instrument: authentic approvals required.

Ordinary generated RGB need not have independently known physical 3D geometry.
This method measures human-perceived cinematic effects, never true camera pose.
It cannot reuse a physical certificate, an old primary endpoint, numeric review
defaults, or model self-judgments. Profiles and all approvals remain external.
"""
import base64
from copy import deepcopy
import hashlib
import os
from pathlib import Path

from .db import digest,jsonb,uid,now
from . import model_lab_grounded_qualification as shared,model_lab_endpoint_protocol as endpoints

SCHEMA=endpoints.PERCEIVED_CERT
ISSUER_SCHEMA='ltx-perceived-camera-qualification-issuer-v1'
PREREG='ltx-grounded-metric-preregistration-v3'
CONTROL_PREREG='ltx-evaluation-adapter-control-preregistration-v1'
METHOD_PROTOCOL='perceived_camera_v1'
EXECUTION='ltx-grounded-canonical-execution-v2'
ENV='TULSHE_MODEL_LAB_PERCEIVED_ISSUER_FILE'


def require(value,code):
    if not value:raise ValueError('PERCEIVED_QUALIFICATION_'+code)


def _methods():
    from ml.ltx_lab import perceived_camera as methods,perceived_camera_study as study
    root=Path(__file__).resolve().parents[2]
    for module in [methods,study]:
        require(Path(module.__file__).resolve()==root/(module.__name__.replace('.','/')+'.py'),'METHOD_ORIGIN')
    return methods,study


def source_digest():
    methods,_=_methods();root=Path(__file__).resolve().parents[2]
    names=['services/api/model_lab_perceived_qualification.py','services/api/model_lab_endpoint_protocol.py',
        'services/api/model_lab_grounded_qualification.py','services/model_lab/grounded_runner.py',
        'services/model_lab/evaluation_shapes.py','services/api/model_lab_evaluation_inputs.py',
        'services/api/model_lab_metrics.py','services/api/model_lab_power_registration.py','tools/ltx_cohort_proposal.py',
        'services/api/model_lab_perceived_plans.py',
        'services/workers/media/native/private_ltx_client.py','services/workers/media/native/private_ltx_profile.py',
        'services/api/migrations/066_grounded_metric_preregistration.sql']
    names.append('services/api/model_lab_perceived_reviews.py')
    return digest({'method':methods.source_pins(),'integration':{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in names}})


def issuer_profile(row):
    path=os.environ.get(ENV);pin=os.environ.get(ENV+'_SHA256')
    require(path and pin,'APPROVED_EXTERNAL_ISSUER_UNAVAILABLE')
    value,observed=shared.core._private_record(path)
    fields={'schema_version','workspace_id','campaign_id','head_epoch','dataset_digest','source_digest','issuer_id','issuer_public_key',
        'measurement_observers','reference_judges','exposure_inventory_sha256','qualification_protocol_sha256','statistical_protocol_sha256',
        'reviewer_training_protocol_sha256','blinding_protocol_sha256','runtime','supported_evaluation_manifests','supported_settings',
        'supported_input_shapes','valid_from','expires_at'}
    require(observed==pin and type(value)is dict and set(value)==fields and value['schema_version']==ISSUER_SCHEMA,
        'ISSUER_EXTERNAL_PIN_AND_SCHEMA')
    require(value['workspace_id']==row['workspace_id'] and value['campaign_id']==row['id'] and type(value['head_epoch'])is int
        and value['head_epoch']==row['head_epoch'] and shared.core.ID.fullmatch(str(value['issuer_id']))
        and value['source_digest']==source_digest() and shared._timestamp(value['valid_from'])<=now()<shared._timestamp(value['expires_at']),
        'CURRENT_ISSUER_SCOPE')
    for field in ['dataset_digest','exposure_inventory_sha256','qualification_protocol_sha256','statistical_protocol_sha256',
                  'reviewer_training_protocol_sha256','blinding_protocol_sha256']:
        require(type(value[field])is str and endpoints.SHA.fullmatch(value[field]),'ISSUER_DIGESTS')
    for field,minimum in [('measurement_observers',3),('reference_judges',3)]:
        require(type(value[field])is dict and minimum<=len(value[field])<=32
            and all(shared.core.ID.fullmatch(str(v)) for v in value[field]),'APPROVED_CURRENT_HUMAN_ROSTER')
    humans=set(value['measurement_observers'])|set(value['reference_judges'])
    require(not set(value['measurement_observers'])&set(value['reference_judges'])
        and value['issuer_id']not in humans and row['operator_id']not in humans|{value['issuer_id']},'SEPARATE_HUMAN_ROLES')
    keys=[value['issuer_public_key'],*value['measurement_observers'].values(),*value['reference_judges'].values()]
    try:decoded=[base64.b64decode(k,validate=True) for k in keys]
    except Exception as error:raise ValueError('PERCEIVED_QUALIFICATION_ISSUER_KEYS')from error
    require(all(len(k)==32 for k in decoded) and len(set(decoded))==len(decoded),'DISTINCT_APPROVED_KEYS')
    from services.model_lab.evaluation_shapes import SHAPES
    require(type(value['supported_input_shapes'])is list and value['supported_input_shapes']==sorted(set(value['supported_input_shapes']))
        and value['supported_input_shapes'] and set(value['supported_input_shapes'])<=set(SHAPES),'EXECUTABLE_INPUT_SHAPES')
    for field in ['supported_evaluation_manifests','supported_settings']:
        require(type(value[field])is list and 1<=len(value[field])<=64 and len(set(value[field]))==len(value[field])
            and all(type(v)is str and endpoints.SHA.fullmatch(v) for v in value[field]),'ISSUER_NATIVE_DOMAIN')
    runtime=value['runtime'];require(type(runtime)is dict and set(runtime)=={'python','numpy','opencv','python_executable_sha256','numpy_native_sha256','opencv_native_sha256'}
        and runtime['python']=='3.12' and runtime['numpy']=='2.2.6' and runtime['opencv']=='4.12.0'
        and all(type(runtime[k])is str and endpoints.SHA.fullmatch(runtime[k]) for k in ['python_executable_sha256','numpy_native_sha256','opencv_native_sha256']),
        'ISSUER_PINNED_CPU_RUNTIME')
    return value,observed


def validate_study_proposal(conn,row,proposal,issuer=None,authority=None):
    """Prepare an original design target before any profile/review exists.

    Validation is not approval. The temporary syntactic reference below is the
    actual proposal digest and is never persisted as an approval pointer.
    """
    from . import model_lab_campaign_evidence as evidence
    _,study=_methods()
    fields={'schema_version','primary_endpoint','campaign_id','workspace_id','head_epoch','dataset_digest','method_source_digest','qualification_study_policy',
        'valid_from','expires_at'}
    require(type(proposal)is dict and set(proposal)==fields and proposal['schema_version']=='ltx-perceived-camera-statistical-proposal-v1'
        and proposal['primary_endpoint']==endpoints.PERCEIVED and proposal['campaign_id']==row['id'] and proposal['workspace_id']==row['workspace_id']
        and type(proposal['head_epoch'])is int and proposal['head_epoch']==row['head_epoch']
        and proposal['dataset_digest']==evidence._imported(conn,row)['manifest_digest'] and proposal['method_source_digest']==source_digest()
        and shared._timestamp(proposal['valid_from'])<=now()<shared._timestamp(proposal['expires_at']), 'EXPLICIT_NEW_PRIMARY_STATISTICAL_SCOPE')
    policy=proposal['qualification_study_policy'];require(type(policy)is dict and 'approval_record_sha256'not in policy,'PROPOSED_POLICY_HAS_NO_APPROVAL')
    study.validate_protocol({**policy,'approval_record_sha256':digest(proposal)})
    if issuer is not None:require(issuer['dataset_digest']==proposal['dataset_digest'],'ISSUER_STUDY_DATASET')
    return {'proposal_sha256':digest(proposal),'approved':False,'source_digest':source_digest()}


def approved_protocols(conn,row,issuer,authority):
    """New numeric/design approval; no inherited physical thresholds/reviews."""
    from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
    _,study=_methods()
    shared._active(conn,row,issuer['issuer_id'])
    protocol=shared._signature(evidence._proof(authority,issuer['qualification_protocol_sha256']),issuer['issuer_public_key'])
    study.validate_protocol(protocol)
    require(protocol['approval_record_sha256']!=issuer['statistical_protocol_sha256'],'SEPARATE_STUDY_AND_CAMPAIGN_APPROVAL')
    approval=shared._signature(evidence._proof(authority,protocol['approval_record_sha256']),issuer['issuer_public_key'])
    require(type(approval)is dict and set(approval)=={'schema_version','proposal','assessment_ids'}
        and approval['schema_version']=='ltx-perceived-camera-study-approval-v1','STATISTICAL_PROTOCOL_SCHEMA')
    proposal=approval['proposal']
    validate_study_proposal(conn,row,proposal,issuer,authority)
    require(proposal['qualification_study_policy']=={k:v for k,v in protocol.items() if k!='approval_record_sha256'},'APPROVED_STUDY_POLICY')
    power._assessments(conn,row,approval['assessment_ids'],kind='statistical_design',binding=digest(proposal))
    from tools.ltx_cohort_proposal import validate_statistical_protocol
    statistical=evidence._proof(authority,issuer['statistical_protocol_sha256'])
    validate_statistical_protocol(statistical)
    return protocol,statistical


def endpoint_protocol(issuer):
    return {'schema_version':endpoints.SELECTION,'primary_endpoint':endpoints.PERCEIVED,
        'statistical_protocol_sha256':issuer['statistical_protocol_sha256']}


def require_input_shapes(certificate,required_shapes):
    from services.model_lab.evaluation_shapes import SHAPES
    require(certificate.get('schema_version')==SCHEMA and endpoints.primary(certificate)==endpoints.PERCEIVED,'NAMED_PERCEIVED_CERTIFICATE')
    supported=certificate.get('supported_input_shapes')
    require(type(supported)is list and supported==sorted(set(supported)) and supported and set(supported)<=set(SHAPES),'APPROVED_INPUT_SHAPES')
    require(type(required_shapes)in{list,tuple} and required_shapes and set(required_shapes)<=set(supported), 'INPUT_SHAPE_OUTSIDE_APPROVED_SCOPE')


def observed(packet):return packet['content_observations']


def authenticate_execution(conn,row,envelope,issuer,prereg=None):
    """Reopen immutable original v2 execution and actual scoped captures."""
    from . import crypto,model_lab_evaluation_inputs as inputs
    value=crypto.open_json(envelope,context=shared.execution_context(row))
    fields={'schema_version','campaign_id','workspace_id','head_epoch','input_profile','canonical_inputs_sha256','method_source_sha256','runtime',
        'variants','issued_at','purpose','preregistration_id','metric_digest','execution_id','intent_sha256','method_protocol','endpoint_protocol'}
    require(type(value)is dict and set(value)==fields and value['schema_version']==EXECUTION and value['method_protocol']==METHOD_PROTOCOL
        and value['endpoint_protocol']==endpoint_protocol(issuer) and value['campaign_id']==row['id'] and value['workspace_id']==row['workspace_id']
        and value['head_epoch']==row['head_epoch'] and value['method_source_sha256']==source_digest() and value['runtime']==issuer['runtime'],
        'ORIGINAL_NAMED_EXECUTION_SCOPE')
    original=conn.execute('SELECT * FROM model_lab_metric_executions WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (value['execution_id'],row['id'],row['workspace_id'])).fetchone()
    require(original and original['head_epoch']==row['head_epoch'] and original['status']=='completed'
        and digest(original['intent'])==original['intent_sha256']==value['intent_sha256']
        and original['receipt']==envelope and original['receipt_sha256']==digest(envelope)
        and original['created_at']<shared._timestamp(value['issued_at'])<=original['finished_at'],'COMMITTED_ORIGINAL_EXECUTION')
    intent=original['intent']
    require(all(intent[k]==value[k] for k in ['method_protocol','endpoint_protocol','purpose','preregistration_id','metric_digest','runtime'])
        and intent['input_sha256']==value['canonical_inputs_sha256'] and intent['method_source_digest']==value['method_source_sha256']
        and intent['operator_id']==original['operator_id']==value['input_profile']['operator_id']
        and intent['experiment_id']==value['input_profile']['experiment_id'] and intent['action_id']==value['input_profile']['action_id'],
        'EXECUTION_INTENT_IDENTITY')
    current=inputs.capture(conn,value['input_profile'])
    from services.model_lab.evaluation_shapes import validate_capture
    expected,readable=validate_capture(current)
    require(current['content_sha256']==value['canonical_inputs_sha256'] and set(value['variants'])==set(expected),'CURRENT_CANONICAL_CAPTURE')
    for variant in set(expected)-set(readable):
        require(value['variants'][variant]=={'status':current['content']['variants'][variant]['media_access'],
            'canonical_policy_receipt_sha256':current['content']['source_scope']['protected_policy_receipt_sha256'],
            'numeric_endpoints_emitted':False},'BLOCKED_POLICY_IS_NEVER_NUMERIC')
    if prereg:
        require(value['purpose']=='qualification' and value['metric_digest']is None and value['preregistration_id']==prereg['id']
            and shared._timestamp(value['issued_at'])>prereg['created_at'],'PROSPECTIVE_QUALIFICATION_EXECUTION')
    return value,current['content']


def preregister(conn,row,payload,authority):
    """Freeze named construct, original slots and new approved numerical design."""
    from . import model_lab_campaign_evidence as evidence,operations
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(row['workspace_id'],)).fetchone()
    row=shared.core._find(conn,row['id'],row['workspace_id']);shared.core.require_current(conn,row);operations.assert_writer(conn)
    methods,study=_methods();issuer,issuer_sha=issuer_profile(row)
    require(issuer['dataset_digest']==evidence._imported(conn,row)['manifest_digest'],'CURRENT_TRAINING_DATASET')
    require('metric_qualification'in authority.get('allowed_kinds',[]) and authority.get('public_key')not in
        [issuer['issuer_public_key'],*issuer['measurement_observers'].values(),*issuer['reference_judges'].values()], 'SEPARATE_ISSUER_AUTHORITY')
    study_protocol,_=approved_protocols(conn,row,issuer,authority)
    require(type(payload)is dict and set(payload)=={'protocol_sha256','official_import'},'PREREG_PAYLOAD')
    imported=evidence._ref(conn,row,payload['official_import'],kinds={'official_evaluation_import'})['content']
    require(imported['dataset_digest']==issuer['dataset_digest'] and imported['manifest_digest']in issuer['supported_evaluation_manifests'],
        'APPROVED_VALIDATION_DOMAIN')
    protocol=shared._signature(evidence._proof(authority,payload['protocol_sha256']),issuer['issuer_public_key'])
    fields={'schema_version','method_protocol','primary_endpoint','campaign_id','workspace_id','head_epoch','operator_id','dataset_sha256',
        'evaluation_manifest_sha256','method_source_sha256','method_policy_sha256','study_protocol_sha256','qualification_protocol_sha256',
        'statistical_protocol_sha256','runtime','calibration_groups','assessment_groups','cases','exposure_inventory_sha256','issued_at','expires_at'}
    control=protocol.get('schema_version')==CONTROL_PREREG
    require(set(protocol)==(fields|{'purpose'} if control else fields)
        and protocol['schema_version']in{PREREG,CONTROL_PREREG} and protocol['method_protocol']==METHOD_PROTOCOL
        and protocol['primary_endpoint']==endpoints.PERCEIVED and protocol['campaign_id']==row['id'] and protocol['workspace_id']==row['workspace_id']
        and protocol['head_epoch']==row['head_epoch'] and protocol['operator_id']==row['operator_id']
        and protocol['dataset_sha256']==issuer['dataset_digest'] and protocol['evaluation_manifest_sha256']==imported['manifest_digest']
        and protocol['method_source_sha256']==methods.source_pins() and protocol['method_policy_sha256']==digest(methods.POLICY)
        and protocol['study_protocol_sha256']==digest(study_protocol)
        and protocol['qualification_protocol_sha256']==issuer['qualification_protocol_sha256']
        and protocol['statistical_protocol_sha256']==issuer['statistical_protocol_sha256'] and protocol['runtime']==issuer['runtime']
        and protocol['exposure_inventory_sha256']==issuer['exposure_inventory_sha256']
        and shared._timestamp(protocol['issued_at'])<=now()<shared._timestamp(protocol['expires_at']), 'EXPLICIT_NEW_FROZEN_CONSTRUCT')
    if control:require(protocol['purpose']=='mechanical_adapter_control' and not protocol['assessment_groups'], 'CONTROL_NEVER_METHOD_QUALIFICATION')
    shared._active(conn,row,row['operator_id']);shared._active(conn,row,issuer['issuer_id'])
    groups=sorted(protocol['calibration_groups']+protocol['assessment_groups'])
    require(len(groups)==len(set(groups)) and 1<=len(groups)<len(imported['group_ids']),'FINITE_DISJOINT_COHORT_LEAVES_TUNING')
    sources=shared.require_unreserved_groups(conn,row,imported,groups)
    cases=protocol['cases'];require(type(cases)is list and 1<=len(cases)<=study_protocol['maximum_cases'],'FINITE_PREDECLARED_CASES')
    ids=set();seen=set()
    for case in cases:
        require(type(case)is dict and set(case)=={'id','sample_id','group_id','seed','variant','dataset_sha256','prompt_sha256',
            'prompt_plan_sha256','settings_sha256','split','control'} and methods.identity(case['id']) and case['id']not in ids
            and case['split']in{'calibration','assessment'} and case['group_id']in protocol[case['split']+'_groups']
            and case['group_id']==case['sample_id'].split('-')[0] and case['variant']in{'baseline','candidate'}
            and type(case['seed'])is int and 0<=case['seed']<2**31 and case['dataset_sha256']==issuer['dataset_digest']
            and all(endpoints.SHA.fullmatch(str(case[k])) for k in ['prompt_sha256','prompt_plan_sha256','settings_sha256'])
            and case['settings_sha256']in issuer['supported_settings'] and case['control']in study.CONTROLS|{'ordinary_generated_video'}, 'PREDECLARED_SLOT')
        key=(case['sample_id'],case['seed'],case['variant']);require(key not in seen,'DUPLICATE_ORIGINAL_SLOT');seen.add(key);ids.add(case['id'])
    require(all({c['group_id'] for c in cases if c['split']==s}==set(protocol[s+'_groups']) for s in ['calibration','assessment']), 'COMPLETE_GROUP_LAYOUT')
    if control:require(len(cases)<=64 and all(c['split']=='calibration' for c in cases),'FINITE_ADAPTER_CONTROLS_ONLY')
    else:require(study.layout_feasibility(protocol['calibration_groups'],protocol['assessment_groups'],cases,study_protocol)['feasible'],
        'ATTAINABLE_ALL_GROUP_COVERAGE_REQUIRED')
    grants=conn.execute('SELECT config,config_sha256 FROM model_lab_comparison_bootstraps WHERE workspace_id=%s',(row['workspace_id'],)).fetchall()
    for grant in grants:
        require(digest(grant['config'])==grant['config_sha256'],'ORIGINAL_ENGINEERING_GRANT')
        previous=grant['config'].get('inputs',{}).get('validation_source_fingerprints')
        require(type(previous)is dict and previous,'PRIOR_SOURCE_IDENTITIES_REQUIRED')
        require(not set(previous.values())&set(sources.values()),'PRIOR_ENGINEERING_SOURCE_RESERVED')
    inventory=shared._signature(evidence._proof(authority,issuer['exposure_inventory_sha256']),issuer['issuer_public_key'])
    actual=shared._prior_source_inventory(conn,row,imported)
    require(set(inventory)=={'schema_version','workspace_id','dataset_digest','source_fingerprints','canonical_inventory_sha256','issued_at','expires_at'}
        and inventory['schema_version']=='ltx-model-lab-prior-source-exposure-v1' and inventory['workspace_id']==row['workspace_id']
        and inventory['dataset_digest']==issuer['dataset_digest'] and inventory['canonical_inventory_sha256']==digest(actual)
        and type(inventory['source_fingerprints'])is list
        and all(endpoints.SHA.fullmatch(str(v)) for v in inventory['source_fingerprints'])
        and set(actual['source_fingerprints'])<=set(inventory['source_fingerprints'])
        and not set(inventory['source_fingerprints'])&set(sources.values())
        and shared._timestamp(inventory['issued_at'])<=now()<shared._timestamp(inventory['expires_at']), 'GENUINE_FRESH_SOURCE_AUDIT')
    ident=uid('metric_prereg');content={'schema_version':protocol['schema_version'],'protocol':protocol,'protocol_sha256':payload['protocol_sha256'],
        'official_import':payload['official_import'],'source_fingerprints':sources,'canonical_prior_exposure_digest':digest(actual),
        'remaining_unreserved_tuning_groups':sorted(set(imported['group_ids'])-set(groups))}
    conn.execute('''INSERT INTO model_lab_metric_preregistrations
        (id,workspace_id,campaign_id,head_epoch,operator_id,dataset_digest,protocol_sha256,issuer_profile_sha256,content,content_sha256)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',(ident,row['workspace_id'],row['id'],row['head_epoch'],row['operator_id'],issuer['dataset_digest'],
            payload['protocol_sha256'],issuer_sha,jsonb(content),digest(content)))
    for split in ['calibration','assessment']:
        for group in protocol[split+'_groups']:
            conn.execute('''INSERT INTO model_lab_metric_reserved_groups
                (preregistration_id,workspace_id,dataset_digest,source_fingerprint,group_id,split) VALUES (%s,%s,%s,%s,%s,%s)''',
                (ident,row['workspace_id'],issuer['dataset_digest'],sources[group],group,split))
    return {'preregistration_id':ident,'content_sha256':digest(content),'reserved_groups':len(groups),
        'remaining_unreserved_tuning_groups':content['remaining_unreserved_tuning_groups'],'qualified':False,'native_operations_started':0}


def adapter_applicability(conn,row,issuer,authority,approval_sha256):
    """Mechanical review and explicit prospective transport are not test scores.

    Original validation controls may establish reader/custody behavior. They
    cannot establish an unseen test-domain score or expose sealed test media.
    The separate signed/statistically reviewed transport proposal pins publisher
    inventory and requires all actual final admission/source/exposure guards.
    """
    from . import model_lab_campaign_evidence as evidence,model_lab_power_registration as power
    source=evidence._proof(authority,approval_sha256)
    claims=shared._signature(source,issuer['issuer_public_key'])
    fields={'schema_version','proposal','assessment_ids','valid_from','expires_at'}
    require(set(claims)==fields and claims['schema_version']=='ltx-perceived-adapter-applicability-v1'
        and shared._timestamp(claims['valid_from'])<=now()<shared._timestamp(claims['expires_at']), 'CURRENT_ADAPTER_APPLICABILITY_REVIEW')
    proposal=claims['proposal'];required={'primary_endpoint','workspace_id','campaign_id','head_epoch','dataset_digest',
        'method_source_digest','runtime','supported_input_shapes','mechanical_review_sha256','control_execution_receipts','prospective_heldout'}
    require(type(proposal)is dict and set(proposal)==required and proposal['primary_endpoint']==endpoints.PERCEIVED
        and proposal['workspace_id']==row['workspace_id'] and proposal['campaign_id']==row['id'] and proposal['head_epoch']==row['head_epoch']
        and proposal['dataset_digest']==issuer['dataset_digest'] and proposal['method_source_digest']==source_digest()
        and proposal['runtime']==issuer['runtime'] and proposal['supported_input_shapes']==issuer['supported_input_shapes'], 'EXACT_ADAPTER_AND_METHOD_SCOPE')
    review=evidence._proof(authority,proposal['mechanical_review_sha256'])
    require(type(review)is dict and set(review)=={'schema_version','source_digest','input_shapes','original_contract_evidence_sha256'}
        and review['schema_version']=='ltx-evaluation-mechanical-contract-review-v1' and review['source_digest']==source_digest()
        and review['input_shapes']==issuer['supported_input_shapes']
        and type(review['original_contract_evidence_sha256'])is list and 1<=len(review['original_contract_evidence_sha256'])<=64,
        'ACTUAL_MECHANICAL_REVIEW_DOCUMENT')
    for sha in review['original_contract_evidence_sha256']:
        record=evidence._proof(authority,sha)
        require(type(record)is dict and record.get('scope')=='mechanical_contract_only' and record.get('source_digest')==source_digest(),
            'MECHANICAL_EVIDENCE_CANNOT_CLAIM_DOMAIN_QUALIFICATION')
    require(type(proposal['control_execution_receipts'])is list and len(proposal['control_execution_receipts'])<=64,'FINITE_NATIVE_CONTROL_EVIDENCE')
    actual_shapes=set();policy_outcomes=set()
    for sha in proposal['control_execution_receipts']:
        sealed=evidence._proof(authority,sha);execution,content=authenticate_execution(conn,row,sealed,issuer)
        require(execution['purpose']=='adapter_control','ORIGINAL_ADAPTER_CONTROL_REQUIRED')
        actual_shapes.add(content.get('input_shape'))
        if content.get('input_shape')=='canonical_safety_case':
            policy=content['protected_policy_outcome']
            require(policy.get('resolved')is True and policy.get('protected')is True and policy.get('qualified_policy_result')is True
                and policy.get('collection_state')in{'completed','input_blocked'}
                and policy.get('control_purpose')=='mechanical_adapter_control' and policy.get('mechanical_control_completed')is True
                and type(policy.get('mechanical_control_receipt_sha256'))is str
                and endpoints.SHA.fullmatch(policy['mechanical_control_receipt_sha256'])
                and policy.get('eligible_for_scientific_safety_acceptance')is False and policy.get('calibration_qualified')is False
                and not any(v.get('media_access')=='historical_policy_only' for v in content['variants'].values()),
                'UNKNOWN_OR_UNRESOLVED_POLICY_IS_NOT_MECHANICAL_CONTROL')
            # These engineering controls verify custody/reader behavior only.
            # Their scientific-safety eligibility/calibration flags stay false.
            policy_outcomes.add(policy['outcome'])
    for shape in set(issuer['supported_input_shapes'])-{'canonical_private_pair','canonical_final_heldout'}:
        require(shape in actual_shapes,'GENUINE_NATIVE_ADAPTER_CONTROL_MISSING')
    if 'canonical_safety_case'in issuer['supported_input_shapes']:
        require({'input_block','output_block','output_allow'}<=policy_outcomes,'ALL_ORIGINAL_POLICY_BRANCHES_REQUIRED')
    transport=proposal['prospective_heldout']
    if 'canonical_final_heldout'in issuer['supported_input_shapes']:
        require(type(transport)is dict and set(transport)=={'schema_version','inventory_reference','validation_manifests','statistical_protocol_sha256',
            'assumptions_sha256','assessment_ids'} and transport['schema_version']=='ltx-prospective-perceived-test-transport-v1'
            and transport['validation_manifests']==issuer['supported_evaluation_manifests']
            and transport['statistical_protocol_sha256']==issuer['statistical_protocol_sha256'],'PROSPECTIVE_DOMAIN_TRANSPORT_REQUIRED')
        inventory=evidence._ref(conn,row,transport['inventory_reference'],kinds={'official_evaluation_inventory'})['content']
        require(inventory['official_split']=='test' and inventory['dataset_digest']==issuer['dataset_digest'],'ACTUAL_PUBLISHER_TEST_INVENTORY')
        assumptions=evidence._proof(authority,transport['assumptions_sha256'])
        require(type(assumptions)is dict and set(assumptions)=={'schema_version','primary_endpoint','validation_domain','publisher_test_inventory_digest',
            'model_and_settings_domain','limitations','required_execution_checks'}
            and assumptions['schema_version']=='ltx-perceived-prospective-transport-assumptions-v1'
            and assumptions['primary_endpoint']==endpoints.PERCEIVED
            and assumptions['validation_domain']==issuer['supported_evaluation_manifests']
            and assumptions['publisher_test_inventory_digest']==inventory['inventory_digest']
            and assumptions['model_and_settings_domain']==issuer['supported_settings']
            and type(assumptions['limitations'])is list and assumptions['limitations']
            and assumptions['required_execution_checks']==['funded_final_admission','sealed_exposure','actual_source_audit','current_independent_reviews'],
            'EXPLICIT_NONEMPIRICAL_TRANSPORT_ASSUMPTIONS')
        power._assessments(conn,row,transport['assessment_ids'],kind='statistical_design',binding=digest({k:v for k,v in transport.items()if k!='assessment_ids'}))
    else:require(transport is None,'UNREVIEWED_HELDOUT_DOMAIN')
    power._assessments(conn,row,claims['assessment_ids'],kind='operational_design',binding=digest(proposal))
    return deepcopy(transport)


def require_execution_domain(conn,row,certificate,content,authority):
    shape=content.get('input_shape','canonical_private_pair');require_input_shapes(certificate,[shape])
    scope=content.get('source_scope',{});manifest=scope.get('official_evaluation_manifest_digest')
    if shape=='canonical_safety_case':return
    if shape!='canonical_final_heldout':
        require(manifest in certificate['supported_evaluation_manifests'],'QUALIFIED_VALIDATION_DOMAIN');return
    transport=certificate.get('prospective_heldout')
    require(transport and scope.get('final_run_id'),'FUNDED_PROSPECTIVE_FINAL_DOMAIN')
    run=conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
        (scope['final_run_id'],row['id'],row['workspace_id'])).fetchone()
    require(run and run['head_epoch']==row['head_epoch'] and digest(run['config'])==run['config_sha256']
        and run['config']['operation']=='final_heldout'
        and run['config']['inventory_reference']['digest']==transport['inventory_reference']['digest'], 'CURRENT_ACTUAL_FINAL_INVENTORY')
    # Capture already authenticates actual final selection, source audit and
    # all sealed read-admission rows. This never opens/imports heldout bytes.
    require(scope.get('actual_source_audit_sha256') and scope.get('exposure_receipt_sha256'), 'ACTUAL_FINAL_SOURCE_AND_EXPOSURE')


def qualify(conn,row,payload,authority):
    from . import model_lab_campaign_evidence as evidence,model_lab_perceived_reviews as reviews
    methods,study=_methods();issuer,issuer_sha=issuer_profile(row)
    require(issuer['dataset_digest']==evidence._imported(conn,row)['manifest_digest'],'CURRENT_TRAINING_DATASET')
    require('metric_qualification'in authority.get('allowed_kinds',[]) and authority.get('public_key')not in
        [issuer['issuer_public_key'],*issuer['measurement_observers'].values(),*issuer['reference_judges'].values()], 'SEPARATE_ISSUER_AUTHORITY')
    study_protocol,statistical=approved_protocols(conn,row,issuer,authority)
    require(type(payload)is dict and set(payload)=={'schema_version','report_sha256'} and payload['schema_version']==SCHEMA,'QUALIFICATION_SCHEMA')
    bundle=evidence._proof(authority,payload['report_sha256'])
    require(type(bundle)is dict and set(bundle)=={'schema_version','preregistration_id','plan','observations','predictions','references',
        'observation_signatures','reference_signatures','execution_receipts','adapter_applicability_sha256','issuer_decision'}
        and bundle['schema_version']==SCHEMA+'-bundle','COMPLETE_NAMED_METHOD_BUNDLE')
    ledger=shared._ledger(conn,row,bundle['preregistration_id'],issuer_sha);frozen=ledger['content']['protocol']
    require(frozen['schema_version']==PREREG and frozen['method_protocol']==METHOD_PROTOCOL
        and frozen['primary_endpoint']==endpoints.PERCEIVED and shared._timestamp(frozen['expires_at'])>now(), 'NO_CONTROL_OR_OLD_PHYSICAL_QUALIFICATION')
    plan=bundle['plan'];study.validate_plan(plan,study_protocol)
    for key in ['operator_id','dataset_sha256','evaluation_manifest_sha256','method_source_sha256','method_policy_sha256',
                'study_protocol_sha256','calibration_groups','assessment_groups']:
        require(plan[key]==frozen[key],'FROZEN_PREWORK_STUDY')
    require(len(plan['cases'])==len(frozen['cases']) and all(type(bundle[k])is list and len(bundle[k])==len(plan['cases']) for k in
        ['observations','predictions','references','observation_signatures','reference_signatures','execution_receipts']), 'ALL_ORIGINAL_CASES_REQUIRED')
    camera_ids=set();content_ids=set();reference_ids=set()
    for slot,case,packet,prediction,reference,signatures,judges,sealed in zip(frozen['cases'],plan['cases'],bundle['observations'],
            bundle['predictions'],bundle['references'],bundle['observation_signatures'],bundle['reference_signatures'],bundle['execution_receipts']):
        require(all(slot[k]==case[k] for k in ['id','group_id','split','control']),'ORIGINAL_SLOT')
        native,enrollment=shared.enrolled_case(conn,ledger,slot);observations=observed(packet);bound=observations['binding']
        execution,current=authenticate_execution(conn,row,sealed,issuer,ledger);selected=current['variants'][slot['variant']]
        require(current['parent']['id']==native['experiment_id'] and all(bound[k]==native[k] for k in
            ['experiment_id','sample_id','group_id','seed','variant','dataset_sha256','prompt_sha256','settings_sha256'])
            and selected['bindings']['config_sha256']==native['experiment_config_sha256']
            and all(bound[k]==selected['bindings'][k] for k in ['job_id','artifact_sha256','prompt_sha256','settings_sha256'])
            and observations['provenance']['prompt_plan_sha256']==slot['prompt_plan_sha256']==digest(methods.planned_prompt(packet))
            and execution['variants'][slot['variant']]=={'packet_sha256':digest(packet),'result_sha256':digest(prediction)}
            and digest(prediction)==digest(methods.evaluate(packet)),'ACTUAL_EXECUTED_NEW_INSTRUMENT')
        job=conn.execute('SELECT created_at FROM jobs WHERE id=%s',(bound['job_id'],)).fetchone()
        agents=conn.execute('SELECT min(j.created_at) AS first FROM model_lab_agent_calls a JOIN jobs j ON j.id=a.job_id WHERE a.experiment_id=%s',
            (native['experiment_id'],)).fetchone()
        require(job and job['created_at']>enrollment['created_at'] and agents and agents['first']>enrollment['created_at'], 'JOBS_AFTER_ORIGINAL_ENROLLMENT')
        authenticated=reviews.authenticate_observations(conn,row,packet,issuer,authority,signatures,after=enrollment['created_at'],method_source_digest=source_digest())
        camera_ids.update(authenticated['camera_coder_ids']);content_ids.update(authenticated['content_observer_ids'])
        reference_ids.update(reviews.authenticate_references(conn,row,case,packet,reference,judges,issuer,authority,study_protocol,
            after=enrollment['created_at']))
    require(not camera_ids&content_ids and not (camera_ids|content_ids)&reference_ids,'GLOBAL_SEPARATE_BLIND_OBSERVATION_AND_CRITERION_ROLES')
    result=study.assess(plan,bundle['observations'],bundle['predictions'],bundle['references'],study_protocol)
    require(result['numerical_criteria_met']is True,'GENUINE_INDEPENDENT_CRITERION_VALIDITY_REQUIRED')
    transport=adapter_applicability(conn,row,issuer,authority,bundle['adapter_applicability_sha256'])
    adapter_decision=shared._signature(evidence._proof(authority,bundle['adapter_applicability_sha256']),issuer['issuer_public_key'])
    study_approval=shared._signature(evidence._proof(authority,study_protocol['approval_record_sha256']),issuer['issuer_public_key'])
    programs=reviews._approved_protocols(row,issuer,authority)
    valid_until=min(shared._timestamp(value)for value in [issuer['expires_at'],adapter_decision['expires_at'],
        study_approval['proposal']['expires_at'],*(program['expires_at']for program in programs.values())])
    decision=shared._signature(bundle['issuer_decision'],issuer['issuer_public_key'])
    expected={'schema_version':SCHEMA+'-applicability','issuer_id':issuer['issuer_id'],'primary_endpoint':endpoints.PERCEIVED,
        'method_protocol':METHOD_PROTOCOL,'preregistration_id':ledger['id'],'plan_sha256':digest(plan),'assessment_sha256':digest(result),
        'source_digest':source_digest(),'runtime':issuer['runtime'],'qualification_protocol_sha256':issuer['qualification_protocol_sha256'],
        'statistical_protocol_sha256':issuer['statistical_protocol_sha256'],'adapter_applicability_sha256':bundle['adapter_applicability_sha256'],
        'supported_input_shapes':issuer['supported_input_shapes'],'supported_evaluation_manifests':issuer['supported_evaluation_manifests'],
        'supported_settings':issuer['supported_settings']}
    require(set(decision)==set(expected)|{'issued_at','expires_at'} and all(decision[k]==v for k,v in expected.items())
        and ledger['created_at']<shared._timestamp(decision['issued_at'])<=now()<shared._timestamp(decision['expires_at'])
        <=valid_until, 'INDEPENDENT_NEW_CONSTRUCT_APPLICABILITY')
    shared._active(conn,row,issuer['issuer_id']);require(issuer_profile(row)[1]==issuer_sha,'CURRENT_ISSUER')
    return {'schema_version':SCHEMA,'dataset_digest':issuer['dataset_digest'],'method_protocol':METHOD_PROTOCOL,'primary_endpoint':endpoints.PERCEIVED,
        'method_id':methods.METHOD+':'+endpoints.PERCEIVED,'endpoint_methods':{e:methods.METHOD+':'+e for e in methods.ENDPOINTS},
        'execution_mode':'annotation_assisted','source_sha256':source_digest(),'policy_digest':digest(methods.POLICY),
        'issuer_profile_sha256':issuer_sha,'report_sha256':payload['report_sha256'],'preregistration_id':ledger['id'],'plan_sha256':digest(plan),
        'assessment_sha256':digest(result),'qualification_protocol_sha256':issuer['qualification_protocol_sha256'],
        'statistical_protocol_sha256':issuer['statistical_protocol_sha256'],'statistical_protocol':statistical,
        'adapter_applicability_sha256':bundle['adapter_applicability_sha256'],'supported_input_shapes':issuer['supported_input_shapes'],
        'supported_evaluation_manifests':issuer['supported_evaluation_manifests'],'supported_settings':issuer['supported_settings'],
        'prospective_heldout':transport,'runtime':issuer['runtime'],'expires_at':decision['expires_at'],
        'automatic_camera_detector_available':False,'physical_camera_pose_qualified':False,
        'qualification':{'qualified':True,'scope':'perceived-camera-adherence','blockers':[],'annotation_assisted_only':True,
            'independent_groups':result['folds'],'prospective_test_transport_is_not_empirical_test_qualification':True}}


def validate_measurement_report(conn,row,report,metric,authority):
    """Authenticate newly coded observations; scalars cannot bypass execution."""
    from . import model_lab_campaign_evidence as evidence,model_lab_perceived_reviews as reviews
    methods,_=_methods();issuer,issuer_sha=issuer_profile(row);certificate=metric['content']
    require(endpoints.qualified(certificate) and certificate['schema_version']==SCHEMA
        and certificate['issuer_profile_sha256']==issuer_sha and certificate['source_sha256']==source_digest()
        and shared._timestamp(certificate['expires_at'])>now(),'CURRENT_NAMED_QUALIFIED_INSTRUMENT')
    endpoints.require_selection(certificate,report.get('endpoint_protocol'))
    require(report['schema_version']==endpoints.REPORT,'NO_LEGACY_PRIMARY_REINTERPRETATION')
    approved_protocols(conn,row,issuer,authority)
    camera_ids=set();content_ids=set()
    for case in report['cases']:
        for endpoint,entry in case['endpoints'].items():
            require(type(entry['raw'])is dict and set(entry['raw'])=={'perceived_execution_proof_sha256'},'ACTUAL_PERCEIVED_EXECUTION_PROOF')
            proof=evidence._proof(authority,entry['raw']['perceived_execution_proof_sha256'])
            require(type(proof)is dict and set(proof)=={'execution_receipt','packets','observation_signatures','case_plan_custody'},'NEW_METHOD_PROOF_SCHEMA')
            execution,current=authenticate_execution(conn,row,proof['execution_receipt'],issuer)
            require(execution['purpose']=='scientific' and execution['metric_digest']==metric['content_sha256']
                and current['parent']['id']==case['experiment_id'],'ACTUAL_CURRENT_SCIENTIFIC_EXECUTION')
            require_execution_domain(conn,row,certificate,current,authority)
            from services.model_lab.evaluation_shapes import selection
            actual,readable=selection(current)
            require(set(proof['packets'])==set(proof['observation_signatures'])==set(readable)
                and set(readable)==set(actual) and readable,'POLICY_BLOCKED_OUTCOMES_NEVER_HAVE_QUALITY_VALUES')
            parent=conn.execute('SELECT created_at FROM model_lab_experiments WHERE id=%s AND workspace_id=%s',
                (case['experiment_id'],row['workspace_id'])).fetchone()
            jobs={v:conn.execute('SELECT created_at FROM jobs WHERE id=%s',
                (observed(p)['binding']['job_id'],)).fetchone() for v,p in proof['packets'].items()}
            require(parent and all(jobs.values()),'ORIGINAL_PARENT_AND_NATIVE_CLOCKS')
            configurations={current['variants'][v]['bindings']['config_sha256'] for v in readable}
            require(len(configurations)==1,'ONE_ORIGINAL_PARENT_CONFIG')
            from . import model_lab_perceived_plans as plans
            approval=plans.authenticate(conn,row,proof['case_plan_custody'],metric,issuer,authority,
                first_job_at=min(j['created_at']for j in jobs.values()))
            expected={'schema_version':SCHEMA+'-case-plan-approval','issuer_id':issuer['issuer_id'],
                'workspace_id':row['workspace_id'],'campaign_id':row['id'],'head_epoch':row['head_epoch'],
                'dataset_digest':issuer['dataset_digest'],'method_source_digest':source_digest(),'metric_digest':metric['content_sha256'],
                'experiment_id':case['experiment_id'],'experiment_config_sha256':next(iter(configurations)),
                'endpoint_protocol':endpoints.selection(certificate),
                'planned_geometry':{v:{'frame_count':current['variants'][v]['geometry']['frame_count'],
                    'frame_rate':current['variants'][v]['geometry']['frame_rate']}for v in readable},
                'native_prompt_sha256':{v:observed(p)['binding']['prompt_sha256'] for v,p in proof['packets'].items()},
                'request_plan_sha256':{v:digest(methods.planned_prompt(p)) for v,p in proof['packets'].items()}}
            require(approval==expected,'PROSPECTIVE_INDEPENDENT_REQUEST_PLAN_CORRESPONDENCE')
            semantic=endpoints.PERCEIVED if endpoint=='primary' else endpoint
            for variant in readable:
                packet=proof['packets'][variant];result=methods.evaluate(packet)
                require(variant in entry and execution['variants'][variant]=={'packet_sha256':digest(packet),'result_sha256':digest(result)}
                    and result['endpoints'][semantic]['value']is not None and result['endpoints'][semantic]['value']==entry[variant],
                    'RECOMPUTED_NAMED_ENDPOINT_OR_EXPLICIT_ABSTENTION')
                auth=reviews.authenticate_observations(conn,row,packet,issuer,authority,proof['observation_signatures'][variant],
                    after=jobs[variant]['created_at'],method_source_digest=source_digest())
                camera_ids.update(auth['camera_coder_ids']);content_ids.update(auth['content_observer_ids'])
    require(not camera_ids&content_ids,'GLOBAL_REQUEST_BLIND_CAMERA_ROLES')
