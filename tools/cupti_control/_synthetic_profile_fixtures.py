"""Generated CPU-only test records. No captured traces or hardware authority."""
from __future__ import annotations
import importlib.util
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('public_synthetic_base_fixtures',HERE/'test_receipt.py')
fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)

def graph_refinements(record):
 for number in range(3):
  record['graph_nodes'].extend([
   {'graph_id':20,'node_id':200+number,'original_node_id':0,'node_type':0,'cloned':False},
   {'graph_id':20,'node_id':200+number,'original_node_id':100+number,'node_type':0,'cloned':True}])
 for kernel in record['kernels']:
  kernel['graph_id']=20;kernel['graph_node_id']+=100;kernel['grid_id']=kernel['graph_node_id']-198

def autofree_fixture():
 record,expected,outcome=fixtures.full_control('captured_graph');graph_refinements(record)
 record['schema_version']='tulshe-cupti-autofree-control-v1'
 record['graph_instantiation']={'calls':1,'flags':1,'result':0}
 return record,expected,outcome

def runtime_fixture(mode='eager'):
 record,expected,outcome=fixtures.full_control(mode)
 if mode=='captured_graph':graph_refinements(record)
 record['schema_version']='tulshe-cupti-runtime-control-v1'
 record['runtime_api']={'version':12080,'entry_callbacks':16 if mode=='eager'else 10,
  'exit_callbacks':16 if mode=='eager'else 10,'context_reset_confirmed':True}
 record['graph_instantiation']={'calls':0,'flags':0,'result':0}if mode=='eager'else{'calls':1,'flags':1,'result':0}
 for ordinal,row in enumerate(record['launches']):
  graph=row['kind']=='graph'
  row.update(runtime_correlation_id=2000+ordinal,driver_correlation_id=row['correlation_id'],
   runtime_cbid=311 if graph else 211,driver_cbid=514 if graph else 307,
   runtime_entry_sequence=ordinal*3+1,driver_exit_sequence=ordinal*3+2,runtime_exit_sequence=ordinal*3+3)
 operations=[]
 for row in record['api_results']:
  operations.append(row['operation'])
  extra={'ENABLE_RESOURCE_CALLBACKS_FAILED':'ENABLE_RUNTIME_CALLBACKS_FAILED',
   'ENABLE_DRIVER_ACTIVITY_FAILED':'ENABLE_RUNTIME_ACTIVITY_FAILED','DISABLE_DRIVER_FAILED':'DISABLE_RUNTIME_FAILED',
   'DISABLE_RESOURCE_CALLBACKS_FAILED':'DISABLE_RUNTIME_CALLBACKS_FAILED'}.get(row['operation'])
  if extra:operations.append(extra)
  if row['operation']=='ENABLE_DRIVER_ACTIVITY_FAILED':operations.extend('RUNTIME_STREAM_ID_ERROR'for _ in record['launches'])
 record['api_results']=[{'ordinal':ordinal,'operation':operation,'status':0}for ordinal,operation in enumerate(operations)]
 return record,expected,outcome
