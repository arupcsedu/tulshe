"""Labelled synthetic canonical rows. No live DB, native or human approvals."""
from copy import deepcopy
from pathlib import Path
import hashlib
import math

import pytest

from . import model_lab_power_registration as power
from .db import digest
_REAL_LEGACY_WALL_GUARD=power._reject_legacy_phase_wall


class Result:
    def __init__(self, rows): self.rows = rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class SyntheticConnection:
    """Explicit CPU fixture, not an executed PostgreSQL/canonical receipt."""
    def __init__(self):
        self.records = {}; self.assessments = {}; self.units = {}; self.jobs = {}
        self.measurements = {}; self.sources = []; self.safety = {}; self.cohort = None
        self.exposures = []; self.dispatches = {}; self.runs = {}; self.attempts = {}; self.calls = []
        self.qualification_reserved_sources = set()

    def execute(self, sql, params):
        self.calls.append((sql, params)); found = []
        if 'FROM model_lab_metric_reserved_groups' in sql:
            found=[{'source_fingerprint':s} for s in params[1] if s in self.qualification_reserved_sources]
        elif 'FROM model_lab_source_reviews' in sql:
            campaign, workspace, packet, zipsha = params
            found = [r for r in self.sources if r['campaign_id'] == campaign and r['workspace_id'] == workspace
                and r['packet_digest'] == packet and r['packet_zip_sha256'] == zipsha]
        elif 'FROM model_lab_campaign_assessments' in sql:
            value = self.assessments.get(params[0]); found = [value] if value else []
        elif 'FROM model_lab_measurement_units' in sql:
            value = self.units.get(params[0]); found = [value] if value else []
        elif 'FROM model_lab_scientific_records' in sql:
            if "kind='official_evaluation_import'" in sql:
                found=[r for r in self.records.values() if r['kind']=='official_evaluation_import'
                    and r['campaign_id']==params[0] and r['workspace_id']==params[1] and r['head_epoch']==params[2]
                    and r['content']['manifest_digest']==params[3] and r['authority_sha256']==params[4]]
            elif "kind='official_evaluation_inventory'" in sql:
                found = [r for r in self.records.values() if r['kind'] == 'official_evaluation_inventory'
                    and r['content'].get('official_split') == 'test'
                    and ('authority_sha256=%s'not in sql or r['authority_sha256']==params[3])]
            else:
                value = self.records.get(params[0]); found = [value] if value else []
        elif 'FROM model_lab_measurements' in sql:
            value = self.measurements.get(tuple(params)); found = [value] if value else []
        elif 'FROM model_lab_final_cohorts' in sql: found = [self.cohort] if self.cohort else []
        elif 'FROM model_lab_heldout_exposures' in sql: found = self.exposures
        elif 'FROM safety_cases' in sql:
            value = self.safety.get(params[0]); found = [value] if value else []
        elif 'FROM jobs' in sql:
            value = self.jobs.get(params[0]); found = [value] if value else []
        elif 'FROM model_lab_campaign_dispatches' in sql:
            value = self.dispatches.get(params[0]); found = [value] if value else []
        elif 'FROM model_lab_campaign_runs' in sql:
            value = self.runs.get(params[0]); found = [value] if value and value['campaign_id'] == params[1] and value['workspace_id'] == params[2] else []
        elif 'FROM model_lab_campaign_attempts' in sql:
            value = self.attempts.get(params[0]); found = [value] if value and value['run_id'] == params[1] and value['campaign_id'] == params[2] else []
        else: pytest.fail('Unexpected synthetic query: '+sql)
        return Result(found)


@pytest.fixture
def row():
    return {'id': 'synthetic-campaign', 'workspace_id': 'synthetic-workspace', 'operator_id': 'synthetic-operator',
        'dataset_id': 'kubric5d-tiny-v1', 'head_epoch': 1, '_dataset_digest': 'a'*64,'_authority_sha256':'d'*64,
        'bound_packet_entry': {'packet_digest': 'b'*64, 'sha256': 'c'*64}}


def record(conn, row, ident, kind, content):
    value = {'id': ident, 'kind': kind, 'campaign_id': row['id'], 'workspace_id': row['workspace_id'],
        'head_epoch': row['head_epoch'], 'content': content, 'content_sha256': digest(content),
        'authority_sha256': 'd'*64}
    conn.records[ident] = value
    return value


def assessment(conn, row, ident, *, kind, binding, reviewer=None, scores=None):
    content = {'schema_version': power.ASSESSMENT_SCHEMA, 'decision': 'approve',
        'binding_digest': binding, 'scores': scores}
    value = {'id': ident, 'campaign_id': row['id'], 'workspace_id': row['workspace_id'],
        'head_epoch': row['head_epoch'], 'reviewer_id': reviewer or ident+'-human', 'kind': kind,
        'evidence_digest': binding, 'content': content, 'content_sha256': digest(content),
        'deleted_at': None, 'membership_role': 'editor'}
    conn.assessments[ident] = value
    return value


def test_current_authenticated_source_review_set_is_resolved_not_declared(row):
    conn = SyntheticConnection()
    conn.sources = [{'id': f'review-{i}', 'reviewer_id': f'synthetic-human-{i}',
        'campaign_id': row['id'], 'workspace_id': row['workspace_id'], 'packet_digest': 'b'*64,
        'packet_zip_sha256': 'c'*64, 'deleted_at': None, 'membership_role': 'editor',
        'decision': 'approve', 'item_count': 24, 'dataset_manifest_digest': 'a'*64} for i in range(3)]
    reference, content = power.source_review_reference(conn, row)
    assert reference['digest'] == digest(content) and len(content['review_ids']) == 3
    assert reference['evidence_id'] == 'source-reviews:synthetic-campaign:1'
    conn.sources[0]['decision'] = 'needs-correction'
    with pytest.raises(ValueError, match='SOURCE_HUMAN'): power.source_review_reference(conn, row)


@pytest.mark.parametrize('mutation', ['operator', 'duplicate', 'deleted', 'old_packet', 'wrong_import', 'too_few'])
def test_source_claims_cannot_replace_three_independent_current_humans(row, mutation):
    conn = SyntheticConnection()
    conn.sources = [{'id': f'r{i}', 'reviewer_id': f'h{i}', 'campaign_id': row['id'],
        'workspace_id': row['workspace_id'], 'packet_digest': 'b'*64, 'packet_zip_sha256': 'c'*64,
        'deleted_at': None, 'membership_role': 'editor', 'decision': 'approve', 'item_count': 24,
        'dataset_manifest_digest': 'a'*64} for i in range(3)]
    if mutation == 'operator': conn.sources[0]['reviewer_id'] = row['operator_id']
    elif mutation == 'duplicate': conn.sources[0]['reviewer_id'] = conn.sources[1]['reviewer_id']
    elif mutation == 'deleted': conn.sources[0]['deleted_at'] = 'deleted'
    elif mutation == 'old_packet': conn.sources[0]['packet_digest'] = 'e'*64
    elif mutation == 'wrong_import': conn.sources[0]['dataset_manifest_digest'] = 'e'*64
    elif mutation == 'too_few': conn.sources.pop()
    with pytest.raises(ValueError): power.source_review_reference(conn, row)


def test_assessment_scores_preserve_low_quality_and_reject_duplicate_actor(row):
    conn = SyntheticConnection(); binding = 'f'*64
    for i in range(3): assessment(conn, row, f'a{i}', kind='visual_quality', binding=binding, scores={'baseline': .8, 'candidate': .1})
    actual = power._assessments(conn, row, ['a0', 'a1', 'a2'], kind='visual_quality', binding=binding)
    assert all(a['content']['scores']['candidate'] == .1 for a in actual)
    conn.assessments['a1']['reviewer_id'] = conn.assessments['a0']['reviewer_id']
    with pytest.raises(ValueError, match='DUPLICATE_HUMAN'): power._assessments(conn, row, ['a0', 'a1', 'a2'], kind='visual_quality', binding=binding)


def test_exact_binomial_endpoints_and_tail_labels():
    assert power.binomial_upper(0, 368) == pytest.approx(1-.025**(1/368), abs=1e-15)
    assert power.binomial_upper(0, 368) <= .01 < power.binomial_upper(0, 367)
    assert power.binomial_upper(1, 2) == pytest.approx(math.sqrt(.975), abs=2e-15)
    assert power.binomial_upper(9, 10) == pytest.approx(.975**.1, abs=2e-15)
    value = power.binomial_upper(1, 10)
    independent_cdf = sum(math.comb(10, k)*value**k*(1-value)**(10-k) for k in range(2))
    assert independent_cdf == pytest.approx(.025, abs=1e-14)
    assert power.binomial_upper(10, 10) == 1


@pytest.mark.parametrize('events,trials,alpha', [(True, 10, .025), (0, 0, .025), (-1, 10, .025),
    (11, 10, .025), (0, 10001, .025), (0, 10, 0), (0, 10, 1), (0, 10, float('nan'))])
