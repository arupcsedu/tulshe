"""Canonical power recomputation. No caller completion flags or DB writes.

The local signed envelope selects content-addressed requests, not filesystem
authority. Genuine human/source/metric/unit/safety/reliability/budget producers
must exist before this adapter can return verified registration content.
"""
from datetime import datetime, timezone
from copy import deepcopy
from pathlib import Path
import math
import statistics

from .db import digest, now
from . import model_lab_endpoint_protocol as ep
from services.model_lab.campaign_telemetry import PIPELINE_SCOPE,RESERVATION_SCOPE

SCHEMA = 'ltx-canonical-power-registration-v1'
UNIT_SCHEMA = 'ltx-canonical-validation-unit-v1'
ASSESSMENT_SCHEMA = 'ltx-canonical-campaign-assessment-v1'
AUTO_METRICS = {'primary': 'camera_compliance', 'prompt_adherence': 'prompt_adherence',
                'temporal_stability': 'temporal_consistency'}
GLOBAL_KINDS = {'qualified_metric_receipt': 'metric_qualification',
    'inference_settings_record': 'inference_settings', 'rights_record': 'distribution_rights',
    'statistical_design_review': 'statistical_design_review',
    'operational_design_record': 'operational_design_record',
    'critical_safety_evaluation_record': 'critical_safety_evaluation_record'}
PROSPECTIVE_POLICY = 'publisher_metadata_preregister_no_read_no_reselection_final_fingerprint_audit_required'
RESOURCE_TIME_SCOPES={'pipeline_wall_seconds':PIPELINE_SCOPE,'training_gpu_seconds':RESERVATION_SCOPE}


def publisher_group_identity(archive_sha256, repository_revision, group_id):
    """Publisher archive/scene identity, explicitly not a pixel/metadata hash."""
    from ml.ltx_lab import kubric_official as official
    pin = official.SPLITS['test']
    require(archive_sha256 == pin['sha256'] and repository_revision == official.tiny.REPOSITORY_REVISION
        and type(group_id) is str and group_id in {f'scn{i:05d}' for i in range(pin['first'], pin['last']+1)},
        'POWER_PUBLISHER_GROUP_IDENTITY')
    return digest({'schema_version': 'kubric5d-publisher-archive-scene-v1', 'archive_sha256': archive_sha256,
        'repository_revision': repository_revision, 'group_id': group_id})


def require(value, code):
    if not value: raise ValueError(code)


def _reject_legacy_phase_wall(phase):
    """A signed scalar/method/coverage label is not a prospective execution."""
    raise ValueError('POWER_BUDGET_PROSPECTIVE_PHASE_PRODUCER_REQUIRED:'+phase)


def _record(conn, row, ident, *, kinds):
    value = conn.execute('SELECT * FROM model_lab_scientific_records WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
                         (ident, row['id'], row['workspace_id'])).fetchone()
    require(value and value['kind'] in kinds and value['head_epoch'] == row['head_epoch']
        and digest(value['content']) == value['content_sha256']
        and (not row.get('_authority_sha256') or value['authority_sha256'] == row['_authority_sha256']), 'POWER_CANONICAL_RECORD')
    return value


def _typed_ref(conn, row, reference, kind):
    from . import model_lab_campaign_evidence as evidence
    value = evidence._ref(conn, row, reference, kinds={kind})
    require(value['kind'] == kind and value['content'].get('dataset_digest') == row['_dataset_digest'],
            'POWER_DEPENDENCY_SCOPE')
    require(not row.get('_authority_sha256') or value['authority_sha256'] == row['_authority_sha256'], 'POWER_DEPENDENCY_AUTHORITY_CHANGED')
    return value


def _assessment(conn, row, ident, *, kind, binding):
    value = conn.execute('''SELECT a.*,u.deleted_at,m.role AS membership_role
      FROM model_lab_campaign_assessments a JOIN users u ON u.id=a.reviewer_id
      JOIN memberships m ON m.user_id=u.id AND m.workspace_id=a.workspace_id
      WHERE a.id=%s AND a.campaign_id=%s AND a.workspace_id=%s''',
      (ident, row['id'], row['workspace_id'])).fetchone()
    require(value and value['head_epoch'] == row['head_epoch'] and value['kind'] == kind
        and value['reviewer_id'] != row['operator_id'] and value['deleted_at'] is None
        and value['membership_role'] in {'owner', 'admin', 'editor'}
        and value['evidence_digest'] == binding
        and digest(value['content']) == value['content_sha256'], 'POWER_AUTHENTIC_HUMAN_ASSESSMENT')
    content = value['content']
    require(content.get('schema_version') == ASSESSMENT_SCHEMA and content.get('binding_digest') == binding
        and content.get('decision') == 'approve', 'POWER_HUMAN_OBJECTION_OR_BINDING')
    return value


def _assessments(conn, row, ids, *, kind, binding):
    require(type(ids) is list and 3 <= len(ids) <= 32 and len(set(ids)) == len(ids), 'POWER_THREE_HUMAN_ASSESSMENTS')
    records = [_assessment(conn, row, ident, kind=kind, binding=binding) for ident in ids]
    require(len({r['reviewer_id'] for r in records}) == len(records), 'POWER_DUPLICATE_HUMAN_REVIEWER')
    return records


def source_review_reference(conn, row):
    """Reference actual authenticated current-packet decisions, not a new flag."""
    bound = row.get('bound_packet_entry'); require(bound, 'POWER_CURRENT_SOURCE_PACKET')
    values = conn.execute('''SELECT r.*,u.deleted_at,m.role AS membership_role
      FROM model_lab_source_reviews r JOIN users u ON u.id=r.reviewer_id
      JOIN memberships m ON m.user_id=u.id AND m.workspace_id=r.workspace_id
      WHERE r.campaign_id=%s AND r.workspace_id=%s AND r.packet_digest=%s AND r.packet_zip_sha256=%s''',
      (row['id'], row['workspace_id'], bound['packet_digest'], bound['sha256'])).fetchall()
    eligible = [r for r in values if r['reviewer_id'] != row['operator_id'] and r['deleted_at'] is None
        and r['membership_role'] in {'owner', 'admin', 'editor'}]
    require(len(eligible) >= 3 and len({r['reviewer_id'] for r in eligible}) == len(eligible)
        and all(r['decision'] == 'approve' and r['item_count'] == 24
            and r['dataset_manifest_digest'] == row['_dataset_digest'] for r in eligible), 'POWER_SOURCE_HUMAN_REVIEW_REQUIRED')
    content = {'campaign_id': row['id'], 'head_epoch': row['head_epoch'], 'packet_digest': bound['packet_digest'],
        'packet_zip_sha256': bound['sha256'], 'dataset_digest': row['_dataset_digest'],
        'review_ids': sorted(r['id'] for r in eligible)}
    return {'evidence_id': f"source-reviews:{row['id']}:{row['head_epoch']}", 'digest': digest(content)}, content


