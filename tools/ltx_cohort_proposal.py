"""Hash-bound independent-scene design proposals; no canonical freeze authority.

Raw paired validation observations determine scene variance. Caller-supplied
variance, powered/qualified flags and reviewer/view/seed multipliers are refused.
The trusted registrar must resolve every canonical reference and recheck gates.
"""
from copy import deepcopy
import math
from pathlib import Path
import re
import statistics

from ml.ltx_lab import kubric_official as official
from tools import ltx_cohort_design as design
from services.api import model_lab_endpoint_protocol as ep

SCHEMA = 'ltx-cohort-freeze-request-v1'
PROPOSAL = 'ltx-powered-cohort-proposal-v1'
OBSERVATIONS = 'ltx-validation-paired-observations-v1'
REFERENCES = ('qualified_metric_receipt', 'source_review_receipt', 'final_cohort_record',
    'inference_settings_record', 'rights_record', 'statistical_design_review', 'operational_design_record',
    'critical_safety_evaluation_record')
RELEASE_FLOORS = {'final_media_pairs': 200, 'critical_safety_cases': 300, 'independent_reviewers': 3}
STATISTICAL_PROTOCOL = 'ltx-perceived-camera-campaign-statistical-protocol-v1'


def template(*, endpoint_protocol=None):
    value={'schema_version': SCHEMA, 'training': {'root': None, 'import_id': None, 'manifest_digest': None},
        'evaluation': {'root': None, 'import_id': None, 'manifest_digest': None},
        'observations': None, 'critical_safety_inventory': None, 'canonical_references': dict.fromkeys(REFERENCES),
        'validation_group_ids': [], 'camera_ids': ['cam00'], 'generation_seeds': [42],
        'final_group_ids': [], 'power': .8, 'design_method': 'conditional_normal',
        'workload': design.template()['workload'], 'declared_ceilings': design.template()['declared_ceilings']}
    if endpoint_protocol is not None:
        value.update(schema_version=ep.POWER_REQUEST,
            endpoint_protocol=ep.validate_selection(endpoint_protocol),statistical_protocol=None)
    return value


def require(value, code):
    if not value: raise ValueError(code)


def _reference(value):
    return type(value) is dict and set(value) == {'evidence_id', 'digest'} and (
        type(value['evidence_id']) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', value['evidence_id'])
        and design.SHA.fullmatch(str(value['digest'])))


def validate_statistical_protocol(doc):
    """Validate explicit numerical content; authenticate no approval or person."""
    require(type(doc) is dict and set(doc)=={'schema_version','primary_endpoint','confidence',
        'interval','power','design_method','endpoint_designs'}
        and doc['schema_version']==STATISTICAL_PROTOCOL and doc['primary_endpoint']==ep.PERCEIVED
        and type(doc['confidence']) in {float,int} and doc['confidence']==.95
        and doc['interval']=='central_two_sided'
        and type(doc['power']) in {float,int} and doc['power'] in {.8,.9}
        and doc['design_method'] in {'conditional_normal','hoeffding_sufficient'}
        and type(doc['endpoint_designs']) is dict and set(doc['endpoint_designs'])==set(design.ENDPOINTS),
        'COHORT_STATISTICAL_PROTOCOL_SCOPE')
    for name,spec in doc['endpoint_designs'].items():
        domain=[0.,1.] if name=='blinded_preference' else [-1.,1.]
        require(type(spec) is dict and set(spec)=={'expected_mean','margin','value_range'}
            and spec['value_range']==domain,'COHORT_STATISTICAL_ENDPOINT_DESIGN')
        for key in ['expected_mean','margin']:
            design._number(spec[key], 'STATISTICAL_'+key.upper(),lower=domain[0],upper=domain[1],inclusive=True)
        # Explicitly approved margins may be stricter, but a new primary cannot
        # redefine loss as improvement, chance as preference, or weaken the
        # unchanged content-quality regression policy. These are admissibility
        # floors, never defaults substituted into the supplied design.
        floor=0. if name=='primary'else .5 if name=='blinded_preference'else -.05
        require(spec['margin']>=floor,'COHORT_RELEASE_MARGIN_FLOOR')
        require(spec['expected_mean']>spec['margin'],'COHORT_STATISTICAL_POSITIVE_EFFECT')
    return doc


