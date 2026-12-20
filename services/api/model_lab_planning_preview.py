"""Bounded count/assumption preview, with no cohort, funding or work admission."""
from dataclasses import dataclass
import math
import re

from . import model_lab_curriculum as core, model_lab_pipeline as pipeline
from .db import digest
from .errors import fail
from services.model_lab import curriculum

SCHEMA = 'ltx-campaign-planning-preview-v1'
FIELDS = {'expected_head_epoch', 'validation_groups', 'final_groups', 'cameras', 'seeds',
    'reliability_pairs', 'safety_cases', 'assumed_scene_variance', 'target_power', 'quote_credit_ceiling'}
LIMITS = {'validation_groups': [2, 200], 'final_groups': [2, 200], 'cameras': [1, 16],
    'seeds': [1, 3], 'reliability_pairs': [0, 10000], 'safety_cases': [300, 10000]}


@dataclass(frozen=True)
class Inventory:
    campaign_id: str
    head_epoch: int
    validation_groups: tuple
    final_groups: tuple
    evidence_sha256: tuple
    publisher_validation_groups: int | None = None
    reserved_qualification_groups: int = 0


def _groups(value):
    return (type(value) is list and 2 <= len(value) <= 200
        and all(type(x) is str and re.fullmatch(r'scn[0-9]{5}', x) for x in value)
        and value == sorted(set(value)))


def inventory(conn, row):
    """Current canonical metadata only. No proof/media files or provider I/O."""
    from . import model_lab_campaign_evidence as evidence
    try:
        _, authority_sha = evidence._authority()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    state = curriculum.derive(core._receipts(conn, row['id']))
    dataset = state.get('dataset_manifest_digest')
    if not dataset: return None
    records = conn.execute("SELECT kind,content,content_sha256,head_epoch,authority_sha256 FROM model_lab_scientific_records WHERE campaign_id=%s AND workspace_id=%s AND head_epoch=%s AND authority_sha256=%s AND kind IN('official_evaluation_import','official_evaluation_inventory') ORDER BY created_at,id LIMIT 65",
        (row['id'], row['workspace_id'],row['head_epoch'],authority_sha)).fetchall()
    if len(records) > 64: return None
    current = {'official_evaluation_import': {}, 'official_evaluation_inventory': {}}
    for r in records:
        c = r.get('content')
        if (r.get('head_epoch') != row['head_epoch'] or r.get('authority_sha256') != authority_sha):
            continue
        if (type(c) is not dict or digest(c) != r.get('content_sha256')
            or c.get('status') != 'verified' or c.get('dataset_digest') != dataset):
            return None
        if r['kind'] == 'official_evaluation_import' and c.get('official_split') != 'validation':
            continue
        current[r['kind']][r['content_sha256']] = c
    if any(len(values) != 1 for values in current.values()): return None
    validation_sha, validation = next(iter(current['official_evaluation_import'].items()))
    final_sha, final = next(iter(current['official_evaluation_inventory'].items()))
    vg = validation.get('group_ids'); fg = final.get('publisher_inventory', {}).get('group_ids')
    reference = final.get('validation_import')
    if (final.get('official_split') != 'test' or final.get('metadata_only') is not True
        or type(reference) is not dict or reference.get('digest') != validation_sha
        or not _groups(vg) or not _groups(fg) or set(vg) & set(fg)):
        return None
    from .model_lab_grounded_qualification import filter_unreserved_groups
    try:
        eligible = filter_unreserved_groups(conn,row,validation)
    except (OSError,ValueError,KeyError,TypeError):
        return None
    return Inventory(row['id'], row['head_epoch'], tuple(eligible['group_ids']), tuple(fg),
        (validation_sha, final_sha), eligible['publisher_groups'], eligible['reserved_qualification_groups'])


def _scope(conn, request, campaign_id):
    _, workspace = pipeline.readonly_scope(conn, request)
    row = core._find(conn, campaign_id, workspace['id'], lock=False)
    core.require_current(conn, row, lock=False)
    return row


def schema(conn, request, campaign_id):
    row = _scope(conn, request, campaign_id); known = inventory(conn, row)
    available = known is not None and len(known.validation_groups)>=2
    return {'schema_version': SCHEMA+'-schema', 'campaign_id': row['id'], 'head_epoch': row['head_epoch'],
        'available': available, 'reason': None if available else 'Fewer than two unreserved validation groups remain.' if known else 'Current source inventories are unavailable or ambiguous.',
        'available_validation_tuning_groups': len(known.validation_groups) if known else 0,
        'available_final_publisher_groups': len(known.final_groups) if known else 0,
        'publisher_validation_groups': known.publisher_validation_groups if known else 0,
        'reserved_qualification_groups': known.reserved_qualification_groups if known else 0,
        'limits': LIMITS, 'admission_granted': False, 'freeze_allowed': False, 'budget_approved': False}


