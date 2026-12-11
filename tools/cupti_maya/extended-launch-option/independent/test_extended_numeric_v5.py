"""Synthetic explicit memset source role; no native source authority from fixtures."""
import ast,copy,importlib.util
from pathlib import Path
import unittest
HERE=Path(__file__).resolve().parent

def load(path,name):
 s=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
n=load(HERE/'extended_numeric_v5.py','memset_numeric_v5_cpu')
old=load(HERE/'test_extended_verification_v4.py','v4_fixture_for_memset_cpu')

def fixture(memset=True,runtime=True):
 r=old.bundle(runtime)[0]
 r['schema_version']='tulshe-cupti-indexed-maya-source-gpu0-extended-v4'
 r['unknown_activity_kind_values']=[]
 r['creator_provenance']['policy']='captured_driver_307_652_kernel_281_memcpy_216_memset'
 r['source_authority']['memory_bytes']=15597728
 if not memset:return r
 old.old.f.old.old.scale_sequences(r);scale=10 if runtime else 1
 frame=copy.deepcopy(next(f for f in r['creator_provenance']['frames']if f['driver_cbid']==281))
 frame.update(driver_cbid=216,correlation_id=503,node_id=103,derived_node_type=2,
  enter_sequence=930*scale,created_sequence=940*scale,exit_sequence=950*scale)
 source=copy.deepcopy(r['graph_nodes'][0]);source.update(node_id=103,node_type=2,created_sequence=940*scale,source_node_id=103)
 clone=copy.deepcopy(next(x for x in r['graph_nodes']if x['node_id']==200));clone.update(node_id=204,node_type=2,
  original_node_id=103,source_node_id=103,created_sequence=1080*scale,cloned_sequence=1090*scale)
 r['graph_nodes'].extend([source,clone]);r['graph_nodes'].sort(key=lambda x:x['created_sequence'])
 r['creator_provenance']['frames'].append(frame)
 r['creator_provenance']['frame_count']+=1;r['creator_provenance']['binding_count']+=1
 r['source_authority']['resource_nodes']+=2
 raw=copy.deepcopy(next(x for x in r['raw_resource_observations']if x['callback_id']==13 and x['node_id']==101))
 raw.update(node_id=103,driver_origin_cbid=216,driver_origin_correlation_id=503,sequence=940*scale)
 create=copy.deepcopy(next(x for x in r['raw_resource_observations']if x['callback_id']==13 and x['node_id']==200));create.update(node_id=204,sequence=1080*scale)
 cloned=copy.deepcopy(next(x for x in r['raw_resource_observations']if x['callback_id']==20 and x['node_id']==200));cloned.update(node_id=204,original_node_id=103,sequence=1090*scale)
 r['raw_resource_observations'].extend([raw,create,cloned]);r['raw_resource_observations'].sort(key=lambda x:x['sequence'])
 changes={'CREATOR_STREAM_ID_ERROR':2,'GRAPH_NODE_ID_ERROR':3,'GRAPH_ID_ERROR':3,'GRAPH_ORIGINAL_NODE_ID_ERROR':1}
 for row in r['api_results']:row['calls']+=changes.get(row['operation'],0)
 return r

class MemsetSourceNumericControls(unittest.TestCase):
 def test_type2_has_exact_closed216_source_and_clone_but_zero_kernel_budget(self):
  before=n.verify_numeric(fixture(False));r=fixture();unchanged=copy.deepcopy(r);result=n.verify_numeric(r)
  self.assertEqual(r,unchanged);self.assertEqual(result['metrics']['kernel_events'],26)
  self.assertEqual(result['metrics']['kernel_union_ns'],before['metrics']['kernel_union_ns'])
  self.assertEqual(result['source_creator_authority']['source_copy_nodes'],1)
  self.assertEqual(result['source_creator_authority']['source_memset_nodes'],1)
  self.assertEqual(result['source_creator_authority']['memset_creator_frames'],1)
  self.assertTrue(result['source_creator_authority']['external_native_memset_source_calibration_required'])
  self.assertFalse(result['model_request_qualified'])

 def test_memset_source_cannot_receive_a_kernel9_activity(self):
  r=fixture();next(k for k in r['kernels']if k['graph_node_id']==200)['graph_node_id']=204
  with self.assertRaisesRegex(ValueError,'ACTIVITY_CLONE_ROOT_IN_REPLAY_KERNEL_SOURCE_SET'):n.verify_numeric(r)

 def test_type2_is_not_a_type1_copy_or_type0_kernel(self):
  for field,value in(('driver_cbid',281),('derived_node_type',1),('derived_node_type',0)):
   r=fixture();next(f for f in r['creator_provenance']['frames']if f['driver_cbid']==216)[field]=value
   with self.subTest(field=field,value=value),self.assertRaises(ValueError):n.verify_numeric(r)

 def test_memset_creator_cannot_borrow_raw_type_or_another_origin(self):
  r=fixture();next(x for x in r['raw_resource_observations']if x['node_id']==103)['driver_origin_cbid']=281
  with self.assertRaises(ValueError):n.verify_numeric(r)

 def test_memset_creator_is_not_a_kernel_enqueue(self):
  r=fixture();row=copy.deepcopy(r['launches'][0]);frame=next(f for f in r['creator_provenance']['frames']if f['driver_cbid']==216)
  row.update(driver_cbid=216,context_id=frame['context_id'],correlation_id=503,driver_correlation_id=503)
  r['launches'].append(row)
  with self.assertRaises(ValueError):n.verify_numeric(r)

 def test_memset_frame_closure_status_global_sequences_and_source_order_are_required(self):
  for key,value in(('closed',0),('status',1),('enter_sequence',0),('exit_sequence',10**10)):
   r=fixture();next(f for f in r['creator_provenance']['frames']if f['driver_cbid']==216)[key]=value
   with self.subTest(key=key),self.assertRaises(ValueError):n.verify_numeric(r)

 def test_old_creator_policy_cannot_implicitly_gain_memset_role(self):
  r=fixture();r['creator_provenance']['policy']='captured_driver_307_652_kernel_281_memcpy'
  with self.assertRaises(ValueError):n.verify_numeric(r)

 def test_graph_helper_is_exact_frozen_parent_except_explicit_allowed_role2(self):
  own=ast.parse((HERE/'extended_numeric_v5.py').read_text());parent=ast.parse(n.BASE.read_text())
  derived=copy.deepcopy(next(x for x in own.body if isinstance(x,ast.FunctionDef)and x.name=='graph_resources'))
  expected=next(x for x in parent.body if isinstance(x,ast.FunctionDef)and x.name=='graph_resources')
  class Restore(ast.NodeTransformer):
   def visit_Tuple(self,node):
    self.generic_visit(node)
    if [x.value for x in node.elts if isinstance(x,ast.Constant)]==[0,1,2]:node.elts=node.elts[:2]
    return node
  self.assertEqual(ast.dump(Restore().visit(derived),include_attributes=False),ast.dump(expected,include_attributes=False))

if __name__=='__main__':unittest.main()