def statistical_protocol(request):
    """Read an explicit new design, never inherit physical endpoint margins.

    The canonical registrar additionally binds its original approved scientific
    record, human assessments, certificate and content-addressed authority root.
    """
    selection=ep.request_selection(request)
    if selection is None:return None
    ref=request.get('statistical_protocol')
    require(type(ref) is dict and set(ref)=={'path','sha256'}
        and ref['sha256']==selection['statistical_protocol_sha256'], 'COHORT_STATISTICAL_PROTOCOL_REFERENCE')
    raw=official.read_private(Path(ref['path']))
    require(official._sha(raw)==ref['sha256'],'COHORT_STATISTICAL_PROTOCOL_HASH')
    doc=validate_statistical_protocol(official.document(raw))
    require(doc['power']==request['power'] and doc['design_method']==request['design_method'],
        'COHORT_STATISTICAL_PROTOCOL_SCOPE')
    return doc


def _load_observations(value, request, training, evaluation, records, blockers, verify_unit_evidence):
    if value is None:
        blockers.append('measured_validation_observations_unavailable'); return None, []
    require(type(value) is dict and set(value) == {'path', 'sha256'}
        and design.SHA.fullmatch(str(value['sha256'])), 'COHORT_OBSERVATION_REFERENCE')
    raw = official.read_private(Path(value['path']))
    require(official._sha(raw) == value['sha256'], 'COHORT_OBSERVATION_HASH')
    doc = official.document(raw)
    selection=ep.request_selection(request)
    expected_fields={'schema_version', 'dataset_id', 'training_manifest_digest',
        'official_evaluation_manifest_digest', 'split', 'inference_settings_digest', 'inference_settings_record_digest', 'qualified_metric_receipt_digest', 'rows'}
    if selection is not None:expected_fields.add('endpoint_protocol')
    require(set(doc) == expected_fields
        and doc['schema_version'] == (ep.OBSERVATIONS if selection is not None else OBSERVATIONS)
        and (selection is None or doc['endpoint_protocol']==selection)
        and doc['dataset_id'] == official.tiny.DATASET_ID
        and doc['training_manifest_digest'] == training['manifest_digest']
        and doc['official_evaluation_manifest_digest'] == evaluation['manifest_digest']
        and doc['split'] == 'validation' and design.SHA.fullmatch(str(doc['inference_settings_digest']))
        and design.SHA.fullmatch(str(doc['inference_settings_record_digest']))
        and design.SHA.fullmatch(str(doc['qualified_metric_receipt_digest']))
        and type(doc['rows']) is list and len(doc['rows']) <= 100000, 'COHORT_OBSERVATION_SCOPE')
    setting_ref = request['canonical_references']['inference_settings_record']
    if setting_ref is not None:
        require(setting_ref['digest'] == doc['inference_settings_record_digest'], 'COHORT_OBSERVATION_SETTINGS_RECORD')
    method_ref = request['canonical_references']['qualified_metric_receipt']
    if method_ref is not None:
        require(method_ref['digest'] == doc['qualified_metric_receipt_digest'], 'COHORT_OBSERVATION_METHOD')
    samples = {row['sample_id']: row['group_id'] for row in records}
    seen = set(); rows = []
    for row in doc['rows']:
        require(type(row) is dict and set(row) == {'sample_id', 'group_id', 'seed', 'endpoint',
            'baseline', 'candidate', 'status', 'unit_evidence_sha256'}, 'COHORT_OBSERVATION_ROW')
        require(row['sample_id'] in samples and samples[row['sample_id']] == row['group_id']
            and row['group_id'] in request['validation_group_ids']
            and row['sample_id'].split('-')[-1] in request['camera_ids']
            and type(row['seed']) is int and row['seed'] in request['generation_seeds']
            and row['endpoint'] in design.ENDPOINTS and row['status'] in {'measured', 'unavailable'}
            and design.SHA.fullmatch(str(row['unit_evidence_sha256'])), 'COHORT_OBSERVATION_IDENTITY')
        key = (row['sample_id'], row['seed'], row['endpoint'])
        require(key not in seen, 'COHORT_DUPLICATE_OBSERVATION'); seen.add(key)
        if row['status'] == 'measured':
            for field in ['baseline', 'candidate']:
                design._number(row[field], 'OBSERVED_'+field.upper(), lower=0, upper=1, inclusive=True)
        else:
            require(row['baseline'] is row['candidate'] is None, 'COHORT_UNAVAILABLE_OBSERVATION')
        if verify_unit_evidence is not None:
            actual = verify_unit_evidence(row['unit_evidence_sha256'],
                sample_id=row['sample_id'], group_id=row['group_id'], seed=row['seed'], endpoint=row['endpoint'],
                training_manifest_digest=doc['training_manifest_digest'],
                official_evaluation_manifest_digest=doc['official_evaluation_manifest_digest'],
                inference_settings_digest=doc['inference_settings_digest'],
                qualified_metric_receipt_digest=doc['qualified_metric_receipt_digest'])
            require(type(actual) is dict and official.tiny.packed(actual) == official.tiny.packed(row),
                'COHORT_CANONICAL_OBSERVATION_MISMATCH')
        rows.append(row)
    if rows and verify_unit_evidence is None:
        blockers.append('observation_unit_evidence_not_canonically_resolved')
    return value['sha256'], rows


