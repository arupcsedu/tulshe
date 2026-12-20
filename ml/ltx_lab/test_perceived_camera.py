"""Original synthetic annotations only: no actual humans, media or qualification."""
from copy import deepcopy
import pytest

from . import perceived_camera as m


def segment(effect='apparent_pan_left',start=0,stop=6):
    evidence=('stable_background' if effect=='fixed_view' else
        'background_rotation' if 'roll_' in effect else
        'differential_parallax' if effect.startswith(('apparent_lateral_','apparent_vertical_'))
            or effect in {'apparent_approach','apparent_retreat'} else
        'uniform_scale' if effect.startswith('uniform_scale_') else
        'subject_view_change' if effect.startswith('apparent_subject_arc_') else 'background_motion')
    arc=effect.startswith('apparent_subject_arc_')
    return {'start':start,'stop':stop,'status':'observed','effects':[effect],
        'reference_frame':'subject_relative' if arc else 'viewer_upright',
        'subject_id':'opaque-subject-1' if arc else None,'visibility':'clear','issues':[],
        'evidence':sorted([evidence,'background_parallax'] if arc else [evidence])}


def phase(effect='apparent_pan_left',start=0,stop=6,ident='phase1'):
    s=segment(effect,start,stop)
    return {k:s[k] for k in ['start','stop','effects','reference_frame','subject_id']}|{'id':ident}


def seal(p):
    for c in p['camera_codings']:
        c['original_observation_sha256']=m.digest(m.original_coding(c))
    return p


def packet():
    times=[i/24 for i in range(6)]
    content={'schema_version':m.content.SCHEMA,'binding':{k:'a'*64 for k in
        ['artifact_sha256','prompt_sha256','settings_sha256','dataset_sha256','decode_receipt_sha256','pts_sha256']},
        'geometry':{'width':640,'height':480,'frames':6},
        'frame_hashes':[m.digest(['original-synthetic-frame',i]) for i in range(6)],
        'timestamps':times,'provenance':{'observer_ids':['synthetic-content-observer'],
            'role':'measurement_observer',**{k:'b'*64 for k in ['scene_reference_sha256',
                'background_reference_sha256','prompt_plan_sha256','observation_source_sha256']}},
        'camera':None,'frames':[{'index':i,'observed':True,'objects':[{'id':'hero','kind':'human',
            'attributes':['red'],'actions':['walk'],'box':[.1,.1,.4,.7]}]} for i in range(6)],
        'constraints':[{'id':'exists','kind':'exists','subject':'id:hero','target':None,
            'value':None,'start':0,'stop':6}],'requires_motion':True,'defects':[]}
    content['binding'].update(campaign_id='synthetic-campaign',experiment_id='synthetic-experiment',
        job_id='synthetic-job',sample_id='synthetic-sample',group_id='synthetic-group',seed=42,
        variant='candidate',pts_sha256=m.digest(times))
    p={'schema_version':m.SCHEMA,'content_observations':content,'frame_rate':24,
        'subject_map_sha256':'c'*64,'camera_plan':[phase()], 'camera_codings':[]}
    for i in range(2):
        p['camera_codings'].append({'coder_id':f'synthetic-coder-{i}',
            'training_record_sha256':m.digest(['training',i]),'blind_view_sha256':m.digest(['blind',i]),
            'subject_map_sha256':p['subject_map_sha256'],'original_observation_sha256':'d'*64,
            'segments':[segment()]})
    return seal(p)


@pytest.mark.parametrize('effect',sorted(m.EFFECTS))
def test_named_effect_match_is_perceived_not_physical(effect):
    p=packet();p['camera_plan']=[phase(effect)]
    for c in p['camera_codings']:c['segments']=[segment(effect)]
    result=m.evaluate(seal(p))
    assert set(result['endpoints'])==set(m.ENDPOINTS)
    assert result['endpoints']['perceived_camera_adherence']['value']==1
    assert result['physical_camera_compliance_established'] is False
    assert result['quality_qualified'] is result['release_qualified'] is False
    assert 'primary' not in result['endpoints']


@pytest.mark.parametrize('a,b',m.OPPOSITES)
def test_signed_opposite_is_zero_not_positive_or_unknown(a,b):
    p=packet();p['camera_plan']=[phase(a)]
    for c in p['camera_codings']:c['segments']=[segment(b)]
    assert m.camera_score(seal(p))['value']==0


def test_phase_reversal_and_missing_phase_not_reordered_or_retimed():
    p=packet();p['camera_plan']=[phase('apparent_pan_left',0,3,'first'),phase('apparent_tilt_up',3,6,'second')]
    for c in p['camera_codings']:
        c['segments']=[segment('apparent_tilt_up',0,3),segment('apparent_pan_left',3,6)]
    assert m.camera_score(seal(p))['value']==0
    for c in p['camera_codings']:c['segments']=[segment('apparent_pan_left')]
    r=m.camera_score(seal(p));assert r['value']==pytest.approx(.25)
    assert r['raw']['ordered_phase_presence_fraction']==.5


def test_literal_pts_time_weighting_and_nonzero_first_pts():
    p=packet();o=p['content_observations'];o['timestamps']=[123+i/24 for i in range(6)]
    o['binding']['pts_sha256']=m.digest(o['timestamps'])
    for c in p['camera_codings']:c['segments']=[segment('apparent_pan_right',0,1),segment('apparent_pan_left',1,6)]
    r=m.camera_score(seal(p))
    assert r['value']==pytest.approx(5/6)
    assert r['raw']['total_duration_seconds']==pytest.approx(6/24)


