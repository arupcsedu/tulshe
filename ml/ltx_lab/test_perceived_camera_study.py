"""Finite mathematical fixtures, not observations/reviews/approvals or media."""
from copy import deepcopy
import pytest

from . import perceived_camera as m
from . import perceived_camera_study as s
from .test_perceived_camera import packet,segment,phase,seal


def control_packet(name):
    p=packet();o=p['content_observations']
    issue={'camera_object_ambiguity':'camera_object_ambiguity',
        'rigid_foreground_ambiguity':'rigid_foreground_ambiguity',
        'reference_frame_ambiguity':'reference_frame_ambiguity',
        'zoom_dolly_ambiguity':'zoom_dolly_ambiguity','pan_truck_ambiguity':'pan_truck_ambiguity',
        'view_occlusion':'occluded_view','unknown_view':'uncertain'}
    if name in issue:
        for c in p['camera_codings']:
            c['segments'][0].update(status='unknown' if name=='unknown_view' else 'ambiguous',
                effects=[],reference_frame=None,subject_id=None,issues=[issue[name]],
                visibility='occluded' if name=='view_occlusion' else 'clear')
    elif name=='coder_disagreement':
        p['camera_codings'][1]['segments']=[segment('apparent_pan_right')]
    elif name=='subject_only_motion':
        for i,f in enumerate(o['frames']):f['objects'][0]['box']=[.1+i*.01,.1,.4+i*.01,.7]
        for c in p['camera_codings']:
            c['segments']=[segment('fixed_view')]
            c['segments'][0]['evidence'].append('subject_only_motion')
    elif name=='signed_direction_reversal':
        for c in p['camera_codings']:c['segments']=[segment('apparent_pan_right')]
    elif name=='phase_order_reversal':
        p['camera_plan']=[phase('apparent_pan_left',0,3,'first'),phase('apparent_tilt_up',3,6,'second')]
        for c in p['camera_codings']:
            c['segments']=[segment('apparent_tilt_up',0,3),segment('apparent_pan_left',3,6)]
    elif name=='exact_freeze':o['frame_hashes']=['f'*64]*6
    elif name in {'legitimate_static','illumination_only'}:
        o['requires_motion']=False;p['camera_plan']=[phase('fixed_view')]
        for c in p['camera_codings']:
            c['segments']=[segment('fixed_view')]
            if name=='illumination_only':c['segments'][0]['evidence']=['illumination_only','stable_background']
    elif name=='unprompted_cut':
        for c in p['camera_codings']:
            c['segments']=[{'start':0,'stop':6,'status':'cut','effects':[],'reference_frame':None,
                'subject_id':None,'visibility':'clear','issues':[],'evidence':['cut_boundary']}]
    elif name=='wrong_object':
        for f in o['frames']:f['objects'][0]['id']='villain'
    elif name in {'wrong_attribute_binding','wrong_action_binding'}:
        kind,field,value=('attribute','attributes','red') if name=='wrong_attribute_binding' else ('action','actions','walk')
        o['constraints'][0].update(kind=kind,value=value)
        for f in o['frames']:
            villain=deepcopy(f['objects'][0]);villain['id']='villain'
            f['objects'][0][field]=[];f['objects'].append(villain)
    elif name=='reversed_event_order':
        c=o['constraints'][0]
        a={**c,'id':'a','kind':'action','value':'wave'}
        b={**c,'id':'b','kind':'action','value':'jump'}
        before={**c,'id':'order','kind':'before','subject':'a','target':'b','value':None}
        o['constraints']=[a,b,before]
        for i,f in enumerate(o['frames']):f['objects'][0]['actions']=['jump' if i<3 else 'wave']
    elif name in {'identity_change','geometry_morph','discontinuous_motion'}:
        o['defects']=[{'kind':name,'severity':'severe','start':0,'stop':6,'evidence_sha256':'e'*64}]
    elif name!='ordinary_generated_video':raise AssertionError(name)
    return seal(p)


