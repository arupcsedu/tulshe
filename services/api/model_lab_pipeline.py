"""Canonical metadata preflight. This view never grants execution or release.

The local registrars and POST admission fences remain the authorities. GET
reports registered, hash-bound evidence, missing inputs and who can supply
them; it does not reopen media, probe providers or acquire admission locks.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import math

from fastapi import HTTPException
from . import model_lab_curriculum as core
from .db import digest, now
from .errors import fail
from services.model_lab import curriculum
from ml.ltx_lab import campaign

SCHEMA = 'ltx-campaign-pipeline-readiness-v1'
OWNERS = {'operator', 'developer', 'independent_reviewer'}
KINDS = {'official_evaluation_import', 'official_evaluation_inventory', 'split_audit', 'baseline',
    'metric_qualification', 'distribution_rights', 'inference_settings', 'engineering_calibration',
    'budget_calibration', 'campaign_budget', 'statistical_design_review', 'operational_design_record',
    'critical_safety_evaluation_record', 'power_design', 'matrix_freeze', 'technique_result',
    'final_evaluation', 'release_rights', 'release_exception', 'release_delivery', 'release_publication',
    'no_release_report', 'actual_final_source_audit', 'final_selection', 'heldout_read_admission',
    'operating_cost_qualification'}
MAX_RECORDS = 2048  # Per-unit measurement reports are deliberately not fetched.


def _instant(value):
    try:
        instant = value if type(value) is datetime else datetime.fromisoformat(value.replace('Z', '+00:00'))
        return instant if instant.utcoffset() is not None else None
    except (TypeError, ValueError, AttributeError):
        return None


def _expiry(value):
    instant = _instant(value)
    return instant is not None and instant > now()


def _evidence(record):
    return {'id': record['id'], 'kind': record['kind'], 'digest': record['content_sha256']}


def _require(value):
    if not value: raise ValueError('PIPELINE_CANONICAL_METADATA')


def _content_scope(record, row, dataset):
    """Backend-derived F01 facts have explicit schemas, not operator flags."""
    content = record['content']; kind = record['kind']
    if kind in {'heldout_read_admission', 'actual_final_source_audit'}:
        schema, status = ({
            'heldout_read_admission': ('ltx-canonical-heldout-read-admission-v1', None),
            'actual_final_source_audit': ('ltx-campaign-final-heldout-v1-source-audit', 'verified_fingerprint_checks'),
        })[kind]
        return (content.get('schema_version') == schema and content.get('status') == status
            and all(content.get(key) == row[key] for key in ['workspace_id', 'head_epoch'])
            and content.get('campaign_id') == row['id'])
    return content.get('status') == 'verified' and (dataset is None or content.get('dataset_digest') == dataset)


@dataclass
class Snapshot:
    row: dict
    receipts: list
    state: dict
    reviews: dict
    authority: dict | None
    authority_sha256: str | None
    records: list
    invalid_records: int
    stale_records: int
    truncated: bool
    cohort: dict | None
    exposures: int
    attempts: list
    budget_units: list
    assessment_counts: dict

    def matching(self, kind):
        return [r for r in self.records if r['kind'] == kind]

    def one(self, kind):
        rows = self.matching(kind)
        # Identical content may have multiple immutable operator slots.
        values = {r['content_sha256']: r for r in rows}
        return next(iter(values.values())) if len(values) == 1 else None

    def reference(self, value, kind):
        if type(value) is not dict or set(value) != {'evidence_id', 'digest'}:
            return None
        return next((r for r in self.matching(kind) if r['id'] == value['evidence_id']
            and r['content_sha256'] == value['digest']), None)


def readonly_scope(conn, request):
    """Same session/membership authority, without entitlement projection writes."""
    from . import identity
    user = identity.authenticate(conn, request)
    workspace_id = request.headers.get('x-workspace-id')
    if not workspace_id: fail(400, 'workspace_required', 'Choose a workspace.')
    workspace = conn.execute('SELECT w.*,m.role FROM workspaces w JOIN memberships m ON m.workspace_id=w.id WHERE w.id=%s AND m.user_id=%s',
        (workspace_id,user['user_id'])).fetchone()
    if not workspace: fail(404, 'workspace_access_removed', 'Workspace access is unavailable. Choose another workspace.')
    history = conn.execute('SELECT 1 FROM purchases WHERE workspace_id=%s AND effective_plan IS NOT NULL AND credits>0 LIMIT 1', (workspace_id,)).fetchone()
    if history:
        active = conn.execute("SELECT effective_plan FROM purchases WHERE workspace_id=%s AND status IN ('verified','grace') AND credits>0 AND effective_plan IS NOT NULL AND (period_end IS NULL OR period_end>now()) ORDER BY COALESCE(period_start,created_at) DESC,created_at DESC,transaction_id DESC LIMIT 1", (workspace_id,)).fetchone()
        workspace['plan'] = active['effective_plan'] if active else 'free'
    return user, workspace


def collect(conn, row, receipts, state, reviews):
    """SELECT-only, same-connection inventory; no caller-supplied readiness."""
    from . import model_lab_campaign_evidence as evidence
    authority = None; authority_sha = None
    try:
        authority, authority_sha = evidence._authority()
    except (OSError, ValueError, KeyError, TypeError):
        pass
    values = conn.execute('SELECT * FROM model_lab_scientific_records WHERE campaign_id=%s AND workspace_id=%s AND kind=ANY(%s) ORDER BY created_at,id LIMIT %s',
        (row['id'], row['workspace_id'], sorted(KINDS), MAX_RECORDS+1)).fetchall()
    records = []; invalid = 0; stale = 0
    dataset = state.get('dataset_manifest_digest')
    for record in values[:MAX_RECORDS]:
        content = record.get('content')
        if (type(content) is not dict or record.get('campaign_id') != row['id']
            or record.get('workspace_id') != row['workspace_id']
            or not curriculum.SHA.fullmatch(str(record.get('content_sha256')))
            or digest(content) != record['content_sha256']):
            invalid += 1; continue
        if (record.get('head_epoch') != row['head_epoch'] or authority_sha is None
            or record.get('authority_sha256') != authority_sha
            or not _content_scope(record, row, dataset)):
            stale += 1; continue
        records.append(record)
    cohort = conn.execute('SELECT * FROM model_lab_final_cohorts WHERE campaign_id=%s AND workspace_id=%s',
        (row['id'], row['workspace_id'])).fetchone()
    groups = [g.get('source_group_id') for g in (cohort or {}).get('group_records', [])]
    exposures = conn.execute('SELECT count(*) n FROM model_lab_heldout_exposures WHERE workspace_id=%s AND dataset_id=%s AND source_group_id=ANY(%s)',
        (row['workspace_id'], row['dataset_id'], groups)).fetchone()['n'] if groups else 0
    attempts = conn.execute("SELECT a.*,CASE WHEN a.comparison_id='F01' THEN r.config ELSE NULL END AS run_config,r.config_sha256 AS run_config_sha256,r.status AS run_status FROM model_lab_campaign_attempts a JOIN model_lab_campaign_runs r ON r.id=a.run_id WHERE a.campaign_id=%s ORDER BY a.created_at,a.id LIMIT %s",
        (row['id'],MAX_RECORDS+1)).fetchall()
    units = conn.execute("SELECT u.content,u.content_sha256,u.head_epoch,u.source_receipt_id,s.kind AS source_kind,s.authority_sha256 FROM model_lab_measurement_units u JOIN model_lab_scientific_records s ON s.id=u.source_receipt_id WHERE u.campaign_id=%s AND u.workspace_id=%s AND u.content->>'schema_version'='ltx-canonical-budget-unit-v1' ORDER BY u.created_at,u.id LIMIT %s",
        (row['id'], row['workspace_id'], MAX_RECORDS+1)).fetchall()
    assessments = conn.execute("SELECT a.kind,count(DISTINCT a.reviewer_id) n FROM model_lab_campaign_assessments a JOIN users u ON u.id=a.reviewer_id JOIN memberships m ON m.user_id=u.id AND m.workspace_id=a.workspace_id WHERE a.campaign_id=%s AND a.workspace_id=%s AND a.head_epoch=%s AND a.reviewer_id<>%s AND u.deleted_at IS NULL AND m.role IN('owner','admin','editor') GROUP BY a.kind",
        (row['id'], row['workspace_id'], row['head_epoch'], row['operator_id'])).fetchall()
    return Snapshot(row, receipts, state, reviews, authority, authority_sha, records, invalid, stale,
        len(values)>MAX_RECORDS or len(units)>MAX_RECORDS or len(attempts)>MAX_RECORDS,
        cohort, exposures, attempts[:MAX_RECORDS], units[:MAX_RECORDS],
        {a['kind']: a['n'] for a in assessments})


def training_preview(conn, row, receipts, matrix):
    """Reuse signed activation checks, without the POST's workspace/capacity locks."""
    core.require_current(conn, row, lock=False)
    state = curriculum.derive(receipts)
    if state['closed'] or any(p['status'] != 'completed' for p in state['prerequisites']):
        fail(409, 'model_lab_campaign_unqualified', 'Current executed prerequisites are required.')
    index = next(i for i, d in enumerate(curriculum.DATASETS) if d['id'] == row['dataset_id'])
    for dataset in curriculum.DATASETS[:index]:
        previous = conn.execute('SELECT c.id,h.epoch,c.head_epoch,c.revision,(SELECT max(n.revision) FROM model_lab_campaigns n WHERE n.workspace_id=h.workspace_id AND n.dataset_id=h.dataset_id) latest_revision FROM model_lab_curriculum_heads h JOIN model_lab_campaigns c ON c.id=h.campaign_id WHERE h.workspace_id=%s AND h.dataset_id=%s',
            (row['workspace_id'], dataset['id'])).fetchone()
        if (not previous or previous['epoch'] != previous['head_epoch']
            or previous['revision'] != previous['latest_revision']
            or not curriculum.derive(core._receipts(conn, previous['id']))['closed']):
            fail(409, 'model_lab_dataset_locked', 'The preceding canonical dataset must close first.')
    content = matrix['content']
    if content['dataset_digest'] != state['dataset_manifest_digest']:
        fail(409, 'model_lab_campaign_recipe_changed', 'The matrix no longer matches its dataset.')
    from services.model_lab.campaign_matrix import deferred
    initial = next((c for c in content['comparisons'] if c['id'] == 'S00'), None)
    runtime = None; activations = []
    for item in content['comparisons']:
        recipe = initial['recipe_digest'] if initial and (item['id'].startswith('B-') or deferred(item.get('native_config'))) else item['recipe_digest']
        activation = core._effective_native_activation(row, receipts, recipe)
        current = activation['content']['authorization']['manifest']['runtime']
        if runtime is not None and current != runtime:
            fail(409, 'model_lab_campaign_recipe_changed', 'The frozen native runtimes disagree.')
        runtime = current; activations.append(activation['content_sha256'])
    if runtime is None:
        fail(409, 'model_lab_campaign_unqualified', 'No frozen comparisons are available.')
    return {'runtime': runtime, 'activation_digests': sorted(set(activations)), 'admission_granted': False}