@pytest.mark.parametrize('issue',sorted(m.ISSUES))
def test_uncertainty_keeps_all_time_and_every_coder_record(issue):
    p=packet();s=p['camera_codings'][0]['segments'][0]
    s.update(status='ambiguous',effects=[],reference_frame=None,subject_id=None,issues=[issue])
    r=m.camera_score(seal(p))
    assert r['value'] is None and r['status']=='abstained'
    assert r['raw']['uncertain_frames']==list(range(6))
    assert r['raw']['total_frames']==6 and r['raw']['unknown_time_dropped'] is False
    assert r['raw']['retained_codings']==p['camera_codings']
    assert len(r['raw']['original_observation_sha256'])==2


def test_even_one_disagreeing_frame_is_not_averaged_or_dropped():
    p=packet();p['camera_codings'][0]['segments']=[segment('apparent_pan_left',0,5),segment('apparent_pan_right',5,6)]
    r=m.camera_score(seal(p)); assert r['value'] is None
    assert r['raw']['disagreement_frames']==[5]


def test_cut_agreement_is_violation_but_cut_disagreement_abstains():
    p=packet()
    s={'start':0,'stop':6,'status':'cut','effects':[],'reference_frame':None,
        'subject_id':None,'visibility':'clear','issues':[],'evidence':['cut_boundary']}
    p['camera_codings'][0]['segments']=[s]
    assert m.camera_score(seal(p))['value'] is None
    p['camera_codings'][1]['segments']=[deepcopy(s)]
    assert m.camera_score(seal(p))['value']==0


def test_exact_freeze_cannot_look_like_correct_moving_camera():
    p=packet();p['content_observations']['frame_hashes']=['a'*64]*6
    assert m.camera_score(p)['value']==0
    p['camera_plan']=[phase('fixed_view')]
    for c in p['camera_codings']:c['segments']=[segment('fixed_view')]
    assert m.camera_score(seal(p))['value']==1


@pytest.mark.parametrize('mutation,code',[
    (lambda p:p.update(frame_rate=True),'CFR_TIMING'),
    (lambda p:p.update(frame_rate=25),'CFR_TIMING'),
    (lambda p:p['camera_plan'][0].update(start=1),'PLAN_COVERAGE'),
    (lambda p:p['camera_plan'][0].update(stop=5),'PLAN_COVERAGE'),
    (lambda p:p['camera_plan'][0].update(effects=['apparent_pan_left','apparent_pan_right']),'OPPOSING'),
    (lambda p:p['camera_plan'][0].update(effects=['apparent_pan_left','fixed_view']),'STATIC_COMBINATION'),
    (lambda p:p['camera_plan'][0].update(reference_frame='world_z_up'),'REFERENCE_FRAME'),
    (lambda p:p['camera_codings'][0].update(subject_map_sha256='e'*64),'CODER_PROVENANCE'),
    (lambda p:p['camera_codings'][1].update(coder_id='synthetic-coder-0'),'DUPLICATE_CODER'),
    (lambda p:p['camera_codings'][0]['segments'][0].update(stop=5),'CODING_COVERAGE'),
    (lambda p:p['camera_codings'][0]['segments'][0].update(issues=['uncertain']),'OBSERVED_UNCERTAINTY'),
    (lambda p:p['camera_codings'][0]['segments'][0].update(evidence=['subject_only_motion']),'EFFECT_EVIDENCE'),
])
def test_bad_plan_observation_or_custody_claim_rejected(mutation,code):
    p=packet();mutation(p)
    with pytest.raises(ValueError,match=code):m.validate_packet(seal(p))


def test_literal_pts_change_not_silently_resampled_or_rounded():
    p=packet();p['content_observations']['timestamps'][2]+=.01
    p['content_observations']['binding']['pts_sha256']=m.digest(p['content_observations']['timestamps'])
    with pytest.raises(ValueError,match='CFR_TIMING'):m.evaluate(p)


def test_mutated_original_coding_hash_and_unblind_plan_field_rejected():
    p=packet();p['camera_codings'][0]['segments'][0]['effects']=['apparent_pan_right']
    with pytest.raises(ValueError,match='ORIGINAL_CODING_HASH'):m.evaluate(p)
    p=packet();p['camera_codings'][0]['request']='leaked prompt'
    with pytest.raises(ValueError,match='CODER_PROVENANCE'):m.evaluate(seal(p))


def test_blind_original_contains_neither_plan_prompt_nor_other_coders():
    p=packet();original=m.original_coding(p['camera_codings'][0])
    assert set(original)=={'schema_version','coder_id','training_record_sha256',
        'blind_view_sha256','subject_map_sha256','segments'}
    assert 'camera_plan' not in original and 'prompt_sha256' not in original
    before=m.digest(original);p['camera_plan']=[phase('apparent_pan_right')]
    p['camera_codings'][1]['segments']=[segment('apparent_tilt_up')]
    assert m.digest(m.original_coding(p['camera_codings'][0]))==before


def test_prospective_request_plan_does_not_depend_on_uncreated_output_subject_map():
    p=packet();before=m.planned_prompt(p)
    p['subject_map_sha256']='f'*64
    for c in p['camera_codings']:c['subject_map_sha256']='f'*64
    assert m.planned_prompt(seal(p))==before
    assert 'subject_map_sha256'not in before