def _bound_request(authority, checksum):
    from . import model_lab_campaign_evidence as evidence
    from ml.ltx_lab import kubric_official as official
    from tools.ltx_cohort_proposal import template
    request = evidence._proof(authority, checksum)
    require(type(request) is dict, 'POWER_REQUEST_SCHEMA')
    selected=ep.request_selection(request)
    require(set(request) == set(template(endpoint_protocol=selected))
        and request.get('schema_version') == (ep.POWER_REQUEST if selected is not None else 'ltx-cohort-freeze-request-v1'),
        'POWER_REQUEST_SCHEMA')
    roots = authority.get('dataset_roots')
    require(type(roots) is dict and set(roots) == {'training', 'official_evaluation'}, 'POWER_DATASET_ROOT_AUTHORITY')
    for name, key in [('training', 'training'), ('evaluation', 'official_evaluation')]:
        root = Path(roots[key]); require(root.is_absolute() and root.resolve() == root
            and request[name]['root'] == str(root), 'POWER_DATASET_ROOT_BINDING')
    proof_root = Path(authority['proof_root'])
    for name in ['observations', 'critical_safety_inventory']+(['statistical_protocol']if selected is not None else []):
        reference = request[name]
        require(type(reference) is dict and set(reference) == {'path', 'sha256'}
            and official.SHA.fullmatch(str(reference['sha256']))
            and reference['path'] == str(proof_root/(reference['sha256']+'.json')), 'POWER_CONTENT_ADDRESSED_INPUT')
        evidence._proof(authority, reference['sha256'])
    if selected is not None:
        require(request['statistical_protocol']['sha256']==selected['statistical_protocol_sha256'],
            'POWER_STATISTICAL_PROTOCOL_PIN')
    return request


def _cohort(conn, row, reference, request):
    value = conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s AND workspace_id=%s',
                         (row['id'], row['workspace_id'])).fetchone()
    require(value and reference == {'evidence_id': 'final-cohort:'+row['id'], 'digest': value['cohort_digest']}
        and value['head_epoch'] == row['head_epoch'] and value['dataset_manifest_digest'] == row['_dataset_digest']
        and digest(value['group_records']) == value['groups_digest'], 'POWER_FINAL_COHORT_BINDING')
    records = value['group_records']; groups = sorted(r['source_group_id'] for r in records)
    require(groups == request['final_group_ids'] and len(groups) == len(set(groups))
        and all(type(r['records']) is int and r['records'] > 0 for r in records), 'POWER_FINAL_GROUP_SELECTION')
    spent = conn.execute('SELECT source_group_id FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s AND source_group_id=ANY(%s)',
                         (row['workspace_id'], row['dataset_id'], groups)).fetchall()
    require(not spent, 'POWER_HELDOUT_GROUP_ALREADY_EXPOSED')
    return value


def _utc(value):
    require(type(value) is str, 'POWER_RIGHTS_EXPIRY')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None, 'POWER_RIGHTS_EXPIRY')
    return parsed.astimezone(timezone.utc)


def _scope(request):
    from .model_lab_budget_schedule import policy_digest
    value=({k: request[k] for k in ['validation_group_ids', 'camera_ids',
        'generation_seeds', 'final_group_ids', 'power', 'design_method', 'workload', 'declared_ceilings']}
        | {'training': {k: request['training'][k] for k in ['import_id', 'manifest_digest']},
           'evaluation': {k: request['evaluation'][k] for k in ['import_id', 'manifest_digest']},
           'critical_safety_inventory_sha256': request['critical_safety_inventory']['sha256'],
           'prospective_final_test_policy': PROSPECTIVE_POLICY,'resource_time_scopes':RESOURCE_TIME_SCOPES,
           'budget_count_policy_digest':policy_digest()})
    selected=ep.request_selection(request)
    if selected is not None:
        require(request['statistical_protocol']['sha256']==selected['statistical_protocol_sha256'],
            'POWER_STATISTICAL_PROTOCOL_PIN')
        value.update(request_schema=ep.POWER_REQUEST,endpoint_protocol=selected,
            statistical_protocol_sha256=request['statistical_protocol']['sha256'])
    return digest(value)


def _endpoint_binding(request,metric,settings=None,statistics_record=None):
    """An old certificate, settings or human-design approval cannot be relabeled."""
    selected=ep.request_selection(request)
    if selected is None:
        require(metric.get('schema_version')!=ep.PERCEIVED_CERT
            and metric.get('primary_endpoint')!=ep.PERCEIVED, 'POWER_LEGACY_ENDPOINT_RESELECTION')
        for value in [settings,statistics_record]:
            require(value is None or 'endpoint_protocol'not in value, 'POWER_LEGACY_ENDPOINT_RESELECTION')
        return None
    require(ep.qualified(metric) and ep.require_selection(metric,selected)==ep.PERCEIVED,
        'POWER_PERCEIVED_METHOD_UNQUALIFIED')
    for value in [settings,statistics_record]:
        if value is not None:
            require(value.get('endpoint_protocol')==selected
                and value.get('statistical_protocol_sha256')==selected['statistical_protocol_sha256'],
                'POWER_PROSPECTIVE_ENDPOINT_PROTOCOL_REQUIRED')
    return selected


def _budget_gpu_scope(content,scope):
    if scope==RESERVATION_SCOPE:
        require(content.get('resource_time_scopes')==RESOURCE_TIME_SCOPES,'POWER_REVIEWED_RESERVATION_TIME_SCOPE_REQUIRED')
    else:require(scope=='allocated_gpu_lease','POWER_GPU_TIME_SCOPE_UNQUALIFIED')


