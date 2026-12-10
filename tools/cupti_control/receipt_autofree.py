"""CPU-only sibling verifier for the single driver captured AutoFree control.

This validates a fresh, separately pinned native control. It never changes the
original07 collector/verifiers/receipts or establishes model-request authority.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,os,sys,types
from pathlib import Path
HERE=Path(__file__).resolve().parent
V1_SHA='a8439230f76f754ee037ab7719fa8676bcee6c013fc97a0ec6d9439514578048'
V2_SHA='e202a8042fd3830399cdfea0170415e3700734dc4c5fce3767fab2635300f003'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def frozen_v2():
 path=HERE/'receipt_v2.py';raw=path.read_bytes()
 if sha(raw)!=V2_SHA:raise RuntimeError('FROZEN_V2_VERIFIER_CHANGED')
 module=types.ModuleType('tulshe_frozen_control_v2_autofree');module.__file__=str(path)
 exec(compile(raw,str(path),'exec'),module.__dict__)
 if sha(module.base.source_bytes(path))!=V2_SHA or sha(module.base.source_bytes(HERE/'receipt.py'))!=V1_SHA:raise RuntimeError('FROZEN_VERIFIER_CUSTODY_CHANGED')
 return module
v2=frozen_v2();base=v2.base
Refused=base.Refused;need=base.need;packed=base.packed;private_bytes=base.private_bytes;pinned_document=base.pinned_document;write_new=base.write_new

def verify_record(record,expected,outcome,receipt_sha):
 original=copy.deepcopy(record)
 base.exact_keys(record,base.TOP_KEYS+('graph_instantiation',),'CLOSED_DRIVER_AUTOFREE_CONTROL_SCHEMA')
 need(record['schema_version']=='tulshe-cupti-autofree-control-v1' and record['mode']=='captured_graph','DRIVER_CAPTURED_AUTOFREE_CONTROL_ONLY')
 inst=record['graph_instantiation'];base.exact_keys(inst,('calls','flags','result'),'EXACT_DRIVER_INSTANTIATION_OBSERVATION')
 for key in inst:base.integer(inst[key],'EXACT_DRIVER_INSTANTIATION_INTEGER')
 need(inst=={'calls':1,'flags':1,'result':0},'EXACT_NAMED_CUDA128_AUTOFREE_FLAG1_SUCCESS_ONCE')
 view=copy.deepcopy(record);view['schema_version']=base.SCHEMA;del view['graph_instantiation']
 result=v2.verify_record(view,expected,outcome,receipt_sha)
 result['frozen_v1_evaluation_of_normalized_autofree_view']=result.pop('frozen_v1_evaluation_of_original_record')
 need(record==original,'ORIGINAL_AUTOFREE_RECEIPT_PRESERVED')
 result.update(schema_version='independent-cupti-autofree-control-verification-v1',frozen_v1_verifier_sha256=V1_SHA,
  frozen_v2_verifier_sha256=V2_SHA,graph_instantiation=copy.deepcopy(inst),original_receipt_sha256=receipt_sha,
  normalized_autofree_view_sha256=sha(packed(view)),original_receipt_bytes_or_outcomes_modified=False,native_control_replayed=False,
  scope='Only a bounded driver captured AutoFree1 control; no runtime, torch, Python, Maya, full-request, batch or cost qualification.',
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
  need(sha(private_bytes(path))==digest,'INPUT_OR_FROZEN_SOURCE_CHANGED_DURING_AUTOFREE_VERIFICATION')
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