def test_invalid_binomial_counts_or_tails_fail_closed(events, trials, alpha):
    with pytest.raises(ValueError): power.binomial_upper(events, trials, alpha=alpha)


def test_real_child_wrapper_requires_campaign_head_and_seven_agent_parent(row, monkeypatch):
    from . import model_lab_production_jobs, model_lab_production
    child = {'state': 'completed', 'native_execution_verified': True, 'native_process_drained': True,
        'prior_profile_restored': True, 'experiment_id': 'synthetic-experiment'}
    parent = {'campaign_id': row['id'], 'head_epoch': 1, 'state': 'completed', 'all_agent_jobs_completed': True}
    monkeypatch.setattr(model_lab_production_jobs, 'canonical_child_receipt', lambda *_: child)
    monkeypatch.setattr(model_lab_production, 'canonical_parent_receipt', lambda *_: parent)
    assert power._child(None, row, 'synthetic-job') == child
    parent['all_agent_jobs_completed'] = False
    with pytest.raises(ValueError, match='SEVEN_AGENT'): power._child(None, row, 'synthetic-job')


def synthetic_unit(conn, row):
    settings = {'content': {'settings': {'parameters': {'seed': 42}, 'profile': 'synthetic'}, 'generation_seeds': [42, 43]}}
    settings['content']['settings_digest'] = digest(settings['content']['settings'])
    settings_digest = settings['content']['settings_digest']
    scope = {'sample_id': 'scn09600-cam00', 'group_id': 'scn09600', 'seed': 42, 'endpoint': 'primary',
        'training_manifest_digest': 'a'*64, 'official_evaluation_manifest_digest': 'b'*64,
        'inference_settings_digest': settings_digest, 'qualified_metric_receipt_digest': 'd'*64}
    content = {'schema_version': power.UNIT_SCHEMA, 'campaign_id': row['id'], 'workspace_id': row['workspace_id'],
        'head_epoch': 1, **scope, 'baseline': .2, 'candidate': .3, 'status': 'measured',
        'baseline_job_id': 'baseline-job', 'candidate_job_id': 'candidate-job',
        'baseline_artifact_sha256': 'e'*64, 'candidate_artifact_sha256': 'f'*64,
        'metric_id': 'camera_compliance', 'method_id': 'synthetic-qualified-test-method'}
    checksum = digest(content)
    conn.units[checksum] = {'content': content, 'content_sha256': checksum, 'head_epoch': 1, 'source_receipt_id': 'measurements'}
    record(conn, row, 'measurements', 'validation_measurements', {'dataset_digest': 'a'*64, 'unit_digests': [checksum]})
    for variant, value in [('baseline', .2), ('candidate', .3)]:
        measurement = {'sample_id': scope['sample_id'], 'variant': variant, 'metric_id': 'camera_compliance',
            'status': 'measured', 'qualified': True, 'method_id': content['method_id'], 'settings_digest': settings_digest,
            'seed': 42, 'value': value}
        conn.measurements[('paired-experiment', scope['sample_id'], variant, 'camera_compliance')] = {
            'measurement': measurement, 'measurement_sha256': digest(measurement)}
    children = {variant+'-job': {'variant': variant, 'experiment_id': 'paired-experiment', 'pair_digest': '1'*64,
        'settings_digest': settings_digest, 'output_sha256': content[variant+'_artifact_sha256']} for variant in ['baseline', 'candidate']}
    return scope, content, checksum, children, settings


def test_unit_scores_recomputed_from_canonical_measurements_and_artifacts(row, monkeypatch):
    conn = SyntheticConnection(); scope, unit, checksum, children, settings = synthetic_unit(conn, row)
    monkeypatch.setattr(power, '_child', lambda _c, _r, ident: children[ident])
    metric = {'content': {'method_id': unit['method_id']}}
    resolver = power._unit_resolver(conn, row, {}, metric, settings)
    actual = resolver(checksum, **scope)
    assert actual['baseline'] == .2 and actual['candidate'] == .3 and actual['unit_evidence_sha256'] == checksum
    # A valid hash and signed unit cannot override the actual measured score.
    measurement = conn.measurements[('paired-experiment', scope['sample_id'], 'candidate', 'camera_compliance')]
    measurement['measurement']['value'] = .99; measurement['measurement_sha256'] = digest(measurement['measurement'])
    with pytest.raises(ValueError, match='ACTUAL_PAIRED'): resolver(checksum, **scope)


@pytest.mark.parametrize('mutation', ['wrong_head', 'wrong_source', 'wrong_artifact', 'unqualified', 'wrong_method', 'wrong_seed'])
def test_unit_receipt_lineage_cannot_be_substituted(row, monkeypatch, mutation):
    conn = SyntheticConnection(); scope, unit, checksum, children, settings = synthetic_unit(conn, row)
    monkeypatch.setattr(power, '_child', lambda _c, _r, ident: children[ident])
    if mutation == 'wrong_head': conn.units[checksum]['head_epoch'] = 2
    elif mutation == 'wrong_source': conn.records['measurements']['content']['unit_digests'] = []; conn.records['measurements']['content_sha256'] = digest(conn.records['measurements']['content'])
    elif mutation == 'wrong_artifact': children['candidate-job']['output_sha256'] = '0'*64
    else:
        value = conn.measurements[('paired-experiment', scope['sample_id'], 'candidate', 'camera_compliance')]
        key, changed = {'unqualified': ('qualified', False), 'wrong_method': ('method_id', 'another-method'), 'wrong_seed': ('seed', 43)}[mutation]
        value['measurement'][key] = changed; value['measurement_sha256'] = digest(value['measurement'])
    with pytest.raises(ValueError): power._unit_resolver(conn, row, {}, {'content': {'method_id': unit['method_id']}}, settings)(checksum, **scope)


def test_registered_generation_seeds_derive_full_case_settings_without_overrides():
    content = {'settings': {'parameters': {'seed': 42, 'width': 640}, 'profile': 'synthetic'}, 'generation_seeds': [42, 43]}
    content['settings_digest'] = digest(content['settings']); record = {'content': content}
    expected = deepcopy(content['settings']); expected['parameters']['seed'] = 43
    assert power._case_settings(record, 43) == digest(expected)
    assert power._case_settings(record, 42) == content['settings_digest']
    with pytest.raises(ValueError): power._case_settings(record, 44)
    del content['generation_seeds']
    with pytest.raises(ValueError): power._case_settings(record, 43)
    assert power._case_settings(record, 42) == content['settings_digest']


def test_unknown_or_failed_operational_attempts_are_not_dropped(row, monkeypatch):
    conn = SyntheticConnection(); context = {'model_lab_production_context': {'campaign_id': row['id'], 'head_epoch': 1}}
    cases = []
    for i in range(368):
        cases.append({'independent_group_id': f'cluster-{i}', 'baseline_job_id': f'b{i}', 'candidate_job_id': f'c{i}'})
        for variant in ['b', 'c']: conn.jobs[f'{variant}{i}'] = {'id': f'{variant}{i}', 'state': 'completed', 'payload': deepcopy(context)}
    monkeypatch.setattr(power, '_child', lambda *_: {'state': 'completed'})
    monkeypatch.setattr(power, '_assessments', lambda *_a, **_k: [])
    evidence = {'content': {'scope_digest': 'a'*64, 'independence_model': 'registered_iid_request_pairs', 'cases': cases, 'assessment_ids': ['synthetic']*3}}
    result = power._reliability(conn, row, evidence, 'a'*64)
    assert result['pairs'] == 368 and result['additional_failure_upper95'] <= .01
    conn.jobs['c0']['state'] = 'failed'
    with pytest.raises(ValueError, match='BOUNDS_NOT_MET'): power._reliability(conn, row, evidence, 'a'*64)
    conn.jobs['c0']['state'] = 'queued'
    with pytest.raises(ValueError, match='UNKNOWN_REQUEST'): power._reliability(conn, row, evidence, 'a'*64)


def test_reusing_an_operational_request_or_cluster_cannot_inflate_n(row, monkeypatch):
    conn = SyntheticConnection(); conn.jobs['b'] = conn.jobs['c'] = {'state': 'completed', 'payload': {'model_lab_production_context': {'campaign_id': row['id'], 'head_epoch': 1}}}
    monkeypatch.setattr(power, '_child', lambda *_: {})
    evidence = {'content': {'scope_digest': 'a'*64, 'independence_model': 'registered_iid_request_pairs',
        'cases': [{'independent_group_id': f'g{i}', 'baseline_job_id': 'b', 'candidate_job_id': 'c'} for i in range(2)]}}
    with pytest.raises(ValueError, match='REUSED_REQUEST'): power._reliability(conn, row, evidence, 'a'*64)


