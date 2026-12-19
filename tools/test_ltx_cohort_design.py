"""Offline numerical controls; no media, database, GPU or human verdicts."""
from copy import deepcopy
import json
import math
from statistics import NormalDist

import pytest

from tools import ltx_cohort_design as d


def test_exact_zero_event_minima_from_binomial_tail_probabilities():
    # Reference criterion: Pr(no events | event probability = limit) <= alpha.
    for interval, alpha, extra, absolute in [
            ('one_sided', .05, 299, 149), ('two_sided', .025, 368, 183)]:
        assert d.minimum_zero_event_trials(.01, interval=interval) == extra
        assert d.minimum_zero_event_trials(.02, interval=interval) == absolute
        for limit, n in ((.01, extra), (.02, absolute)):
            assert (1-limit)**n <= alpha
            assert (1-limit)**(n-1) > alpha
        assert d.zero_event_upper(extra, interval=interval) <= .01
        assert d.zero_event_upper(extra-1, interval=interval) > .01
        assert d.all_success_lower(absolute, interval=interval) >= .98
        assert d.all_success_lower(absolute-1, interval=interval) < .98


def test_zero_event_bound_is_nonzero_and_not_a_zero_variance_bootstrap():
    assert d.zero_event_upper(1) == pytest.approx(.975)
    assert d.zero_event_upper(300) == pytest.approx(.012220974694293554)
    assert d.zero_event_upper(10000) > 0
    assert d.all_success_lower(1) == pytest.approx(.025)


def test_central_interval_more_conservative_than_one_sided():
    assert d.zero_event_upper(1000) > d.zero_event_upper(1000, interval='one_sided')
    assert d.all_success_lower(1000) < d.all_success_lower(1000, interval='one_sided')


def test_normal_design_reference_and_minimum_nominal_power():
    n = d.normal_required_groups(.09, .1, .05, power=.8)
    assert n == 283
    z = NormalDist().inv_cdf(.975)
    # Independent power calculation for known-variance Gaussian group means.
    achieved = lambda count: NormalDist().cdf(.05*math.sqrt(count/.09)-z)
    assert achieved(n) >= .8
    assert achieved(n-1) < .8
    assert d.normal_required_groups(.09, .1, .05, power=.9) == 379


def test_paired_binary_discordance_variance_uses_joint_pair_not_two_samples():
    # P(+1)=.15, P(-1)=.05, P(0)=.8 -> E D=.1, Var D=.19.
    assert d.paired_binary_variance(.1, .2) == pytest.approx(.19)
    with pytest.raises(ValueError, match='DISCORDANCE_CANNOT_SUPPORT'):
        d.paired_binary_variance(.2, .1)


def test_more_variance_power_and_stricter_margin_require_more_groups():
    base = d.normal_required_groups(.09, .1, .05)
    assert d.normal_required_groups(.25, .1, .05) > base
    assert d.normal_required_groups(.09, .1, .05, power=.9) > base
    assert d.normal_required_groups(.09, .1, .06) > base


@pytest.mark.parametrize('domain,expected,margin', [((-1., 1.), .1, .05), ((0., 1.), .6, .5)])
@pytest.mark.parametrize('power', [.8, .9, .96])
def test_hoeffding_design_meets_declared_sufficient_power(domain, expected, margin, power):
    n = d.hoeffding_sufficient_groups(expected, margin, power=power, value_range=domain)
    width = domain[1]-domain[0]
    radius = width*math.sqrt(math.log(40)/(2*n))
    gap = expected-margin
    assert gap > radius
    failure_probability_bound = math.exp(-2*n*(gap-radius)**2/width**2)
    assert 1-failure_probability_bound >= power
    # This does not assert smaller n is universally insufficient.


def test_hoeffding_joint_power_allocation_covers_five_correlated_endpoints():
    power = .8; per_endpoint = 1-(1-power)/5
    n = d.hoeffding_sufficient_groups(.1, .05, power=per_endpoint)
    radius = 2*math.sqrt(math.log(40)/(2*n))
    beta = math.exp(-2*n*(.05-radius)**2/4)
    assert 1-5*beta >= power


@pytest.mark.parametrize('value', [True, False, float('nan'), float('inf'), '0.1', None, 10**400])
def test_invalid_numeric_variance_rejected(value):
    with pytest.raises(ValueError): d.normal_required_groups(value, .1, .05)


