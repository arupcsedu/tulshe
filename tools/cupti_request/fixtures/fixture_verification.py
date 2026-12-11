"""Independent CPU-only TinyTorch numeric workload and native-order checks.

This validates supplied original numeric evidence. It does not run/import Torch,
load a library, contact a service or establish whole-request timing authority.
"""
from __future__ import annotations
import hashlib,json,os,re,stat
from pathlib import Path
MAX_BYTES=4*1024**2;UINT64=(1<<64)-1
class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def integer(value,code,low=0,high=UINT64):need(type(value)is int and low<=value<=high,code)
def exact(value,keys,code):need(type(value)is dict and set(value)==set(keys),code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def strict(raw):
 need(type(raw)is bytes and 0<len(raw)<=MAX_BYTES,'BOUNDED_NUMERIC_JSON_REQUIRED')
 def pairs(rows):
  value={}
  for key,item in rows:need(key not in value,'DUPLICATE_JSON_KEY');value[key]=item
  return value
 try:return json.loads(raw.decode('utf8','strict'),object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(Refused('NONFINITE_JSON')))
 except(UnicodeDecodeError,json.JSONDecodeError,RecursionError):raise Refused('INVALID_JSON')from None

def private_bytes(filename):
 path=Path(filename);need(path.is_absolute()and path.resolve()==path,'CANONICAL_PRIVATE_EVIDENCE_REQUIRED')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as handle:
  before=os.fstat(handle.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1 and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=MAX_BYTES,'OWNED_BOUNDED_REGULAR0600_EVIDENCE_REQUIRED')
  raw=handle.read(MAX_BYTES+1);after=os.fstat(handle.fileno());linked=path.lstat();keys=('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns')
  need(tuple(getattr(before,k)for k in keys)==tuple(getattr(after,k)for k in keys)==tuple(getattr(linked,k)for k in keys)and len(raw)==before.st_size,'EVIDENCE_CHANGED_DURING_READ')
  return raw
FIXTURE_KEYS=('schema_version','fixture_source_sha256','torch_version','cuda_runtime_version_text','logical_device_count','logical_device','compute_major','compute_minor','observed_device_class',
 'eager_additions','warmup_additions','capture_definition_additions','graph_replays','known_executed_torch_additions','eager_value','warmup_value','reset_value','capture_value_before_replay','final_value',
 'synchronized','python_workload_completed','wall_start_ns','wall_finish_ns','errors','full_request_kernel_time_established','whole_process_qualified')
NUMERIC={'logical_device_count':1,'logical_device':0,'compute_major':8,'compute_minor':0,'eager_additions':16,'warmup_additions':1,'capture_definition_additions':3,'graph_replays':4,
 'known_executed_torch_additions':29,'eager_value':16,'warmup_value':17,'reset_value':0,'capture_value_before_replay':0,'final_value':12}

def verify_fixture(record,source_sha256):
 exact(record,FIXTURE_KEYS,'CLOSED_TINY_TORCH_FIXTURE_SCHEMA')
 need(type(source_sha256)is str and re.fullmatch('[a-f0-9]{64}',source_sha256)and record['fixture_source_sha256']==source_sha256,'EXTERNAL_EXACT_FIXTURE_SOURCE_PIN_REQUIRED')
 need(record['schema_version']=='tiny-torch-workload-v1'and record['torch_version']=='2.8.0+cu128'and record['cuda_runtime_version_text']=='12.8'and record['observed_device_class']=='A100','EXACT_BOUNDED_TORCH280_CUDA128_A100_FIXTURE')
 for key,wanted in NUMERIC.items():integer(record[key],'EXACT_TINY_FIXTURE_INTEGER');need(record[key]==wanted,'EXACT_KNOWN_TORCH_OPERATIONS_AND_DEVICE_READBACKS')
 need(record['synchronized']is True and record['python_workload_completed']is True and record['errors']==[] and type(record['errors'])is list
      and record['full_request_kernel_time_established']is False and record['whole_process_qualified']is False,'WORKLOAD_COMPLETION_WITHOUT_PROCESS_TIMING_AUTHORITY')
 integer(record['wall_start_ns'],'EXACT_FIXTURE_MONOTONIC_CLOCK',1);integer(record['wall_finish_ns'],'EXACT_FIXTURE_MONOTONIC_CLOCK',1)
 need(0<=record['wall_finish_ns']-record['wall_start_ns']<=180*10**9,'BOUNDED_ORDERED_FIXTURE_MONOTONIC_WINDOW')
 return {'schema_version':'independent-tiny-torch-workload-verification-v1','passed':True,'known_executed_torch_additions':29,'capture_definition_additions':3,'graph_replays':4,
  'fixture_source_sha256':source_sha256,'numeric_readbacks':{'eager':16,'warmup':17,'reset':0,'capture_before_replay':0,'graph_final':12},
  'python_workload_completed':True,'cuda_library_loads':0,'torch_imports':0,'full_request_kernel_time_established':False,'whole_process_qualified':False,
  'scope':'Only the fixed workload and its numeric readbacks. Native startup, all enqueue/activity records, DT_FINI ordering, late witness, loss accounting and root exit custody require separate joined original evidence.'}
