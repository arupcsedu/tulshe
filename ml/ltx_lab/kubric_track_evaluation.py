"""Cycle-checked temporal correspondence diagnostic; no primary qualification.

Only pixels and declared K enter recovery. Existing v3 geometric acceptance
gates are unchanged. Neither temporal tracking nor peripheral agreement proves
background identity, a world frame, a subject anchor or unknown intrinsics.
"""
from __future__ import annotations
import hashlib,json
from . import kubric_command_evaluation as v3
from . import kubric_temporal_evaluation as geometry

METHOD='kubric-cycle-lk-sift-optical-diagnostic-v4'
POLICY={'windows':[17,49],'corners_per_cell':24,'corner_quality':.02,'corner_minimum_distance':7,
 'lk_window':21,'lk_levels':3,'lk_iterations':30,'lk_epsilon':.01,'lk_minimum_eigenvalue':.00001,
 'maximum_lk_error':25.,'maximum_step_forward_backward_pixels':.75,
 'maximum_global_roundtrip_pixels':.75,'merge_duplicate_pixels':3.,
 'merge_order':'balanced-mutual-SIFT-first;cycle-LK-in-remaining-cell-capacity',
 'geometry_policy_digest':v3.policy_digest(),'geometry_acceptance':'unchanged-v3-two-region-gates',
 'coordinates':'initial-optical-camera:x-right,y-down,z-forward',
 'translation_aggregation':'none;endpoint-unit-direction-only',
 'unknown_intrinsics':'abstain-camera-command', 'background_identity':'unverified',
 'world_orbit':'unobservable-without-independent-subject/world-anchor','qualified':False}