@pytest.mark.parametrize('value', [0, -1, True, 2.5, 10**13])
def test_invalid_trial_counts_rejected(value):
    with pytest.raises(ValueError): d.zero_event_upper(value)
    with pytest.raises(ValueError): d.all_success_lower(value)


@pytest.mark.parametrize('value', [0, -1, 1, 2, float('nan'), True])
def test_invalid_event_limits_rejected(value):
    with pytest.raises(ValueError): d.minimum_zero_event_trials(value)


def test_unsupported_tail_zero_variance_and_impossible_effect_rejected():
    with pytest.raises(ValueError): d.zero_event_upper(100, interval='unspecified')
    with pytest.raises(ValueError, match='ZERO_SAMPLE_VARIANCE'):
        d.normal_required_groups(0, .1, .05)
    with pytest.raises(ValueError, match='POSITIVE_EFFECT'):
        d.hoeffding_sufficient_groups(.05, .05)
    with pytest.raises(ValueError, match='NUMERICAL_RANGE'):
        d.hoeffding_sufficient_groups(1e-100, 0)
    with pytest.raises(ValueError, match='REQUIRED_TRIALS'):
        d.minimum_zero_event_trials(1e-100)


def test_request_does_not_change_inputs_and_emits_deterministic_draft():
    request = d.template(); before = deepcopy(request)
    first = d.build_design(request); second = d.build_design(request)
    assert first == second and request == before
    assert first['status'] == 'draft'
    assert first['request']['available_independent_groups'] == 15
    assert not any(first[k] for k in ('freeze_allowed', 'native_training_admitted',
        'sealed_content_read', 'quality_qualified', 'release_qualified'))
    assert all(row['designs'][0]['normal_approximation_groups'] is None
               for row in first['semantic_designs'])
    assert 'independent_source_reviews_not_declared' in first['blockers']
    assert any('scene_level_variance_not_declared' in item for item in first['blockers'])
    assert first['draft_digest'] == second['draft_digest']


def test_zero_available_groups_remains_a_draft_without_running_anything():
    request = d.template()
    request['available_independent_groups'] = request['workload']['planned_groups'] = 0
    out = d.build_design(request)
    assert out['workload']['semantic_pairs'] == 0
    assert 'no_independent_semantic_groups_planned' in out['blockers']
    assert not out['freeze_allowed'] and not out['native_training_admitted']


def test_supplied_unverified_receipts_cannot_freeze_or_qualify():
    request = d.template()
    request['available_independent_groups'] = 100000
    request['references'] = {key: 'a'*64 for key in d.REFERENCE_FIELDS}
    request['independent_source_review_count'] = 1
    request['group_variances'] = {key: .09 for key in d.ENDPOINTS}
    request['workload']['independent_reliability_pairs'] = 368
    request['declared_ceilings'] = dict.fromkeys(request['declared_ceilings'], 10**12)
    out = d.build_design(request)
    assert out['status'] == 'draft' and not out['freeze_allowed']
    assert 'receipt_references_require_trusted_independent_verification' in out['blockers']
    assert 'training_and_evaluator_costs_not_measured' in out['blockers']
    assert not out['release_qualified'] and not out['native_training_admitted']


def test_repeated_views_seeds_and_reviewers_never_inflate_independent_groups():
    request = d.template()
    request['group_variances'] = {key: .09 for key in d.ENDPOINTS}
    base = d.build_design(request)
    request['workload'].update(prompts_per_group=16, generation_seeds=3, reviewers_per_pair=5)
    repeated = d.build_design(request)
    assert repeated['semantic_designs'] == base['semantic_designs']
    assert repeated['workload']['independent_semantic_groups'] == 15
    assert repeated['workload']['semantic_pairs'] == base['workload']['semantic_pairs']*48
    assert repeated['workload']['human_assessments'] == repeated['workload']['semantic_pairs']*5


def test_one_configuration_per_slot_resource_counts_and_cost_limits():
    out = d.build_design(d.template()); work = out['workload']
    assert work['candidate_checkpoint_evaluations'] == 26
    assert work['semantic_pairs'] == 390 and work['native_video_requests'] == 780
    assert work['human_assessments'] == 1170
    assert work['conditional_virtual_credits'] == 245700
    assert work['conditional_pipeline_wall_seconds'] == pytest.approx(344153.36509854253)
    assert work['conditional_video_storage_bytes'] == 162762600
    assert work['training_gpu_seconds'] is None and work['physical_gpu_occupancy_seconds'] is None
    assert work['cpu_evaluator_seconds'] is None and work['usd_operating_cost'] is None


