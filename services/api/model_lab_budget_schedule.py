"""Exact scheduler counts, separate from measured resources or funding.

Only the canonical adapter may bind these counts to authenticated request/source
metadata. This pure arithmetic supplies no dispatch or scientific authority.
"""
import re

from ml.ltx_lab import campaign
from services.workers.media.native.story_video_spec import PRICE_CREDITS
from .db import digest

SCHEMA = 'ltx-exact-campaign-budget-schedule-v1'
AGENT_QUOTE_CEILING = 20
PARENT_AGENT_CALLS = 9
OUTER_AGENT_CALLS = 16
PHASE_METHODS = {
    'media': ('ltx-media-request-monotonic-wall-v1', 'one_video_request_with_ordinary_moderation_and_cleanup'),
    'agent': ('ltx-agent-call-monotonic-wall-v1', 'one_canonical_model_agent_call_with_cleanup'),
    'evaluator': ('ltx-evaluation-bundle-monotonic-wall-v1', 'one_up_to_two_output_evaluation_bundle_with_cleanup'),
    'safety': ('ltx-scanner-call-monotonic-wall-v1', 'one_qualified_critical_case_scanner_call'),
    'comparison_coordinator': ('ltx-comparison-coordinator-inclusive-monotonic-wall-v1', 'one_inclusive_comparison_coordinator_interval_covering_registered_grid'),
    'case_coordinator': ('ltx-case-coordinator-inclusive-monotonic-wall-v1', 'one_inclusive_standalone_case_coordinator_interval'),
}


def require(value, code):
    if not value:
        raise ValueError(code)


def _list(value, pattern, minimum, maximum, label):
    require(type(value) is list and minimum <= len(value) <= maximum
        and all(type(item) is str and re.fullmatch(pattern,item) for item in value)
        and value == sorted(set(value)), 'POWER_BUDGET_' + label)
    return len(value)


def policy_digest():
    return digest({'schema_version':SCHEMA,'matrix_definition_digest':campaign.matrix()['digest'],
        'video_quote_credits':PRICE_CREDITS,'agent_quote_ceiling':AGENT_QUOTE_CEILING,
        'parent_agent_calls':PARENT_AGENT_CALLS,'outer_agent_calls':OUTER_AGENT_CALLS,'phase_methods':PHASE_METHODS})


