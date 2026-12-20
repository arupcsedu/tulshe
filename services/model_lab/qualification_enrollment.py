"""Fixed sequential qualification-only native enrollment executor.

No scientific run, optimizer, qualified metric, human annotation or certificate
is created. Ordinary seven-role production workers own the actual model jobs.
"""
import argparse
import json
import threading
from services.api import model_lab_qualification_enrollment as api
from services.api.db import transaction,uid
from services.api.model_lab_phase_timing import process_identity


def execute(claimed_row):
 row=dict(claimed_row);api.require(row.get('status')=='running'and row.get('worker_id')and row.get('lease_token'),'ORIGINAL_CLAIM_REQUIRED')
 source=None;process=None;stop=threading.Event();lost=threading.Event();thread=None
 def guard():
  api.require(not lost.is_set()and process_identity()==process and api.source_digest()==source,'ORIGINAL_PROCESS_OR_SOURCE_CHANGED')
  with transaction()as conn:api.current(conn,row)
  return True
 def pulse():
  while not stop.wait(20):
   try:api.heartbeat(row)
   except BaseException:lost.set();return
 try:
  source=api.source_digest();process=process_identity();guard()
  thread=threading.Thread(target=pulse,name='qualification-original-heartbeat',daemon=True);thread.start()
  for slot in row['config']['inputs']['slots']:
   guard();phase=api.start_pair(row,slot)
   parent=api.create_parent(row,phase,guard)
   receipt=api.wait_parent(row,parent,guard)
   api.finish_pair(row,phase,receipt)
  guard();stop.set();thread.join(timeout=5)
  api.require(not thread.is_alive()and not lost.is_set(),'HEARTBEAT_UNKNOWN')
  return api.complete(row)
 except BaseException as error:
  try:api.incomplete(row,'ORIGINAL_INTERRUPTED_'+type(error).__name__)
  except Exception:pass
  raise
 finally:
  stop.set()
  if thread:thread.join(timeout=5)


def main(argv=None):
 parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
 admit=sub.add_parser('admit');admit.add_argument('--profile',required=True);admit.add_argument('--expected-profile-sha256',required=True)
 admit.add_argument('--session-hash',required=True);admit.add_argument('--request-id',required=True);admit.add_argument('--expected-head-epoch',type=int,required=True)
 execute_cmd=sub.add_parser('execute');execute_cmd.add_argument('--collection-id',required=True)
 args=parser.parse_args(argv)
 if args.command=='admit':result=api.admit_from_profile(args.profile,args.expected_profile_sha256,session_hash=args.session_hash,request_id=args.request_id,expected_head_epoch=args.expected_head_epoch)
 else:
  row=api.claim(uid('qualification_worker'),args.collection_id);api.require(row is not None,'ORIGINAL_STATUS_ONLY');result=execute(row)
 print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