def validate_request(body):
    if type(body) is not dict or set(body) != FIELDS:
        fail(422, 'model_lab_planning_preview_invalid', 'Use only bounded planning counts and explicit assumptions.')
    if type(body['expected_head_epoch']) is not int or body['expected_head_epoch'] < 1:
        fail(422, 'model_lab_planning_preview_invalid', 'Use the current campaign head.')
    for key, (low, high) in LIMITS.items():
        if type(body[key]) is not int or not low <= body[key] <= high:
            fail(422, 'model_lab_planning_preview_invalid', 'A planning count is outside its supported range.')
    variance = body['assumed_scene_variance']; ceiling = body['quote_credit_ceiling']
    if (variance is not None and (type(variance) not in (int, float) or not 0 < variance <= 1 or not math.isfinite(variance))
        or type(body['target_power']) not in (int, float) or body['target_power'] not in (.8, .9)
        or ceiling is not None and (type(ceiling) is not int or not 1 <= ceiling <= 100000000)):
        fail(422, 'model_lab_planning_preview_invalid', 'Use a positive assumed variance, 80% or 90% target power and an optional whole-credit ceiling.')
    return body


def calculate(known, body):
    """Pure existing sensitivity calculation; no observations are authenticated."""
    validate_request(body)
    if type(known) is not Inventory:
        raise ValueError('PLANNING_CANONICAL_INVENTORY_REQUIRED')
    if body['expected_head_epoch'] != known.head_epoch:
        fail(409, 'campaign_head_changed', 'The campaign head changed. Refresh the planning inventory.')
    if body['validation_groups'] > len(known.validation_groups) or body['final_groups'] > len(known.final_groups):
        fail(422, 'model_lab_planning_inventory_limit', 'Requested group counts exceed current publisher inventories.')
    from tools import ltx_campaign_sensitivity as sensitivity
    draft = sensitivity.template(); r = draft['schedule_request']
    # IDs are arithmetic inputs only. This preview neither selects nor freezes
    # these groups and never opens sealed content.
    r.update(validation_group_ids=list(known.validation_groups[:body['validation_groups']]),
        final_group_ids=list(known.final_groups[:body['final_groups']]),
        camera_ids=[f'cam{i:02d}' for i in range(body['cameras'])], generation_seeds=[42, 43, 44][:body['seeds']])
    r['workload'].update(prompts_per_group=body['cameras'], generation_seeds=body['seeds'],
        planned_groups=body['final_groups'], independent_reliability_pairs=body['reliability_pairs'])
    draft.update(critical_safety_cases=body['safety_cases'],
        primary_power={'assumed_scene_variances': [body['assumed_scene_variance']], 'powers': [body['target_power']]},
        declared_ceilings={'quote_credits': body['quote_credit_ceiling'], 'nominal_additive_wall_seconds': None})
    calculated = sensitivity.build_report(draft); schedule = calculated['schedule']
    result = {'schema_version': SCHEMA, 'campaign_id': known.campaign_id, 'head_epoch': known.head_epoch,
        'status': 'draft_only', 'parameters': dict(body), 'admission_granted': False, 'freeze_allowed': False, 'budget_approved': False,
        'quality_qualified': False, 'release_qualified': False, 'groups_frozen': False,
        'source_independence_verified': False, 'sealed_media_accessed': False,
        'qualification_reserved_groups_used': False,
        'source_inventory': {'publisher_validation_groups': known.publisher_validation_groups if known.publisher_validation_groups is not None else len(known.validation_groups),
            'reserved_qualification_groups': known.reserved_qualification_groups, 'available_tuning_groups': len(known.validation_groups)},
        'assumed_scene_variance': body['assumed_scene_variance'], 'target_power': body['target_power'],
        'inventory_evidence_sha256': list(known.evidence_sha256), 'request_sha256': digest(body),
        'sensitivity_report_sha256': calculated['report_sha256'],
        'primary_power': calculated['primary_power']['sensitivity'][0],
        'phase_units': schedule['phase_units'], 'quote_credit_floor': schedule['quote_credit_floor'],
        'quote_ceiling_status': calculated['ceiling_checks']['quote_credits'],
        'required_comparisons': 30, 'selected_training_actions': 26,
        'validation_video_requests': schedule['validation']['video_requests'],
        'final_matched_pairs': schedule['final']['matched_pairs'],
        'final_media_floor_met_on_counts_only': schedule['final']['matched_pairs'] >= 200,
        'actual_operating_cost_usd': None, 'complete_campaign_wall_seconds': None,
        'unknown_phases': calculated['wall_sensitivity']['unknown_required_phases'],
        'unqualified_other_endpoints': ['blinded_preference', 'prompt_adherence', 'temporal_stability', 'visual_quality'],
        'limitations': ['All variances and effect sizes are hypotheses; no validation observations were authenticated.',
            'Publisher group IDs do not establish independent scenes. Views, seeds and judges do not multiply the group count.',
            'The primary normal-approximation calculation does not establish all-endpoint or joint power.',
            'Quote credits are neither an approved budget nor USD cost. Full calibration, genuine reviews and funding are still required.']}
    return {**result, 'preview_sha256': digest(result)}


def preview(conn, request, campaign_id, body):
    validate_request(body); row = _scope(conn, request, campaign_id)
    known = inventory(conn, row)
    if known is None:
        fail(409, 'model_lab_planning_inventory_unavailable', 'Current canonical source inventory is unavailable. No planning result was created.')
    return calculate(known, body)