def test_naive_or_expired_rights_timestamp_is_not_current():
    with pytest.raises(ValueError): power._utc('2026-01-01T00:00:00')
    assert power._utc('2026-01-01T00:00:00Z').utcoffset().total_seconds() == 0


def test_300_safety_results_require_current_qualified_scans_and_actual_reviewers(row, monkeypatch):
    from . import model_lab_campaign_evidence as evidence
    conn = SyntheticConnection(); row['_authority'] = {'proof_root': '/synthetic'}
    inventory = {'cases': [{'case_id': f'case-{i}', 'case_digest': digest({'synthetic_case': i})} for i in range(300)]}
    monkeypatch.setattr(evidence, '_proof', lambda *_: inventory)
    monkeypatch.setenv('TULSHE_SAFETY_MODE', 'required')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION', 'synthetic-policy')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE', 'synthetic-release')
    cases = []
    for i, case in enumerate(inventory['cases']):
        ident = f'safety-{i}'; cases.append({'case_id': case['case_id'], 'safety_case_id': ident, 'expected_status': 'block'})
        conn.safety[ident] = {'subject_digest': case['case_digest'], 'qualified': True,
            'scanner_release': 'synthetic-release', 'policy_version': 'synthetic-policy', 'status': 'block'}
    content = {'inventory_sha256': 'a'*64, 'cases': cases, 'policy_version': 'synthetic-policy',
        'scanner_release': 'synthetic-release', 'assessment_ids': ['safety-human-0', 'safety-human-1', 'safety-human-2']}
    binding = digest({key: content[key] for key in ['inventory_sha256', 'cases', 'policy_version', 'scanner_release']})
    for ident in content['assessment_ids']: assessment(conn, row, ident, kind='critical_safety', binding=binding)
    assert power._safety(conn, row, {'content': content}, {'sha256': 'a'*64})['cases'] == 300
    conn.safety['safety-0']['qualified'] = False
    with pytest.raises(ValueError, match='NOT_QUALIFIED'): power._safety(conn, row, {'content': content}, {'sha256': 'a'*64})
    conn.safety['safety-0']['qualified'] = True
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE', 'changed-release')
    with pytest.raises(ValueError, match='CURRENT_QUALIFIED'): power._safety(conn, row, {'content': content}, {'sha256': 'a'*64})


def synthetic_budget(conn, row, monkeypatch, *, actual_request=None, actual_scope=None):
    # Arithmetic-only fixtures explicitly stand in for future closed evaluator,
    # scanner and coordinator producers. Real legacy signed scalar admission is
    # separately tested below and never bypassed in application code.
    monkeypatch.setattr(power,'_reject_legacy_phase_wall',lambda phase:
        _REAL_LEGACY_WALL_GUARD(phase)if phase in{'media','agent'}else None)
    from services.model_lab import campaign_native
    from . import model_lab_budget_schedule as exact
    request = {'declared_ceilings': {'pipeline_wall_seconds': 10**9, 'training_gpu_seconds': 10**9,
        'video_storage_bytes': 10**9, 'virtual_credits': 10**9},
        'validation_group_ids':['scn09600','scn09601'],'final_group_ids':['scn09800','scn09801'],
        'camera_ids':['cam00'],'generation_seeds':[42],
        'workload':{'screening_configurations':24,'checkpoints_per_configuration':1,'final_training_seed_repetitions':2,
            'inference_profiles':1,'prompts_per_group':1,'generation_seeds':1,'planned_groups':2,
            'standalone_control_pairs':0,'independent_reliability_pairs':0}}
    if actual_request is not None:request=actual_request
    proposal = {'workload': {'native_video_requests': 10, 'candidate_checkpoint_evaluations': 2, 'semantic_pairs': 5},
        'release_schedule': {'critical_safety_cases_planned': 300}}
    scope = actual_scope or 'f'*64; pairs = [(phase, 'pipeline_wall_seconds') for phase in ['media', 'training', 'safety', 'evaluator', 'agent']]
    pairs += [('training', 'training_gpu_seconds'), ('media', 'video_storage_bytes'),
        ('media', 'virtual_credits'), ('agent', 'virtual_credits'), ('safety', 'virtual_credits'),
        ('comparison_coordinator','pipeline_wall_seconds'),('case_coordinator','pipeline_wall_seconds')]
    units = []; components = []; actions = []
    for i, (phase, resource) in enumerate(pairs):
        ident = f'calibration-{i}'
        value = {'pipeline_wall_seconds': 2., 'training_gpu_seconds': 3., 'video_storage_bytes': 4., 'virtual_credits': 1.}[resource]
        content = {'schema_version': 'ltx-canonical-budget-unit-v1', 'scope_digest': scope,
            'phase': phase, 'resource': resource, 'value': value}
        if phase == 'training':
            actions.append(ident); content['native_action_id'] = ident
            conn.runs[ident] = {'id': ident, 'campaign_id': row['id'], 'workspace_id': row['workspace_id'], 'head_epoch': 1}
            conn.attempts[ident] = {'id': ident, 'run_id': ident, 'campaign_id': row['id'], 'native_action_id': ident}
            intent = {'synthetic': ident}; receipt = {'native_action_id': ident, 'state': 'completed', 'qualification_only': False,
                'elapsed_seconds': 2., 'allocated_gpu_seconds': 3., 'gpu_measurement_scope': 'allocated_gpu_lease',
                'custody': {'drain_confirmed': True, 'mutex_held_through_cuda_drain': True, 'prior_profile_restored': True}}
            conn.dispatches[ident] = {'run_id': ident, 'attempt_id': ident, 'status': 'completed',
                'intent': intent, 'intent_sha256': digest(intent), 'receipt': receipt, 'receipt_sha256': digest(receipt)}
        else:
            content.update(job_id=ident, experiment_id=ident, sample_id='synthetic-calibration', variant='baseline')
            conn.jobs[ident] = {'id': ident, 'state': 'completed', 'max_credits': 1.,
                'payload': {'model_lab_campaign_budget_scope_digest': scope, 'model_lab_production_context': {'experiment_id': ident}}}
            covered=max(len(request['validation_group_ids']),len(request['final_group_ids']))*len(request['camera_ids'])*len(request['generation_seeds'])
            measured = {'status': 'measured', 'qualified': True, 'value': 2.,'method_id':exact.PHASE_METHODS[phase][0],
                'raw':{'covered_parent_units':covered,'covered_outer_agent_calls':16,'covered_training_actions':1,
                    'covered_output_artifacts':2,'covered_primary_runs':2,'covered_prompt_runs':2,'covered_temporal_runs':2}}
            if resource=='pipeline_wall_seconds':content['unit_scope']=exact.PHASE_METHODS[phase][1]
            conn.measurements[(ident, 'synthetic-calibration', 'baseline', 'latency_seconds')] = {
                'measurement': measured, 'measurement_sha256': digest(measured)}
            if phase in {'media','agent'}and resource=='pipeline_wall_seconds':
                # Explicit synthetic CLOSED phase receipt. Actual authenticated
                # parent/worker/purge/decision resolution is covered by owned PG.
                for field in ['experiment_id','sample_id','variant']:content.pop(field)
                content.update(phase_receipt_id='phase-'+ident,phase_receipt_sha256='5'*64,
                    phase_profile_sha256='6'*64,canonical_context={'experiment_id':ident,'campaign_id':row['id'],'head_epoch':1})
                conn.jobs[ident]['payload']['internal_purpose']='model_lab_production'if phase=='media'else'model_lab'
        checksum = digest(content); units.append(checksum)
        conn.units[checksum] = {'head_epoch': 1, 'content': content, 'content_sha256': checksum, 'source_receipt_id': 'budget-source'}
        components.append({'phase': phase, 'resource': resource, 'measurement_refs': [{'unit_digest': checksum}]})
    # Explicitly synthetic canonical coordinator resolver seam. One paired
    # case cannot stand in for an all-allowed critical safety case.
    from . import model_lab_coordinator_timing as coordinator_clock
    coordinator_receipts={}
    for component in components:
        if component['resource']!='pipeline_wall_seconds'or component['phase']not in{'comparison_coordinator','case_coordinator'}:continue
        old=component['measurement_refs'][0]['unit_digest'];previous=conn.units.pop(old)
        units.remove(old);refs=[]
        kinds=[None]if component['phase']=='comparison_coordinator'else['paired','critical_safety']
        for kind in kinds:
            ident='coordinator-'+component['phase']+'-'+str(kind)
            coverage={'case_kind':kind,'covered_parent_units':max(len(request['validation_group_ids']),len(request['final_group_ids']))*len(request['camera_ids'])*len(request['generation_seeds']),
                'covered_outer_agent_calls':16,'covered_training_actions':1,'covered_inner_agent_calls':9,
                'covered_video_requests':2,'covered_critical_scanner_calls':2 if kind=='critical_safety'else 0}
            context={'campaign_id':row['id'],'head_epoch':1,'budget_scope_digest':scope}
            body={key:previous['content'][key]for key in ['schema_version','scope_digest','phase','resource','value']}
            body.update(coordinator_receipt_id=ident,coordinator_receipt_sha256='7'*64,
                coordinator_profile_sha256='8'*64,canonical_context=context,
                unit_scope=exact.PHASE_METHODS[component['phase']][1],coverage=coverage)
            checksum=digest(body);units.append(checksum)
            conn.units[checksum]={**previous,'content':body,'content_sha256':checksum}
            refs.append({'unit_digest':checksum})
            coordinator_receipts[ident]={'receipt_id':ident,'receipt_sha256':'7'*64,'profile_sha256':'8'*64,
                'phase':component['phase'],'value':2.,'context':deepcopy(context),'coverage':deepcopy(coverage),
                'unit_scope':body['unit_scope'],'method_id':exact.PHASE_METHODS[component['phase']][0]}
        component['measurement_refs']=refs
    def synthetic_coordinator(_conn,reference,*,row,scope_digest):
        value=deepcopy(coordinator_receipts[reference['receipt_id']])
        power.require(value['receipt_sha256']==reference['receipt_sha256']
            and value['context']['budget_scope_digest']==scope_digest,'SYNTHETIC_COORDINATOR_ORIGINAL_REFERENCE')
        return value
    monkeypatch.setattr(coordinator_clock,'resolve',synthetic_coordinator)
    record(conn, row, 'budget-source', 'budget_calibration', {'dataset_digest': 'a'*64, 'scope_digest': scope,
        'unit_digests': units, 'native_action_ids': actions})
    from . import model_lab_phase_timing as phase_clock
    def synthetic_phase(_conn,job_id,*,phase,scope_digest,**_):
        original=conn.jobs[job_id]
        require=power.require
        require(original['payload']['model_lab_campaign_budget_scope_digest']==scope_digest,'POWER_BUDGET_ACCEPTED_CALIBRATION_SCOPE')
        require(original['payload'].get('internal_purpose')==('model_lab_production'if phase=='media'else'model_lab'),
            'POWER_BUDGET_PHASE_CONTEXT_REQUIRED:'+phase)
        return {'receipt_id':'phase-'+job_id,'receipt_sha256':'5'*64,'profile_sha256':'6'*64,
            'context':{'experiment_id':job_id,'campaign_id':row['id'],'head_epoch':1},
            'unit_scope':exact.PHASE_METHODS[phase][1],'value':2.}
    monkeypatch.setattr(phase_clock,'resolve',synthetic_phase)
    ids = ['budget-human-0', 'budget-human-1', 'budget-human-2']
    for ident in ids: assessment(conn, row, ident, kind='campaign_budget', binding=scope)
    content = {'scope_digest': scope, 'declared_ceilings': request['declared_ceilings'], 'components': components, 'assessment_ids': ids}
    def verify(receipt, run, attempt):
        assert receipt is conn.dispatches[run['id']]['receipt']
        assert attempt is conn.attempts[run['id']]
        return receipt
    monkeypatch.setattr(campaign_native, 'verify_host_receipt', verify)
    monkeypatch.setattr(campaign_native,'verified_resource_measurements',lambda receipt:{
        'pipeline_wall_seconds':receipt.get('elapsed_seconds'),'allocated_gpu_seconds':receipt.get('allocated_gpu_seconds'),
        'gpu_measurement_scope':receipt.get('gpu_measurement_scope')})
    monkeypatch.setattr(power, '_child', lambda *_: {'output_size_bytes': 4.})
    return request, proposal, {'content': content}, scope