def policy_digest():
 return hashlib.sha256(json.dumps(POLICY,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def failure(reason,**extra):
 return {**v3.failure(reason,**extra),'method_id':METHOD,'policy_digest':policy_digest()}


def _valid_frames(frames):
 import numpy as np
 try:return (isinstance(frames,(list,tuple,np.ndarray))and 2<=len(frames)<=49
  and isinstance(frames[0],np.ndarray)and frames[0].ndim==2 and frames[0].dtype==np.uint8
  and min(frames[0].shape)>=32 and max(frames[0].shape)<=2048 and frames[0].size<=1048576
  and all(isinstance(f,np.ndarray)and f.shape==frames[0].shape and f.dtype==np.uint8 for f in frames))
 except(TypeError,ValueError):return False


def _propagate(frames,points):
 import cv2,numpy as np
 current=np.asarray(points,np.float32).reshape(-1,1,2).copy();alive=np.ones(len(current),bool)
 movement=[];survivors=[];h,w=frames[0].shape
 options=dict(winSize=(POLICY['lk_window'],)*2,maxLevel=POLICY['lk_levels'],minEigThreshold=POLICY['lk_minimum_eigenvalue'],
  criteria=(cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,POLICY['lk_iterations'],POLICY['lk_epsilon']))
 for first,last in zip(frames,frames[1:]):
  indices=np.flatnonzero(alive)
  if not len(indices):break
  old=current[indices]
  try:
   forward,ok,error=cv2.calcOpticalFlowPyrLK(first,last,old,None,**options)
   if forward is None:alive[:]=False;break
   back,back_ok,back_error=cv2.calcOpticalFlowPyrLK(last,first,forward,None,**options)
   if back is None:alive[:]=False;break
   good=(ok.ravel()==1)&(back_ok.ravel()==1)&np.isfinite(forward).all(axis=(1,2))
   good&=np.isfinite(back).all(axis=(1,2))&(error.ravel()<=POLICY['maximum_lk_error'])&(back_error.ravel()<=POLICY['maximum_lk_error'])
   good&=np.linalg.norm(back.reshape(-1,2)-old.reshape(-1,2),axis=1)<=POLICY['maximum_step_forward_backward_pixels']
   good&=(forward[:,0,0]>=3)&(forward[:,0,0]<w-3)&(forward[:,0,1]>=3)&(forward[:,0,1]<h-3)
   displacement=np.linalg.norm(forward[good].reshape(-1,2)-old[good].reshape(-1,2),axis=1)
   movement.append(float(np.median(displacement))if len(displacement)else None)
   alive[indices[~good]]=False;current[indices[good]]=forward[good];survivors.append(int(alive.sum()))
  except cv2.error:alive[:]=False;break
 return current.reshape(-1,2),alive,{'survivors_per_step':survivors,'median_step_motion_pixels':movement}


def temporal_matches(frames):
 import numpy as np
 geometry._configure_cpu()
 if not _valid_frames(frames):return None,None,{'reason':'invalid_frames'}
 initial=geometry._corners(frames[0]).reshape(-1,2)
 if not len(initial):return None,None,{'reason':'no_corners','initial_corners':0}
 end,alive,forward=_propagate(frames,initial)
 indices=np.flatnonzero(alive)
 if not len(indices):return None,None,{'reason':'no_forward_survivors','initial_corners':len(initial),'forward':forward}
 returned,reverse_alive,reverse=_propagate(list(frames)[::-1],end[indices])
 closure=np.linalg.norm(returned-initial[indices],axis=1)
 good=reverse_alive&(closure<=POLICY['maximum_global_roundtrip_pixels'])
 selected=indices[good]
 return initial[selected].astype(float),end[selected].astype(float),{
  'initial_corners':len(initial),'forward_survivors':len(indices),'cycle_closed_tracks':len(selected),
  'maximum_accepted_global_closure_pixels':float(closure[good].max())if good.any()else None,
  'forward':forward,'reverse':reverse}


def matches(frames):
 import numpy as np
 a,b,sift=v3._matches(frames[0],frames[-1]);ta,tb,tracks=temporal_matches(frames)
 height,width=frames[0].shape;selected=[];cells={};counts={'sift':0,'cycle_lk':0}
 for origin,first,last in [('sift',a,b),('cycle_lk',ta,tb)]:
  if first is None:continue
  for x,y in zip(first,last):
   cell=(min(2,int(x[0]*3/width)),min(2,int(x[1]*3/height)))
   if cells.get(cell,0)>=v3.POLICY['matches_per_cell']:continue
   if origin=='cycle_lk'and any(np.linalg.norm(x-u)<POLICY['merge_duplicate_pixels']or np.linalg.norm(y-v)<POLICY['merge_duplicate_pixels']for u,v in selected):continue
   selected.append((x,y));cells[cell]=cells.get(cell,0)+1;counts[origin]+=1
 if not selected:return None,None,{'sift':sift,'temporal':tracks,'sources':counts}
 points=np.asarray(selected,float)
 return points[:,0],points[:,1],{'sift':sift,'temporal':tracks,'sources':counts,'balanced_matches':len(selected)}


def estimate_matches(a,b,k_first,k_last,image_size,*,intrinsics_known=True,seed=191219,diagnostics=None):
 """Same v3 gates; this separate API permits independent analytic controls."""
 import numpy as np
 if type(intrinsics_known)is not bool or type(seed)is not int or not 0<=seed<2**31-1:return failure('invalid_options')
 if not geometry._valid_k(k_first)or not geometry._valid_k(k_last):return failure('invalid_intrinsics')
 if a is None:return failure('insufficient_balanced_matches',diagnostics=diagnostics or{})
 try:
  width,height=image_size;a,b=np.asarray(a,float),np.asarray(b,float)
  if type(width)is not int or type(height)is not int or not 32<=min(width,height)<=max(width,height)<=2048:return failure('invalid_tracks')
  if a.ndim!=2 or a.shape[1:]!=(2,)or b.shape!=a.shape:return failure('invalid_tracks')
 except(TypeError,ValueError):return failure('invalid_tracks')
 if len(a)<v3.POLICY['minimum_matches']:return failure('insufficient_balanced_matches',diagnostics=diagnostics or{})
 if a.ndim!=2 or a.shape[1:]!=(2,)or b.shape!=a.shape or len(a)>216 or not np.isfinite(a).all()or not np.isfinite(b).all():return failure('invalid_tracks')
 ka,kb=np.asarray(k_first,float),np.asarray(k_last,float)
 outer=lambda p:(p[:,0]<width*.25)|(p[:,0]>width*.75)|(p[:,1]<height*.25)|(p[:,1]>height*.75)
 peripheral=outer(a)&outer(b)
 full=v3._geometry(a,b,ka,kb,(width,height),seed,intrinsics_known)
 edge=v3._geometry(a[peripheral],b[peripheral],ka,kb,(width,height),seed+1,intrinsics_known)
 detail={**(diagnostics or{}),'peripheral_matches':int(peripheral.sum()),'full_frame_geometry':full,'peripheral_geometry':edge}
 status=lambda r:r.get('conditional_status',r['status'])
 if status(full)!='recovered'or status(edge)!='recovered':return failure('insufficient_two_region_geometry',diagnostics=detail)
 rf,re=np.asarray(full['relative_rotation']),np.asarray(edge['relative_rotation'])
 difference=v3.rotation_angle(rf@re.T);detail['region_rotation_disagreement_degrees']=difference
 if difference>v3.POLICY['maximum_rotation_disagreement_degrees']or full.get('conditional_predicted_motion',full.get('predicted_motion'))!=edge.get('conditional_predicted_motion',edge.get('predicted_motion')):
  return failure('foreground_or_multibody_conflict',status='ambiguous',diagnostics=detail)
 tf,te=[r.get('camera_displacement_direction_in_initial_frame')for r in(full,edge)];direction=None
 if tf is not None and te is not None:
  difference=v3.direction_angle(tf,te);detail['region_translation_disagreement_degrees']=difference
  if difference>v3.POLICY['maximum_translation_disagreement_degrees']:return failure('foreground_or_multibody_conflict',status='ambiguous',diagnostics=detail)
  direction=te
 moving=full.get('conditional_predicted_motion',full.get('predicted_motion'))=='moving'
 return {'method_id':METHOD,'policy_digest':policy_digest(),'status':'recovered'if intrinsics_known else'ambiguous',
  'reason':None if intrinsics_known else'unknown_intrinsics_camera_focal_ambiguity',
  'relative_rotation':re.tolist()if intrinsics_known else None,'conditional_relative_rotation':re.tolist(),
  'camera_displacement_direction_in_initial_frame':direction if intrinsics_known else None,
  'conditional_command':v3.optical_command(re,direction,focal_ratio=float(kb[0,0]/ka[0,0]),moving=moving)if intrinsics_known else None,
  'conditional_predicted_motion':'moving'if moving else'static','diagnostics':detail,
  'background_assignment_verified':False,'camera_command_qualified':False,'qualified':False}


def recover_sequence(frames,intrinsics,*,intrinsics_known=True,seed=191219):
 import numpy as np
 if not _valid_frames(frames)or len(frames)not in POLICY['windows']:return failure('invalid_window_or_frames')
 if type(seed)is not int or not 0<=seed<=2**31-4 or type(intrinsics_known)is not bool:return failure('invalid_options')
 try:
  matrices=np.asarray(intrinsics,float)
  if matrices.shape==(3,3):matrices=np.repeat(matrices[None],len(frames),axis=0)
  if matrices.shape!=(len(frames),3,3)or not all(geometry._valid_k(k)for k in matrices):return failure('invalid_intrinsics')
 except(ValueError,TypeError):return failure('invalid_intrinsics')
 midpoint=(len(frames)-1)//2;results=[]
 for end in[midpoint,len(frames)-1]:
  a,b,detail=matches(frames[:end+1])
  results.append(estimate_matches(a,b,matrices[0],matrices[end],(frames[0].shape[1],frames[0].shape[0]),
   intrinsics_known=intrinsics_known,seed=seed+(2 if end==len(frames)-1 else 0),diagnostics=detail))
 middle,endpoint=results
 result={**endpoint,'midpoint':middle,'midpoint_frame':midpoint,'endpoint_frame':len(frames)-1,
  'metric_trajectory':None,'world_orbit':None,'path_observable':False,'temporal_aliasing_unresolved':True}
 motions=endpoint.get('diagnostics',{}).get('temporal',{}).get('forward',{}).get('median_step_motion_pixels',[])
 observed=any(v is not None and v>geometry.POLICY['static_pixel_threshold']for v in motions)
 if endpoint.get('conditional_predicted_motion')=='static'and(observed or middle.get('conditional_predicted_motion')=='moving'):
  result.update(status='ambiguous',reason='returning_or_foreground_path',conditional_command=None,
   relative_rotation=None,path_observable=True)
 return result


def qualification_for_registration(report):
 """Unsupported primary requirements cannot be supplied as boolean flags."""
 import re
 from pathlib import Path
 if report.get('method_id')!=METHOD or report.get('policy_digest')!=policy_digest():raise ValueError('CAMERA_V4_REPORT_METHOD')
 expected=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
 if(report.get('schema_version')!='kubric-camera-track-evaluation-v4'or report.get('status')!='completed'
  or report.get('source_sha256',{}).get('ml/ltx_lab/kubric_track_evaluation.py')!=expected
  or report.get('validation',{}).get('cluster_unit')!='scene'
  or report.get('validation',{}).get('exposed_development_only')is not True):raise ValueError('CAMERA_V4_REPORT_SCOPE')
 rows=report.get('validation',{}).get('records',[])
 identities={(r.get('sample_id'),r.get('frame_count'),r.get('intrinsics_condition'))for r in rows}
 samples={r.get('sample_id')for r in rows};groups={r.get('group_id')for r in rows}
 if(len(rows)!=960 or len(identities)!=960 or len(samples)!=240 or len(groups)!=15
  or any(type(r.get('frame_count'))is not int or r['frame_count']not in[17,49]
   or r.get('intrinsics_condition')not in['known_intrinsics','assumed_intrinsics']
   or not re.fullmatch(r'scn[0-9]{5}-cam(?:0[0-9]|1[0-5])',str(r.get('sample_id','')))
   or r.get('group_id')!=r['sample_id'].split('-')[0]for r in rows)
  or any(sum(sample.startswith(group+'-')for sample in samples)!=16 for group in groups)):
  raise ValueError('CAMERA_V4_REPORT_DENOMINATOR')
 blockers=['independently_identified_background','verified_archive_optical_axis_contract',
  'world_orbit_subject_anchor_support','fresh_generated_unknown_intrinsics_assessment']
 return {'scope':'primary-camera-command','qualified':False,'method_id':METHOD,'policy_digest':policy_digest(),
  'window_observations':960,'primary_coverage':0.,'primary_accuracy':0.,'blockers':blockers,
  'conditional_optical_diagnostic_is_primary_metric':False}
