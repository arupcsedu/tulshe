"""Independent CPU-only runtime launch/AutoFree controls; no request authority.

The pinned published v1/v2 algorithms retain their strict private-evidence checks.
This sibling validates runtime/driver aliases then supplies a derived numeric
view to every frozen source/hardware/drain/drop/graph/count/union check.
"""
from __future__ import annotations
import argparse,copy,json,os,sys,types
from pathlib import Path
import hashlib

HERE=Path(__file__).resolve().parent
V1_SHA='a8439230f76f754ee037ab7719fa8676bcee6c013fc97a0ec6d9439514578048'
V2_SHA='e202a8042fd3830399cdfea0170415e3700734dc4c5fce3767fab2635300f003'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def frozen_v2():
 path=HERE/'receipt_v2.py';raw=path.read_bytes()
 if sha(raw)!=V2_SHA:raise RuntimeError('FROZEN_V2_VERIFIER_CHANGED')
 module=types.ModuleType('tulshe_frozen_control_v2_runtime');module.__file__=str(path)
 exec(compile(raw,str(path),'exec'),module.__dict__)
 if sha(module.base.source_bytes(path))!=V2_SHA or sha(module.base.source_bytes(HERE/'receipt.py'))!=V1_SHA:raise RuntimeError('FROZEN_VERIFIER_CUSTODY_CHANGED')
 return module
v2=frozen_v2();base=v2.base
Refused=base.Refused;need=base.need;packed=base.packed;private_bytes=base.private_bytes
pinned_document=base.pinned_document;write_new=base.write_new
RUNTIME_KEYS=('version','entry_callbacks','exit_callbacks','context_reset_confirmed')
INSTANTIATE_KEYS=('calls','flags','result')
ALIAS_KEYS=('runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid','runtime_entry_sequence','runtime_exit_sequence','driver_exit_sequence')
RUNTIME_REQUIRED=('ENABLE_RUNTIME_CALLBACKS_FAILED','ENABLE_RUNTIME_ACTIVITY_FAILED','DISABLE_RUNTIME_FAILED','DISABLE_RUNTIME_CALLBACKS_FAILED')
RUNTIME_EXTRA=('RUNTIME_STREAM_ID_ERROR','RUNTIME_CONTEXT_ID_ERROR')
UINT32=(1<<32)-1

def runtime_apis(rows,launch_count):
 need(type(rows)is list and 1<=len(rows)<=2048,'BOUNDED_RUNTIME_CUPTI_API_LEDGER')
 counts={};positions={};view=[]
 for ordinal,row in enumerate(rows):
  base.exact_keys(row,('ordinal','operation','status'),'EXACT_RUNTIME_CUPTI_API_SCHEMA')
  need(type(row['ordinal'])is int and row['ordinal']==ordinal and type(row['operation'])is str and
       row['operation']in base.REQUIRED_APIS+base.EXTRA_APIS+RUNTIME_REQUIRED+RUNTIME_EXTRA and
       type(row['status'])is int and row['status']==0,'ORDERED_SUCCESSFUL_RUNTIME_CUPTI_API_RESULTS')
  op=row['operation'];counts[op]=counts.get(op,0)+1;positions.setdefault(op,[]).append(ordinal)
  if op not in RUNTIME_REQUIRED+RUNTIME_EXTRA:view.append(dict(row,ordinal=len(view)))
 need(all(counts.get(op)==1 for op in RUNTIME_REQUIRED),'RUNTIME_SETUP_AND_FINALIZATION_RECORDED_ONCE')
 need(counts.get('RUNTIME_STREAM_ID_ERROR')==launch_count and 0<=counts.get('RUNTIME_CONTEXT_ID_ERROR',0)<=launch_count,
      'ONE_AUTHENTICATED_RUNTIME_STREAM_PER_LAUNCH')
 before=lambda a,b: positions[a][0]<positions[b][0]
 for a,b in (('ENABLE_RESOURCE_CALLBACKS_FAILED','ENABLE_RUNTIME_CALLBACKS_FAILED'),
             ('ENABLE_RUNTIME_CALLBACKS_FAILED','SET_DEVICE_BUFFER_FAILED'),
             ('ENABLE_DRIVER_ACTIVITY_FAILED','ENABLE_RUNTIME_ACTIVITY_FAILED'),
             ('ENABLE_RUNTIME_ACTIVITY_FAILED','NORMAL_FLUSH_FAILED'),
             ('DISABLE_DRIVER_FAILED','DISABLE_RUNTIME_FAILED'),('DISABLE_RUNTIME_FAILED','TERMINAL_FLUSH_FAILED'),
             ('DISABLE_RESOURCE_CALLBACKS_FAILED','DISABLE_RUNTIME_CALLBACKS_FAILED'),
             ('DISABLE_RUNTIME_CALLBACKS_FAILED','UNSUBSCRIBE_FAILED')):
  need(a in positions and b in positions and before(a,b),'ORDERED_RUNTIME_CALLBACK_ACTIVITY_DRAIN_AND_UNSUBSCRIBE')
 return view,{'successful_runtime_api_operations':sum(counts.get(op,0)for op in RUNTIME_REQUIRED+RUNTIME_EXTRA),
              'runtime_stream_resolutions':counts.get('RUNTIME_STREAM_ID_ERROR',0),'runtime_context_resolutions':counts.get('RUNTIME_CONTEXT_ID_ERROR',0)}

