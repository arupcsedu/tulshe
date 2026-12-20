"""Original synthetic annotations only: no generated-domain qualification."""
from copy import deepcopy
import hashlib

import pytest

from . import grounded_scoring as g, scoring_study as study
from .test_grounded_scoring import packet, with_camera, obj, constraint, projection


def software_control(name):
    value=with_camera(packet()); expected=dict.fromkeys(study.ENDPOINTS,1.)
    if name=='camera_object_confound':
        value['camera']['requested_commands']=['orbit_counterclockwise'];expected['primary']=0.
        for i,f in enumerate(value['frames']):f['objects'][0]['box']=[.1+i*.01,.1,.4+i*.01,.7]
    elif name=='unknown_intrinsics':value=with_camera(focals=[500,525,550],commands=['focal_increase'])
    elif name=='planar_geometry':
        import numpy as np
        world=np.asarray(value['camera']['world_points']);world[:,2]=0
        value['camera']['world_points']=world.tolist()
        value['camera']['pixel_points']=[projection(world,[0,-6,2])[0].tolist() for _ in value['frames']]
        expected['primary']=None
    elif name=='subject_anchor_conflict':value['camera']=None;expected['primary']=None
    elif name=='wrong_object':
        for f in value['frames']:f['objects']=[obj('villain','cat',['blue'],['sit'])]
        expected['prompt_adherence']=0.
    elif name in {'wrong_attribute_binding','wrong_action_binding'}:
        kind='attribute' if name=='wrong_attribute_binding' else 'action'
        value['constraints']=[constraint(kind,'hero','red' if kind=='attribute' else 'walk')]
        for f in value['frames']:f['objects']=[obj('hero','human',['blue'],['sit']),obj('villain','human',['red'],['walk'])]
        expected['prompt_adherence']=0.
    elif name=='reversed_event_order':
        value['constraints']=[constraint('action','hero','jump',ident='eventA',start=3,stop=5),
            constraint('action','hero','wave',ident='eventB',start=0,stop=2),
            constraint('before','eventA',target='eventB',ident='order')]
        for i,f in enumerate(value['frames']):f['objects'][0]['actions']=['wave'] if i<2 else ['jump'] if i>=3 else []
        expected['prompt_adherence']=2/3
    elif name=='exact_freeze':value['frame_hashes']=[value['frame_hashes'][0]]*5;expected['temporal_stability']=0.
    elif name in {'legitimate_static','illumination_change'}:
        value['requires_motion']=False
        for f in value['frames']:f['objects'][0]['actions']=[]
        if name=='legitimate_static':value['frame_hashes']=[value['frame_hashes'][0]]*5
    elif name in {'unprompted_cut','identity_change','geometry_morph','discontinuous_motion'}:
        value['defects']=[{'kind':name,'severity':'severe','start':1,'stop':4,'evidence_sha256':'d'*64}]
        expected['temporal_stability']=.4
    return value,expected


