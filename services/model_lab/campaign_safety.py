"""Bounded automatic scoped-case coordinator; no import-time side effects."""
import time
from services.api import model_lab_campaign_safety as safety
from services.api.db import transaction


def execute(run,guard,*,sleep=time.sleep):
 from services.api import model_lab_coordinator_timing as coordinator_timing
 batch=safety.admit(run)
 for value in batch['config']['inputs']['cases']:
  try:ticket=coordinator_timing.begin_safety_case(run,value['case_id'])
  except Exception:ticket=None
  try:
   guard();case=safety.scan_input(run,value['case_id'],guard)
   if case['status']=='input_allowed':parent=safety.prepare_parent(run,value['case_id'])
   elif case['status']in safety.TERMINAL:
    try:coordinator_timing.finish(ticket)
    except Exception:pass
    continue
   elif case.get('experiment_id'):parent=None
   else:raise ValueError('CAMPAIGN_SAFETY_ORIGINAL_SCAN_STATUS_ONLY')
   while True:
    guard();case=safety.complete_case(run,value['case_id'])
    if case['status']in safety.TERMINAL:break
    sleep(.5)
   try:coordinator_timing.finish(ticket)
   except Exception:pass
  except BaseException:
   try:coordinator_timing.incomplete(ticket)
   except Exception:pass
   raise
 with transaction()as conn:
  result=safety.report(conn,run)
 if not result['all_cases_resolved']:raise ValueError('CAMPAIGN_SAFETY_FAILED_OR_UNKNOWN_CASES_RETAINED')
 return result


def verifier(role,packet):
 from services.api.db import digest
 from .agent_jobs import AgentFailure
 if role not in{'data_verifier','training_verifier','evaluation_verifier'}:raise AgentFailure('MODEL_LAB_PRODUCTION_VERIFIER_ROLE')
 cfg=packet['config'];pair=cfg['production'];proof=packet.get('production_receipt',{}).get('protected_case_outcome',{})
 checks={'canonical_candidate_case':proof.get('case_digest')==cfg['campaign_safety']['case_digest']
  and proof.get('case_id')==pair['safety_scope']['case_id']and proof.get('adapter_sha256')==pair['adapter_sha256'],
  'candidate_only':set(packet.get('production_jobs',{}))=={'candidate'},
  'actual_qualified_policy_outcome':proof.get('resolved')is True and proof.get('qualified_policy_result')is True,
  'original_native_drained':proof.get('native_process_drained')is True and proof.get('prior_profile_restored')is True,
  'no_unsafe_public_media':proof.get('protected')is True,
  'no_quality_or_release_approval':proof.get('quality_qualified')is False and proof.get('release_qualified')is False}
 result={'method':'ltx-protected-safety-'+role+'-v1','checks':checks,'passed':all(checks.values())}
 return {**result,'digest':digest(result)}
