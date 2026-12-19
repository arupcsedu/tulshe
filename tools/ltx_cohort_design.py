"""Offline, metadata-only sample-size sensitivity for the Kubric curriculum.

The original draft mode uses declared assumptions. The separate proposal mode
reads authenticated metadata/validation observations and derives scene variance;
it still cannot resolve canonical authority, freeze a cohort, admit work or
qualify a release. Neither mode reads source media or sealed test content.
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


SCHEMA = 'ltx-cohort-design-request-v1'
ENDPOINTS = ('primary', 'blinded_preference', 'prompt_adherence',
             'temporal_stability', 'visual_quality')
SHA = re.compile(r'^[0-9a-f]{64}$')
REFERENCE_FIELDS = ('metric_receipt_digest', 'source_review_receipt_digest',
                    'validation_variance_record_digest', 'fresh_cohort_record_digest',
                    'inference_settings_digest')
MEASURED_PAIR = {
    'baseline_pipeline_wall_seconds': 447.26799470186234,
    'candidate_pipeline_wall_seconds': 435.17653272952884,
    'baseline_video_bytes': 210208, 'candidate_video_bytes': 207132,
    'whole_application_wall_seconds': 1180.145137,
    'virtual_credits': 630,
    'scope': 'One S00 rank-4 five-second 480p seed-42 pair, no reference image.',
    'source': 'artifacts/verification/ltx-private-production-20261218/native-serving.json',
}


def _number(value, name, *, lower=None, upper=None, inclusive=False):
    try:
        finite = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError(name + '_FINITE_NUMBER_REQUIRED')
    if lower is not None and (value < lower if inclusive else value <= lower):
        raise ValueError(name + '_LOWER_BOUND')
    if upper is not None and (value > upper if inclusive else value >= upper):
        raise ValueError(name + '_UPPER_BOUND')
    return value


def _integer(value, name, *, minimum=1, maximum=10**12):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(name + '_INTEGER_RANGE')
    return value


def _tail_alpha(confidence, interval):
    _number(confidence, 'CONFIDENCE', lower=.5, upper=1)
    if interval not in ('one_sided', 'two_sided'):
        raise ValueError('INTERVAL_TAIL_REQUIRED')
    return (1 - confidence) / (2 if interval == 'two_sided' else 1)


def paired_binary_variance(expected_difference, discordance):
    """Var(C-B)=Pr(C!=B)-E[C-B]^2 for ONE binary pair per independent group.

    This formula does not infer the variance of a multi-view scene average.
    """
    _number(expected_difference, 'EXPECTED_DIFFERENCE', lower=-1, upper=1,
            inclusive=True)
    _number(discordance, 'DISCORDANCE', lower=0, upper=1, inclusive=True)
    if discordance < abs(expected_difference):
        raise ValueError('DISCORDANCE_CANNOT_SUPPORT_EXPECTED_DIFFERENCE')
    return discordance - expected_difference**2


def normal_required_groups(variance, expected_mean, required_lower_bound, *,
                           power=.8, confidence=.95, value_range=(-1., 1.)):
    """Normal approximation for a central confidence interval's lower bound.

    n >= variance*(z_(1-alpha/2)+z_power)^2/(expected_mean-margin)^2.
    Positive known/assumed scene-level variance and independent groups are
    necessary. This is not a finite-sample power guarantee or a t-test design.
    """
    low, high = _range(value_range)
    _number(variance, 'VARIANCE', lower=0, upper=(high-low)**2/4, inclusive=True)
    if variance == 0:
        raise ValueError('ZERO_SAMPLE_VARIANCE_IS_NOT_KNOWN_POPULATION_VARIANCE')
    gap = _gap(expected_mean, required_lower_bound, low, high)
    _number(power, 'POWER', lower=.5, upper=1)
    alpha = _tail_alpha(confidence, 'two_sided')
    z = NormalDist().inv_cdf(1-alpha) + NormalDist().inv_cdf(power)
    return max(1, math.ceil(variance*z*z/gap**2))


def _range(value_range):
    if type(value_range) not in (tuple, list) or len(value_range) != 2:
        raise ValueError('VALUE_RANGE_REQUIRED')
    low, high = value_range
    _number(low, 'RANGE_LOW'); _number(high, 'RANGE_HIGH')
    if low >= high:
        raise ValueError('VALUE_RANGE_ORDER')
    return low, high


def _gap(expected, margin, low, high):
    _number(expected, 'EXPECTED_MEAN', lower=low, upper=high, inclusive=True)
    _number(margin, 'REQUIRED_LOWER_BOUND', lower=low, upper=high, inclusive=True)
    if expected <= margin:
        raise ValueError('POSITIVE_EFFECT_ABOVE_MARGIN_REQUIRED')
    if expected - margin < 1e-12:
        raise ValueError('EFFECT_GAP_BELOW_SUPPORTED_NUMERICAL_RANGE')
    return expected - margin


def hoeffding_sufficient_groups(expected_mean, required_lower_bound, *,
                               power=.8, confidence=.95, value_range=(-1., 1.)):
    """Distribution-free SUFFICIENT n under independent bounded group scores.

    For width w, lower CI = sample mean - w*sqrt(log(1/a)/(2*n)).
    Its chance of exceeding the margin is at least power if
    n > w^2*(sqrt(log(1/a))+sqrt(log(1/(1-power))))^2/(2*gap^2),
    using a=(1-confidence)/2 for the central interval's lower tail. This is
    conservative: failing this sufficient bound does not prove impossibility.
    """
    low, high = _range(value_range)
    gap = _gap(expected_mean, required_lower_bound, low, high)
    _number(power, 'POWER', lower=.5, upper=1)
    alpha = _tail_alpha(confidence, 'two_sided')
    bound = (high-low)**2 * (math.sqrt(-math.log(alpha))
            + math.sqrt(-math.log1p(-power)))**2 / (2*gap**2)
    return math.floor(bound) + 1


def zero_event_upper(trials, *, confidence=.95, interval='two_sided'):
    """Exact binomial upper endpoint with zero events in independent IID trials."""
    _integer(trials, 'TRIALS')
    return -math.expm1(math.log(_tail_alpha(confidence, interval))/trials)


def all_success_lower(trials, *, confidence=.95, interval='two_sided'):
    """Exact binomial lower endpoint when every independent IID trial succeeds."""
    _integer(trials, 'TRIALS')
    return math.exp(math.log(_tail_alpha(confidence, interval))/trials)


def minimum_zero_event_trials(maximum_event_probability, *, confidence=.95,
                              interval='two_sided'):
    _number(maximum_event_probability, 'MAXIMUM_EVENT_PROBABILITY', lower=0, upper=1)
    n = max(1, math.ceil(math.log(_tail_alpha(confidence, interval)) /
                         math.log1p(-maximum_event_probability)))
    _integer(n, 'REQUIRED_TRIALS')
    # Preserve a minimum despite floating-point rounding at an integer boundary.
    while zero_event_upper(n, confidence=confidence, interval=interval) > maximum_event_probability:
        n += 1
    while n > 1 and zero_event_upper(n-1, confidence=confidence, interval=interval) <= maximum_event_probability:
        n -= 1
    return n


def template():
    return {
        'schema_version': SCHEMA, 'dataset_id': 'kubric5d-tiny-v1',
        'available_independent_groups': 15,
        'group_variances': dict.fromkeys(ENDPOINTS),
        'references': dict.fromkeys(REFERENCE_FIELDS),
        'independent_source_review_count': 0,
        'workload': {'planned_groups': 15, 'prompts_per_group': 1,
            'generation_seeds': 1, 'inference_profiles': 1,
            'screening_configurations': 24, 'checkpoints_per_configuration': 1,
            'final_training_seed_repetitions': 2, 'reviewers_per_pair': 3,
            'standalone_control_pairs': 0, 'independent_reliability_pairs': 0},
        'declared_ceilings': {'pipeline_wall_seconds': None,
            'video_storage_bytes': None, 'virtual_credits': None,
            'training_gpu_seconds': None},
    }


def _validate_request(request):
    sample = template()
    if type(request) is not dict or set(request) != set(sample) or request['schema_version'] != SCHEMA:
        raise ValueError('COHORT_DESIGN_REQUEST_SCHEMA')
    if request['dataset_id'] != 'kubric5d-tiny-v1':
        raise ValueError('LATER_DATASET_PLANNING_IS_NOT_STAGE_ACTIVATION')
    _integer(request['available_independent_groups'], 'AVAILABLE_GROUPS', minimum=0, maximum=10**6)
    _integer(request['independent_source_review_count'], 'SOURCE_REVIEW_COUNT', minimum=0)
    for field in ('group_variances', 'references', 'workload', 'declared_ceilings'):
        if type(request[field]) is not dict or set(request[field]) != set(sample[field]):
            raise ValueError('COHORT_DESIGN_' + field.upper() + '_SCHEMA')
    for name, variance in request['group_variances'].items():
        if variance is not None:
            maximum = .25 if name == 'blinded_preference' else 1.
            _number(variance, 'GROUP_VARIANCE', lower=0, upper=maximum, inclusive=True)
            if variance == 0:
                raise ValueError('ZERO_SAMPLE_VARIANCE_IS_NOT_KNOWN_POPULATION_VARIANCE')
    for value in request['references'].values():
        if value is not None and (type(value) is not str or not SHA.fullmatch(value)):
            raise ValueError('REFERENCE_DIGEST')
    for key, value in request['workload'].items():
        _integer(value, key.upper(), minimum=0 if key in (
                     'planned_groups', 'independent_reliability_pairs', 'standalone_control_pairs') else 1,
                 maximum=10**6)
    work = request['workload']
    if work['screening_configurations'] > 24 or work['final_training_seed_repetitions'] != 2:
        raise ValueError('REGISTERED_CONFIGURATION_BUDGET')
    if work['reviewers_per_pair'] < 3:
        raise ValueError('REGISTERED_REVIEWER_MINIMUM')
    if work['planned_groups'] > request['available_independent_groups']:
        raise ValueError('PLANNED_GROUPS_EXCEED_DECLARED_INVENTORY')
    for value in request['declared_ceilings'].values():
        if value is not None:
            _number(value, 'DECLARED_CEILING', lower=0)


def workload_estimate(work):
    """Conditional serial pipeline/storage/virtual-credit extrapolation, not GPU time."""
    candidates = (work['screening_configurations'] * work['checkpoints_per_configuration']
                  + work['final_training_seed_repetitions'])
    semantic_pairs = (work['planned_groups'] * work['prompts_per_group'] *
        work['generation_seeds'] * work['inference_profiles'] * candidates)
    operational_pairs = work['independent_reliability_pairs']
    controls = work['standalone_control_pairs']
    pairs = semantic_pairs + controls + operational_pairs
    return {
        'candidate_checkpoint_evaluations': candidates,
        'independent_semantic_groups': work['planned_groups'],
        'semantic_pairs': semantic_pairs, 'separate_operational_pairs': operational_pairs,
        'standalone_prompt_and_conditioning_control_pairs': controls,
        'total_matched_pairs': pairs, 'native_video_requests': pairs*2,
        'human_assessments': (semantic_pairs + controls) * work['reviewers_per_pair'],
        'conditional_pipeline_wall_seconds': pairs * (
            MEASURED_PAIR['baseline_pipeline_wall_seconds'] + MEASURED_PAIR['candidate_pipeline_wall_seconds']),
        'conditional_video_storage_bytes': pairs * (
            MEASURED_PAIR['baseline_video_bytes'] + MEASURED_PAIR['candidate_video_bytes']),
        'conditional_virtual_credits': pairs * MEASURED_PAIR['virtual_credits'],
        'physical_gpu_occupancy_seconds': None, 'training_gpu_seconds': None,
        'cpu_evaluator_seconds': None, 'usd_operating_cost': None,
        'agent_queue_drain_and_restore_overhead_included_in_wall_estimate': False,
        'baseline_reuse_assumed': False, 'reference_measurement': deepcopy(MEASURED_PAIR),
        'complete_T0_through_T9_schedule_enumerated': False,
        'control_schedule_limit': 'Standalone literal/structured/reference prompt controls must be separately enumerated. Zero control pairs omits their cost; 24 configurations plus two repetitions alone does not prove T0-T9 coverage.',
        'extrapolation_limit': 'One S00 pair is not a timing, credit or byte ceiling for other ranks, profiles, references, concurrency or prompts.',
    }


def build_design(request):
    """Return a deterministic draft. References are unverified metadata only."""
    _validate_request(request)
    work = request['workload']; available = request['available_independent_groups']
    blockers = []
    if work['planned_groups'] == 0:
        blockers.append('no_independent_semantic_groups_planned')
    for name, value in request['references'].items():
        if value is None: blockers.append('missing_' + name)
    if request['independent_source_review_count'] == 0:
        blockers.append('independent_source_reviews_not_declared')
    unknown = [name for name, value in request['group_variances'].items() if value is None]
    if unknown: blockers.append('scene_level_variance_not_declared:' + ','.join(unknown))
    semantic = []
    for name in ENDPOINTS:
        expected, margin, domain = ((.6, .5, (0., 1.)) if name == 'blinded_preference'
            else (.1, .05, (-1., 1.)) if name == 'primary'
            else (0., -.05, (-1., 1.)))
        rows = []
        for power in (.8, .9):
            variance = request['group_variances'][name]
            n = (normal_required_groups(variance, expected, margin, power=power,
                 value_range=domain) if variance is not None else None)
            sufficient = hoeffding_sufficient_groups(expected, margin, power=power, value_range=domain)
            rows.append({'marginal_power': power, 'normal_approximation_groups': n,
                'inventory_meets_normal_approximation': None if n is None else available >= n,
                'planned_groups_meet_normal_approximation': None if n is None else work['planned_groups'] >= n,
                'distribution_free_sufficient_groups': sufficient,
                'inventory_meets_sufficient_bound': available >= sufficient,
                'planned_groups_meet_sufficient_bound': work['planned_groups'] >= sufficient,
                'joint_power_sufficient_groups_five_endpoints': hoeffding_sufficient_groups(
                    expected, margin, power=1-(1-power)/len(ENDPOINTS), value_range=domain)})
        semantic.append({'endpoint': name, 'expected_mean_assumption': expected,
            'required_lower_confidence_bound_exceeds': margin, 'score_range': list(domain),
            'declared_variance': request['group_variances'][name], 'designs': rows})
    if any(row['designs'][0]['inventory_meets_normal_approximation'] is False for row in semantic):
        blockers.append('inventory_below_at_least_one_declared_marginal_80pct_normal_design')
    if any(row['designs'][0]['planned_groups_meet_normal_approximation'] is False for row in semantic):
        blockers.append('planned_groups_below_at_least_one_declared_marginal_80pct_normal_design')
    if work['standalone_control_pairs'] == 0:
        blockers.append('standalone_prompt_and_conditioning_control_schedule_not_counted')
    sensitivity = []
    for q in (.1, .25, .5, 1.):
        var = paired_binary_variance(.1, q)
        sensitivity.append({'assumed_discordance': q, 'assumed_variance': var,
            'meaning': 'One binary paired outcome per independent group; not inferred multi-view variance.',
            'groups_80pct': normal_required_groups(var, .1, .05, power=.8),
            'groups_90pct': normal_required_groups(var, .1, .05, power=.9)})
    reliability = []
    for interval in ('one_sided', 'two_sided'):
        additional = minimum_zero_event_trials(.01, interval=interval)
        absolute = minimum_zero_event_trials(.02, interval=interval)
        reliability.append({'interval': interval, 'confidence': .95,
            'zero_candidate_only_failures_required_pairs': additional,
            'upper_candidate_only_failure_probability': zero_event_upper(additional, interval=interval),
            'all_candidate_outputs_playable_required_trials': absolute,
            'lower_playable_probability': all_success_lower(absolute, interval=interval),
            'declared_pairs_meet_zero_event_scenario': work['independent_reliability_pairs'] >= max(additional, absolute),
            'zero_event_scenario_only': True})
    if not reliability[-1]['declared_pairs_meet_zero_event_scenario']:
        blockers.append('operational_pairs_below_central95_zero_event_scenario')
    estimate = workload_estimate(work)
    budget_map = {'pipeline_wall_seconds': 'conditional_pipeline_wall_seconds',
                  'video_storage_bytes': 'conditional_video_storage_bytes',
                  'virtual_credits': 'conditional_virtual_credits'}
    budgets = []
    for field, ceiling in request['declared_ceilings'].items():
        value = estimate[budget_map[field]] if field in budget_map else None
        state = ('unknown' if ceiling is None or value is None
                 else 'exceeds_declared_ceiling' if value > ceiling else 'within_conditional_estimate')
        budgets.append({'resource': field, 'declared_ceiling': ceiling,
                        'conditional_estimate': value, 'state': state})
        if state != 'within_conditional_estimate': blockers.append('budget_' + field + ':' + state)
    blockers.extend(['receipt_references_require_trusted_independent_verification',
                     'operational_tail_choice_and_request_independence_not_registered',
                     'training_and_evaluator_costs_not_measured',
                     'finite_technique_matrix_and_exact_evaluation_schedule_not_frozen'])
    body = {'schema_version': 'ltx-cohort-design-draft-v1', 'status': 'draft',
        'request': deepcopy(request), 'devices': [0, 4],
        'confidence_interval': 'central 95 percent for semantic endpoint lower bounds',
        'semantic_group_unit': 'Independent scene; average within scene under a frozen equal-scene-weight schedule.',
        'semantic_designs': semantic, 'primary_binary_sensitivity': sensitivity,
        'joint_power_rule': 'For five semantic endpoints, allocate beta_total/5 to each endpoint and take the maximum sufficient n; union bound needs no between-endpoint independence. Marginal 80/90 percent is not joint power.',
        'reliability_scenarios': reliability,
        'reliability_scope': 'Exact binomial zero-event endpoints require independent identically distributed request pairs. Candidate-only failure means candidate fails while matched baseline succeeds; its probability conservatively upper-bounds candidate-minus-baseline failure risk. Unequal or correlated workloads need a registered cluster-aware design instead.',
        'workload': estimate, 'budget_checks': budgets, 'blockers': blockers,
        'freeze_allowed': False, 'native_training_admitted': False,
        'sealed_content_read': False, 'quality_qualified': False, 'release_qualified': False,
        'limits': [
            'Declared inputs and digest references are not authenticated by this offline tool.',
            'No views, frames, seeds, checkpoints or reviewers multiply the independent scene count.',
            'Normal designs are asymptotic and conditional on the supplied population variance/effect assumptions; a zero observed variance is not proof of zero population variance.',
            'The distribution-free number is sufficient, not necessary; a smaller inventory alone cannot prove every possible design infeasible.',
            'More groups must remain within the current Kubric stage and pass overlap/freshness checks before registration; no additional corpus is downloaded here.',
            'The projected workload is an unapproved scenario, not permission to increase any execution ceiling.',
        ]}
    body['draft_digest'] = hashlib.sha256(json.dumps(body, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    return body


def _write_new(path, value):
    # No overwrite of a prior proposal, receipt or review; no external action.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write('\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--write-template', metavar='NEW_JSON')
    source.add_argument('--write-proposal-template', metavar='NEW_JSON')
    source.add_argument('--request', metavar='METADATA_JSON')
    source.add_argument('--proposal-request', metavar='HASH_BOUND_OBSERVATIONS_JSON')
    parser.add_argument('--output', metavar='NEW_DRAFT_JSON')
    parser.add_argument('--request-freeze', action='store_true', help='Always rejected: use the trusted campaign registrar after independent qualification.')
    args = parser.parse_args(argv)
    if args.request_freeze:
        parser.error('COHORT_FREEZE_REQUIRES_TRUSTED_REGISTRAR')
    if args.write_proposal_template:
        if args.output: parser.error('--output requires a request')
        from tools.ltx_cohort_proposal import template as proposal_template
        _write_new(args.write_proposal_template, proposal_template())
        return
    if args.write_template:
        if args.output: parser.error('--output requires --request')
        _write_new(args.write_template, template())
        return
    if not args.output: parser.error('--request requires --output')
    with Path(args.proposal_request or args.request).open('rb') as stream:
        raw = stream.read(65537)
    if len(raw) > 65536: parser.error('COHORT_REQUEST_TOO_LARGE')
    if args.proposal_request:
        from tools.ltx_cohort_proposal import build_proposal
        _write_new(args.output, build_proposal(json.loads(raw)))
    else: _write_new(args.output, build_design(json.loads(raw)))


if __name__ == '__main__':
    main()
