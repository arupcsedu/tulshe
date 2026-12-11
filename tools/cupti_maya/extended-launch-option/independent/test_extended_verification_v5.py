"""Synthetic fourth native root and explicit nonkernel memset receipt controls."""
import ast,copy,importlib.util
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parent

def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
v=load(HERE/'extended_verification_v5.py','memset_model_v5_cpu')
f=load(HERE/'test_extended_numeric_v5.py','memset_model_v5_numeric_fixture')
c=load(HERE/'test_calibration_verification_v5.py','memset_model_v5_control_fixture')

def memset_proof():
 r,e,o=c.fixture();e.update(source_sha256='a'*64,binary_sha256='b'*64,build_id='c'*64);o['binary_sha256']=e['binary_sha256']
 digest=v.sha(v.packed(r));o['receipt_sha256']=digest
 return c.c.verify_record(r,e,o,digest,'4'*64,'5'*64)

def pins(proof):
 return {'schema_version':'tulshe-maya-captured-memset-kernel-native-calibration-pins-v1',
  'proof_sha256':v.sha(v.packed(proof)),'receipt_sha256':proof['receipt_sha256'],'root_run_sha256':proof['root_run_sha256'],
  'control_source_sha256':proof['source_sha256'],'control_binary_sha256':proof['binary_sha256'],
  'control_build_id':proof['build_id'],'verifier_sha256':proof['verifier_sha256']}

def bundle(memset=True,runtime=True):
 args=list(f.old.bundle(runtime));r=f.fixture(memset,runtime);args[0]=r
 args[3]=v.sha(v.packed(r));args[2]['receipt_sha256']=args[3]
 proof=memset_proof();p=pins(proof);return(*args,proof,p,p['proof_sha256'])

