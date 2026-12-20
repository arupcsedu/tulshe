"""Request-side validation uses no generated pixels, observations or approvals."""
from copy import deepcopy
import hashlib
import pytest

from . import perceived_camera as p,grounded_scoring as g


def plan():
    prompt='Original synthetic character crosses a plaza while the camera pans left.'
    return {'schema_version':p.SCHEMA+'-prompt-plan','prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest(),
        'camera_plan':[{'id':'phase1','start':0,'stop':120,'effects':['apparent_pan_left'],
            'reference_frame':'viewer_upright','subject_id':None}],
        'content_constraints':[{'id':'hero','kind':'exists','subject':'id:hero','target':None,
            'value':None,'start':0,'stop':120}]}


def test_valid_request_plan_does_not_construct_or_read_any_observation_or_source(monkeypatch):
    value=plan();original=deepcopy(value)
    monkeypatch.setattr(g,'validate_packet',lambda *_:pytest.fail('Observation validator used before native work'))
    monkeypatch.setattr(p,'source_pins',lambda:pytest.fail('Filesystem/source reads are unnecessary'))
    assert p.validate_request_plan(value,120,24)==original
    assert value==original


@pytest.mark.parametrize('frames,rate',[(True,24),(120,True),(2,24),(241,24),(120,0),(120,121)])
def test_request_native_geometry_has_finite_exact_integer_domain(frames,rate):
    with pytest.raises(ValueError,match='REQUEST_NATIVE_GEOMETRY'):p.validate_request_plan(plan(),frames,rate)


@pytest.mark.parametrize('mutation',[
    lambda d:d['camera_plan'].__setitem__(0,None),
    lambda d:d.update(camera_plan=[]),
    lambda d:d['camera_plan'][0].update(start=1),
    lambda d:d['camera_plan'][0].update(stop=119),
    lambda d:d['camera_plan'][0].update(start=False),
    lambda d:d['camera_plan'][0].update(effects=['physical_world_orbit_unsupported']),
    lambda d:d['camera_plan'][0].update(effects=['apparent_pan_left','apparent_pan_right']),
    lambda d:d['camera_plan'][0].update(effects=['apparent_pan_left','fixed_view']),
    lambda d:d['camera_plan'][0].update(reference_frame='world_z_up'),
    lambda d:d['camera_plan'][0].update(effects=['apparent_subject_arc_clockwise'],reference_frame='subject_relative'),
    lambda d:d.update(subject_map_sha256='unavailable-before-generation'),
    lambda d:d.update(prompt_sha256=None),
])
def test_unmatchable_unsupported_or_output_derived_plan_rejected_before_work(mutation):
    value=plan();mutation(value)
    with pytest.raises(ValueError):p.validate_request_plan(value,120,24)


@pytest.mark.parametrize('mutation',[
    lambda c:c.update(subject='hero'),
    lambda c:c.update(kind='freeform_model_judgment'),
    lambda c:c.update(start=-1),
    lambda c:c.update(stop=121),
    lambda c:c.update(value='undeclared'),
    lambda c:c.update(kind='count',subject='class:human',value=True),
    lambda c:c.update(kind='left_of',target='hero'),
    lambda c:c.update(kind='before',subject='missing-action',target='missing-other-action'),
])
def test_request_atoms_use_the_same_typed_actor_time_and_order_rules_as_actual_scoring(mutation):
    value=plan();mutation(value['content_constraints'][0])
    with pytest.raises(ValueError):p.validate_request_plan(value,120,24)


def test_request_partitions_can_express_multiple_original_ordered_phases():
    value=plan();first=value['camera_plan'][0];first['stop']=60
    value['camera_plan'].append({**deepcopy(first),'id':'phase2','start':60,'stop':120,
        'effects':['apparent_tilt_up']})
    assert p.validate_request_plan(value,120,24)==value
    value['camera_plan'][1]['id']='phase1'
    with pytest.raises(ValueError,match='DUPLICATE_PHASE'):p.validate_request_plan(value,120,24)


def test_shared_atom_validator_validates_order_bindings_without_synthetic_frames():
    a={'id':'a','kind':'action','subject':'id:hero','target':None,'value':'wave','start':0,'stop':60}
    b={'id':'b','kind':'action','subject':'id:hero','target':None,'value':'jump','start':60,'stop':120}
    before={'id':'order','kind':'before','subject':'a','target':'b','value':None,'start':0,'stop':120}
    assert g.validate_constraints([a,b,before],120)==[a,b,before]
    b['kind']='exists';b['value']=None
    with pytest.raises(ValueError,match='ORDER_ACTION_BINDING'):g.validate_constraints([a,b,before],120)