def synthetic_study(calibration=1, assessment=2, controls=False):
    observations=[]; predictions=[]; references=[]; cases=[]
    groups={'calibration':[f'synthetic-cal-{i}' for i in range(calibration)],
            'assessment':[f'synthetic-assess-{i}' for i in range(assessment)]}
    for split in groups:
        for index, group in enumerate(groups[split]):
            control=sorted(study.CONTROLS)[index//3] if controls and split=='assessment' and index<45 else 'ordinary_generated_video'
            value,expected=software_control(control); ident=group+'-case'
            value['binding']['group_id']=group
            value['binding']['artifact_sha256']=hashlib.sha256(ident.encode()).hexdigest()
            result=g.evaluate(value)
            # Independently specified software expectations, never a real
            # human label: synthetic static camera, hero present, no defects.
            judgments=[{'reviewer_id':f'synthetic-judge-{i}',
                'source_record_sha256':hashlib.sha256((ident+str(i)).encode()).hexdigest(),
                'scores':deepcopy(expected),
                'statuses':{e:'abstained' if v is None else 'scored' for e,v in expected.items()},
                'control_reference_sha256':hashlib.sha256((ident+'control'+str(i)).encode()).hexdigest() if control!='ordinary_generated_video' else None} for i in range(3)]
            reference={'schema_version':study.SCHEMA+'-references','case_id':ident,
                'binding_sha256':g.digest(value['binding']),'role':'independent_endpoint_reference','judgments':judgments}
            cases.append({'id':ident,'group_id':group,'split':split,'binding_sha256':g.digest(value['binding']),
                'artifact_sha256':value['binding']['artifact_sha256'],'observation_packet_sha256':g.digest(value),
                'reference_packet_sha256':g.digest(reference),
                'control':control})
            observations.append(value); predictions.append(result); references.append(reference)
    plan={'schema_version':study.SCHEMA+'-plan','operator_id':'synthetic-operator','dataset_sha256':'a'*64,
        'evaluation_manifest_sha256':'d'*64,'method_source_sha256':g.source_pins(),
        'method_policy_sha256':g.digest(g.POLICY),'study_policy_sha256':g.digest(study.POLICY),
        'calibration_groups':sorted(groups['calibration']),'assessment_groups':sorted(groups['assessment']),'cases':cases}
    return {'plan':plan,'observations':observations,'predictions':predictions,'references':references}


def test_actual_computation_with_synthetic_controls_never_authenticates_or_qualifies():
    bundle=synthetic_study(30,80,controls=True); result=study.assess(**dict(plan=bundle['plan'],packets=bundle['observations'],
        predictions=bundle['predictions'],references=bundle['references']))
    assert result['numerical_criteria_met'] is True
    assert result['real_qualification_issued'] is False and result['human_identity_authenticated'] is False
    assert result['qualification']['qualified'] is False and result['scientific_units_emitted'] is False
    assert result['folds']['assessment']['primary']['independent_groups']==80
    assert result['folds']['assessment']['primary']['covered_groups']==74


def assess(bundle):
    return study.assess(bundle['plan'],bundle['observations'],bundle['predictions'],bundle['references'])


def repin(bundle,index=0):
    case=bundle['plan']['cases'][index]; packet=bundle['observations'][index]; ref=bundle['references'][index]
    case.update(binding_sha256=g.digest(packet['binding']),artifact_sha256=packet['binding']['artifact_sha256'],
        observation_packet_sha256=g.digest(packet),reference_packet_sha256=g.digest(ref))


def test_forged_scalar_prediction_is_recomputed_not_trusted():
    bundle=synthetic_study(); bundle['predictions'][0]['endpoints']['primary']['value']=.2
    with pytest.raises(ValueError,match='PREDICTION_RECOMPUTATION'): assess(bundle)


def test_observer_cannot_judge_any_case_even_a_different_group():
    bundle=synthetic_study(); bundle['references'][1]['judgments'][0]['reviewer_id']='synthetic-observer'; repin(bundle,1)
    with pytest.raises(ValueError,match='AUTHOR_LEAKAGE'): assess(bundle)


def test_unknown_or_disagreed_reference_stays_in_group_denominator():
    bundle=synthetic_study(); ref=bundle['references'][1]
    for judge in ref['judgments']:
        judge['scores']['primary']=None; judge['statuses']['primary']='unknown'
    repin(bundle,1); result=assess(bundle)
    summary=result['folds']['assessment']['primary']
    assert summary['independent_groups']==2 and summary['covered_groups']==1 and summary['successful_groups']==1
    assert result['numerical_criteria_met'] is False


def test_expected_camera_abstention_is_success_but_cannot_inflate_coverage():
    bundle=synthetic_study(); bundle['observations'][1]['camera']=None
    bundle['predictions'][1]=g.evaluate(bundle['observations'][1])
    for judge in bundle['references'][1]['judgments']:
        judge['scores']['primary']=None; judge['statuses']['primary']='abstained'
    repin(bundle,1); result=assess(bundle)
    assert result['folds']['assessment']['primary']['covered_groups']==1
    assert result['folds']['assessment']['primary']['successful_groups']==2


def test_variants_and_judges_do_not_increase_independent_groups():
    bundle=synthetic_study(); index=2
    value=deepcopy(bundle['observations'][index]); value['binding']['artifact_sha256']='f'*64
    case=deepcopy(bundle['plan']['cases'][index]); case['id']+='-variant'
    reference=deepcopy(bundle['references'][index]); reference['case_id']=case['id']; reference['binding_sha256']=g.digest(value['binding'])
    case.update(artifact_sha256='f'*64,binding_sha256=g.digest(value['binding']),
        observation_packet_sha256=g.digest(value),reference_packet_sha256=g.digest(reference))
    bundle['plan']['cases'].append(case); bundle['observations'].append(value)
    bundle['predictions'].append(g.evaluate(value)); bundle['references'].append(reference)
    assert assess(bundle)['folds']['assessment']['primary']['independent_groups']==2


def test_reference_spread_and_duplicate_artifact_and_split_leakage_rejected():
    bundle=synthetic_study(); bundle['references'][1]['judgments'][0]['scores']['primary']=0.; repin(bundle,1)
    assert assess(bundle)['folds']['assessment']['primary']['covered_groups']==1
    bundle=synthetic_study(); bundle['plan']['assessment_groups'].append(bundle['plan']['calibration_groups'][0]); bundle['plan']['assessment_groups'].sort()
    with pytest.raises(ValueError,match='GROUP_LEAKAGE'): assess(bundle)
    bundle=synthetic_study(); bundle['plan']['cases'][1]['artifact_sha256']=bundle['plan']['cases'][0]['artifact_sha256']
    with pytest.raises(ValueError,match='FROZEN_CASE'): assess(bundle)


def test_wilson_uses_actual_independent_scene_count():
    assert study.wilson(0,0) is None
    assert study.wilson(1,1)[0] < .21
    assert study.wilson(50,50)[0] > .92
    with pytest.raises(ValueError): study.wilson(True,1)


def test_control_tags_on_benign_clips_cannot_meet_prescribed_polarity_or_features():
    bundle=synthetic_study(30,80,controls=True)
    for i,case in enumerate(bundle['plan']['cases']):
        if case['control']=='ordinary_generated_video':continue
        old=bundle['observations'][i];benign=with_camera(packet())
        benign['binding']=deepcopy(old['binding']);bundle['observations'][i]=benign
        bundle['predictions'][i]=g.evaluate(benign)
        for judge in bundle['references'][i]['judgments']:
            judge['scores']=dict.fromkeys(study.ENDPOINTS,1.);judge['statuses']=dict.fromkeys(study.ENDPOINTS,'scored')
        repin(bundle,i)
    result=assess(bundle)
    assert result['numerical_criteria_met'] is False
    assert result['failed_controls']['wrong_object'] and result['failed_controls']['exact_freeze']
    assert result['failed_controls']['camera_object_confound']


def test_impossible_layout_is_detected_before_source_reservation_and_keeps_abstentions():
    small=synthetic_study(30,50,controls=True)
    bound=study.layout_feasibility(small['plan']['calibration_groups'],small['plan']['assessment_groups'],small['plan']['cases'])
    assert bound['endpoints']['primary']['maximum_covered_groups']==44
    assert bound['feasible'] is False
    larger=synthetic_study(30,80,controls=True)
    assert study.layout_feasibility(larger['plan']['calibration_groups'],larger['plan']['assessment_groups'],larger['plan']['cases'])['feasible'] is True
