"""Draft-only, metadata-only power and resource sensitivity; no admission authority.

All supplied durations and variances are explicit hypotheses, not measurements.
The canonical schedule supplies counts. This tool cannot read proof/media files,
register evidence, freeze cohorts, approve budgets or dispatch any work.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import NormalDist
from types import ModuleType

from services.api import model_lab_budget_schedule as policy
from tools import ltx_cohort_design as design


SCHEMA = 'ltx-campaign-sensitivity-v1'
TRAINING_SCOPE = 'host_entry_through_post_cleanup_before_telemetry_persistence'
PHASES = ('training', *policy.PHASE_METHODS)
GAIN = .10
LOWER_BOUND = .05
CONFIDENCE = .95
ROOT = Path(__file__).resolve().parents[1]


def source_pins():
    """Pin this helper and its two planning dependencies, not a model closure."""
    modules = [(policy, 'services/api/model_lab_budget_schedule.py'),
        (design, 'tools/ltx_cohort_design.py')]
    for module, name in modules:
        require(isinstance(module, ModuleType) and type(getattr(module, '__file__', None)) is str
            and Path(module.__file__).resolve() == ROOT / name, 'SENSITIVITY_PLANNING_SOURCE_ORIGIN')
    names = ['tools/ltx_campaign_sensitivity.py', *(name for _, name in modules)]
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def require(value, code):
    if not value:
        raise ValueError(code)


def finite(value, code, *, minimum=0):
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and minimum <= value <= 10**15
    except OverflowError:
        valid = False
    require(valid, code)
    return value


def template():
    """Only public scene identifiers and hypothetical assumptions, never paths."""
    return {
        'schema_version': SCHEMA + '-request',
        'schedule_request': {
            'validation_group_ids': [f'scn{i:05d}' for i in range(9600, 9800)],
            'final_group_ids': [f'scn{i:05d}' for i in range(9800, 10000)],
            'camera_ids': ['cam00'], 'generation_seeds': [42],
            'workload': {'screening_configurations': 24, 'checkpoints_per_configuration': 1,
                'final_training_seed_repetitions': 2, 'inference_profiles': 1,
                'prompts_per_group': 1, 'generation_seeds': 1, 'planned_groups': 200,
                'standalone_control_pairs': 0, 'independent_reliability_pairs': 368}},
        'critical_safety_cases': 300,
        'phase_wall_assumptions': {phase: None for phase in PHASES},
        'primary_power': {'assumed_scene_variances': [None, .09], 'powers': [.8, .9]},
        'declared_ceilings': {'quote_credits': None, 'nominal_additive_wall_seconds': None},
    }


def required_phase_coverage(schedule, phase):
    """Coverage a hypothetical interval must explicitly assume; not proof of it."""
    if phase == 'comparison_coordinator':
        return {'parent_units': max(schedule['validation']['sample_seed_units'],
                    schedule['final']['matched_pairs']),
            'outer_agent_calls': policy.OUTER_AGENT_CALLS, 'training_actions': 1}
    if phase == 'case_coordinator':
        return {'parent_units': 1}
    if phase == 'evaluator':
        return {'output_artifacts': 2, 'primary_runs': 2, 'prompt_runs': 2, 'temporal_runs': 2}
    if phase == 'training':
        return {'any_selected_exact_configuration': True}
    return {}


def phase_scope(phase):
    return TRAINING_SCOPE if phase == 'training' else policy.PHASE_METHODS[phase][1]


def wall_assumption(schedule, phase, *, low_seconds, high_seconds, assumption_id):
    """Construct a declared hypothesis, deliberately not a canonical receipt."""
    return {'unit_scope': phase_scope(phase), 'coverage': required_phase_coverage(schedule, phase),
        'low_seconds': low_seconds, 'high_seconds': high_seconds, 'assumption_id': assumption_id}


def _walls(assumptions, schedule):
    require(type(assumptions) is dict and set(assumptions) == set(PHASES), 'SENSITIVITY_PHASES_REQUIRED')
    rows = []
    for phase in PHASES:
        count = schedule['phase_units'][phase]
        value = assumptions[phase]
        if value is not None:
            require(type(value) is dict and set(value) == {
                'unit_scope', 'coverage', 'low_seconds', 'high_seconds', 'assumption_id'},
                'SENSITIVITY_ASSUMPTION_SCHEMA:' + phase)
            require(value['unit_scope'] == phase_scope(phase), 'SENSITIVITY_PHASE_SCOPE:' + phase)
            # Strict JSON-equivalent typing avoids True silently passing for 1.
            expected = required_phase_coverage(schedule, phase)
            require(type(value['coverage']) is dict and json.dumps(value['coverage'], sort_keys=True,
                allow_nan=False) == json.dumps(expected, sort_keys=True), 'SENSITIVITY_COVERAGE:' + phase)
            require(type(value['assumption_id']) is str and re.fullmatch(
                r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', value['assumption_id']), 'SENSITIVITY_ASSUMPTION_ID')
            low = finite(value['low_seconds'], 'SENSITIVITY_LOW_SECONDS')
            high = finite(value['high_seconds'], 'SENSITIVITY_HIGH_SECONDS')
            require(low <= high and high > 0, 'SENSITIVITY_INTERVAL_ORDER')
        else:
            low = high = None
        product = ([low * count, high * count] if value is not None else [0, 0] if count == 0 else None)
        rows.append({'phase': phase, 'units': count, 'required_unit_scope': phase_scope(phase),
            'required_assumed_coverage': required_phase_coverage(schedule, phase),
            'status': 'hypothetical_range' if value is not None else 'no_planned_units' if count == 0 else 'unknown',
            'assumption': deepcopy(value), 'additive_wall_range_seconds': product,
            'measurement_or_applicability_verified': False})
    known = [row['additive_wall_range_seconds'] for row in rows if row['additive_wall_range_seconds'] is not None]
    partial = [math.fsum(row[i] for row in known) for i in (0, 1)]
    missing = [row['phase'] for row in rows if row['status'] == 'unknown']
    return rows, partial, missing


def _power(value, schedule):
    require(type(value) is dict and set(value) == {'assumed_scene_variances', 'powers'}, 'SENSITIVITY_POWER_SCHEMA')
    variances = value['assumed_scene_variances']; powers = value['powers']
    require(type(variances) is list and 1 <= len(variances) <= 20, 'SENSITIVITY_VARIANCE_SCENARIOS')
    for variance in variances:
        if variance is not None:
            finite(variance, 'SENSITIVITY_SCENE_VARIANCE')
            require(0 < variance <= 1, 'SENSITIVITY_SCENE_VARIANCE')
    require(len(set(variances)) == len(variances), 'SENSITIVITY_DUPLICATE_VARIANCE')
    require(type(powers) is list and 1 <= len(powers) <= 10, 'SENSITIVITY_POWERS')
    for power in powers:
        finite(power, 'SENSITIVITY_POWER')
        require(.5 < power < 1, 'SENSITIVITY_POWER')
    require(len(set(powers)) == len(powers), 'SENSITIVITY_DUPLICATE_POWER')
    groups = schedule['final']['matched_pairs'] // (
        schedule['validation']['sample_seed_units'] // schedule['_validation_group_count'])
    rows = []
    for variance in variances:
        actual_power = (NormalDist().cdf((GAIN - LOWER_BOUND) * math.sqrt(groups / variance)
            - NormalDist().inv_cdf(.975)) if variance is not None else None)
        for power in powers:
            required = (design.normal_required_groups(variance, GAIN, LOWER_BOUND, power=power,
                confidence=CONFIDENCE) if variance is not None else None)
            rows.append({'assumed_scene_variance': variance, 'target_power': power,
                'conditional_normal_required_independent_groups': required,
                'planned_final_independent_groups': groups,
                'planned_group_count_meets_conditional_primary_requirement':
                    None if required is None else groups >= required,
                'conditional_normal_power_at_planned_group_count': actual_power,
                'distribution_free_sufficient_independent_groups': design.hoeffding_sufficient_groups(
                    GAIN, LOWER_BOUND, power=power, confidence=CONFIDENCE)})
    return {'endpoint': 'primary_only', 'expected_gain': GAIN,
        'required_central_95pct_lower_confidence_bound_exceeds': LOWER_BOUND,
        'independent_validation_groups_declared': schedule['_validation_group_count'],
        'independent_final_groups_declared': groups, 'sensitivity': rows,
        'limitations': [
            'Variances and effect size are hypotheses, not observed or qualified validation evidence.',
            'Normal approximation assumes independent scene-level means and known or assumed population variance; it is not a finite-sample guarantee.',
            'Seeds, cameras, outputs and reviewers do not multiply the independent scene count.',
            'The conservative distribution-free sufficient count is not a necessary count or proof that smaller cohorts cannot work.',
            'This primary-only scenario does not qualify the three noninferiority gates, preference endpoint, joint power, source independence, freshness or human review.']}


def build_report(request):
    require(type(request) is dict and set(request) == set(template())
        and request['schema_version'] == SCHEMA + '-request', 'SENSITIVITY_REQUEST_SCHEMA')
    pins = source_pins()
    schedule_request = request['schedule_request']
    expected_schedule = template()['schedule_request']
    require(type(schedule_request) is dict and set(schedule_request) == set(expected_schedule)
        and type(schedule_request.get('workload')) is dict
        and set(schedule_request['workload']) == set(expected_schedule['workload']),
        'SENSITIVITY_CLOSED_SCHEDULE_REQUEST')
    schedule = policy.schedule(schedule_request, critical_safety_cases=request['critical_safety_cases'])
    walls, partial, missing = _walls(request['phase_wall_assumptions'], schedule)
    power_schedule = {**schedule, '_validation_group_count': len(request['schedule_request']['validation_group_ids'])}
    ceilings = request['declared_ceilings']
    require(type(ceilings) is dict and set(ceilings) == {'quote_credits', 'nominal_additive_wall_seconds'},
        'SENSITIVITY_CEILINGS_SCHEMA')
    for ceiling in ceilings.values():
        if ceiling is not None:
            finite(ceiling, 'SENSITIVITY_DECLARED_CEILING')
    credit_ceiling = ceilings['quote_credits']; wall_ceiling = ceilings['nominal_additive_wall_seconds']
    credits = ('undeclared' if credit_ceiling is None else 'below_enumerated_quote_floor'
        if credit_ceiling < schedule['quote_credit_floor'] else 'covers_enumerated_quotes_only')
    wall = ('undeclared' if wall_ceiling is None else 'hypothetical_upper_bound_exceeds_declared_ceiling'
        if partial[1] > wall_ceiling else 'unknown_required_phase' if missing else 'within_declared_ceiling_on_assumptions_only')
    value = {'schema_version': SCHEMA, 'status': 'draft_sensitivity_only', 'admission_authority': 'none',
        'freeze_allowed': False, 'budget_approved': False, 'quality_qualified': False,
        'planning_helper_source_sha256': pins,
        'request_sha256': _digest(request), 'schedule': schedule,
        'primary_power': _power(request['primary_power'], power_schedule),
        'wall_sensitivity': {'phase_rows': walls, 'known_assumptions_subtotal_seconds': partial,
            'unknown_required_phases': missing,
            'conditional_nominal_additive_wall_range_seconds': None if missing else partial,
            'complete_campaign_wall_range_seconds': None,
            'label': 'Sum of hypothetical phase durations, with inclusive coordinator intervals conservatively overlapping nested work; not measured elapsed time.'},
        'ceiling_checks': {'quote_credits': credits, 'nominal_additive_wall_seconds': wall},
        'unresolved': {'failed_attempt_probability': None, 'retry_and_recovery_wall_seconds': None,
            'calibration_campaign_wall_seconds': None, 'independent_human_review_wall_seconds': None,
            'actual_operating_cost_usd': None, 'kernel_busy_seconds': None,
            'configuration_specific_calibration_coverage_verified': False},
        'limitations': [
            'This report neither produces nor authenticates observations, qualification, funding, frozen cohorts or dispatch permission.',
            'Quote floors use current application credit contracts, not USD costs or actual charged credits.',
            'Whole-training-host intervals and media/agent/evaluator/scanner/coordinator wall intervals have distinct boundaries. They are never converted to reserved GPU duration.',
            'A two-update single-configuration engineering measurement cannot establish full-step, all-configuration or failure/retry ceilings.',
            'No full campaign wall or cost total exists while calibration, uncertain attempts, review time and pricing remain unknown.']}
    return {**value, 'report_sha256': _digest(value)}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _read_request(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024**2,
        'SENSITIVITY_BOUNDED_JSON_INPUT')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'SENSITIVITY_DUPLICATE_JSON_KEY')
            result[key] = value
        return result
    with path.open('r', encoding='utf-8') as stream:
        return json.load(stream, object_pairs_hook=unique,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError('SENSITIVITY_NONFINITE_JSON')))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--template', action='store_true')
    parser.add_argument('--request', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    require(args.template != bool(args.request), 'SENSITIVITY_CHOOSE_TEMPLATE_OR_REQUEST')
    value = template() if args.template else build_report(_read_request(args.request))
    raw = json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + '\n'
    if args.output is None:
        print(raw, end='')
    else:
        # Never overwrite a historical request/report, including through symlinks.
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())


if __name__ == '__main__':
    main()