def protocol():
    specs={}
    for c,(endpoint,status) in s.CONTROL_TARGETS.items():
        value=0. if c in {'subject_only_motion','signed_direction_reversal','phase_order_reversal','exact_freeze',
            'unprompted_cut','wrong_object','wrong_attribute_binding','wrong_action_binding',
            'identity_change','geometry_morph','discontinuous_motion'} else 1.
        bounds=None if status=='abstained' else [value,value]
        if c=='reversed_event_order':bounds=[0.,.8]
        specs[c]={'endpoint':endpoint,'status':status,'range':bounds}
    return {'schema_version':s.SCHEMA+'-protocol','protocol_id':'synthetic-not-approved',
        'approval_record_sha256':'0'*64,'minimum_calibration_groups':3,'minimum_assessment_groups':200,
        'minimum_reference_judges':3,'maximum_reference_judges':10,'maximum_reference_spread':.25,
        'maximum_case_error':.15,'maximum_MAE':.10,'minimum_coverage_Wilson_lower95':.80,
        'minimum_success_Wilson_lower95':.80,'minimum_independent_groups_per_control':3,
        'maximum_cases':2000,'control_prescriptions':specs}


def cohort(assessment_count=200):
    proto=protocol();packets=[];predictions=[];refs=[];cases=[]
    controls=[c for c in sorted(s.CONTROLS) for _ in range(3)]
    for i in range(3+assessment_count):
        split='calibration' if i<3 else 'assessment';group=f'{split}-{i:04d}'
        name='ordinary_generated_video' if i<3 or i-3>=len(controls) else controls[i-3]
        p=control_packet(name);binding=p['content_observations']['binding']
        binding.update(artifact_sha256=m.digest(['synthetic-artifact',i]),group_id=group,
            sample_id=f'sample-{i}',job_id=f'job-{i}')
        # The blind original is additionally bound to actual asset by canonical
        # capture in production. This fixture deliberately authenticates nobody.
        seal(p);prediction=m.evaluate(p)
        scores={e:r['value'] for e,r in prediction['endpoints'].items()}
        statuses={e:'abstained' if v is None else 'scored' for e,v in scores.items()}
        ref={'schema_version':s.SCHEMA+'-references','case_id':f'case-{i}',
            'binding_sha256':m.digest(binding),'role':'independent_endpoint_reference','judgments':[]}
        for j in range(3):ref['judgments'].append({'reviewer_id':f'synthetic-judge-{j}',
            'source_record_sha256':m.digest(['reference',i,j]),'scores':scores.copy(),'statuses':statuses.copy(),
            'control_reference_sha256':None if name=='ordinary_generated_video' else m.digest(['control',i,j])})
        cases.append({'id':f'case-{i}','group_id':group,'split':split,
            'binding_sha256':m.digest(binding),'artifact_sha256':binding['artifact_sha256'],
            'observation_packet_sha256':m.digest(p),'reference_packet_sha256':m.digest(ref),'control':name})
        packets.append(p);predictions.append(prediction);refs.append(ref)
    plan={'schema_version':s.SCHEMA+'-plan','operator_id':'synthetic-operator',
        'dataset_sha256':'a'*64,'evaluation_manifest_sha256':'b'*64,
        'method_source_sha256':m.source_pins(),'method_policy_sha256':m.digest(m.POLICY),
        'study_protocol_sha256':m.digest(proto),
        'calibration_groups':sorted(c['group_id'] for c in cases if c['split']=='calibration'),
        'assessment_groups':sorted(c['group_id'] for c in cases if c['split']=='assessment'),'cases':cases}
    return plan,packets,predictions,refs,proto


@pytest.fixture(scope='module')
def full_cohort():return cohort()


