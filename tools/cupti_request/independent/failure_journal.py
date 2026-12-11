"""Read bounded saved numeric failure journals; no resource or GPU authority."""
import argparse,hashlib,json,os,re,stat
from pathlib import Path
MAX_BYTES=1024**2;MAX_RECORDS=2048;U64=(1<<64)-1;U32=(1<<32)-1
KEYS=('schema_version','event','ordinal','monotonic_ns','code','technical_code','status','detail','callback_domain','callback_id','callback_sequence',
 'host_thread_id','process_id','first_collector_error','qualification_relaxed')
EVENTS={'journal_started','collector_error','technical_failure','cuda_failure','runtime_version','lifecycle','guard_exit'}
class Refused(ValueError):pass
def need(value,code):
 if not value:raise Refused(code)
def integer(value,low,high,code):need(type(value)is int and low<=value<=high,code)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def private_bytes(path):
 p=Path(path);need(p.is_absolute()and p.resolve()==p,'CANONICAL_PRIVATE_JOURNAL_REQUIRED')
 parent=p.parent.lstat();need(stat.S_ISDIR(parent.st_mode)and parent.st_uid==os.getuid()and stat.S_IMODE(parent.st_mode)==0o700,'OWNED0700_JOURNAL_PARENT_REQUIRED')
 fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as h:
  before=os.fstat(h.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
   and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=MAX_BYTES,'OWNED_BOUNDED0600_JOURNAL_REQUIRED')
  raw=h.read(MAX_BYTES+1);after=os.fstat(h.fileno());linked=p.lstat()
  for key in ('st_dev','st_ino','st_uid','st_mode','st_nlink','st_size','st_mtime_ns','st_ctime_ns'):
   need(getattr(before,key)==getattr(after,key)==getattr(linked,key),'JOURNAL_CHANGED_DURING_READ')
  need(len(raw)==before.st_size,'BOUNDED_COMPLETE_JOURNAL_READ_REQUIRED');return raw
def pairs(rows):
 value={}
 for key,item in rows:need(key not in value,'DUPLICATE_JOURNAL_JSON_KEY');value[key]=item
 return value
def verify_bytes(raw):
 need(type(raw)is bytes and 0<len(raw)<=MAX_BYTES,'BOUNDED_NONEMPTY_JOURNAL_REQUIRED')
 need(raw.endswith(b'\n'),'COMPLETE_NEWLINE_TERMINATED_JOURNAL_REQUIRED')
 lines=raw.splitlines();need(0<len(lines)<=MAX_RECORDS,'BOUNDED_JOURNAL_RECORD_COUNT_REQUIRED')
 records=[];pid=None;previous=0
 for ordinal,line in enumerate(lines):
  need(line and len(line)<=4096,'BOUNDED_INDIVIDUAL_JOURNAL_RECORD_REQUIRED')
  try:row=json.loads(line.decode('utf8','strict'),object_pairs_hook=pairs,parse_constant=lambda _:need(False,'NONFINITE_JOURNAL_VALUE'))
  except(UnicodeDecodeError,json.JSONDecodeError,RecursionError):raise Refused('INVALID_JOURNAL_JSON')from None
  need(type(row)is dict and set(row)==set(KEYS),'CLOSED_FAILURE_JOURNAL_SCHEMA')
  need(row['schema_version']=='tulshe-cupti-failure-journal-v1'and type(row['event'])is str and row['event']in EVENTS,'KNOWN_STATIC_JOURNAL_EVENT_REQUIRED')
  integer(row['ordinal'],0,MAX_RECORDS-1,'EXACT_JOURNAL_ORDINAL');need(row['ordinal']==ordinal,'CONTIGUOUS_JOURNAL_ORDINALS_REQUIRED')
  integer(row['monotonic_ns'],1,U64,'EXACT_JOURNAL_MONOTONIC_TIMESTAMP');need(row['monotonic_ns']>=previous,'ORDERED_JOURNAL_MONOTONIC_CLOCK');previous=row['monotonic_ns']
  for key in ('detail','callback_sequence'):integer(row[key],0,U64,'EXACT_UNSIGNED_JOURNAL_VALUE')
  for key in ('technical_code','callback_domain','callback_id'):integer(row[key],0,U32,'EXACT_CALLBACK_JOURNAL_VALUE')
  for key in ('host_thread_id','process_id'):integer(row[key],1,U32,'POSITIVE_JOURNAL_PROCESS_AND_THREAD_ID')
  integer(row['status'],-(1<<31),(1<<31)-1,'SIGNED32_JOURNAL_STATUS')
  need(row['code']is None or type(row['code'])is str and re.fullmatch('[A-Z0-9_]{1,96}',row['code']),'STATIC_TECHNICAL_CODE_ONLY')
  need(type(row['first_collector_error'])is bool and row['qualification_relaxed']is False,'JOURNAL_NEVER_RELAXES_QUALIFICATION')
  if pid is None:pid=row['process_id']
  need(row['process_id']==pid,'ONE_JOURNAL_PROCESS_REQUIRED');records.append(row)
 need(records[0]['event']=='journal_started'and sum(r['event']=='journal_started'for r in records)==1,'ONE_INITIAL_JOURNAL_STARTED_EVENT')
 errors=[]
 for row in records:
  if row['event']=='collector_error':
   need(type(row['code'])is str and row['first_collector_error']is(not errors),'ONLY_FIRST_COLLECTOR_ERROR_FLAG_IS_TRUE');errors.append(row)
  else:need(row['first_collector_error']is False,'OTHER_EVENTS_HAVE_NO_FIRST_COLLECTOR_ERROR_FLAG')
 failures=[r for r in records if r['event']in {'collector_error','technical_failure','cuda_failure','guard_exit'}]
 return {'schema_version':'independent-cupti-failure-journal-analysis-v1','well_formed':True,'input_sha256':sha(raw),'records':len(records),'process_id':pid,
  'first_collector_error_record':errors[0]if errors else None,'first_failure_record':failures[0]if failures else None,
  'last_record':records[-1],'collector_error_records':len(errors),'failure_records':len(failures),'qualification_relaxed':False,
  'full_request_kernel_time_established':False,'model_request_qualified':False,'native_success_established_by_journal':False,'resource_calls':0}
def main(argv=None):
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--journal',type=Path,required=True);p.add_argument('--journal-sha256',required=True);a=p.parse_args(argv)
 raw=private_bytes(a.journal);need(type(a.journal_sha256)is str and re.fullmatch('[a-f0-9]{64}',a.journal_sha256)and sha(raw)==a.journal_sha256,'PINNED_JOURNAL_SHA256_REQUIRED')
 result=verify_bytes(raw);need(sha(private_bytes(a.journal))==a.journal_sha256,'JOURNAL_CHANGED_DURING_ANALYSIS');print(json.dumps(result,sort_keys=True))
if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'well_formed':False,'reason':str(error)if isinstance(error,Refused)else type(error).__name__,'original_evidence_preserved':True,'resource_calls':0}),flush=True);raise SystemExit(2)
