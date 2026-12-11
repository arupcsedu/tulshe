"""Synthetic third calibration, complete receipt and excluded-copy counter controls."""
import ast,copy,importlib.util
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parent

def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
v=load(HERE/'extended_verification_v4.py','extended_v4_full_cpu')
old=load(HERE/'test_extended_verification_v3.py','frozen_v3_model_fixture')
c=load(HERE/'test_calibration_verification_v4b.py','runtime_v4b_fixture')

def runtime_proof():
 r,e,o=c.old.fixture();e.update(source_sha256='6'*64,binary_sha256='7'*64,build_id='8'*64);o['binary_sha256']=e['binary_sha256']
 digest=v.sha(v.packed(r));o['receipt_sha256']=digest
 return c.c.verify_record(r,e,o,digest,'4'*64,'5'*64)

def pins(proof):
 return {'schema_version':'tulshe-maya-captured-runtime-extended-native-calibration-pins-v1',
  'proof_sha256':v.sha(v.packed(proof)),'receipt_sha256':proof['receipt_sha256'],'root_run_sha256':proof['root_run_sha256'],
  'control_source_sha256':proof['source_sha256'],'control_binary_sha256':proof['binary_sha256'],
  'control_build_id':proof['build_id'],'verifier_sha256':proof['verifier_sha256']}

def bundle(runtime=True,extended=True):
 args=list(old.bundle(extended));r=args[0]
 r['schema_version']='tulshe-cupti-indexed-maya-source-gpu0-extended-v3';r['excluded_memcpy_activity_records']=0
 if runtime:
  old.f.old.old.scale_sequences(r)
  row=next(row for row in r['launches']if row['driver_cbid']==652)
  row.update(runtime_cbid=430,runtime_correlation_id=row['driver_correlation_id'],runtime_result=0,
   runtime_entry_sequence=row['driver_entry_sequence']-1,runtime_exit_sequence=row['driver_exit_sequence']+1)
  r['runtime_api']['entry_callbacks']+=1;r['runtime_api']['exit_callbacks']+=1
  next(row for row in r['api_results']if row['operation']=='RUNTIME_STREAM_ID_ERROR')['calls']+=1
 args[3]=v.sha(v.packed(r));args[2]['receipt_sha256']=args[3]
 proof=runtime_proof();p=pins(proof);return(*args,proof,p,p['proof_sha256'])