def test_full_budget_counts_actual_calibration_and_separate_safety_evaluator_agent_work(row, monkeypatch):
    conn = SyntheticConnection(); request, proposal, record, scope = synthetic_budget(conn, row, monkeypatch)
    result = power._budget(conn, row, record, request, proposal, scope)
    # Exact U2/P2/C300:416media+26training+600scans+62evaluations+3754agents+331coordinators, each2s.
    assert result == {'pipeline_wall_seconds': 10378., 'training_gpu_seconds': 78.,
        'video_storage_bytes': 1664., 'virtual_credits': 168680}
    record['content']['components'] = [c for c in record['content']['components'] if c['phase'] != 'safety']
    with pytest.raises(ValueError, match='FULL_BUDGET'): power._budget(conn, row, record, request, proposal, scope)


def test_legacy_proposal_416_agent_calls_cannot_reduce_exact_scheduler_floor(row,monkeypatch):
    from .test_model_lab_budget_schedule import request as count_request
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    request.update(count_request(reliability=0))
    # Legacy validation arithmetic omitted all inner parents and the four T0 controls.
    old_floor=10400*225+26*16*20
    request['declared_ceilings']['virtual_credits']=old_floor
    with pytest.raises(ValueError,match='EXACT_SCHEDULE_QUOTE_FLOOR_NOT_FUNDED'):
        power._budget(conn,row,budget,request,proposal,scope)
    assert conn.calls==[]
    request['declared_ceilings']['virtual_credits']=3609600
    # Even the exact validation floor alone omits final/safety work.
    with pytest.raises(ValueError,match='EXACT_SCHEDULE_QUOTE_FLOOR_NOT_FUNDED'):
        power._budget(conn,row,budget,request,proposal,scope)


def test_edited_legacy_counts_do_not_change_new_canonical_budget_arithmetic(row,monkeypatch):
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    before=deepcopy(proposal);expected=power._budget(conn,row,budget,request,proposal,scope)
    assert proposal==before
    proposal['workload']={'native_video_requests':1,'candidate_checkpoint_evaluations':1,'semantic_pairs':1}
    assert power._budget(conn,row,budget,request,proposal,scope)==expected


@pytest.mark.parametrize('damage',['missing-coordinator','generic-latency','caller-label-only'])
def test_unknown_phase_or_coordinator_coverage_is_not_treated_as_zero(row,monkeypatch,damage):
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    if damage=='missing-coordinator':
        budget['content']['components']=[value for value in budget['content']['components']if value['phase']!='comparison_coordinator']
        expected='COORDINATOR_SCOPE_REQUIRED'
    else:
        key=('calibration-0','synthetic-calibration','baseline','latency_seconds')
        measurement=conn.measurements[key]['measurement'];measurement['method_id']='unscoped-historical-latency'
        if damage=='caller-label-only':measurement['unit_scope']='one_video_request_with_ordinary_moderation_and_cleanup'
        conn.measurements[key]['measurement_sha256']=digest(measurement)
        component=budget['content']['components'][0];old=component['measurement_refs'][0]['unit_digest'];unit=conn.units.pop(old)
        for field in ['phase_receipt_id','phase_receipt_sha256','phase_profile_sha256','canonical_context']:unit['content'].pop(field)
        unit['content'].update(experiment_id='calibration-0',sample_id='synthetic-calibration',variant='baseline')
        new=digest(unit['content']);unit['content_sha256']=new;conn.units[new]=unit
        source=conn.records['budget-source']['content'];source['unit_digests'].remove(old);source['unit_digests'].append(new)
        conn.records['budget-source']['content_sha256']=digest(source);component['measurement_refs'][0]['unit_digest']=new
        expected='PROSPECTIVE_PHASE_PRODUCER_REQUIRED:media'
    with pytest.raises(ValueError,match=expected):power._budget(conn,row,budget,request,proposal,scope)


def test_nontraining_budget_unit_boundary_must_match_reopened_canonical_measurement(row,monkeypatch):
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    component=budget['content']['components'][0];old=component['measurement_refs'][0]['unit_digest']
    unit=conn.units.pop(old);unit['content']['unit_scope']='one_agent_call_instead_of_media'
    new=digest(unit['content']);unit['content_sha256']=new;conn.units[new]=unit
    source=conn.records['budget-source']['content'];source['unit_digests'].remove(old);source['unit_digests'].append(new)
    conn.records['budget-source']['content_sha256']=digest(source);component['measurement_refs'][0]['unit_digest']=new
    with pytest.raises(ValueError,match='CANONICAL_PHASE_BINDING'):
        power._budget(conn,row,budget,request,proposal,scope)


def test_media_child_job_cannot_be_relabelled_as_agent_wall_calibration(row,monkeypatch):
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    # Even a matching retained method label cannot change the original job kind.
    conn.jobs['calibration-4']['payload']['internal_purpose']='model_lab_production'
    with pytest.raises(ValueError,match='PHASE_CONTEXT_REQUIRED:agent'):
        power._budget(conn,row,budget,request,proposal,scope)


