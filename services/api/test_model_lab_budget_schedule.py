"""Closed-matrix arithmetic controls; no DB, media, native work or funding."""
from copy import deepcopy

import pytest

from . import model_lab_budget_schedule as schedule


def request(validation=200, final=200, cameras=1, seeds=(42,), reliability=368):
    return {'validation_group_ids':[f'scn{i:05d}'for i in range(9600,9600+validation)],
        'final_group_ids':[f'scn{i:05d}'for i in range(9800,9800+final)],
        'camera_ids':[f'cam{i:02d}'for i in range(cameras)],'generation_seeds':list(seeds),
        'workload':{'screening_configurations':24,'checkpoints_per_configuration':1,'final_training_seed_repetitions':2,
            'inference_profiles':1,'prompts_per_group':cameras,'generation_seeds':len(seeds),
            'planned_groups':final,'standalone_control_pairs':0,'independent_reliability_pairs':reliability}}


def test_actual_two_hundred_unit_full_matrix_reference_arithmetic():
    result=schedule.schedule(request(),critical_safety_cases=300)
    validation=result['validation']
    assert validation['training_actions']==26 and validation['comparisons']==30
    assert validation['video_requests']==11200 and validation['parents']==6000
    assert validation['baseline_only_T0_requests']==800 and validation['matched_pairs']==5200
    assert validation['agent_calls']==54480 and validation['quote_credit_floor']==3609600
    assert result['final']['quote_credit_floor']==126320
    assert result['operational_reliability']['quote_credit_floor']==231840
    assert result['critical_safety']['quote_credit_floor']==121500
    assert result['critical_safety']['scanner_call_bound']==600
    assert result['quote_credit_floor']==4089260
    assert result['phase_units']=={'training':26,'media':12636,'agent':62308,'evaluator':6568,'safety':600,
        'comparison_coordinator':31,'case_coordinator':668}
    assert result['coordinator_interval_count_total']==699
    assert result['complete_phase_coverage']is result['funded']is result['measured']is result['quality_qualified']is False


def test_validation_and_final_group_sizes_are_distinct_views_and_seeds_multiply_cases_only():
    result=schedule.schedule(request(validation=2,final=200,cameras=2,seeds=(42,43),reliability=0),critical_safety_cases=0)
    assert result['validation']['sample_seed_units']==8 and result['validation']['video_requests']==448
    assert result['validation']['parents']==240 and result['validation']['agent_calls']==2640
    assert result['validation']['quote_credit_floor']==153600
    assert result['final']['matched_pairs']==800 and result['final']['video_requests']==1600
    assert result['final']['agent_calls']==7216 and result['final']['quote_credit_floor']==504320
    assert result['operational_reliability']['parents']==0 and result['critical_safety']['scanner_call_bound']==0


@pytest.mark.parametrize('field,value',[('screening_configurations',23),('checkpoints_per_configuration',2),
    ('final_training_seed_repetitions',1),('inference_profiles',2),('planned_groups',199),
    ('prompts_per_group',2),('generation_seeds',True),('standalone_control_pairs',1),
    ('independent_reliability_pairs',-1)])
def test_unsupported_workload_cannot_inherit_closed_matrix_bounds(field,value):
    value_request=request();value_request['workload'][field]=value
    with pytest.raises(ValueError):schedule.schedule(value_request,critical_safety_cases=300)


@pytest.mark.parametrize('field,value',[('validation_group_ids',['scn09600','scn09600']),
    ('camera_ids',['cam16']),('generation_seeds',[True]),('final_group_ids',['scn09600'])])
def test_duplicate_unknown_or_overlapping_case_axes_rejected(field,value):
    value_request=request();value_request[field]=value
    with pytest.raises(ValueError):schedule.schedule(value_request,critical_safety_cases=300)


def test_policy_pins_all_thirty_comparisons_and_price_contract(monkeypatch):
    original=schedule.policy_digest();definition=schedule.campaign.matrix()
    monkeypatch.setattr(schedule.campaign,'matrix',lambda:{**definition,'trials':definition['trials'][:-1]})
    with pytest.raises(ValueError,match='FULL_MATRIX'):schedule.schedule(request(),critical_safety_cases=300)
    assert type(original)is str and len(original)==64


@pytest.mark.parametrize('phase',list(schedule.PHASE_METHODS))
def test_wall_boundary_comes_only_from_retained_qualified_method(phase):
    method,boundary=schedule.PHASE_METHODS[phase]
    actual={'status':'measured','qualified':True,'method_id':method,'value':1.,
        'raw':{'covered_parent_units':200,'covered_outer_agent_calls':16,'covered_training_actions':1,
            'covered_output_artifacts':2,'covered_primary_runs':2,'covered_prompt_runs':2,'covered_temporal_runs':2}}
    context=schedule.schedule(request(),critical_safety_cases=300)
    assert schedule.wall_unit_scope(phase,actual,schedule=context)==boundary
    for bad in [{**actual,'method_id':'historical-unspecified-latency'}, {**actual,'qualified':False},
                {'unit_scope':boundary,'qualified':True,'status':'measured'}]:
        with pytest.raises(ValueError,match='PHASE_SCOPE_REQUIRED'):schedule.wall_unit_scope(phase,bad,schedule=context)


def test_one_case_wall_cannot_cover_full_comparison_and_evaluator_requires_complete_bundle():
    context=schedule.schedule(request(validation=2,final=200),critical_safety_cases=300)
    measured={'status':'measured','qualified':True,'method_id':schedule.PHASE_METHODS['comparison_coordinator'][0],
        'raw':{'covered_parent_units':2,'covered_outer_agent_calls':16,'covered_training_actions':1}}
    with pytest.raises(ValueError,match='COMPARISON_GRID_COVERAGE_REQUIRED'):
        schedule.wall_unit_scope('comparison_coordinator',measured,schedule=context)
    measured['raw']['covered_parent_units']=200
    assert schedule.wall_unit_scope('comparison_coordinator',measured,schedule=context)
    measured={'status':'measured','qualified':True,'method_id':schedule.PHASE_METHODS['evaluator'][0],
        'raw':{'covered_output_artifacts':2,'covered_primary_runs':2,'covered_prompt_runs':2}}
    with pytest.raises(ValueError,match='EVALUATOR_BUNDLE_SCOPE_REQUIRED'):
        schedule.wall_unit_scope('evaluator',measured,schedule=context)
