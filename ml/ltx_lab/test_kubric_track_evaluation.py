"""Prospective synthetic controls only: no corpus, native model or GPU."""
import math
import cv2,numpy as np,pytest
from . import kubric_track_evaluation as candidate
from . import kubric_command_evaluation as old
from .test_kubric_command_evaluation import K,SIZE,point_control,textured_frame


def rotation_frames(axis=1,degrees=3.,count=17,*,returning=False,weak=False):
 rng=np.random.default_rng(20261220)
 frame=(cv2.GaussianBlur(rng.integers(120,137,(384,512),np.uint8),(3,3),.6)
        if weak else textured_frame())
 images=[]
 for i in range(count):
  phase=math.sin(2*math.pi*i/(count-1))if returning else i/(count-1)
  vector=np.zeros(3);vector[axis]=math.radians(degrees*phase)
  r=cv2.Rodrigues(vector)[0]
  images.append(cv2.warpPerspective(frame,K@r.T@np.linalg.inv(K),SIZE))
 return images


@pytest.mark.parametrize('axis,degrees',[(0,3),(0,-3),(1,3),(1,-3),(2,3),(2,-3)])
def test_actual_multiframe_rotation_sign_and_precision(axis,degrees):
 frames=rotation_frames(axis,degrees)
 result=candidate.recover_sequence(frames,K)
 assert result['status']=='recovered',result
 vector=np.zeros(3);vector[axis]=math.radians(degrees)
 assert old.rotation_angle(np.asarray(result['relative_rotation'])@cv2.Rodrigues(vector)[0])<.7
 assert not result['camera_command_qualified']and not result['background_assignment_verified']


@pytest.mark.parametrize('center',[[.3,0,0],[-.3,0,0],[0,.3,0],[0,-.3,0],[0,0,.4],[0,0,-.4]])
def test_analytic_translation_retains_existing_direction_gates(center):
 a,b,k,_=point_control(center=center)
 result=candidate.estimate_matches(a,b,K,k,SIZE)
 assert result['status']=='recovered',result
 assert old.direction_angle(result['camera_displacement_direction_in_initial_frame'],center)<.3


@pytest.mark.parametrize('focal',[1.1,.9])
def test_known_focal_and_unknownK_remain_separate(focal):
 a,b,k,_=point_control(focal=focal)
 known=candidate.estimate_matches(a,b,K,k,SIZE)
 assert known['status']=='recovered'and known['conditional_command']['class'].startswith('declared_focal')
 unknown=candidate.estimate_matches(a,b,K,k,SIZE,intrinsics_known=False)
 assert unknown['status']=='ambiguous'and unknown['relative_rotation']is None and unknown['conditional_command']is None


def test_weak_contrast_adds_closed_tracks_without_relaxing_geometry():
 frames=rotation_frames(weak=True)
 a,b,diagnostics=candidate.matches(frames)
 assert diagnostics['sources']['cycle_lk']>=48,diagnostics
 assert diagnostics['temporal']['maximum_accepted_global_closure_pixels']<=.75
 result=candidate.recover_sequence(frames,K)
 assert result['status']=='recovered',result
 expected=cv2.Rodrigues(np.array([0.,math.radians(3),0.]))[0]
 assert old.rotation_angle(np.asarray(result['relative_rotation'])@expected)<.7


@pytest.mark.parametrize('count',[17,49])
def test_return_between_three_anchors_cannot_become_stationary(count):
 frames=rotation_frames(count=count,returning=True)
 result=candidate.recover_sequence(frames,K)
 assert result['status']=='ambiguous'and result['reason']=='returning_or_foreground_path'
 assert result['conditional_command']is None and result['metric_trajectory']is None


def test_reverse_cycle_drift_is_rejected(monkeypatch):
 frames=rotation_frames();initial=np.asarray([[50+x*40,40+y*35]for y in range(9)for x in range(10)],float)
 monkeypatch.setattr(candidate.geometry,'_corners',lambda _:initial[:,None].astype(np.float32))
 calls=[0]
 def propagated(images,points):
  calls[0]+=1
  result=np.asarray(points).reshape(-1,2)+([2,0]if calls[0]==1 else[0,3])
  return result,np.ones(len(result),bool),{}
 monkeypatch.setattr(candidate,'_propagate',propagated)
 a,b,diagnostics=candidate.temporal_matches(frames)
 assert len(a)==len(b)==0 and diagnostics['cycle_closed_tracks']==0


