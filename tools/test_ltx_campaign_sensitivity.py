"""Explicit hypothetical planning fixtures: no observed data, approvals or effects."""
from copy import deepcopy
import json
import math
from statistics import NormalDist
from types import ModuleType

import pytest

from tools import ltx_campaign_sensitivity as sensitivity


def complete_request():
    request = sensitivity.template()
    schedule = sensitivity.policy.schedule(request['schedule_request'], critical_safety_cases=300)
    request['phase_wall_assumptions'] = {phase: sensitivity.wall_assumption(
        schedule, phase, low_seconds=1., high_seconds=2., assumption_id='synthetic-planning-hypothesis')
        for phase in sensitivity.PHASES}
    return request


def test_reference_full_schedule_and_unknown_resources_remain_unknown():
    report = sensitivity.build_report(sensitivity.template())
    validation = report['schedule']['validation']
    assert (validation['video_requests'], validation['parents'], validation['agent_calls'],
        validation['quote_credit_floor']) == (11200, 6000, 54480, 3609600)
    assert report['schedule']['quote_credit_floor'] == 4089260
    assert report['schedule']['phase_units'] == {'training': 26, 'media': 12636, 'agent': 62308,
        'evaluator': 6568, 'safety': 600, 'comparison_coordinator': 31, 'case_coordinator': 668}
    walls = report['wall_sensitivity']
    assert walls['known_assumptions_subtotal_seconds'] == [0, 0]
    assert set(walls['unknown_required_phases']) == set(sensitivity.PHASES)
    assert walls['conditional_nominal_additive_wall_range_seconds'] is None
    assert walls['complete_campaign_wall_range_seconds'] is None
    assert report['status'] == 'draft_sensitivity_only' and report['admission_authority'] == 'none'
    assert report['freeze_allowed'] is report['budget_approved'] is report['quality_qualified'] is False
    assert len(report['planning_helper_source_sha256']) == 3
    assert all(value is None or value is False for value in report['unresolved'].values())
    assert not report['schedule']['funded'] and not report['schedule']['measured']


def test_complete_hypotheses_have_only_overlapping_nominal_sum_not_complete_campaign_total():
    request = complete_request(); report = sensitivity.build_report(request)
    expected = sum(report['schedule']['phase_units'].values())
    assert report['wall_sensitivity']['conditional_nominal_additive_wall_range_seconds'] == [expected, 2 * expected]
    assert report['wall_sensitivity']['complete_campaign_wall_range_seconds'] is None
    assert 'overlapping' in report['wall_sensitivity']['label']
    assert all(not row['measurement_or_applicability_verified'] for row in report['wall_sensitivity']['phase_rows'])
    assert report['wall_sensitivity']['unknown_required_phases'] == []
    assert report['unresolved']['failed_attempt_probability'] is None
    assert report['unresolved']['configuration_specific_calibration_coverage_verified'] is False


@pytest.mark.parametrize('phase', sensitivity.PHASES)
def test_each_missing_required_scope_makes_total_unknown_not_zero(phase):
    request = complete_request(); request['phase_wall_assumptions'][phase] = None
    report = sensitivity.build_report(request)
    walls = report['wall_sensitivity']
    assert walls['unknown_required_phases'] == [phase]
    assert walls['conditional_nominal_additive_wall_range_seconds'] is None
    assert walls['known_assumptions_subtotal_seconds'][0] > 0


def test_zero_units_are_not_missing_measurements_but_other_phases_stay_required():
    request = sensitivity.template()
    request['critical_safety_cases'] = 0
    request['schedule_request']['workload']['independent_reliability_pairs'] = 0
    report = sensitivity.build_report(request)
    rows = {row['phase']: row for row in report['wall_sensitivity']['phase_rows']}
    for phase in ['case_coordinator', 'safety']:
        assert rows[phase]['status'] == 'no_planned_units'
        assert rows[phase]['additive_wall_range_seconds'] == [0, 0]
    assert rows['comparison_coordinator']['status'] == 'unknown'
    assert report['wall_sensitivity']['conditional_nominal_additive_wall_range_seconds'] is None


