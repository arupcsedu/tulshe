"""Lease-bound coordinator. Restarted workers observe original durable intents."""
import argparse
import signal
import threading
import time
from fastapi import HTTPException
from services.api import model_lab as lab
from services.api.db import transaction,uid
from .orchestrator import Orchestrator,NativeUncertain
from ml.ltx_lab import bridge

def cleanup(row):
 """Observe, cancel and restore the original operation; publish no outputs."""
 if row.get('operation')=='production_evaluation':
  from services.api import model_lab_production_jobs
  with transaction()as conn:
   lab.cleanup_authority(conn,row)
   state=model_lab_production_jobs.cleanup_children(conn,row)
  if not state.get('done'):raise NativeUncertain('MODEL_LAB_PRODUCTION_CLEANUP_PENDING')
  return lab.finish_cleanup(row)
 with transaction()as conn:
  lab.cleanup_authority(conn,row)
  actions=conn.execute('SELECT * FROM model_lab_native_actions WHERE experiment_id=%s ORDER BY created_at,action_id',(row['id'],)).fetchall()
 for action in actions:
  if action['execution_state']=='done':continue
  native_row={**row,'native_action_id':action['action_id'],'native_attempt_id':action['attempt_id']}
  def guard():
   with transaction()as conn:lab.cleanup_authority(conn,row,action['action_id'])
  try:
   value=bridge.execute(native_row,row['config'],guard,cancelled=lambda:True,recover_only=True)
   evidence={'native_confirmed':True,'receipt_sha256':value['receipt_sha256'],'cleanup_only':True}
  except Exception as error:
   if not getattr(error,'native_terminal',False):
    lab.native_state(row,action['action_id'],'uncertain',{'cleanup_only':True,'status_recovery_required':True},cleanup_only=True)
    raise NativeUncertain('MODEL_LAB_CLEANUP_UNCERTAIN')from error
   evidence={'native_confirmed':True,'receipt_sha256':error.receipt_sha256,'cleanup_only':True,'failed':True}
  lab.native_state(row,action['action_id'],'restoring',evidence,cleanup_only=True)
  try:bridge.restore(native_row,guard)
  except Exception as error:
   lab.native_state(row,action['action_id'],'uncertain',{**evidence,'restoration_required':True},cleanup_only=True)
   raise NativeUncertain('MODEL_LAB_CLEANUP_RESTORE_UNCERTAIN')from error
  lab.native_state(row,action['action_id'],'done',evidence,cleanup_only=True)
 lab.finish_cleanup(row)

def execute(row):
 from services.api import model_lab_coordinator_timing as coordinator_timing
 coordinator_ticket=None
 if row.get('operation')=='production_evaluation'and not row.get('cleanup_only'):
  try:coordinator_ticket=coordinator_timing.begin_private_case(row)
  except Exception:pass # No replacement clock; canonical recovery is independent.
 coordinator_failed=True
 stopped=threading.Event();lost=threading.Event();started=time.monotonic()
 def heartbeat():
  while not stopped.wait(20):
   try:lab.heartbeat(row)
   except Exception:lost.set();return
 def guard():
  if lost.is_set():raise ValueError('MODEL_LAB_LEASE_LOST')
  if time.monotonic()-started>row['config']['policy']['max_wall_seconds']:raise ValueError('MODEL_LAB_WALL_BUDGET')
  with transaction()as conn:lab.authority(conn,row)
 thread=threading.Thread(target=heartbeat,daemon=True);thread.start()
 try:
  if row.get('cleanup_only'):cleanup(row)
  elif row.get('operation')=='production_evaluation':
   from .production_orchestrator import ProductionOrchestrator
   ProductionOrchestrator(row,guard).run()
  else:Orchestrator(row,guard).run()
  coordinator_failed=False
 except NativeUncertain:
  # Leave the durable action and experiment recoverable. Expiring this lease
  # never clears CUDA custody or creates another POST on the next claim.
  print('Model lab retains an uncertain native operation for status recovery.',flush=True)
 except Exception as error:
  code=error.detail.get('code')if isinstance(error,HTTPException)and isinstance(error.detail,dict)else getattr(error,'code',str(error))
  code=code if isinstance(code,str)and lab.ID.fullmatch(code)else'MODEL_LAB_COORDINATOR_FAILED'
  try:lab.finish(row,'cancelled'if code=='model_lab_cancelled'else'failed',code)
  except Exception:pass  # Revoked authority cannot publish even an error.
  print('Model lab observation ended:',type(error).__name__,code,flush=True)
 finally:
  stopped.set();thread.join(timeout=2)
  try:coordinator_timing.finish(coordinator_ticket,failed=coordinator_failed,lost=lost.is_set(),heartbeat_alive=thread.is_alive())
  except Exception:pass # A missing clock never rewinds original native/job success.

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args();worker=uid('labworker')
 while True:
  try:row=lab.claim(worker)
  except Exception as error:print('Model lab claim failed:',type(error).__name__,flush=True);row=None
  if row:execute(row)
  if args.once:return
  time.sleep(1)

if __name__=='__main__':main()