def schedule(request, *, critical_safety_cases):
    definition=campaign.matrix()
    require({row['id'] for row in definition['trials']}=={f'S{i:02d}'for i in range(24)}
        and len(definition['trials'])==24 and len(definition['baseline_controls'])==4
        and {row['id']for row in definition['baseline_controls']}=={
            'B-'+caption+'-'+condition for caption in ['minimal','structured']for condition in ['text','first_frame']}
        and [(row['id'],row['training_seed'])for row in definition['repetitions']]==[('R01',43),('R02',44)],
        'POWER_BUDGET_FULL_MATRIX_DEFINITION')
    groups=_list(request.get('validation_group_ids'),r'scn[0-9]{5}',2,200,'VALIDATION_GROUPS')
    final_groups=_list(request.get('final_group_ids'),r'scn[0-9]{5}',1,200,'FINAL_GROUPS')
    cameras=_list(request.get('camera_ids'),r'cam(?:0[0-9]|1[0-5])',1,16,'CAMERAS')
    seeds=request.get('generation_seeds')
    require(type(seeds)is list and 1<=len(seeds)<=3 and seeds==sorted(set(seeds))
        and all(type(seed)is int and seed in{42,43,44}for seed in seeds),'POWER_BUDGET_GENERATION_SEEDS')
    require(not set(request['validation_group_ids'])&set(request['final_group_ids']),'POWER_BUDGET_GROUP_OVERLAP')
    work=request.get('workload')
    require(type(work)is dict and all(type(work.get(key))is int and work[key]==value for key,value in{
        'screening_configurations':24,'checkpoints_per_configuration':1,'final_training_seed_repetitions':2,
        'inference_profiles':1,'prompts_per_group':cameras,'generation_seeds':len(seeds),
        'planned_groups':final_groups}.items()),'POWER_BUDGET_UNSUPPORTED_CHECKPOINT_OR_PROFILE_SCOPE')
    require(type(work.get('standalone_control_pairs'))is int and work['standalone_control_pairs']==0,
        'POWER_BUDGET_EXTRA_CONTROL_SCOPE_UNSUPPORTED')
    reliability=work.get('independent_reliability_pairs')
    require(type(reliability)is int and 0<=reliability<=10000,'POWER_BUDGET_RELIABILITY_SCOPE')
    require(type(critical_safety_cases)is int and 0<=critical_safety_cases<=10000,'POWER_BUDGET_SAFETY_SCOPE')
    u=groups*cameras*len(seeds);p=final_groups*cameras*len(seeds);r=reliability;c=critical_safety_cases
    def row(media,parents,outer,**extra):
        agents=PARENT_AGENT_CALLS*parents+OUTER_AGENT_CALLS*outer
        return {'video_requests':media,'parents':parents,'agent_calls':agents,
            'quote_credit_floor':media*PRICE_CREDITS+agents*AGENT_QUOTE_CEILING,**extra}
    validation=row(56*u,30*u,30,sample_seed_units=u,comparisons=30,training_actions=26,
        matched_pairs=26*u,baseline_only_T0_requests=4*u)
    final=row(2*p,p,1,matched_pairs=p,training_actions=0)
    operational=row(2*r,r,0,matched_pairs=r,training_actions=0)
    safety=row(c,c,0,all_inputs_allowed_scenario=True,scanner_call_bound=2*c,training_actions=0)
    expected={'media':sum(value['video_requests']for value in[validation,final,operational,safety]),
        'agent':sum(value['agent_calls']for value in[validation,final,operational,safety]),'training':26,
        'evaluator':30*u+p+r,'safety':2*c,'comparison_coordinator':31,'case_coordinator':r+c}
    value={'schema_version':SCHEMA,'policy_digest':policy_digest(),'matrix_definition_digest':definition['digest'],
        'validation':validation,'final':final,'operational_reliability':operational,'critical_safety':safety,
        'phase_units':expected,'coordinator_interval_count_total':31+r+c,
        'quote_credit_floor':sum(value['quote_credit_floor']for value in[validation,final,operational,safety]),
        'scenario':'all critical inputs allowed; inclusive coordinator intervals conservatively double counted',
        'complete_phase_coverage':False,'funded':False,'measured':False,'quality_qualified':False,
        'limits':['Counts are derived obligations, not measured resources or complete budget approval.',
            'Ordinary media moderation belongs inside each media wall interval; critical-case scanners are separately counted.',
            'Inclusive coordinator wall intervals conservatively overlap nested work; summed durations are not observed campaign elapsed time.',
            'Human review waiting and actual USD operating costs remain separate. Unknown phase timer scope cannot be treated as zero.']}
    return {**value,'schedule_digest':digest(value)}


def wall_unit_scope(phase, measurement, *, schedule=None):
    """Resolve a boundary from retained canonical measurement, never budget JSON.

    A real monotonic phase measurement producer is still required. Generic old
    latency values, quality scores and caller-provided scope labels cannot pass.
    """
    expected=PHASE_METHODS.get(phase)
    require(expected is not None and type(measurement)is dict
        and measurement.get('status')=='measured'and measurement.get('qualified')is True
        and measurement.get('method_id')==expected[0], 'POWER_BUDGET_PHASE_SCOPE_REQUIRED:'+phase)
    raw=measurement.get('raw',{})
    def covers(key, minimum):
        return type(raw.get(key))is int and raw[key]>=minimum
    if phase=='comparison_coordinator':
        require(schedule is not None and covers('covered_parent_units',max(
            schedule['validation']['sample_seed_units'],schedule['final']['matched_pairs']))
            and covers('covered_outer_agent_calls',OUTER_AGENT_CALLS)and covers('covered_training_actions',1),
            'POWER_BUDGET_COMPARISON_GRID_COVERAGE_REQUIRED')
    elif phase=='case_coordinator':
        require(covers('covered_parent_units',1),'POWER_BUDGET_CASE_COORDINATOR_SCOPE_REQUIRED')
    elif phase=='evaluator':
        require(covers('covered_output_artifacts',2)and all(covers('covered_'+name+'_runs',2)
            for name in ['primary','prompt','temporal']),'POWER_BUDGET_EVALUATOR_BUNDLE_SCOPE_REQUIRED')
    return expected[1]