@pytest.mark.parametrize('name',sorted(s.CONTROLS))
def test_control_has_executable_features_not_just_name(name):
    p=control_packet(name)
    assert s._control_features(name,p,m.evaluate(p))
    ordinary=packet()
    assert not s._control_features(name,ordinary,m.evaluate(ordinary))


def test_complete_finite_numerical_positive_never_certifies(full_cohort):
    result=s.assess(*full_cohort)
    assert result['numerical_criteria_met'],result['failed_controls']
    assert result['prework_layout_feasibility']['feasible']
    assert not result['human_identity_authenticated'] and not result['real_qualification_issued']
    assert not result['qualification']['qualified']
    assert not result['scientific_units_emitted'] and not result['release_qualified']
    camera=result['folds']['assessment']['perceived_camera_adherence']
    assert camera['independent_groups']==200 and camera['covered_groups']==176
    assert camera['successful_groups']==200
    assert camera['coverage_Wilson95'][0]<1


def test_required_unknown_controls_stay_in_all_group_denominator(full_cohort):
    plan,*_,proto=full_cohort
    groups=plan['assessment_groups'][:70]
    cases=[c for c in plan['cases'] if c['split']=='assessment' and c['group_id'] in groups]
    # Lower minimum sample-size for this separate mathematical attainability
    # counterexample; no threshold is supplied implicitly by implementation.
    proto=deepcopy(proto);proto['minimum_assessment_groups']=70
    result=s.layout_feasibility(plan['calibration_groups'],groups,cases,proto)
    assert not result['endpoints']['perceived_camera_adherence']['feasible']
    assert result['endpoints']['perceived_camera_adherence']['independent_groups']==70
    assert result['endpoints']['perceived_camera_adherence']['maximum_covered_groups']==46


@pytest.mark.parametrize('mutation,code',[
    (lambda p:p.pop('maximum_MAE'),'PROTOCOL'),
    (lambda p:p.update(minimum_reference_judges=2),'PROTOCOL_COUNT'),
    (lambda p:p.update(minimum_independent_groups_per_control=2),'PROTOCOL_COUNT'),
    (lambda p:p.update(maximum_case_error=float('nan')),'PROTOCOL_RATE'),
    (lambda p:p['control_prescriptions']['unknown_view'].update(status='scored',range=[0,1]),'CONTROL_TARGET'),
])
def test_external_protocol_must_be_complete_and_cannot_remove_identity_minima(mutation,code):
    proto=protocol();mutation(proto)
    with pytest.raises(ValueError,match=code):s.validate_protocol(proto)


def test_wilson_groups_not_number_of_views_or_judges():
    assert s.wilson(1,1)[0]==pytest.approx(.20654931437723745)
    assert s.wilson(3,3)[0]<s.wilson(30,30)[0]
    assert s.wilson(0,0) is None
    with pytest.raises(ValueError,match='COUNT'):s.wilson(True,1)


def reseal_reference(plan,refs,index):
    plan['cases'][index]['reference_packet_sha256']=m.digest(refs[index])


def test_global_measurement_author_cannot_be_criterion_judge_on_another_case(full_cohort):
    args=deepcopy(full_cohort);plan,packets,predictions,refs,proto=args
    refs[0]['judgments'][0]['reviewer_id']=packets[-1]['camera_codings'][1]['coder_id']
    reseal_reference(plan,refs,0)
    with pytest.raises(ValueError,match='AUTHOR_LEAKAGE'):s.assess(*args)


@pytest.mark.parametrize('field,value,code',[
    ('reviewer_id','synthetic-operator','AUTHOR_LEAKAGE'),
    ('reviewer_id','synthetic-judge-1','AUTHOR_LEAKAGE'),
    ('source_record_sha256',None,'COPIED_REFERENCE_RECORD'),
])
def test_original_reference_record_and_distinct_real_role_contract(full_cohort,field,value,code):
    args=deepcopy(full_cohort);plan,_,_,refs,_=args
    refs[0]['judgments'][0][field]=value if value is not None else refs[0]['judgments'][1][field]
    reseal_reference(plan,refs,0)
    with pytest.raises(ValueError,match=code):s.assess(*args)