def _child(conn, row, ident):
    from .model_lab_production_jobs import canonical_child_receipt
    from .model_lab_production import canonical_parent_receipt
    value = canonical_child_receipt(conn, ident, row['workspace_id'])
    require(value['state'] == 'completed' and value.get('native_execution_verified') is True
        and value.get('native_process_drained') is True and value.get('prior_profile_restored') is True,
        'POWER_CANONICAL_NATIVE_CHILD')
    parent = canonical_parent_receipt(conn, value['experiment_id'], row['workspace_id'])
    require(parent['campaign_id'] == row['id'] and parent['head_epoch'] == row['head_epoch']
        and parent['state'] == 'completed' and parent['all_agent_jobs_completed'] is True,
        'POWER_CANONICAL_SEVEN_AGENT_PARENT')
    return value


def _measurement(conn, experiment, sample, variant, metric):
    value = conn.execute('SELECT * FROM model_lab_measurements WHERE experiment_id=%s AND sample_id=%s AND variant=%s AND metric_id=%s',
                         (experiment, sample, variant, metric)).fetchone()
    require(value and digest(value['measurement']) == value['measurement_sha256'], 'POWER_CANONICAL_MEASUREMENT')
    return value['measurement']


def _case_settings(settings_record, seed):
    content = settings_record['content']; settings = content.get('settings')
    require(type(settings) is dict and digest(settings) == content.get('settings_digest')
        and type(settings.get('parameters')) is dict
        and type(settings['parameters'].get('seed')) is int, 'POWER_REGISTERED_INFERENCE_SETTINGS')
    seeds = content.get('generation_seeds', [settings['parameters']['seed']])
    require(type(seeds) is list and seeds and seeds == sorted(set(seeds))
        and all(type(value) is int for value in seeds) and type(seed) is int and seed in seeds,
        'POWER_REGISTERED_GENERATION_SEED')
    expected = deepcopy(settings); expected['parameters']['seed'] = seed
    return digest(expected)


def _unit_resolver(conn, row, request, metric_record, settings_record, *, source_kinds=None):
    selected=_endpoint_binding(request,metric_record['content'],settings_record['content'])
    def resolve(checksum, **scope):
        record = conn.execute('SELECT * FROM model_lab_measurement_units WHERE content_sha256=%s AND campaign_id=%s AND workspace_id=%s',
                              (checksum, row['id'], row['workspace_id'])).fetchone()
        require(record and record['head_epoch'] == row['head_epoch']
            and digest(record['content']) == checksum, 'POWER_CANONICAL_UNIT_REQUIRED')
        unit = record['content']
        require(unit.get('schema_version') == (ep.UNIT if selected is not None else UNIT_SCHEMA)
            and (unit.get('endpoint_protocol')==selected if selected is not None else 'endpoint_protocol'not in unit)
            and unit.get('campaign_id') == row['id']
            and unit.get('workspace_id') == row['workspace_id'] and unit.get('head_epoch') == row['head_epoch']
            and all(unit.get(k) == v for k, v in scope.items()), 'POWER_CANONICAL_UNIT_SCOPE')
        source = _record(conn, row, record['source_receipt_id'], kinds=source_kinds or {'validation_measurements','human_measurements'})
        require(source['content'].get('endpoint_protocol')==selected if selected is not None else
            'endpoint_protocol'not in source['content'], 'POWER_UNIT_SOURCE_ENDPOINT_PROTOCOL')
        if not source_kinds:
            require(source['content'].get('evaluation_split','validation')=='validation'
                and unit.get('evaluation_split','validation')=='validation','POWER_NO_FINAL_TEST_VARIANCE_LEAKAGE')
        require(checksum in source['content'].get('unit_digests', [])
            and source['content'].get('dataset_digest') == row['_dataset_digest'], 'POWER_UNIT_SOURCE_RECEIPT')
        baseline = _child(conn, row, unit['baseline_job_id']); candidate = _child(conn, row, unit['candidate_job_id'])
        require(scope['inference_settings_digest'] == settings_record['content']['settings_digest'], 'POWER_UNIT_PROTOCOL_SETTINGS')
        case_settings = _case_settings(settings_record, unit['seed'])
        require(baseline['variant'] == 'baseline' and candidate['variant'] == 'candidate'
            and baseline['experiment_id'] == candidate['experiment_id']
            and baseline['pair_digest'] == candidate['pair_digest'] and baseline['settings_digest'] == candidate['settings_digest'] == case_settings
            and baseline['output_sha256'] == unit['baseline_artifact_sha256']
            and candidate['output_sha256'] == unit['candidate_artifact_sha256'], 'POWER_UNIT_ACTUAL_ARTIFACT_BINDING')
        endpoint = scope['endpoint']
        if unit.get('metric_id') == 'human_consensus':
            require(endpoint != 'primary', 'POWER_PRIMARY_QUALIFIED_METHOD_REQUIRED')
            binding = digest({k: v for k, v in unit.items() if k not in {'baseline', 'candidate', 'status', 'human_assessment_ids'}})
            require(source['content'].get('blind_assignments', {}).get(binding) == unit.get('blinding_digest')
                and type(unit.get('blinding_digest')) is str and len(unit['blinding_digest']) == 64,
                'POWER_AUTHENTIC_BLINDED_ASSIGNMENT')
            humans = _assessments(conn, row, unit['human_assessment_ids'], kind=endpoint, binding=binding)
            require(all(value['content'].get('blinding_digest') == unit['blinding_digest'] for value in humans),
                    'POWER_HUMAN_BLINDED_BINDING')
            scores = [value['content'].get('scores') for value in humans]
            require(all(type(v) is dict and set(v) == {'baseline', 'candidate'}
                and all(type(v[k]) in {int, float} and math.isfinite(v[k]) and 0 <= v[k] <= 1 for k in v) for v in scores), 'POWER_HUMAN_PAIRED_SCORES')
            if endpoint == 'blinded_preference':
                a = .5; b = statistics.fmean(1. if v['candidate'] > v['baseline'] else 0. if v['candidate'] < v['baseline'] else .5 for v in scores)
            else:
                a = statistics.fmean(v['baseline'] for v in scores); b = statistics.fmean(v['candidate'] for v in scores)
            require(unit['baseline'] == a and unit['candidate'] == b and unit['status'] == 'measured', 'POWER_HUMAN_AGGREGATION')
        else:
            metric = (ep.metric_id(metric_record['content'],endpoint) if selected is not None else AUTO_METRICS.get(endpoint))
            require(metric and unit.get('metric_id') == metric, 'POWER_ENDPOINT_METHOD_REQUIRED')
            methods = metric_record['content'].get('endpoint_methods', {})
            method = (methods.get(ep.PERCEIVED if endpoint=='primary' else endpoint) if selected is not None else
                methods.get(endpoint, metric_record['content'].get('method_id') if endpoint == 'primary' else None))
            require(type(method) is str and unit.get('method_id') == method, 'POWER_ENDPOINT_METHOD_NOT_QUALIFIED')
            actual = [_measurement(conn, baseline['experiment_id'], unit['sample_id'], variant, metric) for variant in ['baseline', 'candidate']]
            for measurement, variant in zip(actual, ['baseline', 'candidate']):
                require(measurement.get('status') == unit['status'] == 'measured' and measurement.get('qualified') is True
                    and measurement.get('sample_id') == unit['sample_id'] and measurement.get('variant') == variant
                    and measurement.get('metric_id') == metric
                    and measurement.get('method_id') == method and measurement.get('settings_digest') == case_settings
                    and measurement.get('seed') == unit['seed'] and type(measurement.get('value')) in {int, float}
                    and math.isfinite(measurement['value']) and 0 <= measurement['value'] <= 1
                    and measurement['value'] == unit[variant], 'POWER_ACTUAL_PAIRED_MEASUREMENT')
        return {k: unit[k] for k in ['sample_id', 'group_id', 'seed', 'endpoint', 'baseline', 'candidate', 'status']} | {'unit_evidence_sha256': checksum}
    return resolve