class TripleCalibrationControls(unittest.TestCase):
 def test_actual_composition_needs_all_three_separate_roots_and_exact_model_joins(self):
  result=v.verify_record(*bundle());self.assertTrue(result['passed'])
  self.assertTrue(result['captured_runtime_extended_calibration']['required'])
  self.assertTrue(result['captured_runtime_extended_calibration']['model_source_creator_join_required'])
  self.assertEqual(result['numeric_ledger']['source_creator_authority']['captured_extended_runtime_creator_frames'],1)
  self.assertEqual(result['numeric_ledger']['metrics']['extended_graph_activity_geometry_matches'],4)
  self.assertFalse(result['model_request_qualified']);self.assertFalse(result['full_request_kernel_time_established'])

 def test_driver_only_capture_does_not_borrow_runtime_composition_authority(self):
  args=list(bundle(False));args[11:]=[None,None,None]
  result=v.verify_record(*args);self.assertFalse(result['captured_runtime_extended_calibration']['required'])

 def test_missing_any_native_calibration_root_is_refused(self):
  for indices in ((5,6,7),(8,9,10),(11,12,13)):
   args=list(bundle())
   for i in indices:args[i]=None
   with self.subTest(indices=indices),self.assertRaises(ValueError):v.verify_record(*args)

 def test_separate_driver_capture_proof_cannot_replace_runtime_capture(self):
  args=list(bundle());args[11]=copy.deepcopy(args[8]);args[12]=pins(args[11]);args[13]=args[12]['proof_sha256']
  with self.assertRaises(ValueError):v.verify_record(*args)

 def test_third_control_keeps_its_own_source_binary_and_build_pins(self):
  args=list(bundle());self.assertNotEqual(args[11]['binary_sha256'],args[5]['binary_sha256'])
  self.assertTrue(v.verify_record(*args)['passed'])
  for key in ('source_sha256','binary_sha256','build_id','receipt_sha256','root_run_sha256'):
   args=list(bundle());args[11][key]='f'*64;args[13]=v.sha(v.packed(args[11]));args[12]['proof_sha256']=args[13]
   with self.subTest(key=key),self.assertRaises(ValueError):v.verify_record(*args)

 def test_third_control_hardware_sdk_verifier_policy_and_observations_are_exact(self):
  for change in ('hardware','verifier','authority','observations'):
   args=list(bundle())
   if change=='hardware':args[11]['gpu_uuid']='GPU-other'
   elif change=='verifier':args[11]['verifier_sha256']='f'*64
   elif change=='authority':args[11]['numeric_policy']['model_captured_extended_runtime_creator_authority']=True
   else:args[11]['api_activity_join_observations']['outer_runtime_api_activities']=False
   args[12]=pins(args[11]);args[13]=args[12]['proof_sha256']
   with self.subTest(change=change),self.assertRaises(ValueError):v.verify_record(*args)

 def test_excluded_copy_counter_is_bounded_diagnostic_and_cannot_change_kernel_union(self):
  args=list(bundle());before=v.verify_record(*args)['numeric_ledger']['metrics']['kernel_union_ns']
  for count in (0,1,524288):
   args[0]['excluded_memcpy_activity_records']=count;result=v.verify_record(*args)
   self.assertEqual(result['numeric_ledger']['metrics']['kernel_union_ns'],before)
   self.assertEqual(result['excluded_memcpy_activity']['observed_record_count'],count)
   self.assertFalse(result['excluded_memcpy_activity']['complete_copy_coverage_established'])
   self.assertFalse(result['excluded_memcpy_activity']['copy_role_or_graph_source_authority'])
  for count in (-1,524289,2**32,True,1.0,None):
   args[0]['excluded_memcpy_activity_records']=count
   with self.subTest(count=count),self.assertRaises(ValueError):v.verify_record(*args)

 def test_copy_counter_schema_does_not_make_unknown_kind48_acceptable(self):
  for kind in (1,48):
   args=list(bundle());args[0]['unknown_activity_kinds']=kind;args[0]['excluded_memcpy_activity_records']=1
   with self.subTest(kind=kind),self.assertRaises(ValueError):v.verify_record(*args)
  args=list(bundle());args[0].pop('excluded_memcpy_activity_records')
  with self.assertRaises(ValueError):v.verify_record(*args)

 def test_capture_runtime_metadata_nesting_geometry_and_creator_joins_remain_required(self):
  for change in ('entry','correlation','creator','geometry'):
   args=list(bundle());row=next(row for row in args[0]['launches']if row['driver_cbid']==652)
   if change=='entry':row['runtime_entry_sequence']=row['driver_entry_sequence']
   elif change=='correlation':row['runtime_correlation_id']+=1
   elif change=='creator':next(f for f in args[0]['creator_provenance']['frames']if f['driver_cbid']==652)['enter_sequence']-=1
   else:next(k for k in args[0]['kernels']if k['graph_node_id']==200)['execution_config']['grid']=[2,1,1]
   with self.subTest(change=change),self.assertRaises(ValueError):v.verify_record(*args)

 def test_original_receipt_AST_retains_only_schemas_calibration_joins_and_diagnostic_counter_changes(self):
  parent=ast.parse(v.BASE_PATH.read_text());own=ast.parse((HERE/'extended_verification_v4.py').read_text())
  original=next(x for x in parent.body if isinstance(x,ast.FunctionDef)and x.name=='verify_record')
  derived=copy.deepcopy(next(x for x in own.body if isinstance(x,ast.FunctionDef)and x.name=='verify_record'))
  derived.args.args=derived.args.args[:5];derived.args.defaults=[]
  derived.body=[x for x in derived.body if not(isinstance(x,ast.Assign)and any(isinstance(t,ast.Name)and t.id in('calibration_result','capture_result','capture_runtime_result')for t in x.targets))and not(isinstance(x,ast.Expr)and isinstance(x.value,ast.Call)and isinstance(x.value.func,ast.Name)and x.value.func.id=='integer'and any(isinstance(a,ast.Constant)and a.value=='BOUNDED_DIAGNOSTIC_ONLY_EXCLUDED_MEMCPY_RECORD_COUNT'for a in x.value.args))]
  class Restore(ast.NodeTransformer):
   def visit_Constant(self,node):
    changes={'tulshe-cupti-indexed-maya-source-gpu0-extended-v3':'tulshe-cupti-indexed-maya-source-gpu0-v1','independent-indexed-maya-source-gpu0-extended-verification-v4':'independent-indexed-maya-source-gpu0-verification-v1'}
    if type(node.value)is str and node.value in changes:node.value=changes[node.value]
    return node
   def visit_Dict(self,node):
    self.generic_visit(node);keep=[i for i,k in enumerate(node.keys)if not(isinstance(k,ast.Constant)and k.value in('extended_launch_calibration','captured_extended_calibration','captured_runtime_extended_calibration','excluded_memcpy_activity'))]
    node.keys,node.values=[node.keys[i]for i in keep],[node.values[i]for i in keep];return node
  self.assertEqual(ast.dump(Restore().visit(derived),include_attributes=False),ast.dump(original,include_attributes=False))

if __name__=='__main__':unittest.main()