def budget_scope(snapshot):
    """A single current canonical scope, never an arbitrary latest record."""
    for kinds, label in [({'power_design','campaign_budget'}, 'registered'),
                         ({'budget_calibration','statistical_design_review'}, 'prospective')]:
        records = [r for r in snapshot.records if r['kind'] in kinds]
        if not records: continue
        scopes = {r['content'].get('scope_digest') for r in records
            if type(r['content'].get('scope_digest')) is str and curriculum.SHA.fullmatch(r['content']['scope_digest'])}
        if len(scopes) > 1: return None, 'ambiguous'
        if len(scopes) == 1 and all(type(r['content'].get('scope_digest')) is str and r['content']['scope_digest'] in scopes for r in records):
            return next(iter(scopes)), label
        return None, 'unknown'
    return None, 'unknown'


def matrix_coverage(snapshot, matrix):
    definition = campaign.matrix()
    expected = {r['id']: r['techniques'] for r in definition['trials']}
    expected.update({r['id']: ['T0'] for r in definition['baseline_controls']})
    expected.update({'R01': ['T9'], 'R02': ['T9']})
    comparisons = (matrix or {}).get('content', {}).get('comparisons', [])
    frozen = {c['id']: c for c in comparisons if type(c) is dict and type(c.get('id')) is str} if type(comparisons) is list else {}
    definition_valid = type(comparisons) is list and len(comparisons) == 30 and set(frozen) == set(expected)
    by_id = {}; invalid = []
    for record in snapshot.matching('technique_result'):
        content = record['content']; ident = content.get('comparison_id')
        attempt = next((a for a in snapshot.attempts if a['id'] == content.get('attempt_id')), None)
        binding = (attempt or {}).get('execution_config') or (attempt or {}).get('config', {})
        binding_sha = (attempt or {}).get('execution_config_sha256') or (attempt or {}).get('config_sha256')
        if (not definition_valid or ident not in expected or content.get('matrix_digest') != matrix['content']['matrix_digest']
            or content.get('selection_split') != 'validation' or content.get('all_failures_retained') is not True
            or not attempt or attempt['status'] != 'completed' or attempt.get('receipt_id') != record['id']
            or attempt['comparison_id'] != ident or digest(attempt['config']) != attempt['config_sha256']
            or digest(binding) != binding_sha or content.get('recipe_digest') != frozen[ident]['recipe_digest']
            or content.get('executed_recipe_digest') != binding.get('recipe_digest')):
            invalid.append(record['id']); continue
        native = binding.get('native_config')
        if ident.startswith('B-'):
            valid = native is None and content.get('baseline_control_completed') is True and content.get('no_optimizer_executed') is True and content.get('candidate_digest') is None
        else:
            valid = (type(native) is dict and type(content.get('primary_gain')) in (int, float)
                and math.isfinite(content['primary_gain']) and curriculum.SHA.fullmatch(str(content.get('candidate_digest')))
                and native.get('recipe', {}).get('training_seed') == (43 if ident=='R01' else 44 if ident=='R02' else 42))
        if not valid:
            invalid.append(record['id']); continue
        if ident in by_id and by_id[ident]['content_sha256'] != record['content_sha256']:
            invalid.append(record['id']); continue
        by_id[ident] = record
    screens = {k: v for k, v in by_id.items() if k.startswith('S')}
    if len(screens) == 24:
        winner = min(screens, key=lambda ident: (-screens[ident]['content']['primary_gain'], ident))
        for ident in ['R01', 'R02']:
            if ident not in by_id: continue
            attempt = next(a for a in snapshot.attempts if a['id']==by_id[ident]['content']['attempt_id'])
            binding = attempt.get('execution_config') or attempt['config']
            choice = binding.get('selected_from_validation')
            if (type(choice) is not dict or choice.get('trial_id') != winner
                or binding['native_config'].get('trial_id') != winner):
                invalid.append(by_id[ident]['id']); del by_id[ident]
    families = []
    for ident, label in curriculum.TECHNIQUES:
        required = sorted(key for key, techniques in expected.items() if ident in techniques)
        complete = sorted(set(required) & set(by_id))
        families.append({'id': ident, 'label': label, 'required': len(required), 'complete': len(complete),
            'status': 'complete' if len(complete) == len(required) and not invalid else 'blocked'})
    return {'required_comparisons': 30, 'registered_complete': len(by_id),
        'missing_ids': sorted(set(expected)-set(by_id)), 'families': families,
        'repeats': {key: 'complete' if key in by_id else 'blocked' for key in ['R01', 'R02']},
        'invalid_result_count': len(invalid), 'definition_valid': definition_valid}, by_id