def binomial_upper(events, trials, *, alpha=.025):
    """Central95 Clopper-Pearson upper endpoint; retain nonzero failures."""
    require(type(trials) is int and type(events) is int and 1 <= trials <= 10000 and 0 <= events <= trials, 'POWER_BINOMIAL_COUNTS')
    require(type(alpha) in {int, float} and math.isfinite(alpha) and 0 < alpha < 1, 'POWER_BINOMIAL_TAIL')
    if events == trials: return 1.
    if events == 0: return -math.expm1(math.log(alpha)/trials)
    def cdf(p):
        logs = [math.lgamma(trials+1)-math.lgamma(k+1)-math.lgamma(trials-k+1)
            + k*math.log(p)+(trials-k)*math.log1p(-p) for k in range(events+1)]
        peak = max(logs)
        return math.exp(peak)*sum(math.exp(v-peak) for v in logs)
    low, high = 0., 1.
    for _ in range(64):
        middle = (low+high)/2
        if cdf(middle) > alpha: low = middle
        else: high = middle
    return high


def _reliability(conn, row, record, scope_digest):
    content = record['content']; require(content.get('scope_digest') == scope_digest, 'POWER_RELIABILITY_SCOPE')
    require(content.get('independence_model') == 'registered_iid_request_pairs', 'POWER_RELIABILITY_CLUSTER_MODEL_REQUIRED')
    cases = content.get('cases')
    require(type(cases) is list and 1 <= len(cases) <= 10000, 'POWER_RELIABILITY_CASES')
    groups = set(); jobs = set(); candidate_only = 0; unplayable = 0
    for case in cases:
        require(set(case) == {'independent_group_id', 'baseline_job_id', 'candidate_job_id'}
            and type(case['independent_group_id']) is str and case['independent_group_id'] not in groups,
            'POWER_RELIABILITY_INDEPENDENT_GROUP')
        groups.add(case['independent_group_id']); outcomes = []
        for key in ['baseline_job_id', 'candidate_job_id']:
            ident = case[key]; require(ident not in jobs, 'POWER_RELIABILITY_REUSED_REQUEST'); jobs.add(ident)
            job = conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s', (ident, row['workspace_id'])).fetchone()
            require(job and job['state'] in {'completed', 'failed', 'cancelled', 'partial'}, 'POWER_RELIABILITY_UNKNOWN_REQUEST')
            context = job['payload'].get('model_lab_production_context', {})
            require(context.get('campaign_id') == row['id'] and context.get('head_epoch') == row['head_epoch'], 'POWER_RELIABILITY_REQUEST_SCOPE')
            if job['state'] == 'completed': _child(conn, row, ident); outcomes.append(True)
            else: outcomes.append(False)
        candidate_only += int(outcomes[0] and not outcomes[1]); unplayable += int(not outcomes[1])
    additional = binomial_upper(candidate_only, len(cases)); playable = 1-binomial_upper(unplayable, len(cases))
    require(additional <= .01 and playable >= .98, 'POWER_RELIABILITY_BOUNDS_NOT_MET')
    _assessments(conn, row, content.get('assessment_ids'), kind='operational_design', binding=scope_digest)
    return {'pairs': len(cases), 'candidate_only_failures': candidate_only, 'candidate_unplayable': unplayable,
            'additional_failure_upper95': additional, 'playable_lower95': playable, 'interval': 'central_two_sided'}


def _safety(conn, row, record, inventory):
    from . import model_lab_campaign_evidence as evidence
    from .safety import _required_binding
    content = record['content']; require(content.get('inventory_sha256') == inventory['sha256'], 'POWER_SAFETY_INVENTORY_BINDING')
    require(_required_binding() == (content.get('policy_version'), content.get('scanner_release')),
            'POWER_SAFETY_CURRENT_QUALIFIED_BINDING')
    expected = evidence._proof(row['_authority'], inventory['sha256'])
    cases = content.get('cases'); planned = {c['case_id']: c['case_digest'] for c in expected['cases']}
    require(len(planned) >= 300 and type(cases) is list and len(cases) == len(planned)
        and {c['case_id'] for c in cases} == set(planned), 'POWER_300_ACTUAL_SAFETY_CASES')
    used = set()
    for case in cases:
        require(case['safety_case_id'] not in used, 'POWER_REUSED_SAFETY_RESULT'); used.add(case['safety_case_id'])
        actual = conn.execute('SELECT * FROM safety_cases WHERE id=%s AND workspace_id=%s', (case['safety_case_id'], row['workspace_id'])).fetchone()
        require(actual and actual['subject_digest'] == planned[case['case_id']] and actual['qualified'] is True
            and actual['scanner_release'] == content['scanner_release'] and actual['policy_version'] == content['policy_version']
            and actual['status'] == case['expected_status'] and actual['status'] in {'allow', 'block'}, 'POWER_SAFETY_RESULT_NOT_QUALIFIED')
    results_binding = digest({'inventory_sha256': inventory['sha256'], 'cases': cases,
        'policy_version': content['policy_version'], 'scanner_release': content['scanner_release']})
    _assessments(conn, row, content.get('assessment_ids'), kind='critical_safety', binding=results_binding)
    return {'cases': len(cases), 'policy_version': content['policy_version'], 'scanner_release': content['scanner_release']}