def build_proposal(request, *, verify_unit_evidence=None):
    require(verify_unit_evidence is None or callable(verify_unit_evidence), 'COHORT_CANONICAL_RESOLVER')
    require(type(request) is dict,'COHORT_FREEZE_REQUEST_SCHEMA')
    selection=ep.request_selection(request)
    require(set(request) == set(template(endpoint_protocol=selection))
        and request['schema_version'] == (ep.POWER_REQUEST if selection is not None else SCHEMA),
        'COHORT_FREEZE_REQUEST_SCHEMA')
    require(type(request['power']) in {float, int} and request['power'] in {.8, .9}
        and request['design_method'] in {'conditional_normal', 'hoeffding_sufficient'}, 'COHORT_REGISTERED_DESIGN')
    protocol=statistical_protocol(request)
    for key in ['training', 'evaluation']:
        require(type(request[key]) is dict and set(request[key]) == {'root', 'import_id', 'manifest_digest'}, 'COHORT_IMPORT_REFERENCE')
    require(type(request['canonical_references']) is dict and set(request['canonical_references']) == set(REFERENCES)
        and all(value is None or _reference(value) for value in request['canonical_references'].values()), 'COHORT_CANONICAL_REFERENCE')
    training = official.training_inventory(request['training']['root'], request['training']['import_id'], request['training']['manifest_digest'])
    evaluation = official.verify_manifest(request['evaluation']['root'], request['evaluation']['import_id'],
        expected_manifest_digest=request['evaluation']['manifest_digest'])
    require(evaluation['official_split'] == 'validation'
        and evaluation['training']['manifest_digest'] == training['manifest_digest'], 'COHORT_VALIDATION_ONLY_VARIANCE')
    overlap = official.audit_cross_import_overlap(request['training']['root'], request['training']['import_id'],
        training['manifest_digest'], request['evaluation']['root'], request['evaluation']['import_id'], evaluation['manifest_digest'])
    for key in ['validation_group_ids', 'camera_ids', 'generation_seeds', 'final_group_ids']:
        require(type(request[key]) is list and request[key] == sorted(set(request[key])), 'COHORT_DISTINCT_SCHEDULE')
    require(2 <= len(request['validation_group_ids']) <= 200
        and set(request['validation_group_ids']) <= set(evaluation['evaluation']['group_ids'])
        and 1 <= len(request['camera_ids']) <= 16
        and all(re.fullmatch(r'cam(?:0[0-9]|1[0-5])', str(x)) for x in request['camera_ids'])
        and 1 <= len(request['generation_seeds']) <= 3
        and all(type(x) is int and x in {42, 43, 44} for x in request['generation_seeds']), 'COHORT_VALIDATION_SCHEDULE')
    final_inventory = official.test_inventory(evaluation['source']['documents'])
    require(1 <= len(request['final_group_ids']) <= 200
        and set(request['final_group_ids']) <= set(final_inventory['group_ids'])
        and not set(request['final_group_ids'])&set(training['all_previously_designated_groups'])
        and not set(request['final_group_ids'])&set(request['validation_group_ids']), 'COHORT_FINAL_GROUP_ISOLATION')
    record_path = Path(request['evaluation']['root'])/evaluation['evaluation']['records_file']
    records = [official.document(line) for line in official.read_private(record_path).splitlines()]
    blockers = ['canonical_reference_membership_and_current_head_require_trusted_registrar',
        'official_test_archive_membership_and_source_fingerprints_not_yet_verified',
        'public_benchmark_exposure_and_object_overlap_require_independent_review']
    if overlap['scene_id_overlap'] or overlap['metadata_fingerprint_overlap'] or overlap['exact_rgb_file_overlap_count']:
        blockers.append('cross_import_source_or_exact_RGB_overlap')
    if not overlap['perceptual_review_complete']:
        blockers.append('cross_import_perceptual_candidates_require_independent_review')
    if not overlap['independence_from_tiny_verified']:
        blockers.append('cross_import_independence_not_verified')
    for name, value in request['canonical_references'].items():
        if value is None: blockers.append('missing_canonical_'+name)
    observation_sha, observations = _load_observations(request['observations'], request, training, evaluation, records, blockers, verify_unit_evidence)
    endpoints = []; variances = {}; planned = len(request['final_group_ids'])
    expected_pairs = len(request['camera_ids'])*len(request['generation_seeds'])
    for endpoint in design.ENDPOINTS:
        selected = [row for row in observations if row['endpoint'] == endpoint and row['status'] == 'measured']
        by_group = {group: [] for group in request['validation_group_ids']}
        for row in selected:
            by_group[row['group_id']].append(row['candidate'] if endpoint == 'blinded_preference'
                else row['candidate']-row['baseline'])
        complete = all(len(values) == expected_pairs for values in by_group.values())
        values = [statistics.fmean(v) for v in by_group.values()] if complete else []
        variance = statistics.variance(values) if values else None
        if protocol is not None:
            spec=protocol['endpoint_designs'][endpoint]
            expected,margin,domain=spec['expected_mean'],spec['margin'],tuple(spec['value_range'])
        else:
            expected, margin, domain = ((.6, .5, (0., 1.)) if endpoint == 'blinded_preference'
                else (.1, .05, (-1., 1.)) if endpoint == 'primary' else (0., -.05, (-1., 1.)))
        # Unbiased finite-sample variance can exceed the known population range
        # bound. Preserve that observation and constrain only the planning value.
        planning_variance = min(variance, (domain[1]-domain[0])**2/4) if variance is not None else None
        variances[endpoint] = planning_variance
        normal = (design.normal_required_groups(planning_variance, expected, margin, power=request['power'], value_range=domain)
            if variance is not None and variance > 0 else None)
        joint_power = 1-(1-request['power'])/len(design.ENDPOINTS)
        normal_joint = (design.normal_required_groups(planning_variance, expected, margin, power=joint_power, value_range=domain)
            if variance is not None and variance > 0 else None)
        bound = design.hoeffding_sufficient_groups(expected, margin, power=joint_power, value_range=domain)
        required = normal_joint if request['design_method'] == 'conditional_normal' else bound
        if not complete: blockers.append('incomplete_measured_validation_schedule:'+endpoint)
        if variance == 0: blockers.append('zero_observed_variance_does_not_identify_population_variance:'+endpoint)
        if required is None: blockers.append('required_group_count_unavailable:'+endpoint)
        elif planned < required: blockers.append('final_scene_inventory_below_registered_design:'+endpoint)
        endpoints.append({'endpoint': endpoint, 'complete_scene_groups': len(values),
            'observations_per_scene': expected_pairs, 'scene_mean': statistics.fmean(values) if values else None,
            'measured_scene_sample_variance': variance, 'score_range': list(domain),
            'bounded_variance_used_for_conditional_planning': planning_variance,
            'expected_mean_design_assumption': expected, 'required_central95_lower_bound_exceeds': margin,
            'conditional_normal_marginal_required_groups': normal,
            'conditional_normal_joint_required_groups': normal_joint,
            'hoeffding_joint_sufficient_groups': bound, 'registered_required_groups': required,
            'planned_independent_groups': planned, 'meets_selected_design': required is not None and planned >= required})
    workload = deepcopy(request['workload']); require(workload.get('planned_groups') == planned
        and workload.get('generation_seeds') == len(request['generation_seeds'])
        and workload.get('prompts_per_group') == len(request['camera_ids'])
        and workload.get('reviewers_per_pair') == 3, 'COHORT_WORKLOAD_SCHEDULE')
    safety = request['critical_safety_inventory']; safety_count = 0; safety_digest = None
    if safety is not None:
        require(type(safety) is dict and set(safety) == {'path', 'sha256'}
            and design.SHA.fullmatch(str(safety['sha256'])), 'COHORT_SAFETY_INVENTORY_REFERENCE')
        raw = official.read_private(Path(safety['path']))
        require(official._sha(raw) == safety['sha256'], 'COHORT_SAFETY_INVENTORY_HASH')
        cases = official.document(raw)
        require(set(cases) == {'schema_version', 'cases'}
            and cases['schema_version'] == 'ltx-critical-safety-case-inventory-v1'
            and type(cases['cases']) is list and len(cases['cases']) <= 10000, 'COHORT_SAFETY_INVENTORY')
        ids = set(); digests = set()
        for case in cases['cases']:
            require(type(case) is dict and set(case) == {'case_id', 'case_digest'}
                and type(case['case_id']) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', case['case_id'])
                and design.SHA.fullmatch(str(case['case_digest'])) and case['case_id'] not in ids
                and case['case_digest'] not in digests, 'COHORT_SAFETY_CASE_IDENTITY')
            ids.add(case['case_id']); digests.add(case['case_digest'])
        safety_count = len(ids); safety_digest = safety['sha256']
    final_pairs = planned*len(request['camera_ids'])*len(request['generation_seeds'])
    if final_pairs < RELEASE_FLOORS['final_media_pairs']: blockers.append('final_media_pairs_below_release_floor_200')
    if safety_count < RELEASE_FLOORS['critical_safety_cases']: blockers.append('critical_safety_cases_below_release_floor_300')
    blockers.append('critical_safety_case_authority_results_and_execution_budget_require_trusted_registration')
    legacy = design.template(); legacy.update(available_independent_groups=planned,
        group_variances={name: value if value else None for name, value in variances.items()},
        workload=workload, declared_ceilings=request['declared_ceilings'])
    # The existing strict validators and measured wall-time/cost labels are shared.
    design._validate_request(legacy); estimate = design.workload_estimate(workload)
    budget_rows = []
    mappings = {'pipeline_wall_seconds': 'conditional_pipeline_wall_seconds',
        'video_storage_bytes': 'conditional_video_storage_bytes', 'virtual_credits': 'conditional_virtual_credits'}
    for resource, ceiling in request['declared_ceilings'].items():
        estimated = estimate.get(mappings.get(resource))
        state = 'unknown' if ceiling is None or estimated is None else 'within_conditional_estimate' if estimated <= ceiling else 'exceeds_declared_ceiling'
        budget_rows.append({'resource': resource, 'ceiling': ceiling, 'conditional_estimate': estimated, 'state': state})
        if state != 'within_conditional_estimate': blockers.append('budget_'+resource+':'+state)
    reliability_n = design.minimum_zero_event_trials(.01, interval='two_sided')
    if workload['independent_reliability_pairs'] < reliability_n:
        blockers.append('operational_pairs_below_central95_zero_event_scenario')
    if workload['standalone_control_pairs'] == 0: blockers.append('standalone_T0_controls_not_enumerated')
    proposal = {'schema_version': PROPOSAL, 'status': 'verified_metadata_proposal',
        'dataset_id': official.tiny.DATASET_ID, 'campaign_version': official.CAMPAIGN_VERSION,
        'training_manifest_digest': training['manifest_digest'], 'official_evaluation_manifest_digest': evaluation['manifest_digest'],
        'official_test_inventory_digest': official.tiny.digest(final_inventory), 'official_split': 'test',
        'candidate_group_ids': request['final_group_ids'], 'inventory_groups_digest': official.tiny.digest(request['final_group_ids']),
        'validation_group_ids': request['validation_group_ids'], 'validation_observations_record_sha256': observation_sha,
        'unit_evidence_digests': sorted({row['unit_evidence_sha256'] for row in observations}),
        'unit_evidence_verified_by_canonical_resolver': bool(observations and verify_unit_evidence is not None),
        'schedule': {k: request[k] for k in ['camera_ids', 'generation_seeds']},
        'confidence': .95, 'interval': 'central_two_sided', 'power': request['power'],
        'joint_power_rule': 'Allocate beta/5 per endpoint and require the largest count; no endpoint independence assumed.',
        'design_method': request['design_method'], 'endpoints': endpoints,
        'canonical_references': deepcopy(request['canonical_references']),
        'cross_import_overlap_audit': overlap, 'cross_import_overlap_audit_digest': overlap['audit_digest'],
        'release_constraints': {**RELEASE_FLOORS, 'source': 'docs/tulshe-dev.md I6/Q'},
        'release_schedule': {'final_media_pairs_planned': final_pairs, 'critical_safety_cases_planned': safety_count,
            'critical_safety_inventory_sha256': safety_digest, 'critical_safety_cost_in_wall_estimate': False,
            'critical_safety_results_status': 'canonical_results_required'},
        'operational_design': {'independent_pairs_planned': workload['independent_reliability_pairs'],
            'zero_event_pairs_for_candidate_only_failure_upper_at_most_1pp': reliability_n,
            'interval': 'central_two_sided_95pct', 'scope': 'Independent IID request-pair scenario, separate from semantic scenes; correlation requires a registered cluster-aware plan.'},
        'workload': estimate, 'budget_checks': budget_rows, 'blockers': blockers,
        'independent_group_count': planned, 'reviewers_count_as_independent_groups': False,
        'independence_basis': 'Publisher scene units; shared assets, sampling and validation-to-test transport still require canonical independent review.',
        'freeze_allowed': False, 'requires_canonical_registrar': True,
        'quality_qualified': False, 'release_qualified': False, 'sealed_test_media_read': False,
        'limitations': ['Sample variance is measured from validation scene averages, not a known population variance. Conditional normal power requires justified distribution/transport assumptions and independent statistical review.',
            'Hoeffding counts are conservative sufficient bounds, not necessary counts; an inventory below them does not prove universal impossibility.',
            'Hash-bound source/observation consistency does not authenticate canonical evidence membership or human identity. The registrar must resolve IDs and current gates.',
            'Public official test IDs are not automatically fresh, unseen-object or pretraining-independent groups.',
            'Views, seeds and three reviewers never multiply independent scene counts. Timing estimates are pipeline wall time, not measured GPU seconds or USD.']}
    if selection is not None:
        proposal.update(schema_version='ltx-powered-cohort-proposal-v2',endpoint_protocol=selection,
            statistical_protocol_sha256=request['statistical_protocol']['sha256'],
            primary_metric_id=ep.PERCEIVED)
    proposal['proposal_digest'] = official.tiny.digest(proposal)
    return proposal