@pytest.mark.parametrize('frames',[[np.zeros((384,512),np.uint8)]*17,[np.zeros((8,8),np.uint8)]*17,
 [np.zeros((64,64),np.float32)]*17,[np.zeros((64,64,3),np.uint8)]*17,
 [np.zeros((64,64),np.uint8)]*2])
def test_featureless_or_invalid_input_fails_closed(frames):
 result=candidate.recover_sequence(frames,K)
 assert result['status']=='unrecoverable'and result['conditional_command']is None


def test_foreground_and_world_identity_are_never_inferred():
 frames=rotation_frames()
 # A rigid foreground filling the image and a moving optical camera can give
 # these identical pixels. Recovery receives no hidden scene label to tell them apart.
 first=candidate.recover_sequence(frames,K);second=candidate.recover_sequence([f.copy()for f in frames],K)
 assert first['relative_rotation']==second['relative_rotation']
 assert first['world_orbit']is None and first['metric_trajectory']is None
 assert first['background_assignment_verified']is False and first['camera_command_qualified']is False


def test_preserves_all_v3_geometric_gates_and_omits_truth_inputs():
 import inspect
 assert candidate.POLICY['geometry_policy_digest']==old.policy_digest()
 assert candidate.POLICY['translation_aggregation']=='none;endpoint-unit-direction-only'
 assert set(inspect.signature(candidate.recover_sequence).parameters)=={'frames','intrinsics','intrinsics_known','seed'}


def test_merge_preserves_every_existing_SIFT_match():
 frames=rotation_frames();a,b,_=old._matches(frames[0],frames[-1])
 c,d,detail=candidate.matches(frames)
 assert detail['sources']['sift']==len(a)
 assert np.array_equal(c[:len(a)],a)and np.array_equal(d[:len(a)],b)


def test_noncommuting_rotation_control():
 frame=textured_frame(20261220);frames=[]
 for t in np.linspace(0,1,17):
  r=cv2.Rodrigues(np.array([.035*t,0.,0.]))[0]@cv2.Rodrigues(np.array([0.,.05*t,0.]))[0]@cv2.Rodrigues(np.array([0.,0.,.02*t]))[0]
  frames.append(cv2.warpPerspective(frame,K@r.T@np.linalg.inv(K),SIZE))
 result=candidate.recover_sequence(frames,K)
 assert result['status']=='recovered',result
 assert old.rotation_angle(np.asarray(result['relative_rotation'])@r)<.7


@pytest.mark.parametrize('center',[[.3,0,0],[0,0,-.4]])
def test_compound_focal_translation_controls(center):
 a,b,k,_=point_control(center=center,focal=1.1)
 result=candidate.estimate_matches(a,b,K,k,SIZE)
 assert result['status']=='recovered'and result['conditional_command']['class']=='compound_focal_and_camera'
 assert old.direction_angle(result['camera_displacement_direction_in_initial_frame'],center)<.3


def test_central_moving_foreground_does_not_establish_background():
 frame=textured_frame();frames=[]
 for i in range(17):
  image=frame.copy();shift=i//2
  image[120:264,180+shift:324+shift]=frame[120:264,180:324]
  frames.append(image)
 result=candidate.recover_sequence(frames,K)
 assert result['background_assignment_verified']is False and result['camera_command_qualified']is False
 assert result.get('conditional_command')in(None,{'class':'stationary_bearings'})


@pytest.mark.parametrize('value',[None,True,np.array(0),[],[None]*17])
def test_nonsequence_inputs_are_bounded(value):
 assert candidate.recover_sequence(value,K)['status']=='unrecoverable'


@pytest.mark.parametrize('distance',[.3,-.3])
def test_procedural_nonplanar_translation_tracks_have_correct_direction(distance):
 texture=textured_frame(20261220);frames=[]
 layers=[]
 for row in range(2):
  for column in range(2):
   mask=np.zeros_like(texture);mask[row*192:(row+1)*192,column*256:(column+1)*256]=255
   layers.append((5+3*(row*2+column),mask))
 for t in np.linspace(0,1,17):
  image=np.zeros_like(texture)
  for depth,mask in layers[::-1]:
   transform=np.array([[1.,0.,-320*distance*t/depth],[0.,1.,0.]])
   moved=cv2.warpAffine(texture,transform,SIZE);visible=cv2.warpAffine(mask,transform,SIZE)>254
   image[visible]=moved[visible]
  frames.append(image)
 result=candidate.recover_sequence(frames,K)
 assert result['status']=='recovered',result
 assert old.direction_angle(result['camera_displacement_direction_in_initial_frame'],[distance,0,0])<10.


