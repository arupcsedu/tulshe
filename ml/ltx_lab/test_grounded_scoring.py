"""Original in-memory synthetic geometry/annotations only. No media or GPU."""
from copy import deepcopy
import hashlib

import numpy as np
import pytest

from . import grounded_scoring as g


def packet(frames=5):
    times = [i/24 for i in range(frames)]
    value = {'schema_version':g.SCHEMA,'binding':{key:'a'*64 for key in
        ['artifact_sha256','prompt_sha256','settings_sha256','dataset_sha256','decode_receipt_sha256','pts_sha256']},
        'geometry':{'width':640,'height':480,'frames':frames},
        'frame_hashes':[hashlib.sha256(f'synthetic-frame-{i}'.encode()).hexdigest() for i in range(frames)],
        'timestamps':times,'provenance':{'observer_ids':['synthetic-observer'],'role':'measurement_observer',
            **{k:'b'*64 for k in ['scene_reference_sha256','background_reference_sha256','prompt_plan_sha256','observation_source_sha256']}},
        'camera':None,'frames':[],'constraints':[constraint('exists','hero')],
        'requires_motion':True,'defects':[]}
    value['binding'].update(campaign_id='synthetic-campaign',experiment_id='synthetic-experiment',
        job_id='synthetic-job',sample_id='synthetic-sample',group_id='synthetic-group',seed=42,
        variant='candidate',pts_sha256=g.digest(times))
    value['constraints'][0]['stop']=frames
    for index in range(frames):
        value['frames'].append({'index':index,'observed':True,'objects':[obj('hero','human',['red'],['walk'])]})
    return value


def obj(ident,kind,attributes=None,actions=None,box=None):
    return {'id':ident,'kind':kind,'attributes':attributes or [],'actions':actions or [],
            'box':box or [.1,.1,.4,.7]}


def constraint(kind,subject,value=None,target=None,ident='constraint',start=0,stop=5):
    if kind!='before':
        subject=('class:' if kind=='count' else 'id:')+subject if ':' not in subject else subject
        if target is not None: target='id:'+target if ':' not in target else target
    return {'id':ident,'kind':kind,'subject':subject,'target':target,'value':value,'start':start,'stop':stop}


def projection(world,center,focal=500):
    center=np.asarray(center,float); forward=-center/np.linalg.norm(center)
    right=np.cross(forward,[0,0,1]);right/=np.linalg.norm(right)
    down=np.cross(forward,right);rotation=np.array([right,down,forward])
    camera=(world-center)@rotation.T;k=np.array([[focal,0,320],[0,focal,240],[0,0,1.]])
    q=camera@k.T
    return q[:,:2]/q[:,2:],k,rotation


def camera_fixture(centers=None,focals=None):
    generator=np.random.default_rng(937)
    world=generator.uniform(-1.6,1.6,(80,3))
    centers=centers or [[0,-6,2],[0,-6,2],[0,-6,2]]
    pixels=[projection(world,c,f)[0] for c,f in zip(centers,focals or [500]*len(centers))]
    fit=[i for i in range(80) if i%3]
    return world,pixels,fit


def with_camera(value=None,centers=None,focals=None,commands=None):
    value=value or packet();world,pixels,fit=camera_fixture(centers,focals)
    if len(pixels)==3:
        centers = centers or [[0,-6,2]]*3
        centers = [centers[0],np.mean(centers[:2],axis=0).tolist(),centers[1],np.mean(centers[1:],axis=0).tolist(),centers[2]]
        focals = focals or [500]*3
        focals = [focals[0],sum(focals[:2])/2,focals[1],sum(focals[1:])/2,focals[2]]
        world,pixels,fit=camera_fixture(centers,focals)
    value['camera']={'world_points':world.tolist(),'pixel_points':[p.tolist() for p in pixels],
        'fit_indices':fit,'frame_indices':list(range(value['geometry']['frames'])),'subject_anchor':[0,0,0],
        'requested_commands':commands or ['static'],'same_scene_reference_sha256':'b'*64,
        'static_anchor_reference_sha256':'b'*64}
    return value


def test_unknown_intrinsics_recovered_from_independent_nonplanar_anchors():
    world,pixels,fit=camera_fixture()
    result=g.recover_camera(world,pixels[0],fit,[640,480])
    assert result['status']=='recovered_annotation_assisted'
    assert np.asarray(result['world_camera_center'])==pytest.approx([0,-6,2],abs=1e-8)
    assert np.asarray(result['intrinsics'])==pytest.approx(projection(world,[0,-6,2])[1],abs=1e-7)
    assert result['raw']['holdout_anchors']==27 and result['qualified']is False