@pytest.mark.parametrize('phase', sensitivity.PHASES)
def test_incompatible_interval_cannot_masquerade_as_whole_unit(phase):
    request = complete_request()
    request['phase_wall_assumptions'][phase]['unit_scope'] = 'executor_or_gpu_time'
    with pytest.raises(ValueError, match='PHASE_SCOPE'):
        sensitivity.build_report(request)


@pytest.mark.parametrize('phase,key,value', [
    ('comparison_coordinator', 'parent_units', 1),
    ('comparison_coordinator', 'outer_agent_calls', 15),
    ('comparison_coordinator', 'training_actions', True),
    ('case_coordinator', 'parent_units', 0),
    ('evaluator', 'output_artifacts', 1),
    ('evaluator', 'prompt_runs', 1),
    ('training', 'any_selected_exact_configuration', 'true'),
])
def test_partial_workload_hypothesis_rejected(phase, key, value):
    request = complete_request(); request['phase_wall_assumptions'][phase]['coverage'][key] = value
    with pytest.raises(ValueError, match='COVERAGE'):
        sensitivity.build_report(request)


@pytest.mark.parametrize('low,high', [(True, 2), (1, False), (-1, 2), (2, 1),
    (0, 0), (1, math.inf), (math.nan, 2), (1, 10**1000)])
def test_nonfinite_reversed_negative_or_boolean_intervals_rejected(low, high):
    request = complete_request()
    request['phase_wall_assumptions']['media'].update(low_seconds=low, high_seconds=high)
    with pytest.raises(ValueError):
        sensitivity.build_report(request)


def test_normal_primary_power_matches_independent_formula_and_never_multiplies_group_count():
    request = sensitivity.template()
    request['primary_power']['assumed_scene_variances'] = [.09]
    report = sensitivity.build_report(request)
    rows = report['primary_power']['sensitivity']
    assert [row['conditional_normal_required_independent_groups'] for row in rows] == [283, 379]
    assert all(row['planned_final_independent_groups'] == 200 for row in rows)
    assert all(row['planned_group_count_meets_conditional_primary_requirement'] is False for row in rows)
    independent_power = NormalDist().cdf(.05 * math.sqrt(200 / .09) - NormalDist().inv_cdf(.975))
    assert rows[0]['conditional_normal_power_at_planned_group_count'] == pytest.approx(independent_power)
    request['schedule_request']['camera_ids'] = ['cam00', 'cam01']
    request['schedule_request']['generation_seeds'] = [42, 43, 44]
    request['schedule_request']['workload'].update(prompts_per_group=2, generation_seeds=3)
    multipliers = sensitivity.build_report(request)
    assert multipliers['primary_power'] == report['primary_power']
    assert multipliers['schedule']['validation']['sample_seed_units'] == 1200


def test_different_validation_final_groups_and_unknown_variance_stay_distinct():
    request = sensitivity.template()
    request['schedule_request']['validation_group_ids'] = ['scn09600', 'scn09601']
    request['schedule_request']['final_group_ids'] = [f'scn{i:05d}' for i in range(9800, 9815)]
    request['schedule_request']['workload']['planned_groups'] = 15
    report = sensitivity.build_report(request)
    power = report['primary_power']
    assert power['independent_validation_groups_declared'] == 2
    assert power['independent_final_groups_declared'] == 15
    for row in power['sensitivity']:
        if row['assumed_scene_variance'] is None:
            assert row['conditional_normal_required_independent_groups'] is None
            assert row['planned_group_count_meets_conditional_primary_requirement'] is None
        else:
            assert row['planned_group_count_meets_conditional_primary_requirement'] is False
    assert any('not a necessary' in text for text in power['limitations'])


@pytest.mark.parametrize('variances,powers', [([0], [.8]), ([True], [.8]), ([1.1], [.8]),
    ([math.nan], [.8]), ([.09, .09], [.8]), ([None, None], [.8]), ([.09], [True]),
    ([.09], [.5]), ([.09], [1]), ([.09], [.8, .8]), ([], [.8]), ([.09], [])])
def test_invalid_power_scenarios_rejected(variances, powers):
    request = sensitivity.template()
    request['primary_power'] = {'assumed_scene_variances': variances, 'powers': powers}
    with pytest.raises(ValueError):
        sensitivity.build_report(request)