class FourCalibrationControls(unittest.TestCase):
 def test_all_four_roots_and_exact_role2_model_joins_are_required(self):
  result=v.verify_record(*bundle());self.assertTrue(result['passed'])
  self.assertTrue(result['captured_memset_calibration']['required'])
  self.assertEqual(result['captured_memset_calibration']['source_role'],'nonkernel_memset_type2')
  self.assertEqual(result['captured_memset_calibration']['memset_kernel9_events_admitted'],0)
  self.assertEqual(result['numeric_ledger']['metrics']['kernel_events'],26)
  self.assertFalse(result['model_request_qualified']);self.assertFalse(result['total_physical_gpu_work_established'])

 def test_absent_memset_role_does_not_borrow_fourth_root_authority(self):
  args=list(bundle(False));args[14:]=[None,None,None]
  result=v.verify_record(*args);self.assertFalse(result['captured_memset_calibration']['required'])

 def test_missing_any_required_root_is_refused(self):
  for indices in ((5,6,7),(8,9,10),(11,12,13),(14,15,16)):
   args=list(bundle())
   for i in indices:args[i]=None
   with self.subTest(indices=indices),self.assertRaises(ValueError):v.verify_record(*args)

 def test_prior_capture_proof_cannot_replace_memset_source_type_query(self):
  args=list(bundle());args[14]=copy.deepcopy(args[11]);args[15]=pins(args[14]);args[16]=args[15]['proof_sha256']
  with self.assertRaises(ValueError):v.verify_record(*args)

 def test_fourth_proof_has_separate_exact_source_binary_build_root_and_receipt_pins(self):
  self.assertTrue(v.verify_record(*bundle())['passed'])
  for key in('source_sha256','binary_sha256','build_id','receipt_sha256','root_run_sha256'):
   args=list(bundle());args[14][key]='f'*64;args[16]=v.sha(v.packed(args[14]));args[15]['proof_sha256']=args[16]
   with self.subTest(key=key),self.assertRaises(ValueError):v.verify_record(*args)

 def test_memset_control_hardware_verifier_type_kernel_count_and_authority_are_exact(self):
  for change in('hardware','verifier','node_type','kernel_count','authority','api_observation'):
   args=list(bundle())
   if change=='hardware':args[14]['gpu_uuid']='GPU-other'
   elif change=='verifier':args[14]['verifier_sha256']='f'*64
   elif change=='node_type':args[14]['numeric_policy']['queried_memset_node_type']=1
   elif change=='kernel_count':args[14]['numeric_policy']['memset_kernel9_executions']=1
   elif change=='authority':args[14]['numeric_policy']['model_memset_source_authority_inherited']=True
   else:args[14]['api_activity_join_observations']['standalone_driver_api_activities']=True
   args[15]=pins(args[14]);args[16]=args[15]['proof_sha256']
   with self.subTest(change=change),self.assertRaises(ValueError):v.verify_record(*args)

 def test_numeric_unknown_kind_diagnostics_are_an_exact_empty_list(self):
  for value in(None,{},0,False,(),[0],[1],[2],[48]):
   args=list(bundle());args[0]['unknown_activity_kind_values']=value
   with self.subTest(value=value),self.assertRaises(ValueError):v.verify_record(*args)
  args=list(bundle());args[0].pop('unknown_activity_kind_values')
  with self.assertRaises(ValueError):v.verify_record(*args)

 def test_actual_new_top_key_set_is_closed_and_old_schema_not_implicitly_promoted(self):
  args=list(bundle());self.assertEqual(set(args[0]),set(v.TOP_KEYS))
  args[0]['schema_version']='tulshe-cupti-indexed-maya-source-gpu0-extended-v3'
  with self.assertRaises(ValueError):v.verify_record(*args)
  args=list(bundle());args[0]['memset_time_ns']=1
  with self.assertRaises(ValueError):v.verify_record(*args)

 def test_memset_source_cannot_add_kernel_budget_even_with_accepted_control_root(self):
  args=list(bundle());next(k for k in args[0]['kernels']if k['graph_node_id']==200)['graph_node_id']=204
  with self.assertRaises(ValueError):v.verify_record(*args)

 def test_original_receipt_body_has_only_schemas_four_roots_and_diagnostics_changes(self):
  parent=ast.parse(v.BASE_PATH.read_text());own=ast.parse((HERE/'extended_verification_v5.py').read_text())
  original=next(x for x in parent.body if isinstance(x,ast.FunctionDef)and x.name=='verify_record')
  derived=copy.deepcopy(next(x for x in own.body if isinstance(x,ast.FunctionDef)and x.name=='verify_record'))
  derived.args.args=derived.args.args[:5];derived.args.defaults=[]
  def added(node):
   if isinstance(node,ast.Assign):return any(isinstance(t,ast.Name)and t.id in('calibration_result','capture_result','capture_runtime_result','memset_result')for t in node.targets)
   if isinstance(node,ast.Expr)and isinstance(node.value,ast.Call):return any(isinstance(a,ast.Constant)and a.value in('BOUNDED_DIAGNOSTIC_ONLY_EXCLUDED_MEMCPY_RECORD_COUNT','NO_UNKNOWN_ACTIVITY_KIND_NUMERIC_DIAGNOSTICS')for a in node.value.args)
   return False
  derived.body=[x for x in derived.body if not added(x)]
  class Restore(ast.NodeTransformer):
   def visit_Constant(self,node):
    changes={'tulshe-cupti-indexed-maya-source-gpu0-extended-v4':'tulshe-cupti-indexed-maya-source-gpu0-v1','independent-indexed-maya-source-gpu0-extended-verification-v5':'independent-indexed-maya-source-gpu0-verification-v1'}
    if type(node.value)is str and node.value in changes:node.value=changes[node.value]
    return node
   def visit_Dict(self,node):
    self.generic_visit(node);keep=[i for i,k in enumerate(node.keys)if not(isinstance(k,ast.Constant)and k.value in('extended_launch_calibration','captured_extended_calibration','captured_runtime_extended_calibration','captured_memset_calibration','excluded_memcpy_activity'))]
    node.keys,node.values=[node.keys[i]for i in keep],[node.values[i]for i in keep];return node
  self.assertEqual(ast.dump(Restore().visit(derived),include_attributes=False),ast.dump(original,include_attributes=False))

if __name__=='__main__':unittest.main()