def final_preview(snapshot, matrix):
    """Eligible-to-submit metadata view; final POST replays every retained proof."""
    coverage, _ = matrix_coverage(snapshot, matrix)
    if coverage['registered_complete'] != 30 or coverage['invalid_result_count']:
        return {'ready': False, 'blocker': 'model_lab_final_all_30_results_required'}
    cohort = snapshot.cohort
    inventory = snapshot.one('official_evaluation_inventory')
    settings = snapshot.one('inference_settings')
    if not cohort or not inventory or not settings:
        return {'ready': False, 'blocker': 'model_lab_final_frozen_protocol_required'}
    if cohort['head_epoch'] != snapshot.row['head_epoch'] or digest(cohort['group_records']) != cohort['groups_digest']:
        return {'ready': False, 'blocker': 'model_lab_final_cohort_changed'}
    if (not snapshot.reference(matrix['content'].get('inference_settings'), 'inference_settings')
        or not snapshot.reference(matrix['content'].get('final_protocol', {}).get('inventory'), 'official_evaluation_inventory')):
        return {'ready': False, 'blocker': 'model_lab_final_protocol_reference_changed'}
    from .model_lab_campaign_final import validate_protocol
    try:
        validate_protocol(matrix['content']['final_protocol'], cohort=cohort,
            inventory=inventory['content']['publisher_inventory'],
            settings_digest=settings['content']['settings_digest'],
            generation_seeds=settings['content']['generation_seeds'], pair_budget=matrix['content']['pair_budget'])
    except (ValueError, KeyError, TypeError, HTTPException):
        return {'ready': False, 'blocker': 'model_lab_final_frozen_protocol_invalid'}
    if snapshot.exposures:
        return {'ready': False, 'blocker': 'model_lab_final_original_exposure_requires_status'}
    return {'ready': True, 'blocker': None}