def test_quote_underfunding_and_unknown_wall_never_become_funding_approval():
    request = complete_request()
    request['declared_ceilings'] = {'quote_credits': 416 * 20, 'nominal_additive_wall_seconds': 1}
    report = sensitivity.build_report(request)
    assert report['ceiling_checks'] == {'quote_credits': 'below_enumerated_quote_floor',
        'nominal_additive_wall_seconds': 'hypothetical_upper_bound_exceeds_declared_ceiling'}
    request['declared_ceilings'] = {'quote_credits': 4089260, 'nominal_additive_wall_seconds': 10**9}
    report = sensitivity.build_report(request)
    assert report['ceiling_checks']['quote_credits'] == 'covers_enumerated_quotes_only'
    assert report['ceiling_checks']['nominal_additive_wall_seconds'] == 'within_declared_ceiling_on_assumptions_only'
    request['phase_wall_assumptions']['evaluator'] = None
    assert sensitivity.build_report(request)['ceiling_checks']['nominal_additive_wall_seconds'] == 'unknown_required_phase'


@pytest.mark.parametrize('key,value', [('inference_profiles', 2), ('checkpoints_per_configuration', 2),
    ('standalone_control_pairs', 1)])
def test_expanded_unsupported_protocol_does_not_inherit_policy_counts(key, value):
    request = sensitivity.template(); request['schedule_request']['workload'][key] = value
    with pytest.raises(ValueError):
        sensitivity.build_report(request)


def test_no_request_flags_or_paths_can_supply_qualification_and_inputs_immutable():
    request = complete_request(); original = deepcopy(request)
    first = sensitivity.build_report(request)
    assert request == original and sensitivity.build_report(request) == first
    for location in [request, request['schedule_request'], request['schedule_request']['workload']]:
        location['approved'] = True
        with pytest.raises(ValueError):
            sensitivity.build_report(request)
        location.pop('approved')
    request['phase_wall_assumptions']['media']['measurement_path'] = '/private/caller-claim.json'
    with pytest.raises(ValueError):
        sensitivity.build_report(request)


def test_cli_template_report_and_exclusive_output_preserve_historical_bytes(tmp_path, capsys):
    path = tmp_path / 'request.json'; output = tmp_path / 'report.json'
    sensitivity.main(['--template', '--output', str(path)])
    original = path.read_bytes()
    sensitivity.main(['--request', str(path), '--output', str(output)])
    report = json.loads(output.read_text())
    assert report['status'] == 'draft_sensitivity_only' and path.read_bytes() == original
    assert output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        sensitivity.main(['--request', str(path), '--output', str(output)])
    assert report == json.loads(output.read_text())
    sensitivity.main(['--request', str(path)])
    assert json.loads(capsys.readouterr().out) == report


@pytest.mark.parametrize('raw', ['{"schema_version":1,"schema_version":2}', '{"value":NaN}'])
def test_cli_rejects_duplicate_keys_and_nonfinite_json(tmp_path, raw):
    path = tmp_path / 'request.json'; path.write_text(raw)
    with pytest.raises(ValueError):
        sensitivity.main(['--request', str(path)])


def test_cli_refuses_symlink_and_oversize_input_without_reading_targets(tmp_path):
    path = tmp_path / 'target'; path.write_text('{}')
    link = tmp_path / 'input.json'; link.symlink_to(path)
    with pytest.raises(ValueError, match='BOUNDED_JSON_INPUT'):
        sensitivity.main(['--request', str(link)])
    path.write_bytes(b' ' * (1024**2 + 1))
    with pytest.raises(ValueError, match='BOUNDED_JSON_INPUT'):
        sensitivity.main(['--request', str(path)])


@pytest.mark.parametrize('name', ['policy', 'design'])
def test_cached_different_checkout_planner_cannot_claim_current_source_pins(monkeypatch, name):
    other = ModuleType('wrong_checkout')
    other.__file__ = '/other-checkout/planner.py'
    other.schedule = lambda *a, **k: pytest.fail('wrong planner must never run')
    other.normal_required_groups = lambda *a, **k: pytest.fail('wrong power helper must never run')
    request = sensitivity.template()
    monkeypatch.setattr(sensitivity, name, other)
    with pytest.raises(ValueError, match='PLANNING_SOURCE_ORIGIN'):
        sensitivity.build_report(request)