def normalize(record):
 base.exact_keys(record,base.TOP_KEYS+('runtime_api','graph_instantiation'),'CLOSED_RUNTIME_NUMERIC_CONTROL_SCHEMA')
 need(record['schema_version']=='tulshe-cupti-runtime-control-v1' and record['mode']in {'eager','captured_graph'},'SUPPORTED_RUNTIME_CONTROL_ONLY')
 mode=record['mode'];api=record['runtime_api'];inst=record['graph_instantiation']
 base.exact_keys(api,RUNTIME_KEYS,'EXACT_RUNTIME_API_COUNTER_SCHEMA')
 for key in ('version','entry_callbacks','exit_callbacks'):base.integer(api[key],'EXACT_RUNTIME_API_COUNTER',0,UINT32)
 count=16 if mode=='eager'else 10
 need(api['version']==12080 and api['entry_callbacks']==api['exit_callbacks']==count and api['context_reset_confirmed']is True,
      'EXACT_RUNTIME128_CALLBACK_PAIR_BUDGET_AND_CONTEXT_RESET')
 base.exact_keys(inst,INSTANTIATE_KEYS,'EXACT_RUNTIME_GRAPH_INSTANTIATION_SCHEMA')
 for key in INSTANTIATE_KEYS:base.integer(inst[key],'EXACT_GRAPH_INSTANTIATION_INTEGER',0,base.UINT64)
 need(inst==({'calls':0,'flags':0,'result':0}if mode=='eager'else{'calls':1,'flags':1,'result':0}),
      'ONE_NAMED_CUDA128_AUTOFREE_FLAG1_OR_NO_EAGER_GRAPH')
 need(type(record['launches'])is list and len(record['launches'])==(16 if mode=='eager'else 7),'EXACT_RUNTIME_LOGICAL_LAUNCH_COUNT')
 view=copy.deepcopy(record);view['schema_version']=base.SCHEMA;del view['runtime_api'];del view['graph_instantiation']
 aliases={};sequences=set();runtime_only=0;nested=0;runtime_windows=[]
 for ordinal,row in enumerate(record['launches']):
  base.exact_keys(row,base.LAUNCH_KEYS+ALIAS_KEYS,'EXACT_RUNTIME_LAUNCH_ALIAS_SCHEMA')
  for key in ('correlation_id','context_id','runtime_correlation_id','driver_correlation_id','runtime_cbid','driver_cbid'):
   base.integer(row[key],'EXACT_RUNTIME_CORRELATION_ABI',0,UINT32)
  for key in ('runtime_entry_sequence','runtime_exit_sequence','driver_exit_sequence'):base.integer(row[key],'EXACT_RUNTIME_CALLBACK_SEQUENCE')
  need(row['kind']in {'kernel','graph'} and row['context_id']>0 and row['runtime_correlation_id']>0,
       'RUNTIME_LAUNCH_CONTEXT_AND_ID_REQUIRED')
  need(row['runtime_cbid']==(211 if row['kind']=='kernel'else 311),'EXACT_CUDA128_RUNTIME_LAUNCH_CBID')
  entry=row['runtime_entry_sequence'];exit_=row['runtime_exit_sequence'];driver_exit=row['driver_exit_sequence']
  need(0<entry<exit_,'RUNTIME_ENTER_BEFORE_RUNTIME_EXIT');runtime_windows.append((entry,exit_))
  driver=row['driver_correlation_id'];canonical=driver or row['runtime_correlation_id']
  need(row['correlation_id']==canonical,'CANONICAL_CORRELATION_IS_AUTHENTIC_DRIVER_OR_RUNTIME_ONLY')
  local_sequences=[entry,exit_]
  if driver:
   nested+=1;need(row['driver_cbid']==(307 if row['kind']=='kernel'else 514)and entry<driver_exit<exit_,
                  'ONE_TYPED_NESTED_DRIVER_EXIT_INSIDE_RUNTIME_PAIR');local_sequences.append(driver_exit)
  else:
   runtime_only+=1;need(row['driver_cbid']==0 and driver_exit==0,'RUNTIME_ONLY_HAS_NO_INVENTED_DRIVER_ALIAS')
  for sequence in local_sequences:need(sequence not in sequences,'ONE_CALLBACK_PER_GLOBAL_SEQUENCE');sequences.add(sequence)
  for correlation in set((row['runtime_correlation_id'],canonical)):
   key=(row['context_id'],correlation);need(key not in aliases,'ONE_CANONICAL_LAUNCH_PER_CONTEXT_CORRELATION_ALIAS');aliases[key]=canonical
  view['launches'][ordinal]={key:row[key]for key in base.LAUNCH_KEYS}
 need(len(aliases)>=len(record['launches']),'CLOSED_RUNTIME_ALIAS_INDEX')
 ordered=sorted(runtime_windows)
 need(all(left[1]<right[0]for left,right in zip(ordered,ordered[1:])),'SERIAL_CONTROL_RUNTIME_PAIRS_DO_NOT_OVERLAP')
 need(type(record['kernels'])is list and len(record['kernels'])<=base.MAX_EVENTS,'BOUNDED_RUNTIME_KERNEL_LEDGER')
 used_runtime=used_driver=0
 for ordinal,kernel in enumerate(record['kernels']):
  base.exact_keys(kernel,base.KERNEL_KEYS,'EXACT_RUNTIME_KERNEL_SCHEMA');base.kernel_numbers(kernel)
  key=(kernel['context_id'],kernel['correlation_id']);need(key in aliases,'KERNEL_MATCHES_AUTHENTIC_RUNTIME_OR_DRIVER_ALIAS')
  canonical=aliases[key];used_runtime+=kernel['correlation_id']!=canonical;used_driver+=kernel['correlation_id']==canonical
  view['kernels'][ordinal]['correlation_id']=canonical
 view['api_results'],api_metrics=runtime_apis(record['api_results'],len(record['launches']))
 return view,{'runtime_only_logical_launches':runtime_only,'nested_driver_logical_launches':nested,
              'unique_context_correlation_aliases':len(aliases),'unique_callback_sequences':len(sequences),
              'kernel_records_requiring_alias_normalization':used_runtime,'kernel_records_using_canonical_alias':used_driver,
              'runtime_version':12080,'context_reset_confirmed':True,'auto_free_on_launch_flag':1 if mode=='captured_graph'else None,
              'runtime_callbacks_entered_and_exited':count,**api_metrics}