def test_report_flags_cannot_turn_diagnostic_into_primary_qualification():
 import hashlib
 from pathlib import Path
 rows=[{'sample_id':f'scn{scene:05d}-cam{cam:02d}','group_id':f'scn{scene:05d}',
  'frame_count':frames,'intrinsics_condition':condition}
  for scene in range(15)for cam in range(16)for frames in[17,49]for condition in['known_intrinsics','assumed_intrinsics']]
 report={'schema_version':'kubric-camera-track-evaluation-v4','status':'completed',
  'method_id':candidate.METHOD,'policy_digest':candidate.policy_digest(),'qualified':True,
  'source_sha256':{'ml/ltx_lab/kubric_track_evaluation.py':hashlib.sha256(Path(candidate.__file__).read_bytes()).hexdigest()},
  'validation':{'records':rows,'cluster_unit':'scene','exposed_development_only':True}}
 actual=candidate.qualification_for_registration(report)
 assert actual['qualified']is False and actual['primary_coverage']==0
 assert 'world_orbit_subject_anchor_support'in actual['blockers']


@pytest.mark.parametrize('bad',[True,1.,None])
def test_driver_rejects_changed_or_boolean_preregistered_numeric_policy(bad):
 from tools import ltx_camera_v4 as driver
 matching={key:candidate.POLICY[key]for key in['corners_per_cell','corner_quality','corner_minimum_distance',
  'lk_window','lk_levels','lk_iterations','lk_epsilon','lk_minimum_eigenvalue','maximum_lk_error',
  'maximum_step_forward_backward_pixels','maximum_global_roundtrip_pixels','merge_duplicate_pixels']}
 matching.update(initial_grid=[3,3],geometry='all v3 support/parallax/foreground/disagreement gates unchanged',
  merge_order='existing balanced mutual SIFT first; add surviving cycle-closed LK only in remaining per-cell capacity')
 benchmark={'windows':[17,49],'observations':960,'workers':2,'maximum_wall_seconds':2400,
  'maximum_snapshot_bytes':4*1024**3,'intrinsics_conditions':['known_intrinsics','assumed_intrinsics'],
  'axis_hypotheses':['published_c2w','blender_to_optical_hypothesis'],'rotation_limit_degrees':5.,
  'all_failures_in_denominator':True,'cluster_unit':'scene','fresh_independent_qualification':False,
  'no_hypothesis_selection':True,'engineering_goal':{'accepted_rotation_precision_minimum':.95,
   'published_knownK_all_window_rotation_success_gain_minimum':.05}}
 p={'matching_policy':matching,'benchmark':benchmark};driver.validate_preregistration(p)
 p['matching_policy']['corners_per_cell']=bad
 with pytest.raises(ValueError,match='PREREGISTERED_POLICY'):driver.validate_preregistration(p)


def test_driver_denominator_includes_failures_and_keeps_axis_hypotheses_separate():
 from tools import ltx_camera_v4 as driver
 rows=[]
 for group in['scn00001','scn00002']:
  for known in['known_intrinsics','assumed_intrinsics']:
   for good in[False,True]:
    rows.append({'group_id':group,'intrinsics_condition':known,'assessment':{
     axis:{method:{'accepted_estimate':good,'rotation_within_5_degrees':good and axis=='published_c2w'}
      for method in['v3','v4']}for axis in['published_c2w','blender_to_optical_hypothesis']}})
 table=driver.aggregate(rows,{'exposed_development':['scn00001'],'exposed_regression':['scn00002']})
 known=table['all_exposed:known_intrinsics']
 assert known['published_c2w']['v4']['observations']==4
 assert known['published_c2w']['v4']['all_window_rotation_success']==.5
 assert known['published_c2w']['v4']['accepted_rotation_precision']==1.
 assert known['blender_to_optical_hypothesis']['v4']['rotation_within_5_degrees']==0


def test_private_metadata_fifo_rejected_without_blocking(tmp_path):
 import os
 from tools import ltx_camera_v4 as driver
 path=tmp_path/'fifo';os.mkfifo(path,0o600)
 with pytest.raises(ValueError,match='PRIVATE_FILE'):driver.read(path)
