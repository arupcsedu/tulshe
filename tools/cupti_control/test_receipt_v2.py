"""Private CPU-only normalization tests. No resource calls or CUDA loading."""
import copy,importlib.util
from pathlib import Path
import pytest

HERE=Path(__file__).resolve().parent
def load(name,path):
 spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module
review=load('independent_control_reconciliation_v2',HERE/'receipt_v2.py')
fixtures=load('frozen_v1_cpu_fixtures',HERE/'test_receipt.py')

def refined_graph():
 record,expected,outcome=fixtures.full_control('explicit_graph')
 for number in range(3):
  record['graph_nodes'].extend([{'graph_id':20,'node_id':200+number,'original_node_id':0,'node_type':0,'cloned':False},
   {'graph_id':20,'node_id':200+number,'original_node_id':100+number,'node_type':0,'cloned':True}])
 record['graph_nodes'].append({'graph_id':20,'node_id':299,'original_node_id':0,'node_type':0,'cloned':False})
 for kernel in record['kernels']:
  kernel['graph_id']=20;kernel['graph_node_id']+=100;kernel['grid_id']=kernel['graph_node_id']-198
 return record,expected,outcome

def verify(bundle):
 record,expected,outcome=bundle;rawsha=review.sha(review.packed(record));outcome['receipt_sha256']=rawsha
 return review.verify_record(record,expected,outcome,rawsha)

def test_ordered_created_then_cloned_refines_one_resource_without_erasing_original_record():
 bundle=refined_graph();saved=copy.deepcopy(bundle[0]);proof=verify(bundle)
 assert bundle[0]==saved and len(saved['graph_nodes'])==10
 assert proof['schema_version']=='independent-cupti-control-verification-v2'
 assert proof['frozen_v1_evaluation_of_original_record']=={'passed':False,'reason':'DUPLICATE_GRAPH_NODE_REGISTRATION'}
 assert proof['resource_notification_normalization']['raw_resource_notifications']==10
 assert proof['resource_notification_normalization']['canonical_resource_nodes']==7
 assert len(proof['resource_notification_normalization']['created_then_cloned_refinements'])==3
 assert proof['metrics']['graph_nodes']==3 and proof['metrics']['graph_replays']==4
 assert proof['execution_grid_identity']['grid_ids_reused_across_distinct_launches']==3
 assert proof['native_control_replayed']is proof['original_receipt_bytes_or_outcomes_modified']is False
 assert proof['full_request_kernel_time_established']is False

@pytest.mark.parametrize('mode',list(review.base.EXPECTED))
def test_previously_valid_v1_controls_keep_all_checks_and_scope(mode):
 proof=verify(fixtures.full_control(mode))
 assert proof['passed']is True and proof['frozen_v1_evaluation_of_original_record']['passed']is True
 assert proof['resource_notification_normalization']['created_then_cloned_refinements']==[]

@pytest.mark.parametrize('change',['reverse-order','two-created','two-cloned','third-notification','wrong-original','same-graph-parent','self-parent','wrong-type','float-id','extra-field','raw-name','missing-node','duplicate-execution-grid','missing-replay-node','unknown-graph','wrong-context','wrong-correlation','wrong-union','dropped-record','write-error','root-exit','source-pin'])
def test_only_precise_resource_refinement_is_admitted_and_all_v1_failures_still_fail(change):
 bundle=refined_graph();record,expected,outcome=bundle
 if change=='reverse-order':record['graph_nodes'][3:5]=list(reversed(record['graph_nodes'][3:5]))
 elif change=='two-created':record['graph_nodes'][4]=copy.deepcopy(record['graph_nodes'][3])
 elif change=='two-cloned':record['graph_nodes'][3]=copy.deepcopy(record['graph_nodes'][4])
 elif change=='third-notification':record['graph_nodes'].append(copy.deepcopy(record['graph_nodes'][4]))
 elif change=='wrong-original':record['graph_nodes'][4]['original_node_id']=999
 elif change=='same-graph-parent':record['graph_nodes'][4]['original_node_id']=299
 elif change=='self-parent':record['graph_nodes'][4]['original_node_id']=200
 elif change=='wrong-type':record['graph_nodes'][4]['node_type']=1
 elif change=='float-id':record['graph_nodes'][4]['node_id']=200.0
 elif change=='extra-field':record['graph_nodes'][4]['unexpected']=1
 elif change=='raw-name':record['graph_nodes'][4]['name']='No raw kernel names in this schema.'
 elif change=='missing-node':record['graph_nodes'].pop(4)
 elif change=='duplicate-execution-grid':record['kernels'][1]['grid_id']=record['kernels'][0]['grid_id']
 elif change=='missing-replay-node':record['kernels'][-1]['graph_node_id']=200
 elif change=='unknown-graph':record['kernels'][0]['graph_id']=999
 elif change=='wrong-context':record['kernels'][0]['context_id']=2
 elif change=='wrong-correlation':record['kernels'][0]['correlation_id']=999
 elif change=='wrong-union':record['qualified_control_kernel_union_ns']+=1
 elif change=='dropped-record':record['drop_reads'][0]['value']=record['dropped_total']=1
 elif change=='write-error':record['lifecycle']['write_error']=True
 elif change=='root-exit':outcome['exit_code']=1
 else:record['source_sha256']='0'*64
 with pytest.raises(review.Refused):verify(bundle)