def verify_record(record,expected,outcome,receipt_sha):
 original=copy.deepcopy(record);view,metrics=normalize(record)
 result=v2.verify_record(view,expected,outcome,receipt_sha)
 result['frozen_v1_evaluation_of_normalized_runtime_view']=result.pop('frozen_v1_evaluation_of_original_record')
 need(record==original,'ORIGINAL_RUNTIME_RECEIPT_PRESERVED')
 result.update(schema_version='independent-cupti-runtime-control-verification-v1',
  frozen_v1_verifier_sha256=V1_SHA,frozen_v2_verifier_sha256=V2_SHA,runtime_alias_validation=metrics,
  original_receipt_sha256=receipt_sha,normalized_runtime_view_sha256=sha(packed(view)),
  original_receipt_bytes_or_outcomes_modified=False,native_control_replayed=False,
  scope='Bounded runtime eager or captured AutoFree control only; no Maya, Python, torch, startup/destructor, full-request, batch or cost qualification.',
  full_request_kernel_time_established=False)
 return result

def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__)
 for name in ('receipt','expected','root-run'):
  parser.add_argument('--'+name,type=Path,required=True);parser.add_argument('--'+name+'-sha256',required=True)
 parser.add_argument('--output',type=Path,required=True);args=parser.parse_args(argv);os.umask(0o077)
 record,record_sha=pinned_document(args.receipt,args.receipt_sha256)
 expected,expected_sha=pinned_document(args.expected,args.expected_sha256)
 outcome,outcome_sha=pinned_document(args.root_run,args.root_run_sha256)
 result=verify_record(record,expected,outcome,record_sha)
 result.update(verifier_sha256=sha(base.source_bytes(Path(__file__).resolve())),expectations_sha256=expected_sha,root_run_sha256=outcome_sha,
  filesystem_reads_only_for_inputs=True,cuda_library_loads=0,subprocess_service_http_or_sql_calls=0)
 for path,digest in ((args.receipt,record_sha),(args.expected,expected_sha),(args.root_run,outcome_sha)):
  need(sha(private_bytes(path))==digest,'INPUT_OR_FROZEN_SOURCE_CHANGED_DURING_RUNTIME_VERIFICATION')
 for path,digest in ((HERE/'receipt.py',V1_SHA),(HERE/'receipt_v2.py',V2_SHA)):
  need(sha(base.source_bytes(path))==digest,'PUBLIC_FROZEN_SOURCE_CHANGED_DURING_VERIFICATION')
 write_new(args.output,result)
 print(json.dumps({'passed':True,'mode':result['mode'],'control_capture_complete':result['control_capture_complete'],
  'full_request_kernel_time_established':False,'native_control_replayed':False,'output_sha256':sha(private_bytes(args.output))},sort_keys=True))

if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'passed':False,'reason':str(error)if isinstance(error,Refused)else type(error).__name__,
   'existing_evidence_preserved':True,'cuda_library_loads':0,'subprocess_service_http_or_sql_calls':0}),file=sys.stderr);sys.exit(1)