@pytest.mark.parametrize('centers,focals,command',[
    ([[0,-6,2],[.5,-5.98,2],[1,-5.92,2]],None,'orbit_counterclockwise'),
    ([[0,-6,2],[-.5,-5.98,2],[-1,-5.92,2]],None,'orbit_clockwise'),
    ([[0,-6,2],[0,-5.7,1.9],[0,-5.4,1.8]],None,'radial_in'),
    ([[0,-6,2],[0,-6.3,2.1],[0,-6.6,2.2]],None,'radial_out'),
    ([[0,-6,2],[0,-6,2.2],[0,-6,2.4]],None,'elevate_up'),
    ([[0,-6,2],[0,-6,1.8],[0,-6,1.6]],None,'elevate_down'),
    (None,[500,525,550],'focal_increase'),(None,[500,475,450],'focal_decrease'),
    (None,None,'static')])
def test_camera_direction_and_focal_commands(centers,focals,command):
    p=with_camera(centers=centers,focals=focals,commands=[command])
    r=g.camera_score(p);assert r['value']==1,r
    assert r['qualified']is False


def test_camera_wrong_direction_is_measured_failure_not_an_abstention():
    p=with_camera(centers=[[0,-6,2],[.5,-5.98,2],[1,-5.92,2]],commands=['orbit_clockwise'])
    assert g.camera_score(p)['value']==0


def test_returning_camera_path_cannot_claim_static():
    p=with_camera(centers=[[0,-6,2],[.8,-6,2],[0,-6,2]])
    assert g.camera_score(p)['value']==0


def test_returning_focal_or_principal_point_path_cannot_claim_static():
    p=with_camera(focals=[500,650,500],commands=['static'])
    assert g.camera_score(p)['value']==0
    p=with_camera(commands=['static'])
    for xy in p['camera']['pixel_points'][2]:xy[0]+=30
    assert g.camera_score(p)['value']==0


def test_actor_id_never_aliases_another_objects_class_label():
    p=packet();p['constraints']=[constraint('attribute','hero','red'),constraint('action','hero','walk',ident='action')]
    for frame in p['frames']:frame['objects']=[obj('villain','hero',['red'],['walk'])]
    assert g.prompt_score(p)['value']==0
    p['constraints'][0]['subject']='hero'
    with pytest.raises(ValueError,match='TYPED_SUBJECT_SELECTOR'):g.prompt_score(p)


def test_near_polar_tiny_translation_cannot_claim_observable_camera_orbit():
    p=with_camera(commands=['orbit_counterclockwise']);world=np.asarray(p['camera']['world_points'])
    points=[];rotation=np.diag([1.,-1.,-1.]);k=np.array([[500.,0,320],[0,500,240],[0,0,1.]])
    for angle in np.linspace(0,np.pi/2,5):
        center=np.array([1e-5*np.cos(angle),1e-5*np.sin(angle),6.])
        projected=(world-center)@rotation.T@k.T
        points.append((projected[:,:2]/projected[:,2:]).tolist())
    p['camera']['pixel_points']=points
    result=g.camera_score(p)
    assert result['value'] is None and result['reason']=='near_axis_orbit_azimuth_not_observable'


@pytest.mark.parametrize('commands',[['static','orbit_counterclockwise'],['radial_in','radial_out'],
    ['orbit_clockwise','orbit_counterclockwise'],['focal_increase','focal_decrease']])
def test_contradictory_camera_commands_are_rejected(commands):
    with pytest.raises(ValueError,match='CONTRADICTORY_CAMERA_COMMANDS'):g.camera_score(with_camera(commands=commands))


def test_planar_anchor_fit_cannot_supply_unknown_K():
    world,pixels,fit=camera_fixture();world[:,2]=0
    pixels=projection(world,[0,-6,2])[0]
    assert g.recover_camera(world,pixels,fit,[640,480])['reason']=='coplanar_or_degenerate_world_anchors'


def test_independent_holdout_rejects_changed_generated_scene_correspondence():
    world,pixels,fit=camera_fixture();changed=pixels[0].copy();changed[0]+=[20,-20]
    r=g.recover_camera(world,changed,fit,[640,480])
    assert r['value']is None and r['reason']=='fit_or_heldout_anchor_reprojection_failed'