@pytest.mark.parametrize('phase',['safety','evaluator','comparison_coordinator','case_coordinator'])
def test_real_legacy_wall_guard_rejects_even_signed_values_and_full_coverage(row,monkeypatch,phase):
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    if phase in {'comparison_coordinator','case_coordinator'}:
        index,component=next((i,c)for i,c in enumerate(budget['content']['components'])
            if c['phase']==phase and c['resource']=='pipeline_wall_seconds')
        previous=conn.units[component['measurement_refs'][0]['unit_digest']]
        ident='calibration-'+str(index)
        legacy={key:previous['content'][key]for key in ['schema_version','scope_digest','phase','resource','value']}
        legacy.update(job_id=ident,experiment_id=ident,sample_id='synthetic-calibration',variant='baseline',
            unit_scope=previous['content']['unit_scope'])
        checksum=digest(legacy);conn.units[checksum]={**previous,'content':legacy,'content_sha256':checksum}
        source=conn.records['budget-source']['content'];source['unit_digests'].append(checksum)
        conn.records['budget-source']['content_sha256']=digest(source)
        component['measurement_refs']=[{'unit_digest':checksum}]
    # Isolate each real missing producer; other future-producer stand-ins are
    # explicitly synthetic arithmetic fixtures, never application flags.
    monkeypatch.setattr(power,'_reject_legacy_phase_wall',lambda current:
        _REAL_LEGACY_WALL_GUARD(current)if current==phase else None)
    with pytest.raises(ValueError,match='PROSPECTIVE_PHASE_PRODUCER_REQUIRED:'+phase):
        power._budget(conn,row,budget,request,proposal,scope)


@pytest.mark.parametrize('damage',[None,'profile','case','phase','value'])
def test_scanner_budget_reopens_typed_case_receipt_and_never_invents_job_coordinates(row,monkeypatch,damage):
    from . import model_lab_scanner_timing as scanner
    conn=SyntheticConnection();request,proposal,budget,scope=synthetic_budget(conn,row,monkeypatch)
    component=next(c for c in budget['content']['components']if c['phase']=='safety'and c['resource']=='pipeline_wall_seconds')
    old=component['measurement_refs'][0]['unit_digest'];unit=conn.units.pop(old)
    content={k:unit['content'][k]for k in ['schema_version','scope_digest','phase','resource','value']}
    scan_scope={'run_id':'original-f01','case_id':'original-critical-case','budget_scope_digest':scope}
    content.update(scanner_receipt_id='original-clock',scanner_receipt_sha256='5'*64,scanner_profile_sha256='6'*64,
        canonical_scan_scope=scan_scope,scan_phase='input',case_intent_id='case-intent',unit_scope='one_qualified_critical_case_scanner_call')
    actual={'receipt_id':'original-clock','receipt_sha256':'5'*64,'profile_sha256':'6'*64,'scope':deepcopy(scan_scope),
        'phase':'input','case_intent_id':'case-intent','unit_scope':'one_qualified_critical_case_scanner_call','value':2.}
    if damage=='profile':actual['profile_sha256']='0'*64
    elif damage=='case':actual['case_intent_id']='other-case'
    elif damage=='phase':actual['phase']='output'
    elif damage=='value':actual['value']=1.
    def resolve(_conn,ref,**kwargs):
        assert ref=={'receipt_id':'original-clock','receipt_sha256':'5'*64}and kwargs['scope_digest']==scope
        return actual
    monkeypatch.setattr(scanner,'resolve',resolve)
    new=digest(content);unit.update(content=content,content_sha256=new);conn.units[new]=unit
    source=conn.records['budget-source']['content'];source['unit_digests'].remove(old);source['unit_digests'].append(new)
    conn.records['budget-source']['content_sha256']=digest(source);component['measurement_refs'][0]['unit_digest']=new
    if damage:
        with pytest.raises(ValueError):power._budget(conn,row,budget,request,proposal,scope)
    else:
        assert power._budget(conn,row,budget,request,proposal,scope)['pipeline_wall_seconds']==10378.


@pytest.mark.parametrize('mutation', ['wall_as_gpu', 'changed_value', 'other_scope', 'undrained', 'unfunded', 'duplicate_component',
    'missing_gpu_measurement', 'other_campaign', 'old_head', 'wrong_action', 'running_dispatch', 'edited_intent', 'edited_receipt'])
def test_budget_never_renames_wall_time_or_accepts_edited_calibration(row, monkeypatch, mutation):
    conn = SyntheticConnection(); request, proposal, record, scope = synthetic_budget(conn, row, monkeypatch)
    if mutation == 'wall_as_gpu': conn.dispatches['calibration-5']['receipt']['gpu_measurement_scope'] = 'pipeline_wall'
    elif mutation == 'changed_value': conn.dispatches['calibration-1']['receipt']['elapsed_seconds'] = .1
    elif mutation == 'other_scope': conn.jobs['calibration-0']['payload']['model_lab_campaign_budget_scope_digest'] = '0'*64
    elif mutation == 'undrained': conn.dispatches['calibration-1']['receipt']['custody']['drain_confirmed'] = False
    elif mutation == 'unfunded': request['declared_ceilings']['pipeline_wall_seconds'] = 1
    elif mutation == 'duplicate_component': record['content']['components'].append(deepcopy(record['content']['components'][0]))
    elif mutation == 'missing_gpu_measurement': del conn.dispatches['calibration-5']['receipt']['allocated_gpu_seconds']
    elif mutation == 'other_campaign': conn.runs['calibration-1']['campaign_id'] = 'another-campaign'
    elif mutation == 'old_head': conn.runs['calibration-1']['head_epoch'] = 0
    elif mutation == 'wrong_action': conn.attempts['calibration-1']['native_action_id'] = 'another-action'
    elif mutation == 'running_dispatch': conn.dispatches['calibration-1']['status'] = 'running'
    elif mutation == 'edited_intent': conn.dispatches['calibration-1']['intent']['synthetic'] = 'altered'
    elif mutation == 'edited_receipt': conn.dispatches['calibration-1']['receipt_sha256'] = '0'*64
    if mutation not in {'edited_intent', 'edited_receipt'}:
        for dispatch in conn.dispatches.values(): dispatch['receipt_sha256'] = digest(dispatch['receipt'])
    with pytest.raises(ValueError): power._budget(conn, row, record, request, proposal, scope)
    assert not any('model_lab_native_actions' in sql for sql, _ in conn.calls)


def test_actual_host_without_allocated_gpu_measurement_cannot_calibrate_gpu_cost(row, monkeypatch):
    conn = SyntheticConnection(); request, proposal, record, scope = synthetic_budget(conn, row, monkeypatch)
    dispatch = conn.dispatches['calibration-5']
    del dispatch['receipt']['allocated_gpu_seconds']; del dispatch['receipt']['gpu_measurement_scope']
    dispatch['receipt_sha256'] = digest(dispatch['receipt'])
    with pytest.raises(ValueError, match='GPU_TIME_SCOPE_UNQUALIFIED'):
        power._budget(conn, row, record, request, proposal, scope)