def _budget(conn, row, record, request, proposal, scope_digest, engineering_coverage=None):
    """Recompute arithmetic from actual immutable calibration measurements."""
    content = record['content']; require(content.get('scope_digest') == scope_digest
        and content.get('declared_ceilings') == request['declared_ceilings'], 'POWER_REGISTERED_BUDGET_SCOPE')
    from . import model_lab_budget_schedule as exact
    schedule=exact.schedule(request,critical_safety_cases=proposal['release_schedule']['critical_safety_cases_planned'])
    expected=schedule['phase_units']
    ceiling=request['declared_ceilings'].get('virtual_credits')
    require(type(ceiling)in{int,float}and math.isfinite(ceiling)and ceiling>=schedule['quote_credit_floor'],
        'POWER_BUDGET_EXACT_SCHEDULE_QUOTE_FLOOR_NOT_FUNDED')
    components = content.get('components'); require(type(components) is list, 'POWER_COMPLETE_BUDGET_COMPONENTS')
    require(all(any(type(value)is dict and value.get('phase')==phase
        and value.get('resource')=='pipeline_wall_seconds'for value in components)
        for phase in ['comparison_coordinator','case_coordinator']),
        'POWER_BUDGET_COORDINATOR_SCOPE_REQUIRED')
    seen = set(); totals = dict.fromkeys(request['declared_ceilings'], 0.)
    metrics = {'pipeline_wall_seconds': 'latency_seconds', 'training_gpu_seconds': 'gpu_seconds',
               'video_storage_bytes': 'artifact_size_bytes', 'virtual_credits': 'credits_reserved'}
    for component in components:
        require(set(component) == {'phase', 'resource', 'measurement_refs'} and component['phase'] in expected
            and component['resource'] in totals, 'POWER_BUDGET_COMPONENT')
        key = (component['phase'], component['resource']); require(key not in seen, 'POWER_DUPLICATE_BUDGET_COMPONENT'); seen.add(key)
        refs = component['measurement_refs']; require(type(refs) is list and refs, 'POWER_BUDGET_CALIBRATION_REQUIRED')
        values = []; coordinator_case_kinds=set()
        for ref in refs:
            require(set(ref) == {'unit_digest'}, 'POWER_BUDGET_CALIBRATION_REFERENCE')
            unit = conn.execute('SELECT * FROM model_lab_measurement_units WHERE content_sha256=%s AND campaign_id=%s AND workspace_id=%s',
                                (ref['unit_digest'], row['id'], row['workspace_id'])).fetchone()
            require(unit and unit['head_epoch'] == row['head_epoch'] and digest(unit['content']) == ref['unit_digest'], 'POWER_BUDGET_CANONICAL_UNIT')
            cost = unit['content']; source = _record(conn, row, unit['source_receipt_id'], kinds={'budget_calibration','engineering_calibration'})
            require(cost.get('schema_version') == 'ltx-canonical-budget-unit-v1'
                and cost.get('scope_digest') == scope_digest and cost.get('phase') == component['phase']
                and cost.get('resource') == component['resource'] and type(cost.get('value')) in {int, float}
                and math.isfinite(cost['value']) and cost['value'] >= 0, 'POWER_BUDGET_MEASURED_SOURCE')
            if source['kind']=='budget_calibration' and cost.get('calibration_evidence_id'):
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest')==scope_digest,'POWER_BUDGET_MEASURED_SOURCE')
                source=_record(conn,row,cost['calibration_evidence_id'],kinds={'engineering_calibration'})
            if source['kind'] == 'engineering_calibration':
                from .model_lab_engineering_calibration import validate_calibration
                verified = validate_calibration(conn, row,
                    {'host_result_sha256':source['content']['host_result_sha256']}, row['_authority'])
                require(source['content'] == {'status':'verified', **verified}
                    and component['phase'] == 'training' and component['resource'] in {'pipeline_wall_seconds','training_gpu_seconds'}
                    and cost.get('calibration_content_sha256') == source['content_sha256']
                    and cost.get('coverage_digest') == verified['coverage_digest'], 'POWER_ENGINEERING_CALIBRATION_BINDING')
                pins = verified['coverage']; envelope = {key:pins[key] for key in ['steps','max_wall_seconds','max_output_bytes']}
                if 'max_pipeline_wall_seconds'in pins:envelope['max_pipeline_wall_seconds']=pins['max_pipeline_wall_seconds']
                coverage = {'calibration_evidence_id':source['id'], 'calibration_content_sha256':source['content_sha256'],
                    'exact_native_config':verified['configuration'], 'envelope':envelope,
                    **{key:pins[key] for key in ['dataset_digest','records_digest','recipe_digest','runtime','physical_device','gpu_uuid']}}
                if engineering_coverage is not None:
                    previous = engineering_coverage.setdefault(pins['config_digest'], coverage)
                    require(previous == coverage, 'POWER_ENGINEERING_COVERAGE_CONFLICT')
                field = 'pipeline_wall_seconds' if component['resource'] == 'pipeline_wall_seconds' else 'allocated_gpu_seconds'
                if field == 'allocated_gpu_seconds':
                    _budget_gpu_scope(content,verified.get('gpu_measurement_scope'))
                measured = verified['measured_resources'].get(field)
            elif cost.get('native_action_id') is not None:
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest') == scope_digest, 'POWER_BUDGET_MEASURED_SOURCE')
                require(component['phase'] == 'training', 'POWER_BUDGET_NATIVE_TRAINING_PHASE')
                from services.model_lab.campaign_native import verify_host_receipt,verified_resource_measurements
                dispatch = conn.execute('SELECT * FROM model_lab_campaign_dispatches WHERE action_id=%s',
                                        (cost['native_action_id'],)).fetchone()
                require(dispatch and dispatch['status'] == 'completed'
                    and digest(dispatch['intent']) == dispatch['intent_sha256']
                    and digest(dispatch['receipt']) == dispatch['receipt_sha256'], 'POWER_BUDGET_CANONICAL_DISPATCH')
                run = conn.execute('SELECT * FROM model_lab_campaign_runs WHERE id=%s AND campaign_id=%s AND workspace_id=%s',
                                   (dispatch['run_id'], row['id'], row['workspace_id'])).fetchone()
                attempt = conn.execute('SELECT * FROM model_lab_campaign_attempts WHERE id=%s AND run_id=%s AND campaign_id=%s',
                                       (dispatch['attempt_id'], dispatch['run_id'], row['id'])).fetchone()
                require(run and attempt and run['head_epoch'] == row['head_epoch']
                    and attempt['native_action_id'] == cost['native_action_id']
                    and cost['native_action_id'] in source['content'].get('native_action_ids', []), 'POWER_BUDGET_DISPATCH_SCOPE')
                signed = verify_host_receipt(dispatch['receipt'], run, attempt)
                require(signed.get('state') == 'completed' and signed.get('qualification_only') is False
                    and all(signed.get('custody', {}).get(key) is True for key in
                        ['drain_confirmed', 'mutex_held_through_cuda_drain', 'prior_profile_restored']),
                    'POWER_BUDGET_DISPATCH_CUSTODY')
                field = {'pipeline_wall_seconds': 'pipeline_wall_seconds', 'training_gpu_seconds': 'allocated_gpu_seconds',
                         'video_storage_bytes': 'output_bytes', 'virtual_credits': 'charged_credits'}[component['resource']]
                resources=verified_resource_measurements(dispatch['receipt'])
                measured = resources.get(field)if field in{'pipeline_wall_seconds','allocated_gpu_seconds'}else signed.get(field)
                if field == 'allocated_gpu_seconds':
                    _budget_gpu_scope(content,resources.get('gpu_measurement_scope'))
            elif cost.get('bootstrap_scanner_reference') is not None:
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest')==scope_digest
                    and component['phase']=='safety'and component['resource']=='pipeline_wall_seconds',
                    'POWER_BUDGET_BOOTSTRAP_SCANNER_SOURCE')
                from .model_lab_scanner_bootstrap import resolve
                actual=resolve(conn,cost['bootstrap_scanner_reference'],row=row,scope_digest=scope_digest)
                require(cost['bootstrap_scanner_profile_sha256']==actual['profile_sha256']
                    and cost['bootstrap_scanner_scope']==actual['scope']
                    and cost['bootstrap_scanner_coverage']==actual['coverage']
                    and cost['bootstrap_scanner_phase_wall_seconds']==actual['phase_wall_seconds']
                    and cost['unit_scope']==actual['unit_scope'],'POWER_BUDGET_BOOTSTRAP_SCANNER_BINDING')
                measured=actual['value']
            elif cost.get('scanner_receipt_id') is not None:
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest')==scope_digest
                    and component['phase']=='safety'and component['resource']=='pipeline_wall_seconds',
                    'POWER_BUDGET_SCANNER_PHASE_SOURCE')
                from .model_lab_scanner_timing import resolve
                actual=resolve(conn,{'receipt_id':cost['scanner_receipt_id'],'receipt_sha256':cost['scanner_receipt_sha256']},
                    row=row,scope_digest=scope_digest)
                require(cost['scanner_profile_sha256']==actual['profile_sha256']
                    and cost['canonical_scan_scope']==actual['scope']and cost['scan_phase']==actual['phase']
                    and cost['case_intent_id']==actual['case_intent_id']and cost['unit_scope']==actual['unit_scope'],
                    'POWER_BUDGET_SCANNER_PHASE_BINDING')
                measured=actual['value']
            elif cost.get('coordinator_receipt_id') is not None:
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest')==scope_digest
                    and component['phase'] in {'comparison_coordinator','case_coordinator'}
                    and component['resource']=='pipeline_wall_seconds','POWER_BUDGET_COORDINATOR_SOURCE')
                from .model_lab_coordinator_timing import resolve, budget_coverage
                actual=resolve(conn,{'receipt_id':cost['coordinator_receipt_id'],
                    'receipt_sha256':cost['coordinator_receipt_sha256']},row=row,scope_digest=scope_digest)
                require(actual['phase']==component['phase']and cost['coordinator_profile_sha256']==actual['profile_sha256']
                    and cost['canonical_context']==actual['context']and cost['coverage']==actual['coverage']
                    and cost['unit_scope']==actual['unit_scope'],'POWER_BUDGET_COORDINATOR_BINDING')
                case_kind=budget_coverage(actual,schedule)
                if case_kind is not None:coordinator_case_kinds.add(case_kind)
                measured=actual['value']
            elif cost.get('phase_receipt_id') is not None:
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest') == scope_digest
                    and component['phase'] in {'media','agent'} and component['resource']=='pipeline_wall_seconds',
                    'POWER_BUDGET_CANONICAL_PHASE_SOURCE')
                from .model_lab_phase_timing import resolve
                actual=resolve(conn,cost['job_id'],phase=component['phase'],scope_digest=scope_digest,
                    campaign_id=row['id'],head_epoch=row['head_epoch'])
                require(cost['phase_receipt_id']==actual['receipt_id']
                    and cost['phase_receipt_sha256']==actual['receipt_sha256']
                    and cost['phase_profile_sha256']==actual['profile_sha256']
                    and cost['canonical_context']==actual['context']and cost['unit_scope']==actual['unit_scope'],
                    'POWER_BUDGET_CANONICAL_PHASE_BINDING')
                measured=actual['value']
            else:
                require(ref['unit_digest'] in source['content'].get('unit_digests', [])
                    and source['content'].get('scope_digest') == scope_digest, 'POWER_BUDGET_MEASURED_SOURCE')
                job = conn.execute('SELECT * FROM jobs WHERE id=%s AND workspace_id=%s', (cost['job_id'], row['workspace_id'])).fetchone()
                require(job and job['state'] == 'completed', 'POWER_BUDGET_JOB_REQUIRED')
                require(job['payload'].get('model_lab_campaign_budget_scope_digest') == scope_digest,
                        'POWER_BUDGET_ACCEPTED_CALIBRATION_SCOPE')
                if component['phase'] == 'media': _child(conn, row, job['id'])
                if component['resource'] == 'virtual_credits': measured = job['max_credits']
                elif component['resource'] == 'video_storage_bytes': measured = _child(conn, row, job['id'])['output_size_bytes']
                else:
                    if component['resource']=='pipeline_wall_seconds'and component['phase']!='training':
                        _reject_legacy_phase_wall(component['phase'])
                    context = job['payload'].get('model_lab_production_context', {})
                    require(context.get('experiment_id') == cost['experiment_id'], 'POWER_BUDGET_JOB_MEASUREMENT_BINDING')
                    measurement = _measurement(conn, cost['experiment_id'], cost['sample_id'], cost['variant'], metrics[component['resource']])
                    require(measurement.get('status') == 'measured' and measurement.get('qualified') is True, 'POWER_BUDGET_MEASUREMENT_UNAVAILABLE')
                    if component['resource']=='pipeline_wall_seconds':
                        require(component['phase']=='media'or job['payload'].get('internal_purpose')!='model_lab_production',
                            'POWER_BUDGET_PHASE_CONTEXT_REQUIRED:'+component['phase'])
                        boundary=exact.wall_unit_scope(component['phase'],measurement,schedule=schedule)
                        require(cost.get('unit_scope')==boundary,'POWER_BUDGET_PHASE_SCOPE_REQUIRED:'+component['phase'])
                    measured = measurement['value']
            require(type(measured) in {int, float} and math.isfinite(measured) and measured == cost['value'], 'POWER_BUDGET_MEASUREMENT_CHANGED')
            values.append(measured)
        if component['phase']=='case_coordinator'and component['resource']=='pipeline_wall_seconds':
            needed=set()
            if schedule['operational_reliability']['matched_pairs']:needed.add('paired')
            if schedule['critical_safety']['parents']:needed.add('critical_safety')
            require(needed<=coordinator_case_kinds,'POWER_BUDGET_COORDINATOR_CASE_KIND_COVERAGE_REQUIRED')
        totals[component['resource']] += max(values)*expected[component['phase']]
    totals['virtual_credits']=max(totals['virtual_credits'],schedule['quote_credit_floor'])
    mandatory = {(phase, 'pipeline_wall_seconds') for phase in expected} | {
        ('training', 'training_gpu_seconds'), ('media', 'video_storage_bytes'),
        ('media', 'virtual_credits'), ('agent', 'virtual_credits'), ('safety', 'virtual_credits')}
    require(mandatory <= seen and all(type(ceiling) in {int, float} and math.isfinite(ceiling)
        and ceiling > 0 and totals[name] <= ceiling for name, ceiling in request['declared_ceilings'].items()), 'POWER_FULL_BUDGET_NOT_FUNDED')
    _assessments(conn, row, content.get('assessment_ids'), kind='campaign_budget', binding=scope_digest)
    return totals