def test_foreground_points_as_static_world_cannot_pass_geometric_consistency():
    world,pixels,fit=camera_fixture();changed=pixels[0].copy();changed[::4]+=[35,0]
    assert g.recover_camera(world,changed,fit,[640,480])['value']is None


def test_missing_correspondences_abstain_and_different_reference_is_rejected():
    p=packet();assert g.camera_score(p)['value']is None
    p=with_camera();p['camera']['same_scene_reference_sha256']='c'*64
    with pytest.raises(ValueError,match='CAMERA_REFERENCE_BINDING'):g.camera_score(p)


@pytest.mark.parametrize('change',[{'artifact_sha256':'not-a-hash'},{'seed':True},{'variant':'best'},{'group_id':'../scene'}])
def test_identity_tampering_rejected(change):
    p=packet();p['binding'].update(change)
    with pytest.raises(ValueError):g.validate_packet(p)


def test_prompt_counts_attributes_actions_and_relations_are_actor_bound():
    p=packet();p['constraints']=[constraint('count','human',2,ident='count'),
        constraint('attribute','hero','red',ident='color'),constraint('action','hero','walk',ident='action'),
        constraint('left_of','hero',target='villain',ident='relation')]
    for f in p['frames']:f['objects'].append(obj('villain','human',['blue'],['sit'],[.6,.1,.9,.7]))
    assert g.prompt_score(p)['value']==1
    for f in p['frames']:
        f['objects'][0]['attributes']=['blue'];f['objects'][1]['attributes']=['red']
        f['objects'][0]['actions']=['sit'];f['objects'][1]['actions']=['walk']
    assert g.prompt_score(p)['value']==.5


def test_relation_cannot_succeed_with_a_single_self_related_object():
    p=packet();p['constraints']=[constraint('left_of','human',target='hero')]
    assert g.prompt_score(p)['value']==0


def ordered_packet(reverse=False):
    p=packet();p['constraints']=[constraint('action','hero','charge',ident='charge',stop=2),
        constraint('action','hero','fire',ident='fire',start=3),
        constraint('before','charge',target='fire',ident='order')]
    for f in p['frames']:
        f['objects'][0]['actions']=(['fire'] if reverse else ['charge'])if f['index']<2 else (['charge']if reverse else ['fire'])if f['index']>=3 else []
    return p


def test_event_order_respects_actor_and_time_binding():
    assert g.prompt_score(ordered_packet())['value']==1
    assert g.prompt_score(ordered_packet(True))['value']==0
    p=ordered_packet();p['constraints'][-1]['subject']='unbound-action'
    with pytest.raises(ValueError,match='ORDER_ACTION_BINDING'):g.prompt_score(p)


def test_missing_annotations_are_unknown_not_silent_zero():
    p=packet();p['frames'][2].update(observed=False,objects=[])
    assert g.prompt_score(p)['value']is None and g.temporal_score(p)['value']is None


def test_temporal_localized_defects_use_union_and_frame_duration():
    p=packet();p['defects']=[{'kind':'identity_change','severity':'major','start':0,'stop':2,'evidence_sha256':'c'*64},
        {'kind':'texture_flicker','severity':'severe','start':1,'stop':3,'evidence_sha256':'d'*64}]
    r=g.temporal_score(p);assert r['value']==pytest.approx(.5)
    assert r['raw']['annotated_defect_frames']==3


def test_exact_freeze_is_not_rewarded_for_motion_but_static_is_legitimate():
    p=packet();p['frame_hashes']=['a'*64]*5
    assert g.temporal_score(p)['value']==0
    p['requires_motion']=False;assert g.temporal_score(p)['value']==1


def test_illumination_or_camera_changes_are_not_implicitly_temporal_defects():
    p=packet();assert g.temporal_score(p)['value']==1
    p['defects']=[{'kind':'unprompted_illumination','severity':'major','start':0,'stop':5,'evidence_sha256':'c'*64}]
    assert g.temporal_score(p)['value']==.5


def test_real_computation_does_not_claim_authenticity_or_activate_registry():
    r=g.evaluate(with_camera())
    assert all(x['value']==1 for x in r['endpoints'].values())
    assert r['canonical_input_authentication_performed']is False
    assert r['scientific_units_emitted']is r['production_registry_activated']is False
    assert r['quality_qualified']is r['release_qualified']is False
