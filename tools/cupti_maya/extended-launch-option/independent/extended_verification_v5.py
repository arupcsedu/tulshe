"""Independent extended-launch Maya receipt verification, CPU only.

The frozen baseline supplies lifecycle, custody, loss and source-creator checks.
Extended enqueues use their actual CBIDs, closed configuration, geometry and
entry/exit results, with a separately rooted native calibration prerequisite.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, stat
from pathlib import Path
import types

HERE = Path(__file__).resolve().parent
BASE_PATH = HERE.parents[1] / 'independent/maya_verification.py'
BASE_SOURCE_SHA = 'dc0cdb8eaba0909666c1d585dba834fe48661b2c0699444ab4d13d2bcaad129d'
NUMERIC_SOURCE_SHA = '42f4a1b19cfdada4641e79e6f907114b16ce7b7078ebc445e25b65b29f93a96e'
CALIBRATION_SOURCE_SHA = 'f83c0e39ea3804e9eeb7d78195b1b2a7879965a7e46dded1b6952ac7a819dd3f'
CAPTURE_RUNTIME_CALIBRATION_SOURCE_SHA = '24bb02af9f25c235041978fffed547b142a2f4dc94e9314574b1c2a95ea62822'
MEMSET_CALIBRATION_SOURCE_SHA = 'ffc548fd68f25756b756bc2215007863a815a327972763805448c605a8d460ce'

def source_bytes(path):
 if not path.is_absolute()or path.resolve()!=path:raise RuntimeError('CANONICAL_SOURCE_FILE')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as stream:
  before=os.fstat(stream.fileno())
  if not(stat.S_ISREG(before.st_mode)and before.st_uid in{0,os.getuid()}and before.st_nlink==1
   and not before.st_mode&0o022 and 0<before.st_size<=16*1024**2):
   raise RuntimeError('OWNED_NONWRITABLE_BY_OTHERS_SOURCE_FILE')
  raw=stream.read(16*1024**2+1);after=os.fstat(stream.fileno());linked=path.lstat()
  names=('st_dev','st_ino','st_uid','st_nlink','st_mode','st_size','st_mtime_ns','st_ctime_ns')
  if not(tuple(getattr(before,k)for k in names)==tuple(getattr(after,k)for k in names)
   ==tuple(getattr(linked,k)for k in names)and len(raw)==before.st_size):raise RuntimeError('SOURCE_FILE_CHANGED')
 return raw

def load_source(path, name, wanted=None):
 raw=source_bytes(path)
 if wanted is not None and hashlib.sha256(raw).hexdigest() != wanted:
  raise RuntimeError('PINNED_EXTENDED_INDEPENDENT_SOURCE_REQUIRED')
 module = types.ModuleType(name);module.__file__ = str(path)
 exec(compile(raw,str(path),'exec'),module.__dict__)
 if source_bytes(path)!=raw:raise RuntimeError('INDEPENDENT_SOURCE_CHANGED_DURING_IMPORT')
 return module

parent = load_source(BASE_PATH,'extended_frozen_full_receipt_checks',BASE_SOURCE_SHA)
numeric = load_source(HERE/'extended_numeric_v5.py','extended_numeric_receipt_checks',NUMERIC_SOURCE_SHA)
base = parent.base
sha, packed = parent.sha, parent.packed
Refused, need, integer, exact = numeric.Refused, numeric.need, numeric.integer, numeric.exact
TOP_KEYS,CLOSING_KEYS,LIFECYCLE_KEYS,SDK_KEYS = (*parent.TOP_KEYS,"excluded_memcpy_activity_records","unknown_activity_kind_values"),parent.CLOSING_KEYS,parent.LIFECYCLE_KEYS,parent.SDK_KEYS
check_native_outcome_gpu0 = parent.check_native_outcome_gpu0
loss_buffers,api_results,request_and_process_pins = parent.loss_buffers,parent.api_results,parent.request_and_process_pins
private_bytes,document = parent.private_bytes,parent.document

CALIBRATION_PIN_KEYS = ('schema_version','proof_sha256','receipt_sha256','root_run_sha256',
 'control_source_sha256','control_binary_sha256','control_build_id','verifier_sha256')
CALIBRATION_KEYS = ('schema_version','passed','mode','physical_device','gpu_uuid','driver_version','runtime_version',
 'sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest','source_sha256','binary_sha256','build_id',
 'receipt_sha256','root_run_sha256','verifier_sha256','numeric_policy','cryptographic_origin_authenticated','api_activity_join_observations')
CALIBRATION_POLICY = {'driver_cbid':652,'runtime_cbid':430,'attribute_count':0,
 'driver_only_kernel_executions':1,'nested_runtime_kernel_executions':1,
 'same_correlation':True,'matching_context_stream_configuration':True,'strict_nested_callback_frames':True,
 'all_api_returns_success':True,'zero_activity_drops':True,'all_kernels_joined':True,
 'captured_extended_creator_authority':False,'runtime_function_pointer_equivalence_inferred':False,'outer_runtime_api_activity_required':True,
 'nested_driver_api_activity_optional_only_inside_verified_runtime_wrapper':True}

def check_calibration(proof,pins,digest,expected,joins):
 aliases=joins['launch_aliases']
 if not aliases['external_extended_native_calibration_required']:
  return {'required':False,'extended_enqueue_calls':0,'native_authority_inherited_from_CPU_tests':False}
 exact(pins,CALIBRATION_PIN_KEYS,'SEPARATE_ROOTED_EXTENDED_CALIBRATION_PINS_REQUIRED')
 need(pins['schema_version']=='tulshe-maya-extended-native-calibration-pins-v1','EXTENDED_CALIBRATION_PINS_SCHEMA')
 for key in CALIBRATION_PIN_KEYS:
  if key!='schema_version':need(type(pins[key])is str and re.fullmatch('[a-f0-9]{64}',pins[key]),'EXACT_CALIBRATION_EXTERNAL_SHA_PINS')
 need(digest==pins['proof_sha256'],'EXACT_SEPARATE_NATIVE_CALIBRATION_PROOF_SHA')
 exact(proof,CALIBRATION_KEYS,'CLOSED_SEPARATE_NATIVE_CALIBRATION_PROOF')
 need(proof['schema_version']=='tulshe-maya-extended-native-calibration-verification-v2'
  and proof['passed']is True and proof['mode']=='paired' and type(proof['physical_device'])is int
  and proof['physical_device']==0,'ACCEPTED_ORIGINAL_GPU0_PAIRED_CALIBRATION_REQUIRED')
 for key in ('gpu_uuid','driver_version','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(type(proof[key])is type(expected[key])and proof[key]==expected[key],'CALIBRATION_MATCHES_MODEL_HARDWARE_SDK_IMAGE')
 need(type(proof['runtime_version'])is int and proof['runtime_version']==12080,'EXACT_CALIBRATED_RUNTIME_VERSION')
 for key,external in (('source_sha256','control_source_sha256'),('binary_sha256','control_binary_sha256'),
                     ('build_id','control_build_id'),('receipt_sha256','receipt_sha256'),
                     ('root_run_sha256','root_run_sha256'),('verifier_sha256','verifier_sha256')):
  need(proof[key]==pins[external],'CALIBRATION_SOURCE_BINARY_BUILD_ROOT_RECEIPT_PINS')
 need(proof['verifier_sha256']==CALIBRATION_SOURCE_SHA==sha(base.source_bytes(HERE/'calibration_verification_v2.py')),'EXACT_NATIVE_CALIBRATION_VERIFIER_SOURCE')
 exact(proof['numeric_policy'],CALIBRATION_POLICY,'CLOSED_CALIBRATED_EXTENDED_NUMERIC_POLICY')
 need(all(type(proof['numeric_policy'][key])is type(value)and proof['numeric_policy'][key]==value
  for key,value in CALIBRATION_POLICY.items())and proof['cryptographic_origin_authenticated']is False,
  'ONLY_OBSERVED_CLOSED_NATIVE_EXTENDED_POLICY')
 obs=proof['api_activity_join_observations']
 exact(obs,('standalone_driver_api_activities','outer_runtime_api_activities','nested_driver_frames',
  'nested_driver_api_activities_observed','nested_driver_api_activities_suppressed'),'CLOSED_NATIVE_API_ACTIVITY_ALIAS_OBSERVATIONS')
 for key in ('standalone_driver_api_activities','outer_runtime_api_activities','nested_driver_frames'):
  integer(obs[key],'EXACT_NATIVE_API_ACTIVITY_REQUIRED_COUNTS',1,1)
 for key in ('nested_driver_api_activities_observed','nested_driver_api_activities_suppressed'):
  integer(obs[key],'BOUNDED_NATIVE_NESTED_DRIVER_ACTIVITY_COUNT',0,1)
 need(obs['nested_driver_api_activities_observed']+obs['nested_driver_api_activities_suppressed']==1,
  'ONE_NESTED_DRIVER_CALLBACK_FRAME_WITH_REQUIRED_OUTER_RUNTIME_ACTIVITY')
 return {'required':True,'proof_sha256':digest,'receipt_sha256':proof['receipt_sha256'],
  'root_run_sha256':proof['root_run_sha256'],'extended_enqueue_calls':
   aliases['extended_nested_runtime_enqueue_calls']+aliases['extended_driver_only_enqueue_calls'],
  'native_authority_inherited_from_CPU_tests':False,'captured_extended_creator_authority':False}


CAPTURE_CALIBRATION_KEYS=tuple(key for key in CALIBRATION_KEYS if key!='api_activity_join_observations')
CAPTURE_CALIBRATION_POLICY={'captured_driver_cbid':652,'queried_node_type':0,'model_captured_extended_creator_authority':False}

def check_capture_calibration(proof,pins,digest,expected,joins,paired_proof):
 aliases=joins['launch_aliases']
 if not aliases['external_captured_extended_native_calibration_required']:
  return {'required':False,'captured_extended_creator_definitions':0,'native_authority_inherited_from_CPU_tests':False}
 exact(pins,CALIBRATION_PIN_KEYS,'SEPARATE_ROOTED_CAPTURED_EXTENDED_CALIBRATION_PINS_REQUIRED')
 need(pins['schema_version']=='tulshe-maya-captured-extended-native-calibration-pins-v1','CAPTURED_EXTENDED_CALIBRATION_PINS_SCHEMA')
 for key in CALIBRATION_PIN_KEYS:
  if key!='schema_version':need(type(pins[key])is str and re.fullmatch('[a-f0-9]{64}',pins[key]),'EXACT_CAPTURED_CALIBRATION_EXTERNAL_SHA_PINS')
 need(digest==pins['proof_sha256'],'EXACT_SEPARATE_CAPTURED_NATIVE_CALIBRATION_PROOF_SHA')
 exact(proof,CAPTURE_CALIBRATION_KEYS,'CLOSED_SEPARATE_CAPTURED_NATIVE_CALIBRATION_PROOF')
 need(proof['schema_version']=='tulshe-maya-captured-extended-native-observation-verification-v1'
  and proof['passed']is True and proof['mode']=='captured_driver' and type(proof['physical_device'])is int
  and proof['physical_device']==0,'ACCEPTED_ORIGINAL_GPU0_CAPTURED_CALIBRATION_REQUIRED')
 for key in ('gpu_uuid','driver_version','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(type(proof[key])is type(expected[key])and proof[key]==expected[key],'CAPTURED_CALIBRATION_MATCHES_MODEL_HARDWARE_SDK_IMAGE')
 need(type(proof['runtime_version'])is int and proof['runtime_version']==12080,'EXACT_CAPTURED_CALIBRATED_RUNTIME_VERSION')
 for key,external in (('source_sha256','control_source_sha256'),('binary_sha256','control_binary_sha256'),
                     ('build_id','control_build_id'),('receipt_sha256','receipt_sha256'),
                     ('root_run_sha256','root_run_sha256'),('verifier_sha256','verifier_sha256')):
  need(proof[key]==pins[external],'CAPTURED_CALIBRATION_SOURCE_BINARY_BUILD_ROOT_RECEIPT_PINS')
 need(proof['verifier_sha256']==CALIBRATION_SOURCE_SHA==sha(base.source_bytes(HERE/'calibration_verification_v2.py')),
  'EXACT_CAPTURED_NATIVE_CALIBRATION_VERIFIER_SOURCE')
 exact(proof['numeric_policy'],CAPTURE_CALIBRATION_POLICY,'CLOSED_CAPTURED_NATIVE_NUMERIC_POLICY')
 need(all(type(proof['numeric_policy'][key])is type(value)and proof['numeric_policy'][key]==value
  for key,value in CAPTURE_CALIBRATION_POLICY.items())and proof['cryptographic_origin_authenticated']is False,
  'ONLY_SEPARATE_CAPTURED_SOURCE_OBSERVATION_WITHOUT_INHERITED_MODEL_AUTHORITY')
 for key in ('source_sha256','binary_sha256','build_id','gpu_uuid','driver_version','runtime_version',
  'sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest','verifier_sha256'):
  need(type(proof[key])is type(paired_proof[key])and proof[key]==paired_proof[key],
   'PAIRED_AND_CAPTURED_CONTROL_PROOFS_HAVE_THE_SAME_PINNED_SOURCE_RUNTIME_HARDWARE')
 need(aliases['captured_extended_creator_definitions']==joins['source_creator_authority']['captured_extended_creator_frames'],
  'EVERY_CAPTURED_EXTENDED_DEFINITION_HAS_ITS_EXACT_CALIBRATED_CREATOR_FRAME')
 return {'required':True,'proof_sha256':digest,'receipt_sha256':proof['receipt_sha256'],
  'root_run_sha256':proof['root_run_sha256'],'captured_extended_creator_definitions':aliases['captured_extended_creator_definitions'],
  'native_authority_inherited_from_CPU_tests':False,'model_source_creator_join_required':True}


CAPTURE_RUNTIME_CALIBRATION_POLICY = {"captured_driver_cbid":652,"captured_runtime_cbid":430,"queried_node_type":0,
 "strict_nested_callback_frames":True,"same_correlation":True,"matching_context_stream_configuration":True,
 "all_api_returns_success":True,"outer_runtime_api_activity_required":True,
 "nested_driver_api_activity_optional_only_inside_verified_runtime_wrapper":True,
 "zero_activity_drops":True,"model_captured_extended_runtime_creator_authority":False}

def check_capture_runtime_calibration(proof,pins,digest,expected,joins,paired_proof):
 aliases=joins['launch_aliases']
 if not aliases['external_captured_runtime_extended_native_calibration_required']:
  return {'required':False,'captured_extended_runtime_creator_definitions':0,'native_authority_inherited_from_CPU_tests':False}
 exact(pins,CALIBRATION_PIN_KEYS,'SEPARATE_ROOTED_CAPTURED_RUNTIME_EXTENDED_CALIBRATION_PINS_REQUIRED')
 need(pins['schema_version']=='tulshe-maya-captured-runtime-extended-native-calibration-pins-v1','CAPTURED_RUNTIME_EXTENDED_CALIBRATION_PINS_SCHEMA')
 for key in CALIBRATION_PIN_KEYS:
  if key!='schema_version':need(type(pins[key])is str and re.fullmatch('[a-f0-9]{64}',pins[key]),'EXACT_CAPTURED_RUNTIME_CALIBRATION_EXTERNAL_SHA_PINS')
 need(digest==pins['proof_sha256'],'EXACT_SEPARATE_CAPTURED_RUNTIME_NATIVE_CALIBRATION_PROOF_SHA')
 exact(proof,CALIBRATION_KEYS,'CLOSED_SEPARATE_CAPTURED_RUNTIME_NATIVE_CALIBRATION_PROOF')
 need(proof['schema_version']=='tulshe-maya-captured-runtime-extended-native-observation-verification-v1'
  and proof['passed']is True and proof['mode']=='captured_runtime' and type(proof['physical_device'])is int
  and proof['physical_device']==0,'ACCEPTED_ORIGINAL_GPU0_CAPTURED_RUNTIME_CALIBRATION_REQUIRED')
 for key in ('gpu_uuid','driver_version','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(type(proof[key])is type(expected[key])and proof[key]==expected[key],'CAPTURED_RUNTIME_CALIBRATION_MATCHES_MODEL_HARDWARE_SDK_IMAGE')
 need(type(proof['runtime_version'])is int and proof['runtime_version']==12080,'EXACT_CAPTURED_RUNTIME_CALIBRATED_VERSION')
 for key,external in (('source_sha256','control_source_sha256'),('binary_sha256','control_binary_sha256'),
                     ('build_id','control_build_id'),('receipt_sha256','receipt_sha256'),
                     ('root_run_sha256','root_run_sha256'),('verifier_sha256','verifier_sha256')):
  need(proof[key]==pins[external],'CAPTURED_RUNTIME_SOURCE_BINARY_BUILD_ROOT_RECEIPT_PINS')
 need(proof['verifier_sha256']==CAPTURE_RUNTIME_CALIBRATION_SOURCE_SHA==sha(base.source_bytes(HERE/'calibration_verification_v4b.py')),
  'EXACT_CAPTURED_RUNTIME_NATIVE_CALIBRATION_VERIFIER_SOURCE')
 exact(proof['numeric_policy'],CAPTURE_RUNTIME_CALIBRATION_POLICY,'CLOSED_CAPTURED_RUNTIME_NATIVE_NUMERIC_POLICY')
 need(all(type(proof['numeric_policy'][key])is type(value)and proof['numeric_policy'][key]==value
  for key,value in CAPTURE_RUNTIME_CALIBRATION_POLICY.items())and proof['cryptographic_origin_authenticated']is False,
  'ONLY_SEPARATE_CAPTURED_RUNTIME_OBSERVATION_WITHOUT_INHERITED_MODEL_AUTHORITY')
 obs=proof['api_activity_join_observations']
 exact(obs,('standalone_driver_api_activities','outer_runtime_api_activities','nested_driver_frames',
  'nested_driver_api_activities_observed','nested_driver_api_activities_suppressed'),'CLOSED_CAPTURED_RUNTIME_API_ALIAS_OBSERVATIONS')
 for key in ('standalone_driver_api_activities','outer_runtime_api_activities','nested_driver_frames'):
  integer(obs[key],'EXACT_CAPTURED_RUNTIME_NATIVE_REQUIRED_COUNTS',1,1)
 for key in ('nested_driver_api_activities_observed','nested_driver_api_activities_suppressed'):
  integer(obs[key],'BOUNDED_CAPTURED_RUNTIME_NESTED_DRIVER_ACTIVITY_COUNT',0,1)
 need(obs['nested_driver_api_activities_observed']+obs['nested_driver_api_activities_suppressed']==1,
  'ONE_CAPTURED_RUNTIME_NESTED_DRIVER_FRAME_WITH_OUTER_ACTIVITY')
 for key in ('gpu_uuid','driver_version','runtime_version','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(type(proof[key])is type(paired_proof[key])and proof[key]==paired_proof[key],
   'CAPTURED_RUNTIME_PROOF_MATCHES_ORIGINAL_PAIRED_HARDWARE_SDK_IMAGE')
 need(aliases['captured_extended_runtime_creator_definitions']==joins['source_creator_authority']['captured_extended_runtime_creator_frames'],
  'EVERY_CAPTURED_RUNTIME_EXTENDED_DEFINITION_HAS_ITS_EXACT_CREATOR_FRAME')
 return {'required':True,'proof_sha256':digest,'receipt_sha256':proof['receipt_sha256'],
  'root_run_sha256':proof['root_run_sha256'],'captured_extended_runtime_creator_definitions':aliases['captured_extended_runtime_creator_definitions'],
  'native_authority_inherited_from_CPU_tests':False,'model_source_creator_join_required':True}


MEMSET_CALIBRATION_POLICY = {'captured_memset_cbid': 216, 'queried_memset_node_type': 2, 'captured_kernel_cbid': 652, 'queried_kernel_node_type': 0, 'attribute_count': 0, 'memset_fill_value': 33, 'memset_fill_bytes': 4, 'kernel_readback': 33, 'memset_readback': 555819297, 'memset_kernel9_executions': 0, 'kernel652_kernel9_executions': 1, 'strict_closed_callback_frames': True, 'matching_context_stream': True, 'zero_activity_drops': True, 'model_memset_source_authority_inherited': False}

def check_memset_calibration(proof,pins,digest,expected,joins,paired_proof):
 authority=joins['source_creator_authority']
 if not authority['external_native_memset_source_calibration_required']:
  return {'required':False,'memset_creator_frames':0,'native_authority_inherited_from_CPU_tests':False}
 exact(pins,CALIBRATION_PIN_KEYS,'SEPARATE_ROOTED_MEMSET_CALIBRATION_PINS_REQUIRED')
 need(pins['schema_version']=='tulshe-maya-captured-memset-kernel-native-calibration-pins-v1','MEMSET_CALIBRATION_PINS_SCHEMA')
 for key in CALIBRATION_PIN_KEYS:
  if key!='schema_version':need(type(pins[key])is str and re.fullmatch('[a-f0-9]{64}',pins[key]),'EXACT_MEMSET_CALIBRATION_EXTERNAL_SHA_PINS')
 need(digest==pins['proof_sha256'],'EXACT_SEPARATE_MEMSET_NATIVE_CALIBRATION_PROOF_SHA')
 exact(proof,CALIBRATION_KEYS,'CLOSED_SEPARATE_MEMSET_NATIVE_CALIBRATION_PROOF')
 need(proof['schema_version']=='tulshe-maya-captured-memset-kernel-native-observation-verification-v1'
  and proof['passed']is True and proof['mode']=='captured_memset_kernel' and type(proof['physical_device'])is int
  and proof['physical_device']==0,'ACCEPTED_ORIGINAL_GPU0_MEMSET_KERNEL_CALIBRATION_REQUIRED')
 for key in ('gpu_uuid','driver_version','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(type(proof[key])is type(expected[key])and proof[key]==expected[key],'MEMSET_CALIBRATION_MATCHES_MODEL_HARDWARE_SDK_IMAGE')
 need(type(proof['runtime_version'])is int and proof['runtime_version']==12080,'EXACT_MEMSET_CALIBRATED_RUNTIME_VERSION')
 for key,external in (('source_sha256','control_source_sha256'),('binary_sha256','control_binary_sha256'),
                     ('build_id','control_build_id'),('receipt_sha256','receipt_sha256'),
                     ('root_run_sha256','root_run_sha256'),('verifier_sha256','verifier_sha256')):
  need(proof[key]==pins[external],'MEMSET_SOURCE_BINARY_BUILD_ROOT_RECEIPT_PINS')
 need(proof['verifier_sha256']==MEMSET_CALIBRATION_SOURCE_SHA==sha(base.source_bytes(HERE/'calibration_verification_v5.py')),
  'EXACT_MEMSET_NATIVE_CALIBRATION_VERIFIER_SOURCE')
 exact(proof['numeric_policy'],MEMSET_CALIBRATION_POLICY,'CLOSED_MEMSET_NATIVE_NUMERIC_POLICY')
 need(all(type(proof['numeric_policy'][key])is type(value)and proof['numeric_policy'][key]==value
  for key,value in MEMSET_CALIBRATION_POLICY.items())and proof['cryptographic_origin_authenticated']is False,
  'ONLY_SEPARATE_MEMSET_OBSERVATION_WITHOUT_INHERITED_MODEL_AUTHORITY')
 obs=proof['api_activity_join_observations']
 expected_obs={'standalone_driver_api_activities':3,'outer_runtime_api_activities':0,'nested_driver_frames':0,
  'nested_driver_api_activities_observed':0,'nested_driver_api_activities_suppressed':0}
 exact(obs,expected_obs,'CLOSED_MEMSET_CONTROL_API_ACTIVITY_OBSERVATIONS')
 for key,value in expected_obs.items():integer(obs[key],'EXACT_MEMSET_CONTROL_API_ACTIVITY_COUNTS',value,value)
 for key in ('gpu_uuid','driver_version','runtime_version','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(type(proof[key])is type(paired_proof[key])and proof[key]==paired_proof[key],
   'MEMSET_PROOF_MATCHES_ORIGINAL_PAIRED_HARDWARE_SDK_IMAGE')
 integer(authority['memset_creator_frames'],'POSITIVE_CALIBRATED_MEMSET_CREATOR_COUNT',1,numeric.MAX_NODES)
 integer(authority['source_memset_nodes'],'BOUNDED_TYPED_SOURCE_MEMSET_NODE_COUNT',0,authority['memset_creator_frames'])
 return {'required':True,'proof_sha256':digest,'receipt_sha256':proof['receipt_sha256'],
  'root_run_sha256':proof['root_run_sha256'],'memset_creator_frames':authority['memset_creator_frames'],
  'source_memset_nodes':authority['source_memset_nodes'],'memset_kernel9_events_admitted':0,
  'source_role':'nonkernel_memset_type2','native_authority_inherited_from_CPU_tests':False,'model_source_creator_join_required':True}


def verify_record(record,expected,outcome,receipt_sha,input_expected,calibration=None,calibration_expected=None,calibration_sha=None,capture_calibration=None,capture_calibration_expected=None,capture_calibration_sha=None,capture_runtime_calibration=None,capture_runtime_calibration_expected=None,capture_runtime_calibration_sha=None,memset_calibration=None,memset_calibration_expected=None,memset_calibration_sha=None):
 exact(record,TOP_KEYS,'CLOSED_INDEXED_REQUEST_RECEIPT_SCHEMA')
 need(record['schema_version']=='tulshe-cupti-indexed-maya-source-gpu0-extended-v4'and record['mode']=='maya_creator_gpu0_probe','ONLY_PINNED_MAYA_PROBE_SCHEMA')
 need(type(record['unknown_activity_kind_values'])is list and record['unknown_activity_kind_values']==[],'NO_UNKNOWN_ACTIVITY_KIND_NUMERIC_DIAGNOSTICS')
 integer(record['excluded_memcpy_activity_records'],'BOUNDED_DIAGNOSTIC_ONLY_EXCLUDED_MEMCPY_RECORD_COUNT',0,524288)
 base.expected_pins(expected);check_native_outcome_gpu0(outcome,expected,'maya_creator_gpu0_probe',receipt_sha)
 for key in ('build_id','source_sha256','sdk_verified_sha256','crt_supplement_sha256','runtime_image_digest'):
  need(record[key]==expected[key],'EXTERNAL_REQUEST_BUILD_SOURCE_SDK_IMAGE_BINDINGS')
 exact(record['sdk'],SDK_KEYS,'CLOSED_REQUEST_SDK_SCHEMA')
 for key in ('header_api_version','loaded_api_version'):integer(record['sdk'][key],'EXACT_REQUEST_SDK_ABI_INTEGER')
 need(record['sdk']=={'cupti_package':'12.8.90','runtime_package':'12.8.90','header_api_version':26,'loaded_api_version':26},'EXACT_AUTHENTICATED_REQUEST_SDK128')
 exact(record['hardware'],base.HARDWARE_KEYS,'CLOSED_REQUEST_HARDWARE_SCHEMA');h=record['hardware']
 need(h['gpu_uuid']==expected['gpu_uuid']and h['device_observed']is True and type(h['physical_device'])is int and h['physical_device']==0
      and type(h['logical_device'])is int and h['logical_device']==0 and type(h['driver_version'])is int and h['driver_version']==expected['driver_version']
      and type(h['compute_major'])is int and h['compute_major']==8 and type(h['compute_minor'])is int and h['compute_minor']==0,'OBSERVED_SINGLE_PINNED_A1000')
 integer(record['process_id'],'PRIVATE_PROCESS_IS_PID1',1,1)
 clock=record['lifecycle'];exact(clock,LIFECYCLE_KEYS,'CLOSED_NATIVE_CAPTURE_LIFECYCLE')
 for name in ('collector_start_ns','first_cuda_ns','driver_shutdown_ns','collector_finish_ns','monotonic_start_ns','monotonic_finish_ns'):integer(clock[name],'EXACT_NATIVE_CAPTURE_CLOCK',1)
 need(clock['clock']=='cupti-nanoseconds'and clock['collector_start_ns']<=clock['first_cuda_ns']<=clock['driver_shutdown_ns']<=clock['collector_finish_ns']
      and 0<=clock['monotonic_finish_ns']-clock['monotonic_start_ns']<=900*10**9,'BOUNDED_ORDERED_NATIVE_CLOCK_DOMAINS')
 need(all(clock[key]is True for key in ('collector_started_before_cuda','driver_shutdown_observed','final_flush_confirmed','subscriber_exclusive'))
      and clock['cancelled']is False and clock['write_error']is False,'COMPLETE_UNINTERRUPTED_SINGLE_SUBSCRIBER_CAPTURE')
 close=record['closing'];exact(close,CLOSING_KEYS,'NO_OLD_INACTIVE_RESET_OR_FINAL_SYNC_CLOSING_CLAIMS')
 need(type(close['python_status'])is int and close['python_status']==0 and close['main_returned']is True and close['post_close_launch_guard']is True,
      'NORMAL_PYTHON_MAIN_RETURN_AND_RETAINED_POSTCLOSE_GUARD')
 for key,wanted in (('observer_primary_retains',2),('observer_primary_releases',2),('observer_references_outstanding',0),('contexts_created',1),('contexts_destroyed',1)):
  integer(close[key],'EXACT_OWNED_OBSERVER_AND_CONTEXT_LIFETIME_COUNTS',wanted,wanted)
 need(close['runtime_owned_references_modified']is False and close['primary_reset_attempted']is False
      and close['driver_probe_api']=='cuCtxGetCurrent'and type(close['driver_probe_status'])is int and close['driver_probe_status']==4
      and type(close['expected_driver_shutdown_status'])is int and close['expected_driver_shutdown_status']==4,
      'OWNED_REFERENCES_ONLY_AND_OBSERVED_DRIVER_SHUTDOWN_WITHOUT_RESET')
 for key in ('invalid_records','zero_timestamps','parser_errors','unknown_activity_kinds','late_launches','unsupported_launch_modes'):
  need(type(record[key])is int and record[key]==0,'NO_UNQUALIFIED_CAPTURE_OR_LAUNCH_ERRORS')
 need(type(record['errors'])is list and record['errors']==[]and record['supported_host_kernel_trace_complete']is True
      and record['full_request_kernel_time_established']is False and record['model_request_qualified']is False,'SUPPORTED_PROBE_ONLY_WITHOUT_MODEL_OR_COST_AUTHORITY')
 need(record['node_type_policy']=='closed_captured_driver_creators_plus_historical_source_clones'and record['copy_activity_collected']is False and record['copy_intervals_excluded_from_kernel_union']is True
  and record['total_physical_gpu_work_established']is False and record['scope']=='maya_application_host_kernel_union','KERNEL_ONLY_APPLICATION_SCOPE_WITHOUT_COPY_OR_PHYSICAL_AUTHORITY')
 joins=numeric.verify_numeric(record);buffers=loss_buffers(record);apis=api_results(record,joins)
 calibration_result=check_calibration(calibration,calibration_expected,calibration_sha,expected,joins)
 capture_result=check_capture_calibration(capture_calibration,capture_calibration_expected,capture_calibration_sha,expected,joins,calibration)
 capture_runtime_result=check_capture_runtime_calibration(capture_runtime_calibration,capture_runtime_calibration_expected,capture_runtime_calibration_sha,expected,joins,calibration)
 memset_result=check_memset_calibration(memset_calibration,memset_calibration_expected,memset_calibration_sha,expected,joins,calibration)
 runtime=record['runtime_api'];exact(runtime,('version','entry_callbacks','exit_callbacks'),'CLOSED_RUNTIME_CALLBACK_COUNTS')
 for key in runtime:integer(runtime[key],'EXACT_RUNTIME_COUNTER_INTEGER',0,numeric.UINT32)
 need(runtime['version']==12080 and runtime['entry_callbacks']==runtime['exit_callbacks']
      and runtime['entry_callbacks']>=joins['launch_aliases']['nested_runtime_enqueue_calls'],'BALANCED_SUPPORTED_RUNTIME_ENQUEUE_CALLBACKS')
 request_result=request_and_process_pins(record,input_expected,clock)
 return {'schema_version':'independent-indexed-maya-source-gpu0-extended-verification-v5','extended_launch_calibration':calibration_result,'captured_extended_calibration':capture_result,'captured_runtime_extended_calibration':capture_runtime_result,'captured_memset_calibration':memset_result,'excluded_memcpy_activity':{'activity_kind':1,'observed_record_count':record['excluded_memcpy_activity_records'],'payloads_retained':False,'intervals_retained_or_in_kernel_union':False,'complete_copy_coverage_established':False,'copy_role_or_graph_source_authority':False},'passed':True,'mode':'maya_creator_gpu0_probe','receipt_sha256':receipt_sha,
  'source_sha256':expected['source_sha256'],'binary_sha256':expected['binary_sha256'],'sdk_verified_sha256':expected['sdk_verified_sha256'],
  'physical_device':0,'numeric_ledger':joins,'buffers':buffers,'api_results':apis,'input_and_process_scope':request_result,
  'full_request_kernel_time_established':False,'model_request_qualified':False,'total_physical_gpu_work_established':False,'actual_fiat_cost':None,'cryptographic_origin_authenticated':False,
  'scope':'Maya GPU0 candidate with externally pinned input/assets/fence/adapter, closed captured Driver creator source types, historical clones, dynamic indexed supported single-process kernel enqueues and a separately identified ordinary-atexit diagnostic. Model-associated union includes initialization/cleanup; whole-process child scope, model result acceptance, cost and production qualification remain unestablished.'}

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 for name in ('receipt','expected','root-run','input-expected','calibration','calibration-expected','capture-calibration','capture-calibration-expected','capture-runtime-calibration','capture-runtime-calibration-expected','memset-calibration','memset-calibration-expected'):
  parser.add_argument('--'+name,type=Path,required=True);parser.add_argument('--'+name+'-sha256',required=True)
 parser.add_argument('--output',type=Path,required=True);args=parser.parse_args(argv)
 paths=[(getattr(args,name.replace('-','_')),getattr(args,name.replace('-','_')+'_sha256'))
  for name in ('receipt','expected','root-run','input-expected','calibration','calibration-expected','capture-calibration','capture-calibration-expected','capture-runtime-calibration','capture-runtime-calibration-expected','memset-calibration','memset-calibration-expected')]
 values=[document(path,digest)for path,digest in paths]
 source_paths=[Path(__file__).resolve(),HERE/'extended_numeric_v5.py',HERE/'calibration_verification_v2.py',HERE/'calibration_verification_v4b.py',HERE/'calibration_verification_v5.py',
  BASE_PATH,numeric.BASE,parent.C/'cupti_control/receipt.py',HERE/'extended_verification.py',HERE/'extended_numeric.py']
 source_hashes={str(path):sha(base.source_bytes(path))for path in source_paths}
 result=verify_record(*values[:3],args.receipt_sha256,values[3],values[4],values[5],args.calibration_sha256,values[6],values[7],args.capture_calibration_sha256,values[8],values[9],args.capture_runtime_calibration_sha256,values[10],values[11],args.memset_calibration_sha256)
 for path,digest in paths:need(sha(private_bytes(path))==digest,'REQUEST_INPUT_CHANGED_DURING_INDEPENDENT_VERIFICATION')
 for path in source_paths:need(sha(base.source_bytes(path))==source_hashes[str(path)],'INDEPENDENT_SOURCE_CHANGED_DURING_VERIFICATION')
 result.update(verifier_sha256=source_hashes[str(Path(__file__).resolve())],
  numeric_verifier_sha256=source_hashes[str(HERE/'extended_numeric_v5.py')],
  calibration_verifier_sha256=source_hashes[str(HERE/'calibration_verification_v2.py')],
  captured_runtime_calibration_verifier_sha256=source_hashes[str(HERE/'calibration_verification_v4b.py')],
  memset_calibration_verifier_sha256=source_hashes[str(HERE/'calibration_verification_v5.py')],
  frozen_parent_verifier_sha256=BASE_SOURCE_SHA,frozen_parent_numeric_sha256=numeric.BASE_SHA,
  input_expectations_sha256=args.input_expected_sha256,expectations_sha256=args.expected_sha256,
  root_run_sha256=args.root_run_sha256,cuda_library_loads=0,torch_imports=0,resource_calls=0)
 base.write_new(args.output,result)
 print(json.dumps({'passed':True,'output_sha256':sha(private_bytes(args.output)),
  'full_request_kernel_time_established':False,'model_request_qualified':False},sort_keys=True))

if __name__=='__main__':
 try:main()
 except Exception as error:
  code=str(error)if isinstance(error,(Refused,parent.Refused,base.Refused))else type(error).__name__
  print(json.dumps({'passed':False,'reason':code,'original_evidence_preserved':True,'resource_calls':0}),flush=True)
  raise SystemExit(2)
