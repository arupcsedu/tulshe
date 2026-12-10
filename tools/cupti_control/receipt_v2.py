"""CPU-only sibling reconciliation for authenticated CREATED -> CLONED records.

The frozen v1 verifier and every original receipt remain unchanged. All v1
source/hardware/drain/drop/launch/count/union checks still run. This adapter only
normalizes one ordered resource notification refinement for the same node.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,os,sys,types
from pathlib import Path

HERE=Path(__file__).resolve().parent
BASE_SHA='a8439230f76f754ee037ab7719fa8676bcee6c013fc97a0ec6d9439514578048'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def frozen_base():
 path=HERE/'receipt.py';raw=path.read_bytes()
 if sha(raw)!=BASE_SHA:raise RuntimeError('FROZEN_V1_VERIFIER_CHANGED')
 module=types.ModuleType('tulshe_frozen_control_v1');module.__file__=str(path)
 exec(compile(raw,str(path),'exec'),module.__dict__)
 if module.source_bytes(path)!=raw:raise RuntimeError('FROZEN_V1_VERIFIER_CHANGED')
 return module
base=frozen_base()
Refused=base.Refused;need=base.need;packed=base.packed;private_bytes=base.private_bytes
pinned_document=base.pinned_document;write_new=base.write_new

def canonical_nodes(rows):
 need(type(rows)is list and len(rows)<=base.MAX_EVENTS,'BOUNDED_RESOURCE_NOTIFICATION_LEDGER')
 groups={};order=[]
 for ordinal,row in enumerate(rows):
  base.exact_keys(row,base.NODE_KEYS,'EXACT_RESOURCE_NOTIFICATION_SCHEMA')
  for key in('graph_id','node_id','original_node_id','node_type'):base.integer(row[key],'EXACT_NUMERIC_RESOURCE_NOTIFICATION')
  need(row['graph_id']>0 and row['node_id']>0 and row['node_type']==0 and type(row['cloned'])is bool,'CONTROL_KERNEL_RESOURCE_NOTIFICATIONS_ONLY')
  key=(row['graph_id'],row['node_id'])
  if key not in groups:groups[key]=[];order.append(key)
  groups[key].append((ordinal,row));need(len(groups[key])<=2,'TOO_MANY_NOTIFICATIONS_FOR_ONE_NODE')
 canonical=[];refinements=[]
 for key in order:
  entries=groups[key]
  if len(entries)==1:canonical.append(copy.deepcopy(entries[0][1]));continue
  (first_ordinal,created),(last_ordinal,cloned)=entries
  need(created['cloned']is False and created['original_node_id']==0 and cloned['cloned']is True and cloned['original_node_id']>0
       and created['graph_id']==cloned['graph_id']and created['node_id']==cloned['node_id']and created['node_type']==cloned['node_type'],
       'ONLY_ORDERED_CREATED_THEN_AUTHENTIC_CLONED_REFINEMENT')
  canonical.append(copy.deepcopy(cloned));refinements.append({'graph_id':key[0],'node_id':key[1],'created_ordinal':first_ordinal,
    'cloned_ordinal':last_ordinal,'original_node_id':cloned['original_node_id']})
 # The original v1 graph verifier subsequently requires every clone to resolve
 # to exactly one un-cloned original in a different registered graph. It also
 # checks all three original nodes on every one of the four actual launches.
 return canonical,{'raw_resource_notifications':len(rows),'canonical_resource_nodes':len(canonical),
   'created_then_cloned_refinements':refinements,'notification_order_preserved':True}

def execution_grid_identity(kernels):
 seen=set();grid_replays={}
 for kernel in kernels:
  key=(kernel['context_id'],kernel['correlation_id'],kernel['grid_id'])
  need(key not in seen,'DUPLICATE_GRID_WITHIN_ONE_CANONICAL_EXECUTION');seen.add(key)
  grid_replays.setdefault((kernel['context_id'],kernel['grid_id']),set()).add(kernel['correlation_id'])
 return {'execution_grid_pairs':len(seen),'grid_ids_reused_across_distinct_launches':sum(len(value)>1 for value in grid_replays.values()),
  'grid_identity_scope':'context plus canonical execution correlation plus grid; graph replays may reuse grid IDs'}

def verify_record(record,expected,outcome,receipt_sha):
 original=copy.deepcopy(record);legacy_verdict={}
 try:
  result=base.verify_record(record,expected,outcome,receipt_sha);legacy_verdict={'passed':True,'reason':None}
 except Refused as error:
  if str(error)!='DUPLICATE_GRAPH_NODE_REGISTRATION':raise
  legacy_verdict={'passed':False,'reason':str(error)}
  normalized,normalization=canonical_nodes(record['graph_nodes'])
  view=copy.deepcopy(record);view['graph_nodes']=normalized
  result=base.verify_record(view,expected,outcome,receipt_sha)
 else:
  _nodes,normalization=canonical_nodes(record['graph_nodes'])
  need(_nodes==record['graph_nodes'],'NO_REFINEMENT_IF_FROZEN_V1_ALREADY_PASSED')
 grid_metrics=execution_grid_identity(record['kernels'])
 need(record==original,'ORIGINAL_INPUT_OBJECT_PRESERVED')
 result.update(schema_version='independent-cupti-control-verification-v2',
   frozen_v1_verifier_sha256=BASE_SHA,frozen_v1_evaluation_of_original_record=legacy_verdict,
   resource_notification_normalization=normalization,execution_grid_identity=grid_metrics,
   normalized_resource_nodes_sha256=sha(packed(canonical_nodes(record['graph_nodes'])[0])),
   original_receipt_sha256=receipt_sha,original_receipt_bytes_or_outcomes_modified=False,
   native_control_replayed=False,
   reconciliation_scope='Only ordered CREATED then CLONED notifications for the same authenticated resource identity are refined; every v1 check is retained. Resource definitions are not execution events.')
 return result

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 for name in('receipt','expected','root-run'):
  parser.add_argument('--'+name,type=Path,required=True);parser.add_argument('--'+name+'-sha256',required=True)
 parser.add_argument('--output',type=Path,required=True);args=parser.parse_args(argv);os.umask(0o077)
 record,record_sha=pinned_document(args.receipt,args.receipt_sha256)
 expected,expected_sha=pinned_document(args.expected,args.expected_sha256)
 outcome,outcome_sha=pinned_document(args.root_run,args.root_run_sha256)
 result=verify_record(record,expected,outcome,record_sha)
 result.update(verifier_sha256=sha(base.source_bytes(Path(__file__).resolve())),expectations_sha256=expected_sha,root_run_sha256=outcome_sha,
  filesystem_reads_only_for_inputs=True,cuda_library_loads=0,subprocess_service_http_or_sql_calls=0)
 for filename,checksum in((args.receipt,record_sha),(args.expected,expected_sha),(args.root_run,outcome_sha)):
  need(sha(private_bytes(filename))==checksum,'INPUT_CHANGED_DURING_VERIFICATION')
 need(sha(base.source_bytes(HERE/'receipt.py'))==BASE_SHA,'FROZEN_V1_VERIFIER_CHANGED')
 write_new(args.output,result)
 print(json.dumps({'passed':True,'mode':result['mode'],'control_capture_complete':result['control_capture_complete'],
   'full_request_kernel_time_established':False,'native_control_replayed':False,'output_sha256':sha(private_bytes(args.output))},sort_keys=True))

if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'passed':False,'reason':str(error)if isinstance(error,Refused)else type(error).__name__,
   'existing_evidence_preserved':True,'cuda_library_loads':0,'subprocess_service_http_or_sql_calls':0}),file=sys.stderr);sys.exit(1)