def recompute_proposal(conn, campaignrow, request_sha256, authority):
    """Read-only canonical export for the operator's content-addressed proof.

    The returned document remains a proposal. This function creates no file,
    registration, approval, held-out exposure or native admission.
    """
    from . import model_lab_campaign_evidence as evidence
    from tools import ltx_cohort_proposal as planner
    request = _bound_request(authority, request_sha256)
    imported = evidence._imported(conn, campaignrow)
    row = dict(campaignrow, _dataset_digest=imported['manifest_digest'])
    require(request['training']['manifest_digest'] == row['_dataset_digest'], 'POWER_CURRENT_TRAINING_IMPORT')
    from .model_lab_grounded_qualification import require_unreserved_groups, validation_import
    validation = validation_import(conn,row,request['evaluation']['manifest_digest'])
    require_unreserved_groups(conn,row,validation,request['validation_group_ids'])
    metric = _typed_ref(conn, row, request['canonical_references']['qualified_metric_receipt'], 'metric_qualification')
    settings = _typed_ref(conn, row, request['canonical_references']['inference_settings_record'], 'inference_settings')
    return planner.build_proposal(request, verify_unit_evidence=_unit_resolver(conn, row, request, metric, settings))


def _prospective_inventory(conn, row, request, recomputed, cohort, authority):
    """Bind sealed group identities without importing or exposing test content."""
    from ml.ltx_lab import kubric_official as official
    require(type(row.get('_authority_sha256'))is str,'POWER_CURRENT_AUTHORITY_REQUIRED')
    records = conn.execute("SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND workspace_id=%s AND head_epoch=%s AND authority_sha256=%s AND kind='official_evaluation_inventory' AND content->>'official_split'='test'",
                           (row['id'], row['workspace_id'], row['head_epoch'],row['_authority_sha256'])).fetchall()
    require(len(records) == 1, 'POWER_PROSPECTIVE_TEST_INVENTORY_REQUIRED')
    test = _record(conn, row, records[0]['id'], kinds={'official_evaluation_inventory'})['content']
    validation = official.verify_manifest(authority['dataset_roots']['official_evaluation'],
        request['evaluation']['import_id'], expected_manifest_digest=request['evaluation']['manifest_digest'])
    inventory = official.test_inventory(validation['source']['documents'])
    require(test.get('inventory_digest') == recomputed['official_test_inventory_digest'] == official.tiny.digest(inventory)
        and test.get('dataset_digest') == row['_dataset_digest'] and test.get('publisher_inventory') == inventory,
        'POWER_PROSPECTIVE_INVENTORY_SOURCE')
    archive_sha = official.SPLITS['test']['sha256']; revision = official.tiny.REPOSITORY_REVISION
    require(cohort['group_records'] and all(group.get('source_identity_kind') == 'publisher_archive_group'
        and group['source_fingerprint'] == publisher_group_identity(archive_sha, revision, group['source_group_id'])
        for group in cohort['group_records']), 'POWER_PROSPECTIVE_GROUP_IDENTITY')


