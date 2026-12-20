"""Source-frozen development comparison of cycle-LK evidence, never qualification."""
from __future__ import annotations
import argparse,hashlib,json,os,stat,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from ml.ltx_lab import kubric_track_evaluation as candidate
from tools import ltx_camera_v3 as previous,ltx_camera_development as old
ROOT=Path(__file__).resolve().parents[1]


def read(path,expected=None):
 path=Path(path)
 if not path.is_absolute()or path.resolve()!=path or path.is_symlink():raise ValueError('CAMERA_V4_PRIVATE_PATH')
 with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb')as stream:
  info=os.fstat(stream.fileno())
  if not stat.S_ISREG(info.st_mode)or info.st_uid!=os.getuid()or info.st_mode&0o077 or info.st_nlink!=1 or not 0<info.st_size<=64*1024**2:raise ValueError('CAMERA_V4_PRIVATE_FILE')
  raw=stream.read();after=os.fstat(stream.fileno())
 if(info.st_ino,info.st_size,info.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('CAMERA_V4_FILE_CHANGED')
 sha=hashlib.sha256(raw).hexdigest()
 if expected is not None and sha!=expected:raise ValueError('CAMERA_V4_EXTERNAL_PIN')
 return json.loads(raw),sha


def sources():
 names=set(previous.sources())|{'ml/ltx_lab/kubric_track_evaluation.py','ml/ltx_lab/test_kubric_track_evaluation.py','tools/ltx_camera_v4.py'}
 return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest()for name in sorted(names)}


def validate_preregistration(p):
 """Assert the declared experiment, including every numeric matching setting."""
 from ml.ltx_lab import kubric_validation_scope as scope
 matching=p['matching_policy'];benchmark=p['benchmark']
 numeric=['corners_per_cell','corner_quality','corner_minimum_distance','lk_window','lk_levels',
  'lk_iterations','lk_epsilon','lk_minimum_eigenvalue','maximum_lk_error',
  'maximum_step_forward_backward_pixels','maximum_global_roundtrip_pixels','merge_duplicate_pixels']
 if(any(type(matching[k])is not type(candidate.POLICY[k])or matching[k]!=candidate.POLICY[k]for k in numeric)
  or matching['initial_grid']!=[3,3]
  or [candidate.geometry.POLICY['grid_rows'],candidate.geometry.POLICY['grid_columns']]!=[3,3]
  or candidate.geometry.POLICY['corners_per_cell']!=matching['corners_per_cell']
  or matching['geometry']!='all v3 support/parallax/foreground/disagreement gates unchanged'
  or matching['merge_order']!='existing balanced mutual SIFT first; add surviving cycle-closed LK only in remaining per-cell capacity'
  or benchmark['windows']!=candidate.POLICY['windows']or benchmark['observations']!=960
  or benchmark['workers']!=2 or benchmark['maximum_wall_seconds']!=2400
  or benchmark['maximum_snapshot_bytes']!=scope.MAX_SNAPSHOT_BYTES
  or benchmark['intrinsics_conditions']!=['known_intrinsics','assumed_intrinsics']
  or benchmark['axis_hypotheses']!=['published_c2w','blender_to_optical_hypothesis']
  or benchmark['rotation_limit_degrees']!=5. or benchmark['all_failures_in_denominator']is not True
  or benchmark['cluster_unit']!='scene'or benchmark['fresh_independent_qualification']is not False
  or benchmark['no_hypothesis_selection']is not True
  or benchmark['engineering_goal']!={'accepted_rotation_precision_minimum':.95,
   'published_knownK_all_window_rotation_success_gain_minimum':.05}):raise ValueError('CAMERA_V4_PREREGISTERED_POLICY')