def final_thresholds(snapshot, matrix, value):
    """Read approved canonical protocol metadata; never trust result margins."""
    from . import model_lab_endpoint_protocol as endpoints
    fields={'endpoint_protocol','statistical_protocol_sha256','endpoint_thresholds','thresholds_source'}
    selected=value.get('endpoint_protocol')
    if selected is None:
        _require(not fields & set(value) and matrix['content'].get('endpoint_protocol') is None)
        checksum=matrix['content'].get('scientific_dependencies',{}).get('metric_qualification')
        metrics=[r for r in snapshot.matching('metric_qualification')if checksum is None or r['content_sha256']==checksum]
        _require(checksum is None or bool(metrics))
        _require(all(r['content'].get('schema_version')!=endpoints.PERCEIVED_CERT
            and r['content'].get('primary_endpoint')!=endpoints.PERCEIVED
            and r['content'].get('qualification',{}).get('scope')!='perceived-camera-adherence'for r in metrics))
        return {'primary':.05,'blinded_preference':.5,'prompt_adherence':-.05,'temporal_stability':-.05,'visual_quality':-.05}
    selected=endpoints.validate_selection(selected)
    dependencies=matrix['content']['scientific_dependencies']
    def bound(kind):
        return next(r for r in snapshot.matching(kind) if r['content_sha256']==dependencies[kind])
    power=bound('power_design');content=power['content'];refs=content['canonical_refs']
    metric=snapshot.reference(refs['qualified_metric_receipt'],'metric_qualification')
    settings=snapshot.reference(matrix['content']['inference_settings'],'inference_settings')
    _require(metric and metric['content_sha256']==dependencies['metric_qualification']
        and settings and endpoints.qualified(metric['content'])
        and endpoints.require_selection(metric['content'],selected)==endpoints.PERCEIVED)
    _require(snapshot.reference(refs['inference_settings_record'],'inference_settings')==settings)
    review=snapshot.reference(refs['statistical_design_review'],'statistical_design_review')
    _require(review and review['content']['scope_digest']==content['scope_digest'])
    for current in [matrix['content'],content,settings['content'],review['content']]:
        _require(current.get('endpoint_protocol')==selected
            and current.get('statistical_protocol_sha256')==selected['statistical_protocol_sha256'])
    from tools.ltx_cohort_proposal import validate_statistical_protocol
    protocol=validate_statistical_protocol(content['statistical_protocol'])
    _require(review['content']['statistical_protocol']==protocol)
    thresholds={endpoint:spec['margin']for endpoint,spec in protocol['endpoint_designs'].items()}
    supplied=value['endpoint_thresholds']
    _require(type(supplied)is dict and set(supplied)==set(thresholds)
        and all(type(x)in(int,float)and math.isfinite(x)for x in supplied.values())
        and supplied==thresholds and value['statistical_protocol_sha256']==selected['statistical_protocol_sha256']
        and value['thresholds_source']=='approved_perceived_statistical_protocol')
    return thresholds


def final_metadata(snapshot, matrix, results):
    """Check retained canonical links only; never replay media/issuer services."""
    final = snapshot.one('final_evaluation')
    if not final: return None, 'final_evaluation_required'
    value = final['content']
    try:
        require = _require
        require(matrix and len(results) == 30)
        require(value['evaluation_digest'] == digest({k:v for k,v in value.items() if k not in {'status','evaluation_digest'}}))
        attempt = next(a for a in snapshot.attempts if a['id'] == value['attempt_id'])
        require(attempt['comparison_id'] == 'F01' and attempt['run_id'] == value['run_id']
            and attempt['status'] == 'completed' and attempt['receipt_id'] == final['id']
            and digest(attempt['config']) == attempt['config_sha256']
            and attempt['config']['native_config'] is None)
        run = attempt['run_config']
        require(digest(run) == attempt['run_config_sha256'] and run['operation'] == 'final_heldout'
            and run['campaign_id'] == snapshot.row['id'] and run['head_epoch'] == snapshot.row['head_epoch']
            and run['dataset_digest'] == value['dataset_digest'] == matrix['content']['dataset_digest']
            and run['matrix_digest'] == value['matrix_digest'] == matrix['content']['matrix_digest'])
        selection = snapshot.reference(run['selection_reference'], 'final_selection')
        require(selection and value['selection_digest'] == selection['content_sha256'])
        chosen = selection['content']
        require(chosen['candidate_digest'] == value['candidate_digest']
            and chosen['dataset_digest'] == value['dataset_digest'] and chosen['matrix_digest'] == value['matrix_digest']
            and chosen['training_seed'] == 42 and chosen['heldout_used_for_selection'] is False
            and chosen['all_technique_records'] == {k:r['content_sha256'] for k,r in results.items()})
        audit = next(r for r in snapshot.matching('actual_final_source_audit') if r['content_sha256'] == value['actual_source_audit_digest'])
        admission = next(r for r in snapshot.matching('heldout_read_admission') if r['content_sha256'] == audit['content']['admission_digest'])
        require(audit['content']['run_id'] == admission['content']['run_id'] == value['run_id']
            and audit['content']['hard_checks_passed'] is True and admission['content']['recorded_before_read'] is True
            and admission['content']['selection_digest'] == selection['content_sha256']
            and audit['content']['cohort_digest'] == admission['content']['cohort_digest'] == value['cohort_digest']
            and snapshot.cohort and snapshot.cohort['cohort_digest'] == value['cohort_digest'])
        require(value['selection_split'] == 'validation' and value['evaluation_split'] == 'test'
            and value['thresholds_weakened'] is False and value['heldout_reselection_allowed'] is False
            and value['release_qualified'] is False and type(value['paired_media_count']) is int and value['paired_media_count'] >= 200)
        reviewers = value['independent_reviewer_ids']
        require(type(reviewers) is list and all(type(v) is str for v in reviewers)
            and len(set(reviewers)) == len(reviewers) == value['reviewer_count'] and len(reviewers) >= 3)
        thresholds = final_thresholds(snapshot,matrix,value)
        require(set(value['endpoint_results']) == set(thresholds) == set(value['endpoint_gates']))
        gates = {}
        for key, threshold in thresholds.items():
            interval = value['endpoint_results'][key]['ci95']
            require(interval is None or type(interval) is list and len(interval) == 2
                and all(type(n) in (int,float) and math.isfinite(n) for n in interval) and interval[0] <= interval[1])
            gates[key] = interval is not None and interval[0] > threshold
        require(gates == value['endpoint_gates'])
        safety = value['critical_safety']; economics = value['economics']
        require(type(safety['cases']) is int and safety['cases'] >= 300
            and safety['final_run_id'] == value['run_id'] and safety['candidate_digest'] == value['candidate_digest']
            and economics['credits_used_as_usd'] is False)
        usd = economics['actual_usd']; ratio = economics['candidate_to_baseline_ratio']
        require(all(type(usd[k]) in (int,float) and math.isfinite(usd[k]) and usd[k] >= 0 for k in ['baseline','candidate'])
            and usd['baseline'] > 0 and type(ratio) in (int,float) and math.isfinite(ratio)
            and math.isclose(ratio, usd['candidate']/usd['baseline'], rel_tol=1e-12)
            and economics['within_ten_percent'] is (ratio <= 1.10))
        exception = snapshot.reference(value.get('accepted_cost_exception'), 'release_exception')
        exception_valid = bool(exception and exception['content']['candidate_digest'] == value['candidate_digest']
            and exception['content']['base_evaluation_digest'] == value['base_evaluation_digest']
            and _instant(exception['content']['expires_at']) is not None
            and ratio <= exception['content']['approved_ratio_limit'])
        if exception_valid and final.get('created_at') is not None:
            evaluated_at = _instant(final['created_at'])
            exception_valid = bool(evaluated_at is not None and evaluated_at < _instant(exception['content']['expires_at']))
            if exception.get('created_at') is not None:
                approved_at = _instant(exception['created_at'])
                exception_valid = exception_valid and approved_at is not None and approved_at <= evaluated_at
        require(value.get('accepted_cost_exception') is None or exception_valid)
        improved = all(gates.values()) and (economics['within_ten_percent'] or exception_valid)
        primary = value['endpoint_results']['primary']['ci95']
        outcome = 'improved' if improved else 'no_gain' if primary is not None and primary[1] <= thresholds['primary'] else 'inconclusive'
        require(value['outcome'] == outcome and value['all_release_gates_passed'] is improved and value['quality_qualified'] is improved)
    except (ValueError, KeyError, TypeError, StopIteration):
        return None, 'canonical_final_evaluation_metadata_changed'
    return final, None