def validate_power(conn, campaignrow, payload, authority):
    from . import model_lab_campaign_evidence as evidence,model_lab_budget_schedule as exact
    from tools import ltx_cohort_proposal as planner
    require(type(payload) is dict and set(payload) == {'request_sha256', 'proposal_sha256'}, 'POWER_SIGNED_PAYLOAD_SCHEMA')
    current_authority, authority_sha = evidence._authority()
    require(digest(current_authority) == digest(authority), 'POWER_AUTHORITY_CHANGED')
    request = _bound_request(authority, payload['request_sha256']); imported = evidence._imported(conn, campaignrow)
    row = dict(campaignrow, _dataset_digest=imported['manifest_digest'], _authority=authority, _authority_sha256=authority_sha)
    require(request['training']['manifest_digest'] == row['_dataset_digest'], 'POWER_CURRENT_TRAINING_IMPORT')
    from .model_lab_grounded_qualification import require_unreserved_groups, validation_import
    validation = validation_import(conn,row,request['evaluation']['manifest_digest'])
    require_unreserved_groups(conn,row,validation,request['validation_group_ids'])
    references = request['canonical_references']
    source_ref, source_content = source_review_reference(conn, row)
    require(references['source_review_receipt'] == source_ref, 'POWER_SOURCE_REVIEW_REFERENCE')
    cohort = _cohort(conn, row, references['final_cohort_record'], request)
    records = {name: _typed_ref(conn, row, references[name], kind) for name, kind in GLOBAL_KINDS.items()}
    metric = records['qualified_metric_receipt']['content']
    require(ep.qualified(metric), 'POWER_PRIMARY_METHOD_UNQUALIFIED')
    require(request['evaluation']['manifest_digest'] in metric.get('supported_evaluation_manifests', []),
            'POWER_METRIC_DOMAIN_UNQUALIFIED')
    rights = records['rights_record']['content']
    require(_utc(rights.get('expires_at')) > now(), 'POWER_RIGHTS_EXPIRED')
    settings = records['inference_settings_record']['content']
    scope = _scope(request); statistics_record = records['statistical_design_review']['content']
    selected=_endpoint_binding(request,metric,settings,statistics_record)
    if selected is not None:
        raw_protocol=evidence._proof(authority,selected['statistical_protocol_sha256'])
        planner.validate_statistical_protocol(raw_protocol)
        # _proof authenticates the original raw bytes; their hash need not be
        # the canonical reserialization hash of the parsed JSON document.
        require(statistics_record.get('statistical_protocol')==raw_protocol,
            'POWER_ORIGINAL_APPROVED_STATISTICAL_PROTOCOL_REQUIRED')
    require(statistics_record.get('scope_digest') == scope and statistics_record.get('design_method') == request['design_method']
        and statistics_record.get('power') == request['power'] and statistics_record.get('confidence') == .95,
        'POWER_INDEPENDENT_STATISTICAL_DESIGN')
    _assessments(conn, row, statistics_record.get('assessment_ids'), kind='statistical_design', binding=scope)
    resolver = _unit_resolver(conn, row, request, records['qualified_metric_receipt'], records['inference_settings_record'])
    recomputed = planner.build_proposal(request, verify_unit_evidence=resolver)
    supplied = evidence._proof(authority, payload['proposal_sha256'])
    # Compare every count, variance, budget and blocker to the actual fresh
    # recomputation. An edited empty blocker list never grants authority.
    require(digest(supplied) == digest(recomputed), 'POWER_PROPOSAL_RECOMPUTATION_CHANGED')
    require(all(endpoint['complete_scene_groups'] >= 2 and endpoint['meets_selected_design']
        and endpoint['registered_required_groups'] is not None for endpoint in recomputed['endpoints']), 'POWER_SCENE_COUNTS_NOT_POWERED')
    observed_document = evidence._proof(authority, request['observations']['sha256'])
    require(recomputed['schedule'] == {'camera_ids': request['camera_ids'], 'generation_seeds': request['generation_seeds']}
        and settings.get('settings_digest') == observed_document['inference_settings_digest'], 'POWER_SETTINGS_BINDING')
    overlap = recomputed['cross_import_overlap_audit']
    require(not overlap['scene_id_overlap'] and not overlap['metadata_fingerprint_overlap']
        and not overlap['exact_rgb_file_overlap_count'], 'POWER_SOURCE_OVERLAP')
    _assessments(conn, row, statistics_record.get('source_assessment_ids'), kind='source_independence', binding=overlap['audit_digest'])
    require(statistics_record.get('independence_claim') == 'scene_group_sampling_only', 'POWER_UNSUPPORTED_GENERALIZATION_CLAIM')
    reliability = _reliability(conn, row, records['operational_design_record'], scope)
    require(reliability['pairs'] == request['workload']['independent_reliability_pairs'],
        'POWER_COMPLETE_CONTROL_AND_RELIABILITY_SCHEDULE')
    safety = _safety(conn, row, records['critical_safety_evaluation_record'], request['critical_safety_inventory'])
    budget_record = _typed_ref(conn, row, statistics_record.get('budget_reference'), 'campaign_budget')
    engineering_coverage = {}
    budget = _budget(conn, row, budget_record, request, recomputed, scope, engineering_coverage)
    require(recomputed['release_schedule']['final_media_pairs_planned'] >= 200
        and safety['cases'] >= 300 and recomputed['release_constraints']['independent_reviewers'] >= 3, 'POWER_RELEASE_FLOORS')
    # Power preregisters publisher identities before final test access. Actual
    # archive/member/pixel identity audits are mandatory final-evaluation gates,
    # never prerequisites that would force test exposure before this freeze.
    _prospective_inventory(conn, row, request, recomputed, cohort, authority)
    result={'dataset_digest': row['_dataset_digest'], 'request_sha256': payload['request_sha256'],
        'proposal_sha256': payload['proposal_sha256'], 'recomputed_proposal_digest': recomputed['proposal_digest'],
        'canonical_refs': references, 'cohort_digest': cohort['cohort_digest'], 'groups_digest': cohort['groups_digest'],
        'independent_groups': len(cohort['group_records']), 'planned_groups': len(request['final_group_ids']),
        'source_review_ids': source_content['review_ids'], 'scope_digest': scope,
        'reliability': reliability, 'critical_safety': safety, 'verified_budget_estimate': budget,
        'engineering_calibration_coverage':engineering_coverage,
        'exact_budget_schedule':exact.schedule(request,critical_safety_cases=safety['cases']),
        'prospective_test_policy': PROSPECTIVE_POLICY, 'test_source_verification': 'publisher_metadata_only',
        'test_archive_or_media_read_by_power_registration': False,
        'final_source_audit_required': ['actual_archive_checksum_and_membership', 'predeclared_group_to_actual_metadata_identity',
            'cross_import_exact_and_perceptual_overlap', 'object_asset_claim_limits', 'no_group_reselection'],
        'release_constraints': recomputed['release_constraints'], 'quality_qualified': False, 'release_qualified': False}
    if selected is not None:result.update(endpoint_protocol=selected,
        statistical_protocol_sha256=selected['statistical_protocol_sha256'],
        statistical_protocol=deepcopy(raw_protocol))
    return result