def test_operational_cohort_is_separate_from_semantic_pairs():
    request = d.template(); request['workload']['independent_reliability_pairs'] = 368
    work = d.build_design(request)['workload']
    assert work['semantic_pairs'] == 390
    assert work['separate_operational_pairs'] == 368
    assert work['total_matched_pairs'] == 758
    assert work['native_video_requests'] == 1516
    assert work['independent_semantic_groups'] == 15


def test_standalone_controls_counted_separately_without_claiming_matrix_coverage():
    request = d.template(); request['workload']['standalone_control_pairs'] = 30
    out = d.build_design(request); work = out['workload']
    assert work['semantic_pairs'] == 390
    assert work['standalone_prompt_and_conditioning_control_pairs'] == 30
    assert work['total_matched_pairs'] == 420
    assert work['human_assessments'] == 1260
    assert not work['complete_T0_through_T9_schedule_enumerated']
    assert not out['freeze_allowed']


def test_inventory_capacity_does_not_power_a_smaller_planned_cohort():
    request = d.template()
    request['available_independent_groups'] = 100000
    request['group_variances'] = {key: .09 for key in d.ENDPOINTS}
    out = d.build_design(request)
    primary = out['semantic_designs'][0]['designs'][0]
    assert primary['inventory_meets_normal_approximation']
    assert not primary['planned_groups_meet_normal_approximation']
    assert 'planned_groups_below_at_least_one_declared_marginal_80pct_normal_design' in out['blockers']


def test_budget_exceedance_does_not_truncate_work_or_raise_the_ceiling():
    request = d.template(); request['declared_ceilings']['virtual_credits'] = 50000
    out = d.build_design(request)
    credit = next(r for r in out['budget_checks'] if r['resource'] == 'virtual_credits')
    assert credit['state'] == 'exceeds_declared_ceiling'
    assert credit['declared_ceiling'] == 50000
    assert out['workload']['semantic_pairs'] == 390
    assert request['declared_ceilings']['virtual_credits'] == 50000


@pytest.mark.parametrize('mutation', [
    lambda x: x.update(unknown_field=True),
    lambda x: x.update(dataset_id='multiface-subset-v1'),
    lambda x: x.update(available_independent_groups=True),
    lambda x: x['workload'].update(screening_configurations=25),
    lambda x: x['workload'].update(final_training_seed_repetitions=3),
    lambda x: x['workload'].update(reviewers_per_pair=2),
    lambda x: x['workload'].update(planned_groups=16),
    lambda x: x['group_variances'].update(primary=0),
    lambda x: x['group_variances'].update(blinded_preference=.5),
    lambda x: x['references'].update(metric_receipt_digest='not-a-digest'),
    lambda x: x['declared_ceilings'].update(virtual_credits=True),
])
def test_schema_and_existing_stage_budgets_fail_closed(mutation):
    request = d.template(); mutation(request)
    with pytest.raises(ValueError): d.build_design(request)


def test_cli_template_draft_and_refuse_overwrite_or_freeze(tmp_path):
    request = tmp_path/'request.json'; output = tmp_path/'draft.json'
    d.main(['--write-template', str(request)])
    d.main(['--request', str(request), '--output', str(output)])
    result = json.loads(output.read_text())
    assert result['status'] == 'draft' and not result['freeze_allowed']
    assert request.stat().st_mode & 0o777 == output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError): d.main(['--write-template', str(request)])
    with pytest.raises(FileExistsError): d.main(['--request', str(request), '--output', str(output)])
    before = output.read_bytes()
    with pytest.raises(SystemExit):
        d.main(['--request', str(request), '--output', str(output), '--request-freeze'])
    assert output.read_bytes() == before


def test_cli_bounded_input_and_no_output_on_rejection(tmp_path):
    source = tmp_path/'large.json'; output = tmp_path/'unused.json'
    source.write_text(' '*65537)
    with pytest.raises(SystemExit): d.main(['--request', str(source), '--output', str(output)])
    assert not output.exists()