def freeze(prereg,expected_prereg,controls,expected_controls,baseline):
 import cv2,numpy as np
 p,_=read(prereg,expected_prereg);c,_=read(controls,expected_controls)
 validate_preregistration(p)
 b,_=read(baseline,p['baseline_report_sha256'])
 if(p['schema_version']!='kubric-camera-track-preregistration-v4'or type(c['cases'])is not int
  or c['failed']!=0 or c['skipped']!=0 or c['passed']!=c['cases']
  or c['cases']<35 or c['policy_digest']!=candidate.policy_digest()or c['source_sha256']!=sources()):raise ValueError('CAMERA_V4_FREEZE_CONTROL')
 groups=p['benchmark']['scene_folds'];all_groups=groups['exposed_development']+groups['exposed_regression']
 if(len(all_groups)!=15 or len(set(all_groups))!=15 or len(p['benchmark']['sample_ids'])!=240
  or sorted(p['benchmark']['sample_ids'])!=p['benchmark']['sample_ids']
  or len(set(p['benchmark']['sample_ids']))!=240
  or {r['sample_id']for r in b['validation']['records']}!=set(p['benchmark']['sample_ids'])
  or {r['group_id']for r in b['validation']['records']}!=set(all_groups)
  or len(b['validation']['records'])!=960 or b['status']!='completed'
  or len({(r['sample_id'],r['frame_count'],r['intrinsics_condition'])for r in b['validation']['records']})!=960
  or b['dataset_manifest_digest']!=p['dataset_manifest_digest']):raise ValueError('CAMERA_V4_FROZEN_COHORT')
 old.plan(p['dataset_root'],p['import_id'],p['dataset_manifest_digest'])
 return {'schema_version':'kubric-camera-track-source-freeze-v4','preregistration':str(prereg),
  'preregistration_sha256':expected_prereg,'controls':str(controls),'controls_sha256':expected_controls,
  'baseline':str(baseline),'baseline_sha256':p['baseline_report_sha256'],'method_id':candidate.METHOD,
  'policy_digest':candidate.policy_digest(),'source_sha256':sources(),
  'packages':{'opencv':cv2.__version__,'numpy':np.__version__},'preregistered':p,
  'fresh_assessment':False,'primary_qualified':False,'native_calls':0}


def assess(root,row,baseline):
 import cv2,numpy as np
 from ml.ltx_lab import kubric_evaluation as decoder
 try:
  values=decoder._frames(root/row['video'],set(range(49)));frames=[values[i]for i in range(49)]
 except(ValueError,cv2.error):frames=None
 with np.load(root/row['pose'],allow_pickle=False)as poses:real_k,extrinsics=poses['intrinsics'],poses['extrinsics']
 output=[]
 for count in[17,49]:
  for condition in['known_intrinsics','assumed_intrinsics']:
   key=(row['sample_id'],count,condition);original=baseline[key]
   known=condition=='known_intrinsics'
   assumed=np.array([[.8*row['width'],0,row['width']/2],[0,.8*row['width'],row['height']/2],[0,0,1.]])
   matrices=real_k[:count]if known else np.repeat(assumed[None],count,axis=0)
   seed=int(hashlib.sha256((row['sample_id']+str(count)).encode()).hexdigest()[:6],16)
   result=(candidate.failure('video_decode_failed')if frames is None else
    candidate.recover_sequence(frames[:count],matrices,intrinsics_known=known,seed=seed))
   assessments={}
   for hypothesis in['published_c2w','blender_to_optical_hypothesis']:
    truth=old.pose_truth(extrinsics,0,count-1,hypothesis)
    value=old.errors(result,truth)
    r=result.get('relative_rotation')
    value['axis_invariant_rotation_angle_error_degrees']=(None if r is None else
     abs(previous.candidate.rotation_angle(np.asarray(r))-previous.candidate.rotation_angle(truth[0])))
    assessments[hypothesis]={'v3':original['assessment'][hypothesis]['v3'],'v4':value}
   output.append({'sample_id':row['sample_id'],'group_id':row['group_id'],'frame_count':count,
    'intrinsics_condition':condition,'candidate':previous.compact(result),'assessment':assessments,
    'primary_camera_command':None,'primary_truth_independently_verified':False})
 return output


def aggregate(rows,folds):
 output={}
 for fold,groups in{'all_exposed':sum(folds.values(),[]),**folds}.items():
  for condition in['known_intrinsics','assumed_intrinsics']:
   part=[r for r in rows if r['group_id']in groups and r['intrinsics_condition']==condition]
   tables={}
   for hypothesis in['published_c2w','blender_to_optical_hypothesis']:
    methods={}
    for method in['v3','v4']:
     measured=[r['assessment'][hypothesis][method]for r in part]
     covered=sum(v['accepted_estimate']for v in measured)
     correct=sum(v['rotation_within_5_degrees']for v in measured)
     scene_means={g:sum(r['assessment'][hypothesis][method]['rotation_within_5_degrees']for r in part if r['group_id']==g)/sum(r['group_id']==g for r in part)for g in sorted(groups)}
     methods[method]={'observations':len(part),'recovered':covered,'rotation_within_5_degrees':correct,
      'all_window_rotation_success':correct/len(part),'accepted_rotation_precision':correct/covered if covered else None,
      'scene_group_rotation_success':scene_means}
    tables[hypothesis]=methods
   output[fold+':'+condition]=tables
 return output