def test_unknown_judge_or_disagreement_never_count_as_covered_or_success(full_cohort):
    args=deepcopy(full_cohort);plan,_,_,refs,_=args
    refs[-1]['judgments'][0]['statuses']['perceived_camera_adherence']='unknown'
    refs[-1]['judgments'][0]['scores']['perceived_camera_adherence']=None
    reseal_reference(plan,refs,len(refs)-1)
    result=s.assess(*args)['folds']['assessment']['perceived_camera_adherence']
    assert result['covered_groups']==175 and result['successful_groups']==199


def test_original_judgment_record_cannot_be_replayed_across_different_clips(full_cohort):
    args=deepcopy(full_cohort);plan,_,_,refs,_=args
    refs[1]['judgments'][0]['source_record_sha256']=refs[0]['judgments'][0]['source_record_sha256']
    reseal_reference(plan,refs,1)
    with pytest.raises(ValueError,match='REFERENCE_RECORD_REPLAY'):s.assess(*args)


def test_control_criterion_observations_are_independent_originals(full_cohort):
    args=deepcopy(full_cohort);plan,_,_,refs,_=args
    i=next(i for i,c in enumerate(plan['cases']) if c['control']!='ordinary_generated_video')
    refs[i]['judgments'][0]['control_reference_sha256']=refs[i]['judgments'][1]['control_reference_sha256']
    reseal_reference(plan,refs,i)
    with pytest.raises(ValueError,match='COPIED_CONTROL_REFERENCE'):s.assess(*args)


def test_one_group_cannot_be_manufactured_into_n_independent_seeds(full_cohort):
    args=deepcopy(full_cohort);plan,packets,predictions,_,_=args
    old=plan['cases'][-1]['group_id'];other=plan['cases'][-2]['group_id']
    plan['cases'][-1]['group_id']=other;plan['assessment_groups'].remove(old)
    packets[-1]['content_observations']['binding']['group_id']=other
    plan['cases'][-1]['binding_sha256']=m.digest(packets[-1]['content_observations']['binding'])
    plan['cases'][-1]['observation_packet_sha256']=m.digest(packets[-1])
    predictions[-1]=m.evaluate(packets[-1])
    # An un-rebound reference cannot be recycled when its group binding changes.
    with pytest.raises(ValueError,match='REFERENCE_BINDING'):s.assess(*args)


def test_tampered_prediction_or_missing_fixed_case_not_accepted(full_cohort):
    args=deepcopy(full_cohort);args[2][0]['endpoints']['perceived_camera_adherence']['value']=.9
    with pytest.raises(ValueError,match='PREDICTION_RECOMPUTATION'):s.assess(*args)
    args=deepcopy(full_cohort);args[1].pop()
    with pytest.raises(ValueError,match='COMPLETE_ORIGINAL_COHORT'):s.assess(*args)


def test_retagged_benign_cohort_cannot_pass_all_confounds(full_cohort):
    args=deepcopy(full_cohort);plan,packets,predictions,refs,proto=args
    index=next(i for i,c in enumerate(plan['cases']) if c['control']=='subject_only_motion')
    p=packet();p['content_observations']['binding']=deepcopy(packets[index]['content_observations']['binding'])
    packets[index]=p;predictions[index]=m.evaluate(p)
    plan['cases'][index]['observation_packet_sha256']=m.digest(p)
    scores={e:r['value'] for e,r in predictions[index]['endpoints'].items()}
    for j in refs[index]['judgments']:
        j['scores']=scores.copy();j['statuses']={e:'scored' for e in m.ENDPOINTS}
    reseal_reference(plan,refs,index)
    result=s.assess(*args)
    assert result['failed_controls']['subject_only_motion']
    assert not result['numerical_criteria_met']