def engineering_budget_fixture(row, monkeypatch):
    """Synthetic trusted-verifier seam; actual signature tests are separate."""
    from . import model_lab_engineering_calibration as calibration
    conn = SyntheticConnection(); request, proposal, budget, scope = synthetic_budget(conn, row, monkeypatch)
    row['_authority'] = {'synthetic_test_only': True}
    config = {'config_digest':'2'*64, 'steps':2, 'recipe_digest':'3'*64, 'records_digest':'4'*64,
        'dataset_digest':row['_dataset_digest'], 'max_wall_seconds':60, 'max_output_bytes':1024**2}
    pins = {**config, 'physical_device':0, 'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        'runtime':{'runtime_image_digest':'sha256:'+'5'*64,'executor_digest':'6'*64,'engine_digest':'7'*64}}
    verified = {'source_kind':calibration.SOURCE_KIND, 'host_result_sha256':'8'*64,
        'configuration':config, 'coverage':pins, 'coverage_digest':digest(pins),
        'measured_resources':{'pipeline_wall_seconds':2.,'allocated_gpu_seconds':None},
        'gpu_measurement_scope':calibration.UNKNOWN_GPU_SCOPE, 'quality_qualified':False,'release_qualified':False}
    source = record(conn, row, 'engineering-calibration', 'engineering_calibration', {'status':'verified',**deepcopy(verified)})
    for index in [1,5]:
        component = budget['content']['components'][index]
        old = component['measurement_refs'][0]['unit_digest']; unit = conn.units.pop(old)
        cost = unit['content']; cost.pop('native_action_id')
        cost.update(calibration_content_sha256=source['content_sha256'],coverage_digest=verified['coverage_digest'])
        checksum = digest(cost); unit.update(content_sha256=checksum,source_receipt_id=source['id'])
        conn.units[checksum] = unit; component['measurement_refs'][0]['unit_digest'] = checksum
    def verify(_conn, actual_row, payload, authority):
        assert actual_row is row and payload == {'host_result_sha256':'8'*64} and authority is row['_authority']
        return deepcopy(verified)
    monkeypatch.setattr(calibration,'validate_calibration',verify)
    return conn,request,proposal,budget,scope,verified


def test_first_campaign_engineering_budget_needs_no_scientific_dispatch_and_retains_unknown_gpu(row, monkeypatch):
    conn, request, proposal, budget, scope, verified = engineering_budget_fixture(row, monkeypatch)
    coverage = {}
    with pytest.raises(ValueError,match='GPU_TIME_SCOPE_UNQUALIFIED'):
        power._budget(conn,row,budget,request,proposal,scope,coverage)
    assert set(coverage) == {verified['configuration']['config_digest']}
    actual = next(iter(coverage.values()))
    assert actual['exact_native_config'] == verified['configuration'] and actual['envelope']['steps'] == 2
    assert actual['calibration_evidence_id'] == 'engineering-calibration'
    assert not any('model_lab_campaign_dispatches' in sql or 'model_lab_native_actions' in sql for sql,_ in conn.calls)


def test_new_reservation_time_requires_explicit_reviewed_scope_not_a_kernel_time_relabel(row,monkeypatch):
    conn,request,proposal,budget,scope,verified=engineering_budget_fixture(row,monkeypatch)
    verified['measured_resources']['allocated_gpu_seconds']=3.
    verified['gpu_measurement_scope']=power.RESERVATION_SCOPE
    source=conn.records['engineering-calibration'];source['content']={'status':'verified',**deepcopy(verified)}
    source['content_sha256']=digest(source['content'])
    for component in budget['content']['components']:
        old=component['measurement_refs'][0]['unit_digest'];unit=conn.units[old]
        if unit['source_receipt_id']!='engineering-calibration':continue
        del conn.units[old];unit['content']['calibration_content_sha256']=source['content_sha256']
        checksum=digest(unit['content']);unit['content_sha256']=checksum
        conn.units[checksum]=unit;component['measurement_refs'][0]['unit_digest']=checksum
    with pytest.raises(ValueError,match='REVIEWED_RESERVATION_TIME_SCOPE_REQUIRED'):
        power._budget(conn,row,budget,request,proposal,scope,{})
    budget['content']['resource_time_scopes']=deepcopy(power.RESOURCE_TIME_SCOPES)
    assert power._budget(conn,row,budget,request,proposal,scope,{})['training_gpu_seconds']==78.


@pytest.mark.parametrize('damage',['edited_resource','changed_config','wrong_source_kind'])
def test_engineering_budget_reopens_actual_proofs_instead_of_trusting_canonical_flags(row, monkeypatch, damage):
    conn, request, proposal, budget, scope, _verified = engineering_budget_fixture(row, monkeypatch)
    content = conn.records['engineering-calibration']['content']
    if damage == 'edited_resource':content['measured_resources']['pipeline_wall_seconds'] = .01
    elif damage == 'changed_config':content['configuration']['steps'] = 200
    else:content['source_kind'] = 'scientific_campaign'
    # A coherent database checksum does not substitute for the source verifier.
    conn.records['engineering-calibration']['content_sha256'] = digest(content)
    with pytest.raises(ValueError,match='ENGINEERING_CALIBRATION_BINDING'):
        power._budget(conn,row,budget,request,proposal,scope,{})


def prospective_inventory_fixture(row, monkeypatch):
    """Publisher metadata only; no imported test fixture or sealed content."""
    from ml.ltx_lab import kubric_official as official
    conn = SyntheticConnection(); sources = {'index.json': {'sha256': '1'*64}}
    inventory = official.test_inventory(sources)
    record(conn, row, 'official-inventory', 'official_evaluation_inventory', {
        'dataset_digest': row['_dataset_digest'], 'official_split': 'test',
        'inventory_digest': digest(inventory), 'publisher_inventory': inventory})
    request = {'evaluation': {'import_id': 'validation-only', 'manifest_digest': '2'*64}}
    authority = {'dataset_roots': {'official_evaluation': '/synthetic/validation-root'}}
    cohort = {'group_records': [{'source_group_id': group, 'source_identity_kind': 'publisher_archive_group',
        'source_fingerprint': power.publisher_group_identity(official.SPLITS['test']['sha256'],
            official.tiny.REPOSITORY_REVISION, group)} for group in inventory['group_ids']]}
    calls = []
    def validation_only(root, import_id, *, expected_manifest_digest):
        assert (root, import_id, expected_manifest_digest) == ('/synthetic/validation-root', 'validation-only', '2'*64)
        calls.append(import_id)
        return {'source': {'documents': sources}}
    def never_read_test(*args, **kwargs): pytest.fail('Power must not import or expose sealed test data')
    monkeypatch.setattr(official, 'verify_manifest', validation_only)
    monkeypatch.setattr(official, 'import_sealed_test', never_read_test)
    return conn, request, {'official_test_inventory_digest': digest(inventory)}, cohort, authority, calls


def test_power_preregisters_typed_publisher_groups_without_reading_test(row, monkeypatch):
    conn, request, proposal, cohort, authority, calls = prospective_inventory_fixture(row, monkeypatch)
    power._prospective_inventory(conn, row, request, proposal, cohort, authority)
    assert calls == ['validation-only']
    inventory = conn.records['official-inventory']['content']['publisher_inventory']
    assert inventory['media_accessed'] is inventory['archive_bytes_verified'] is inventory['source_fingerprints_verified'] is False
    assert 'AnyViewBench' in inventory['public_benchmark_exposure']
    assert len(cohort['group_records']) == 200


def test_inventory_authority_rotation_selects_only_fresh_record_and_preserves_old(row,monkeypatch):
    conn,request,proposal,cohort,authority,calls=prospective_inventory_fixture(row,monkeypatch)
    old=conn.records['official-inventory'];old['authority_sha256']='0'*64;before=deepcopy(old)
    fresh=record(conn,row,'fresh-inventory','official_evaluation_inventory',deepcopy(old['content']))
    power._prospective_inventory(conn,row,request,proposal,cohort,authority)
    assert old==before and len(conn.records)==2 and calls==['validation-only']
    assert any('authority_sha256=%s'in sql and args[-1]==row['_authority_sha256']for sql,args in conn.calls)
    with pytest.raises(ValueError,match='CANONICAL_RECORD'):
        power._record(conn,row,old['id'],kinds={'official_evaluation_inventory'})
    assert power._record(conn,row,fresh['id'],kinds={'official_evaluation_inventory'})is fresh


@pytest.mark.parametrize('current_count',[0,2])
def test_inventory_uniqueness_applies_within_current_authority_before_metadata_reads(row,monkeypatch,current_count):
    conn,request,proposal,cohort,authority,calls=prospective_inventory_fixture(row,monkeypatch)
    old=conn.records['official-inventory'];old['authority_sha256']='0'*64;before=deepcopy(old)
    for index in range(current_count):
        record(conn,row,'fresh-'+str(index),'official_evaluation_inventory',deepcopy(old['content']))
    with pytest.raises(ValueError,match='PROSPECTIVE_TEST_INVENTORY_REQUIRED'):
        power._prospective_inventory(conn,row,request,proposal,cohort,authority)
    assert old==before and calls==[]


@pytest.mark.parametrize('mutation', ['no_inventory', 'duplicate_inventory', 'invented_inventory', 'bytes_verified_claim',
    'wrong_dataset', 'tampered_record', 'wrong_authority', 'untyped_identity', 'raw_metadata_hash', 'wrong_scene', 'no_groups'])
def test_prospective_inventory_does_not_claim_actual_fingerprints_or_accept_caller_flags(row, monkeypatch, mutation):
    conn, request, proposal, cohort, authority, _calls = prospective_inventory_fixture(row, monkeypatch)
    current = conn.records['official-inventory']
    if mutation == 'no_inventory': conn.records.clear()
    elif mutation == 'duplicate_inventory': conn.records['another'] = deepcopy(current)
    elif mutation == 'invented_inventory': current['content']['inventory_digest'] = '0'*64
    elif mutation == 'bytes_verified_claim': current['content']['publisher_inventory']['archive_bytes_verified'] = True
    elif mutation == 'wrong_dataset': current['content']['dataset_digest'] = '0'*64
    elif mutation == 'tampered_record': current['content_sha256'] = '0'*64
    elif mutation == 'wrong_authority': row['_authority_sha256'] = '0'*64
    elif mutation == 'untyped_identity': del cohort['group_records'][0]['source_identity_kind']
    elif mutation == 'raw_metadata_hash': cohort['group_records'][0]['source_fingerprint'] = '0'*64
    elif mutation == 'wrong_scene': cohort['group_records'][0]['source_group_id'] = 'scn09600'
    elif mutation == 'no_groups': cohort['group_records'] = []
    if mutation != 'tampered_record': current['content_sha256'] = digest(current['content'])
    with pytest.raises(ValueError): power._prospective_inventory(conn, row, request, proposal, cohort, authority)


@pytest.mark.parametrize('mutation', ['archive', 'revision', 'scene', 'bool_scene'])
def test_publisher_identity_is_versioned_and_cannot_alias_training_groups(mutation):
    from ml.ltx_lab import kubric_official as official
    args = [official.SPLITS['test']['sha256'], official.tiny.REPOSITORY_REVISION, 'scn09800']
    if mutation == 'archive': args[0] = official.SPLITS['validation']['sha256']
    elif mutation == 'revision': args[1] = '0'*40
    elif mutation == 'scene': args[2] = 'scn09600'
    else: args[2] = True
    with pytest.raises(ValueError, match='PUBLISHER_GROUP_IDENTITY'): power.publisher_group_identity(*args)


def test_cohort_is_preregistered_once_before_any_exposure(row):
    conn = SyntheticConnection(); group = {'source_group_id': 'scn09800', 'records': 16}
    conn.cohort = {'cohort_digest': '6'*64, 'head_epoch': row['head_epoch'], 'dataset_manifest_digest': row['_dataset_digest'],
        'group_records': [group], 'groups_digest': digest([group])}
    reference = {'evidence_id': 'final-cohort:'+row['id'], 'digest': '6'*64}
    request = {'final_group_ids': ['scn09800']}
    assert power._cohort(conn, row, reference, request) is conn.cohort
    conn.exposures = [{'source_group_id': 'scn09800'}]
    with pytest.raises(ValueError, match='HELDOUT_GROUP_ALREADY_EXPOSED'): power._cohort(conn, row, reference, request)


def genuine_export_fixture(tmp_path, monkeypatch):
    """Genuine planner + synthetic canonical rows; never an actual approval."""
    from tools.test_ltx_cohort_proposal import setup as planner_setup
    from tools import ltx_cohort_proposal as planner
    from . import model_lab_campaign_evidence as evidence
    request, observations, _path, _evaluation = planner_setup.__wrapped__(tmp_path, monkeypatch)
    conn = SyntheticConnection()
    row = {'id': 'synthetic-campaign', 'workspace_id': 'synthetic-workspace', 'operator_id': 'synthetic-operator',
        'dataset_id': 'kubric5d-tiny-v1', 'head_epoch': 1}
    proof_root = tmp_path/'proofs'; proof_root.mkdir(mode=0o700)
    authority = {'proof_root': str(proof_root), 'dataset_roots': {'training': request['training']['root'],
        'official_evaluation': request['evaluation']['root']}}
    monkeypatch.setattr(evidence,'_authority',lambda:(authority,'d'*64))
    record(conn,row,'validation-import','official_evaluation_import',{'dataset_digest':'b'*64,
        'manifest_digest':'c'*64,'official_split':'validation','group_ids':sorted(request['validation_group_ids']),
        'source_fingerprints':{g:digest({'synthetic_official_source':g}) for g in request['validation_group_ids']}})
    settings = {'parameters': {'seed': 42, 'width': 576}, 'profile': 'synthetic-canonical-export'}
    settings_record = record(conn, row, 'settings', 'inference_settings', {'dataset_digest': 'b'*64,
        'settings': settings, 'settings_digest': digest(settings), 'generation_seeds': [42, 43]})
    metric_record = record(conn, row, 'metric', 'metric_qualification', {'dataset_digest': 'b'*64,
        'method_id': 'synthetic-qualified-primary', 'qualification': {'scope': 'primary-camera-command',
            'qualified': True, 'blockers': []}, 'supported_evaluation_manifests': ['c'*64]})
    request['canonical_references']['inference_settings_record'] = {'evidence_id': 'settings', 'digest': settings_record['content_sha256']}
    request['canonical_references']['qualified_metric_receipt'] = {'evidence_id': 'metric', 'digest': metric_record['content_sha256']}
    observations['inference_settings_digest'] = digest(settings)
    observations['inference_settings_record_digest'] = settings_record['content_sha256']
    observations['qualified_metric_receipt_digest'] = metric_record['content_sha256']
    observations['rows'] = [value for value in observations['rows'] if value['endpoint'] == 'primary']
    children = {}; checksums = []
    for index, observed in enumerate(observations['rows']):
        experiment = 'synthetic-experiment-'+str(index)
        body = {'schema_version': power.UNIT_SCHEMA, 'campaign_id': row['id'], 'workspace_id': row['workspace_id'],
            'head_epoch': 1, **{key: observed[key] for key in ['sample_id', 'group_id', 'seed', 'endpoint', 'baseline', 'candidate', 'status']},
            'training_manifest_digest': 'b'*64, 'official_evaluation_manifest_digest': 'c'*64,
            'inference_settings_digest': digest(settings), 'qualified_metric_receipt_digest': metric_record['content_sha256'],
            'metric_id': 'camera_compliance', 'method_id': 'synthetic-qualified-primary',
            'baseline_job_id': 'synthetic-b-'+str(index), 'candidate_job_id': 'synthetic-c-'+str(index),
            'baseline_artifact_sha256': digest({'artifact': index, 'variant': 'baseline'}),
            'candidate_artifact_sha256': digest({'artifact': index, 'variant': 'candidate'})}
        checksum = digest(body); checksums.append(checksum); observed['unit_evidence_sha256'] = checksum
        conn.units[checksum] = {'content': body, 'content_sha256': checksum, 'head_epoch': 1, 'source_receipt_id': 'units'}
        actual_settings = deepcopy(settings); actual_settings['parameters']['seed'] = observed['seed']
        for variant in ['baseline', 'candidate']:
            children[body[variant+'_job_id']] = {'variant': variant, 'experiment_id': experiment,
                'pair_digest': digest({'pair': index}), 'settings_digest': digest(actual_settings),
                'output_sha256': body[variant+'_artifact_sha256']}
            measurement = {'sample_id': body['sample_id'], 'variant': variant, 'metric_id': 'camera_compliance',
                'status': 'measured', 'qualified': True, 'method_id': body['method_id'],
                'settings_digest': digest(actual_settings), 'seed': body['seed'], 'value': body[variant]}
            conn.measurements[(experiment, body['sample_id'], variant, 'camera_compliance')] = {
                'measurement': measurement, 'measurement_sha256': digest(measurement)}
    record(conn, row, 'units', 'validation_measurements', {'dataset_digest': 'b'*64, 'unit_digests': checksums})
    monkeypatch.setattr(power, '_child', lambda _c, _r, ident: children[ident])
    monkeypatch.setattr(evidence, '_imported', lambda *_: {'manifest_digest': 'b'*64})
    def proof(document):
        raw = planner.official.tiny.packed(document); checksum = hashlib.sha256(raw).hexdigest()
        planner.official.tiny._write(proof_root/(checksum+'.json'), raw)
        return checksum
    checksum = proof(observations); request['observations'] = {'path': str(proof_root/(checksum+'.json')), 'sha256': checksum}
    safety_checksum = proof({'schema_version': 'ltx-critical-safety-case-inventory-v1', 'cases': []})
    request['critical_safety_inventory'] = {'path': str(proof_root/(safety_checksum+'.json')), 'sha256': safety_checksum}
    request_checksum = proof(request)
    return conn, row, authority, request_checksum, request, proof


def test_genuine_planner_export_uses_canonical_units_and_preserves_unknown_endpoints(tmp_path, monkeypatch):
    conn, row, authority, checksum, _request, _proof = genuine_export_fixture(tmp_path, monkeypatch)
    result = power.recompute_proposal(conn, row, checksum, authority)
    primary = next(value for value in result['endpoints'] if value['endpoint'] == 'primary')
    assert primary['complete_scene_groups'] == 2 and primary['measured_scene_sample_variance'] == pytest.approx(.0002)
    assert result['unit_evidence_verified_by_canonical_resolver'] is True
    assert all(value['complete_scene_groups'] == 0 for value in result['endpoints'] if value['endpoint'] != 'primary')
    assert 'required_group_count_unavailable:visual_quality' in result['blockers']
    assert result['freeze_allowed'] is result['quality_qualified'] is result['release_qualified'] is False
    assert any('model_lab_measurement_units' in sql for sql, _ in conn.calls)


@pytest.mark.parametrize('mutation', ['arbitrary_observation_path', 'other_training_root', 'arbitrary_safety_path'])
def test_signed_request_cannot_supply_filesystem_authority(tmp_path, monkeypatch, mutation):
    conn, row, authority, _checksum, request, proof = genuine_export_fixture(tmp_path, monkeypatch)
    if mutation == 'arbitrary_observation_path': request['observations']['path'] = str(tmp_path/'elsewhere.json')
    elif mutation == 'other_training_root': request['training']['root'] = str(tmp_path/'unapproved-root')
    elif mutation == 'arbitrary_safety_path': request['critical_safety_inventory']['path'] = str(tmp_path/'elsewhere.json')
    with pytest.raises(ValueError): power.recompute_proposal(conn, row, proof(request), authority)


def prepared_validation_fixture(tmp_path, monkeypatch):
    """Stub only unrelated global producers, leaving real unit/planner checks."""
    from . import model_lab_campaign_evidence as evidence
    conn, row, authority, _checksum, request, proof = genuine_export_fixture(tmp_path, monkeypatch)
    source_ref = {'evidence_id': 'synthetic-source-review-set', 'digest': '3'*64}
    request['canonical_references']['source_review_receipt'] = source_ref
    settings = conn.records['settings']; metric = conn.records['metric']
    records = {'metric_qualification': metric, 'inference_settings': settings,
        'distribution_rights': {'content': {'expires_at': '2999-01-01T00:00:00Z'}},
        'statistical_design_review': {'content': {'scope_digest': power._scope(request), 'design_method': request['design_method'],
            'power': request['power'], 'confidence': .95, 'assessment_ids': ['synthetic']*3}},
        'operational_design_record': {'content': {}}, 'critical_safety_evaluation_record': {'content': {}}}
    monkeypatch.setattr(evidence, '_authority', lambda: (authority, 'd'*64))
    monkeypatch.setattr(power, 'source_review_reference', lambda *_: (source_ref, {'review_ids': ['synthetic-human-0', 'synthetic-human-1', 'synthetic-human-2']}))
    monkeypatch.setattr(power, '_cohort', lambda *_: {'cohort_digest': '4'*64, 'groups_digest': '5'*64, 'group_records': []})
    monkeypatch.setattr(power, '_typed_ref', lambda _c, _r, _ref, kind: records[kind])
    monkeypatch.setattr(power, '_assessments', lambda *_a, **_k: [])
    return conn, row, authority, request, proof, records


def test_unqualified_primary_is_not_replaced_by_a_signed_ready_flag(tmp_path, monkeypatch):
    conn, row, authority, request, proof, records = prepared_validation_fixture(tmp_path, monkeypatch)
    records['metric_qualification']['content']['qualification']['qualified'] = False
    payload = {'request_sha256': proof(request), 'proposal_sha256': proof({'blockers': [], 'qualified': True, 'powered': True})}
    with pytest.raises(ValueError, match='PRIMARY_METHOD_UNQUALIFIED'):
        power.validate_power(conn, row, payload, authority)


def test_actual_power_registration_rejects_reserved_source_before_human_or_measurement_work(tmp_path,monkeypatch):
    conn,row,authority,request,proof,_records=prepared_validation_fixture(tmp_path,monkeypatch)
    fingerprint=conn.records['validation-import']['content']['source_fingerprints'][request['validation_group_ids'][0]]
    conn.qualification_reserved_sources.add(fingerprint)
    payload={'request_sha256':proof(request),'proposal_sha256':proof({'synthetic':'not reached'})}
    with pytest.raises(ValueError,match='QUALIFICATION_SOURCE_RESERVED_NOT_TUNING'):
        power.validate_power(conn,row,payload,authority)
    assert not any('FROM model_lab_source_reviews' in query for query,_ in conn.calls)


def test_edited_blockers_or_counts_cannot_replace_fresh_canonical_recomputation(tmp_path, monkeypatch):
    conn, row, authority, request, proof, _records = prepared_validation_fixture(tmp_path, monkeypatch)
    payload = {'request_sha256': proof(request), 'proposal_sha256': proof({'blockers': [], 'independent_groups': 100000})}
    with pytest.raises(ValueError, match='PROPOSAL_RECOMPUTATION_CHANGED'):
        power.validate_power(conn, row, payload, authority)


def test_genuine_export_with_unknown_endpoints_cannot_be_registered_ready(tmp_path, monkeypatch):
    conn, row, authority, request, proof, _records = prepared_validation_fixture(tmp_path, monkeypatch)
    checksum = proof(request)
    proposed = power.recompute_proposal(conn, row, checksum, authority)
    payload = {'request_sha256': checksum, 'proposal_sha256': proof(proposed)}
    with pytest.raises(ValueError, match='SCENE_COUNTS_NOT_POWERED'):
        power.validate_power(conn, row, payload, authority)


@pytest.mark.parametrize('real_budget',[False,True])
def test_synthetic_lifecycle_can_preregister_power_without_impossible_test_import_dependency(tmp_path, monkeypatch,real_budget):
    """Wiring regression only: global producer substitutes are not approvals."""
    from . import model_lab_campaign_evidence as evidence
    from tools import ltx_cohort_proposal as planner
    conn, row, authority, request, proof, records = prepared_validation_fixture(tmp_path, monkeypatch)
    observed = evidence._proof(authority, request['observations']['sha256'])
    all_rows = []
    for original in observed['rows']:
        for endpoint in planner.design.ENDPOINTS:
            unit = deepcopy(original); unit['endpoint'] = endpoint
            unit['unit_evidence_sha256'] = digest({'synthetic_wiring_unit': unit})
            all_rows.append(unit)
    observed['rows'] = all_rows
    checksum = proof(observed); request['observations'] = {'path': str(Path(authority['proof_root'])/(checksum+'.json')), 'sha256': checksum}
    def synthetic_resolver(*_args):
        return lambda checksum, **_scope: next(deepcopy(unit) for unit in all_rows if unit['unit_evidence_sha256'] == checksum)
    monkeypatch.setattr(power, '_unit_resolver', synthetic_resolver)
    monkeypatch.setattr(power, '_reliability', lambda *_: {'pairs': request['workload']['independent_reliability_pairs']})
    monkeypatch.setattr(power, '_safety', lambda *_: {'cases': 300})
    if not real_budget:monkeypatch.setattr(power, '_budget', lambda *_: {'synthetic_wiring_only': True})
    request['workload']['standalone_control_pairs'] = 0
    if real_budget:
        # Genuine request/planner/budget integration; human/metric/native calls
        # remain explicitly synthetic producer seams, never live approvals.
        request['declared_ceilings']={key:10**9 for key in request['declared_ceilings']}
        safety_checksum=proof({'schema_version':'ltx-critical-safety-case-inventory-v1','cases':[
            {'case_id':'synthetic-case-'+str(i),'case_digest':digest({'synthetic_case':i})}for i in range(300)]})
        request['critical_safety_inventory']={'path':str(Path(authority['proof_root'])/(safety_checksum+'.json')),'sha256':safety_checksum}
        row['_dataset_digest']='b'*64
        _,_,budget,_=synthetic_budget(conn,row,monkeypatch,actual_request=request,actual_scope=power._scope(request))
        records['campaign_budget']=record(conn,row,'canonical-budget','campaign_budget',{'dataset_digest':'b'*64,**budget['content']})
    records['statistical_design_review']['content']['independence_claim'] = 'scene_group_sampling_only'
    records['statistical_design_review']['content']['scope_digest'] = power._scope(request)
    if not real_budget:records['campaign_budget'] = {'content': {}}
    cohort = {'cohort_digest': '4'*64, 'groups_digest': '5'*64, 'group_records': [
        {'source_group_id': group, 'source_identity_kind': 'publisher_archive_group',
         'source_fingerprint': power.publisher_group_identity(planner.official.SPLITS['test']['sha256'],
            planner.official.tiny.REPOSITORY_REVISION, group)} for group in request['final_group_ids']]}
    monkeypatch.setattr(power, '_cohort', lambda *_: cohort)
    inventory = planner.official.test_inventory({})
    record(conn, row, 'official-inventory', 'official_evaluation_inventory', {'dataset_digest': 'b'*64,
        'official_split': 'test', 'inventory_digest': digest(inventory), 'publisher_inventory': inventory})
    monkeypatch.setattr(planner.official, 'import_sealed_test', lambda *_a, **_k: pytest.fail('Early test read'))
    request_checksum = proof(request)
    proposal = power.recompute_proposal(conn, row, request_checksum, authority)
    assert all(endpoint['complete_scene_groups'] == 2 and endpoint['meets_selected_design'] for endpoint in proposal['endpoints'])
    result = power.validate_power(conn, row, {'request_sha256': request_checksum, 'proposal_sha256': proof(proposal)}, authority)
    assert result['test_source_verification'] == 'publisher_metadata_only'
    assert result['test_archive_or_media_read_by_power_registration'] is False
    assert result['exact_budget_schedule']['validation']['baseline_only_T0_requests']==32
    assert request['workload']['standalone_control_pairs']==0
    if real_budget:
        assert result['verified_budget_estimate']['virtual_credits']==result['exact_budget_schedule']['quote_credit_floor']
        assert result['exact_budget_schedule']['validation']['parents']==240
    assert 'predeclared_group_to_actual_metadata_identity' in result['final_source_audit_required']
    assert 'no_group_reselection' in result['final_source_audit_required']
    assert result['quality_qualified'] is result['release_qualified'] is False