def run(frozen_path,expected,output):
 from ml.ltx_lab import kubric_validation_scope as scope
 frozen,_=read(frozen_path,expected)
 actual=freeze(frozen['preregistration'],frozen['preregistration_sha256'],frozen['controls'],frozen['controls_sha256'],frozen['baseline'])
 if frozen!=actual:raise ValueError('CAMERA_V4_SOURCE_FREEZE_CHANGED')
 if Path(output).exists():raise ValueError('CAMERA_V4_ORIGINAL_REPORT_EXISTS')
 p=frozen['preregistered'];benchmark=p['benchmark'];source_rows,_=read(frozen['baseline'],frozen['baseline_sha256'])
 baseline={(r['sample_id'],r['frame_count'],r['intrinsics_condition']):r for r in source_rows['validation']['records']}
 started=time.monotonic();rows=[];input_scope=None
 try:
  with scope.prepare(Path(p['dataset_root']),p['import_id'],expected_manifest_digest=p['dataset_manifest_digest'])as inputs:
   input_scope=dict(inputs['input_scope']);selected=inputs['selected_records']
   if sorted(r['sample_id']for r in selected)!=p['benchmark']['sample_ids']:raise ValueError('CAMERA_V4_SELECTION_CHANGED')
   with ThreadPoolExecutor(max_workers=2)as pool:
    for i in range(0,len(selected),2):
     futures=[pool.submit(assess,inputs['assessment_root'],row,baseline)for row in selected[i:i+2]]
     for future in futures:
      remaining=benchmark['maximum_wall_seconds']-(time.monotonic()-started)
      if remaining<=0:raise TimeoutError('CAMERA_V4_DEADLINE')
      rows.extend(future.result(timeout=remaining))
     print(json.dumps({'completed_records':min(i+2,len(selected)),'total_records':len(selected)}),flush=True)
   scope.assert_sources(inputs['input_scope']['source_sha256'])
  input_scope['snapshot_cleanup_completed']=True
  if sources()!=frozen['source_sha256']:raise ValueError('CAMERA_V4_SOURCE_CHANGED')
  metrics=aggregate(rows,benchmark['scene_folds'])
  conditions={}
  for fold in['all_exposed','exposed_development','exposed_regression']:
   table=metrics[fold+':known_intrinsics']['published_c2w'];a,b=table['v3'],table['v4']
   gain=benchmark['engineering_goal']['published_knownK_all_window_rotation_success_gain_minimum']
   precision=benchmark['engineering_goal']['accepted_rotation_precision_minimum']
   conditions[fold]={'gain':b['all_window_rotation_success']-a['all_window_rotation_success'],
    'gain_minimum':gain,'accepted_precision_minimum':precision,
    'passed':b['all_window_rotation_success']-a['all_window_rotation_success']>=gain and(b['accepted_rotation_precision']or 0)>=precision}
  report={'schema_version':'kubric-camera-track-evaluation-v4','status':'completed','method_id':candidate.METHOD,
   'policy_digest':candidate.policy_digest(),'source_sha256':sources(),'source_freeze_sha256':expected,
   'preregistration_sha256':frozen['preregistration_sha256'],'dataset_manifest_digest':p['dataset_manifest_digest'],
   'controls_sha256':frozen['controls_sha256'],'benchmark_policy':benchmark,
   'input_scope':input_scope,'validation':{'records':rows,'metrics':metrics,'cluster_unit':'scene','exposed_development_only':True},
   'engineering_goal':conditions,'cpu_wall_seconds':time.monotonic()-started,'gpu_calls':0,'quality_qualified':False,'release_qualified':False}
  report['qualification']=candidate.qualification_for_registration(report)
  old.write(Path(output),report)
  return {'report_sha256':hashlib.sha256(Path(output).read_bytes()).hexdigest(),'cpu_wall_seconds':report['cpu_wall_seconds'],
   'engineering_goal':conditions,'metrics':metrics,'qualification':report['qualification']}
 except BaseException as error:
  if not Path(output).exists():old.write(Path(output),{'schema_version':'kubric-camera-track-evaluation-v4','status':'failed',
   'error_class':type(error).__name__,'records':rows,'input_scope':input_scope,'qualified':False})
  raise


def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--freeze',type=Path,required=True)
 parser.add_argument('--expected-freeze-sha256',required=True);parser.add_argument('--output',type=Path,required=True)
 args=parser.parse_args();print(json.dumps(run(args.freeze,args.expected_freeze_sha256,args.output)))


if __name__=='__main__':main()