def report(snapshot, execution):
    """Only the route's collected Snapshot is accepted; no HTTP readiness flags."""
    if type(snapshot) is not Snapshot:
        raise ValueError('PIPELINE_CANONICAL_SNAPSHOT_REQUIRED')
    s = snapshot; row = s.row; base = '/v1/model-lab/curriculum/campaigns/'+row['id']
    if not core.ID.fullmatch(row['id']):
        raise ValueError('PIPELINE_CAMPAIGN_ID')
    routes = {name: base+'/'+name for name in ['source-reviews', 'assessments', 'execution', 'engineering']}
    stages = []
    def blocker(code, owner, message, label, view=None):
        assert owner in OWNERS and (view is None or view in routes)
        action = {'kind': 'view' if view else 'manual', 'label': label}
        if view: action['route'] = routes[view]
        return {'code': code, 'owner': owner, 'message': message, 'action': action}
    def missing(kind, message, *, owner='operator', view=None):
        return blocker(kind+'_required', owner, message, 'Supply and register '+kind.replace('_', ' ')+'.', view)
    def stage(ident, label, dependencies, blockers, facts, evidence=(), complete=False, available=False):
        blockers = [issue for issue in errors if issue not in blockers]+blockers
        stages.append({'id': ident, 'label': label,
            'status': 'blocked' if blockers else 'complete' if complete else 'available' if available else 'blocked',
            'depends_on': dependencies, 'blockers': blockers, 'facts': facts,
            'evidence': [_evidence(r) for r in evidence if r]})
    def authority_blockers(kinds):
        unavailable = sorted(set(kinds)-set((s.authority or {}).get('allowed_kinds', [])))
        return [] if not unavailable else [blocker('approved_authority_scope_required', 'operator',
            'The current validator authority cannot register these evidence kinds: '+', '.join(unavailable)+'.',
            'Provision an independently approved, source-pinned validator for the missing kinds.')]
    errors = []
    if row.get('is_current') is not True or set(execution.get('blockers', [])) & {'campaign_superseded','campaign_head_changed'}:
        errors.append(blocker('canonical_campaign_head_required', 'operator',
            'This report cannot establish the current canonical head. Historical publication facts remain visible but cannot close or unlock the current campaign.',
            'Select the current immutable campaign revision and refresh its execution report.'))
    if s.invalid_records or s.truncated:
        errors.append(blocker('canonical_metadata_invalid_or_incomplete', 'operator',
            'Canonical metadata has changed or exceeds the bounded report inventory. It cannot establish readiness.',
            'Resolve the immutable evidence conflict in an approved campaign revision.'))
    reviews = s.reviews
    matrix = s.one('matrix_freeze')
    coverage, results = matrix_coverage(s, matrix)
    final, final_error = final_metadata(s, matrix, results)
    source = list(errors)
    if not s.state.get('dataset_manifest_digest'):
        source.append(missing('dataset_import', 'Register a verified media import before scientific work.'))
    for kind in ['official_evaluation_import', 'official_evaluation_inventory', 'split_audit']:
        if not s.one(kind): source.append(missing(kind, 'Current-head, current-authority source metadata is not registered.'))
    if reviews['approve'] < 3 or reviews['reject'] or reviews['needs_correction']:
        source.append(blocker('independent_source_reviews_required', 'independent_reviewer',
            'Three independent current-packet approvals are required, with no unresolved objections.',
            'Open the source packet review assignments.', 'source-reviews'))
    stage('source', 'Sources and independent review', [], source,
        {'approved_source_reviews': reviews['approve'], 'required_source_reviews': 3,
         'rejected_source_reviews': reviews['reject'], 'correction_requests': reviews['needs_correction'],
         'active_assessment_submissions': s.assessment_counts, 'submissions_are_not_approvals': True},
        [s.one(k) for k in ['official_evaluation_import', 'official_evaluation_inventory', 'split_audit']], not source)
    metric = s.one('metric_qualification'); problems = authority_blockers(['metric_qualification'])
    from . import model_lab_endpoint_protocol as endpoints
    from .model_lab_grounded_qualification import require_input_shapes, CAMPAIGN_INPUT_SHAPES
    content = (metric or {}).get('content', {})
    qualified_primary = endpoints.qualified(content)
    if not qualified_primary:
        problems.append(blocker('applicable_primary_evaluator_required', 'independent_reviewer',
            'The selected generated-video camera method needs independent domain qualification. Physical geometry and perceived camera adherence are distinct endpoints; passing numerical controls does not qualify either.',
            'Preregister the explicit method and fresh source groups, then supply authentic observations, blinded reference judgments and approved protocols for its exact runtime.', 'engineering'))
    methods = (metric or {}).get('content', {}).get('endpoint_methods', {})
    if not methods or not (metric or {}).get('content', {}).get('supported_evaluation_manifests'):
        problems.append(missing('qualified_endpoint_methods', 'The annotation-assisted prompt and temporal methods also require independent, applicable domain certificates.', owner='independent_reviewer'))
    qualified_shapes = False
    if qualified_primary:
        try:
            require_input_shapes(content, CAMPAIGN_INPUT_SHAPES)
            qualified_shapes = True
        except (ValueError,KeyError,TypeError):
            pass
    if not qualified_shapes:
        problems.append(blocker('native_input_shape_qualification_required','independent_reviewer',
            'Canonical private-pair, baseline-only, protected-safety and final-heldout adapters are implemented. Their original native controls and prospective applicability still need genuine qualification before full scientific admission.',
            'Use approved finite validation controls and independent applicability review. Keep actual test media sealed until funded final admission.','engineering'))
    if not s.one('baseline'):
        problems.append(missing('baseline', 'Register the matched canonical validation baseline with exact samples, seeds, settings and current cohort binding.', view='execution'))
    stage('metric', 'Applicable quality measurement', ['source'], problems,
        {'primary_scope': content.get('qualification',{}).get('scope') if qualified_primary else None,
         'primary_endpoint': endpoints.primary(content) if qualified_primary else None,
         'available_protocols': ['physical_v1','perceived_camera_v1'],
         'semantic_and_temporal_certificates_required': True,
         'input_adapters_implemented': list(CAMPAIGN_INPUT_SHAPES),
         'baseline_control_enrollment_implemented': True,
         'native_input_shape_qualification_complete': qualified_shapes,
         'annotation_assisted_methods_implemented': True, 'automatic_observation_detector_available': False}, [metric], not problems)
    rights = s.one('distribution_rights'); problems = authority_blockers(['distribution_rights'])
    if not rights or not _expiry(rights['content'].get('expires_at')):
        problems.append(missing('distribution_rights', 'Current issuer-backed training/use rights must cover the exact dataset and base model.'))
    stage('rights', 'Training and use rights', ['source'], problems,
        {'public_redistribution_is_separate': True}, [rights], not problems)
    power = s.one('power_design'); budget = s.one('campaign_budget')
    scope, scope_status = budget_scope(s)
    from .model_lab_budget_schedule import PHASE_METHODS, policy_digest
    phases = ['training', *PHASE_METHODS]; covered = set(); invalid_units = 0; case_kinds = set()
    for unit in s.budget_units:
        content = unit.get('content', {})
        if type(content) is not dict:
            invalid_units += 1; continue
        source = next((r for r in s.records if r['id']==unit.get('source_receipt_id')
            and r['kind'] in {'budget_calibration','engineering_calibration'}), None)
        if (unit.get('head_epoch') != row['head_epoch'] or unit.get('authority_sha256') != s.authority_sha256
            or digest(content) != unit.get('content_sha256') or not scope or content.get('scope_digest') != scope
            or unit.get('source_kind') not in {'budget_calibration', 'engineering_calibration'} or not source
            or type(content.get('value')) not in (int,float) or not math.isfinite(content['value']) or content['value']<0
            or source['kind']=='budget_calibration' and (source['content'].get('scope_digest')!=scope
                or unit['content_sha256'] not in source['content'].get('unit_digests', []))):
            invalid_units += 1; continue
        if content.get('resource') == 'pipeline_wall_seconds':
            if content.get('phase') == 'case_coordinator':
                unit_coverage = content.get('coverage')
                kind = unit_coverage.get('case_kind') if type(unit_coverage) is dict else None
                if kind in {'paired','critical_safety'}: case_kinds.add(kind)
                else: invalid_units += 1
            else: covered.add(content.get('phase'))
    required_case_kinds = {'paired','critical_safety'}
    if case_kinds == required_case_kinds: covered.add('case_coordinator')
    problems = authority_blockers(['budget_calibration', 'campaign_budget', 'engineering_calibration'])
    if not budget: problems.append(missing('campaign_budget', 'No current canonical full-budget record is registered.'))
    if scope_status in {'unknown','ambiguous'}:
        problems.append(blocker('calibration_scope_'+scope_status, 'operator',
            'No single canonical budget scope can be selected. Progress is not combined across unknown or conflicting designs.',
            'Bind one reviewed scope in current typed calibration/statistical design records; conflicting scopes need an approved revision.'))
    bootstrap = {
        'comparison_coordinator': ('comparison_calibration_receipt_required',
            'The independent engineering comparison path is implemented. It needs a finite approved grant, an original supported training plan, the complete scope-bound grid and actual original job/cleanup receipts. Partial grids cannot qualify the complete workload.'),
        'evaluator': ('qualified_evaluation_bundle_producer_required',
            'A qualified primary/prompt/temporal bundle with complete cleanup and authentic wall measurement is required. Decoding observations do not qualify this bundle.'),
    }
    for phase in phases:
        if phase in {'case_coordinator','safety'}: continue
        if phase not in covered:
            code, message = bootstrap.get(phase, ('calibration_'+phase+'_required',
                'Measured '+phase.replace('_', ' ')+' calibration with the exact reviewed budget scope is missing.'))
            problems.append(blocker(code, 'independent_reviewer' if phase=='evaluator' else 'operator', message,
                'Qualify the exact methods with independent evidence, then measure the complete canonical evaluation bundle and cleanup.'
                if phase=='evaluator' else 'Collect and register the authentic '+phase.replace('_', ' ')+' budget-scope receipt.'))
    if 'paired' not in case_kinds:
        problems.append(blocker('paired_case_coordinator_calibration_required', 'operator',
            'The paired-case collector is implemented. It needs an independently approved original private pair carrying this exact budget scope and prospective profile, including both outputs and cleanup ACKs.',
            'Collect and register the approved scope-bound paired-case interval; a profile or unrelated old pair alone does not count.'))
    if 'critical_safety' not in case_kinds:
        problems.append(blocker('critical_case_calibration_receipt_required', 'operator',
            'The independent protected critical-case engineering path is implemented. It needs an approved original case, qualified current moderation, a finite grant, actual generation when input is allowed and original cleanup receipts. Paired cases cannot substitute.',
            'Provision the approved case and moderation profiles, then execute and register the original bounded critical-case interval.'))
    if 'safety' not in covered:
        problems.append(blocker('independent_scanner_calibration_required', 'operator',
            'The independent scanner bootstrap is implemented. It requires an exactly matching approved case/inventory, qualified current provider, prospective bounded profile and budget_calibration authority, with original input/output receipts.',
            'Provide the authentic approved inputs, required provider and scope-bound scanner receipts; never relabel unrelated benign scans.'))
    if not s.one('critical_safety_evaluation_record'):
        problems.append(missing('critical_safety_inputs',
            'Approved scoped critical-case inputs and a genuinely qualified current moderation service are required; 300 actual case outcomes remain a separate final gate.'))
    schedule = (power or {}).get('content', {}).get('exact_budget_schedule')
    schedule_valid = type(schedule) is dict and schedule.get('policy_digest') == policy_digest()
    if schedule_valid:
        schedule_valid = schedule.get('schedule_digest') == digest({k:v for k,v in schedule.items() if k != 'schedule_digest'})
    if power and not schedule_valid:
        problems.append(missing('exact_budget_schedule', 'The registered budget count policy changed; revalidate the complete schedule.'))
    stage('calibration_budget', 'Measured coverage and full budget', ['metric', 'rights'], problems,
        {'required_phases': phases, 'scope_bound_phases': sorted(covered), 'invalid_or_other_scope_units': invalid_units,
         'scope_status': scope_status, 'scope_digest': scope,
         'case_coordinator_present_kinds': sorted(case_kinds),
         'case_coordinator_missing_kinds': sorted(required_case_kinds-case_kinds),
         'paired_case_bootstrap_implemented': True, 'independent_scanner_bootstrap_implemented': True,
         'comparison_bootstrap_implemented': True, 'critical_case_bootstrap_implemented': True,
         'calibration_progress_grants_budget': False,
         'private_engineering_receipts_grant_budget': False,
         'registered_quote_floor': schedule.get('quote_credit_floor') if schedule_valid else None,
         'registered_phase_units': schedule.get('phase_units') if schedule_valid else None,
         'resource_profiles_registered': sum(r['kind']=='resource_profile' for r in s.receipts)}, [budget, power], not problems)
    cohort = s.cohort; groups = (cohort or {}).get('group_records', [])
    cohort_valid = bool(cohort and cohort.get('head_epoch') == row['head_epoch']
        and cohort.get('dataset_manifest_digest') == s.state.get('dataset_manifest_digest')
        and digest(groups) == cohort.get('groups_digest') and groups)
    problems = authority_blockers(['power_design'])
    if not cohort_valid: problems.append(missing('final_cohort', 'Preregister whole independent source groups before reading held-out media.'))
    if not power or not cohort_valid or power['content'].get('cohort_digest') != cohort.get('cohort_digest'):
        problems.append(missing('power_design', 'Register the recomputed, independently reviewed and funded scene-level power design.'))
    if s.exposures and not final: problems.append(blocker('heldout_groups_already_exposed', 'operator', 'The selected held-out groups are already spent.', 'Observe the original final admission; never reselect or reread to retry.', 'execution'))
    stage('cohort_power', 'Fresh cohort and statistical design', ['source', 'metric', 'calibration_budget'], problems,
        {'independent_groups': len(groups), 'exposed_selected_groups': s.exposures,
         'cameras_and_seeds_do_not_multiply_independent_groups': True}, [power], not problems)
    problems = authority_blockers(['matrix_freeze'])
    if not matrix or not coverage['definition_valid']:
        problems.append(missing('matrix_freeze', 'Freeze all 30 comparisons, matched settings, exact calibration and final reserved budget.'))
    stage('matrix_freeze', 'Frozen complete experiment matrix', ['cohort_power', 'rights'], problems,
        {'required_comparisons': 30, 'includes_T0_controls': 4, 'screenings': 24, 'training_seed_repeats': 2}, [matrix], not problems)
    problems = []
    if not execution.get('ready') and not final:
        problems.append(blocker('atomic_execution_prerequisites_required', 'operator',
            'The current metadata execution preview is blocked. Native admission still rechecks signed activation, source, capacity and budgets atomically.',
            'Resolve the stage blockers before enabling a reviewed bounded campaign dispatcher.', 'execution'))
    stage('native_activation', 'Bounded native admission preview', ['matrix_freeze'], problems,
        {'preflight_only': True, 'atomic_admission_still_required': True}, (), not problems)
    problems = []
    if coverage['missing_ids'] or coverage['invalid_result_count']:
        problems.append(blocker('complete_T0_T9_results_required', 'operator',
            'All four controls, 24 screenings and both validation-selected repeats need original canonical results.',
            'Run only the admitted remaining comparisons, then register their exact measured results.', 'execution'))
    stage('techniques', 'T0–T9 and reproducibility', ['native_activation'], problems,
        coverage, results.values(), not problems)
    problems = authority_blockers(['final_evaluation'])
    if final_error: problems.append(blocker(final_error, 'operator',
        'The original F01 held-out result needs bound source/admission/selection, at least 200 matched pairs, 300 scoped safety cases, actual costs and independent reviews.',
        'Register the original complete final evidence; unknown or mismatched records remain blocked.', 'execution'))
    stage('final_evaluation', 'Held-out release evaluation', ['techniques'], problems,
        {'minimum_media_pairs': 200, 'minimum_safety_cases': 300, 'minimum_independent_reviewers': 3,
         'eligible_to_submit_preview': execution.get('final_evaluation', {}).get('ready', False),
         'fresh_proof_revalidation_happens_on_admission_and_registration': True}, [final], not problems)
    outcome = (final or {}).get('content', {}).get('outcome'); publication = s.one('release_publication'); no_release = s.one('no_release_report')
    final_digest = (final or {}).get('content', {}).get('evaluation_digest'); candidate = (final or {}).get('content', {}).get('candidate_digest')
    publication_valid = bool(publication and outcome == 'improved' and publication['content'].get('final_evaluation_digest') == final_digest
        and publication['content'].get('candidate_digest') == candidate and publication['content'].get('distribution_approved') is True
        and publication['content'].get('release_qualified') is True and type(publication['content'].get('reviewer_count')) is int
        and publication['content']['reviewer_count'] >= 3)
    no_release_valid = bool(no_release and outcome in {'no_gain', 'inconclusive'} and no_release['content'].get('final_evaluation_digest') == final_digest
        and no_release['content'].get('candidate_digest') == candidate and no_release['content'].get('outcome') == outcome
        and no_release['content'].get('published') is False and no_release['content'].get('release_qualified') is False
        and curriculum.SHA.fullmatch(str(no_release['content'].get('report_sha256'))))
    problems = []
    if outcome == 'improved':
        exception = s.reference(final['content'].get('accepted_cost_exception'), 'release_exception')
        if exception and not _expiry(exception['content'].get('expires_at')):
            problems.append(missing('current_cost_exception', 'The original cost exception is a retained historical fact. A current independently approved exception is required before new release permission.'))
        rights = s.one('release_rights')
        if not rights or rights['content'].get('candidate_digest') != candidate or rights['content'].get('distribution_approved') is not True or not _expiry(rights['content'].get('expires_at')):
            problems.append(missing('release_rights', 'Current issuer-backed redistribution approval and independent rights reviews must cover this candidate.'))
        delivery = s.reference((publication or {}).get('content', {}).get('delivery_reference'), 'release_delivery')
        content = (delivery or {}).get('content', {})
        if (not delivery or content.get('candidate_digest') != candidate or content.get('final_evaluation_digest') != final_digest
            or content.get('source_kind') != 'authenticated_artifact_delivery' or content.get('published') is not True
            or content.get('all_remote_bytes_verified') is not True or content.get('base_revision') != curriculum.POLICY['base_revision']
            or not set(content.get('artifact_roles', [])) >= {'adapter','configuration','model_card','evaluation','license'}):
            problems.append(missing('release_delivery', 'Authenticated published delivery must bind this final evaluation and all five original artifact roles. Draft uploads do not close release.'))
        if not publication_valid: problems.append(missing('registered_release_publication', 'A manifest or draft upload is not an authenticated published release.'))
    elif outcome in {'no_gain', 'inconclusive'}:
        if not no_release_valid: problems.append(missing('no_release_report', 'Register a hash-bound no-release report for the actual negative or inconclusive final evaluation.'))
    else:
        problems.append(missing('registered_final_decision', 'No canonical held-out final outcome is registered.'))
    stage('release_decision', 'Release or documented no-release', ['final_evaluation'], problems,
        {'outcome': outcome, 'published_fact_is_not_a_new_permission': True}, [publication, no_release], not problems)
    actions = []; seen = set()
    for item in stages:
        for issue in item['blockers']:
            key = (issue['code'], issue['owner'], issue['action']['label'], issue['action'].get('route'))
            if key not in seen:
                seen.add(key); actions.append({'stage_id': item['id'], **issue})
    return {'schema_version': SCHEMA, 'campaign_id': row['id'], 'head_epoch': row['head_epoch'],
        'claim_scope': 'canonical_metadata_preflight', 'admission_granted': False,
        'stages': stages, 'next_actions': actions[:40], 'matrix': coverage,
        'decision': {'outcome': outcome, 'required_path': 'release' if outcome=='improved' else 'no_release' if outcome in {'no_gain','inconclusive'} else None,
            'publication_recorded': publication_valid, 'no_release_recorded': no_release_valid,
            'closed_if_current_snapshot': bool((publication_valid or no_release_valid) and not any(item['blockers'] for item in stages)),
            'historical_publication_records': sum(r.get('kind')=='release_publication' for r in s.receipts),
            'release_qualified': False},
        'inventory': {'current_records': len(s.records), 'stale_records': s.stale_records, 'invalid_records': s.invalid_records,
            'truncated': s.truncated, 'authority_sha256': s.authority_sha256},
        'release_qualified': False}
