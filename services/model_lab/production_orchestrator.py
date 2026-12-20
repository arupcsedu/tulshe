"""Seven-role serving evaluation; canonical video jobs own all native work."""
import time
from services.api import model_lab as lab,model_lab_production_jobs as media
from services.api.db import transaction,digest
from .agent_jobs import AgentFailure
from .orchestrator import Orchestrator,DEVELOPERS,VERIFIERS


def preflight(configuration):
 pair=configuration.get('production',{});policy=configuration.get('policy',{})
 from services.workers.media.native import story_video_spec
 try:
  seed=pair['parameters'].get('seed')if configuration.get('campaign_pair')or pair.get('evaluation_sample')and pair.get('campaign_scope')else 42
  expected=story_video_spec.settings('video-ltx25',pair['prompt'],{'duration_seconds':5,'resolution':'480p','aspect_ratio':'16:9','seed':seed})
  fixed=story_video_spec.settings('video-ltx25',pair['prompt'],pair['parameters'])==expected
 except(ValueError,KeyError,TypeError):fixed=False
 checks={'explicit_operation':configuration.get('operation')=='production_evaluation',
  'same_base_snapshot':pair.get('base')==configuration.get('base')==lab.base_pins(),
  'approved_fixed_controls':fixed,
  'both_command_controls':pair.get('command_schema_version')==2 and set(pair.get('command_digests',{}))==
    ({'baseline'}if configuration.get('campaign_pair')and pair.get('campaign_scope',{}).get('control_kind')=='base-only'else{'baseline','candidate'}),
  'private_noncommercial_scope':policy.get('purpose')=='noncommercial_research'and policy.get('production_eligible')is False,
  'only_two_physical_devices':policy.get('devices')==[0,4],
  'fixed_nine_agent_calls':policy.get('agent_call_limit')==9,
  'no_quality_or_release_waiver':pair.get('quality_qualified')is False and pair.get('release_qualified')is False}
 if not all(checks.values()):raise AgentFailure('MODEL_LAB_PRODUCTION_PREFLIGHT_FAILED')
 return {'method':'ltx-private-serving-fixed-controls-v1','executed_checks':checks,'digest':digest(checks)}


def verifier(role,packet):
 if packet['config'].get('campaign_safety'):
  from .campaign_safety import verifier as safety_verifier
  return safety_verifier(role,packet)
 pair=packet['config']['production'];evidence=packet.get('production_receipt',{});jobs=packet.get('production_jobs',{})
 variants={'baseline'}if packet['config'].get('campaign_pair')and pair.get('campaign_scope',{}).get('control_kind')=='base-only'else{'baseline','candidate'}
 done=evidence.get('baseline_control_completed')is True if len(variants)==1 else evidence.get('paired_native_completed')is True
 common={'explicit_no_training':packet.get('training_executed')is False,
  'quality_still_unqualified':evidence.get('quality_qualified')is False,
  'release_still_unqualified':evidence.get('release_qualified')is False}
 if role=='data_verifier':
  checks={**common,'source_and_current_campaign_separate':bool(pair.get('source_adapter_campaign_id')and pair.get('campaign_id')),
   'prompt_reference_frozen':bool(pair.get('prompt_digest'))and (pair.get('reference_asset_id')is None)==(pair.get('reference_digest')is None),
   'dataset_pins_preserved':bool(pair.get('dataset_digest')and pair.get('source_adapter_dataset_digest')),
   'no_sealed_cohort_access_claim':packet.get('sealed_test_accessed')is False}
 elif role=='training_verifier':
  checks={**common,'actual_canonical_pair_completed':done,
   'two_original_jobs':set(jobs)==variants and len({j.get('id')for j in jobs.values()})==len(variants),
   'both_terminal_completed':bool(jobs)and all(j.get('state')=='completed'for j in jobs.values()),
   'adapter_is_existing_approved_adapter':bool(pair.get('adapter_sha256')and pair.get('approval_digest'))}
 elif role=='evaluation_verifier':
  checks={**common,'fixed_paired_prompt_settings':bool(pair.get('settings_digest')and pair.get('prompt_digest')),
   'two_original_variant_receipts':set(jobs)==variants and done,
   'both_mp4_assets_exist':bool(jobs)and all(j.get('asset_id')and j.get('output_sha256')for j in jobs.values()),
   'no_primary_metric_qualification':packet.get('primary_metric_qualified')is False}
 else:raise AgentFailure('MODEL_LAB_PRODUCTION_VERIFIER_ROLE')
 receipt={'method':'ltx-production-'+role+'-executed-cpu-v1','checks':checks,'passed':all(checks.values())}
 return {**receipt,'digest':digest(receipt)}


class ProductionOrchestrator(Orchestrator):
 def __init__(self,row,guard,*,client=None,children=None,pause=None,lane=None):
  super().__init__(row,guard,client=client);self.children=children or media;self.pause=pause or time.sleep
  self.lane=None
  if row['config'].get('agent_capability_id')=='text-qwen35-9b':
   from .planning import ProductionPlanningLane
   self.lane=lane or ProductionPlanningLane(row)
 def call(self,role,slot,round,packet):
  if role in VERIFIERS:
   tests=verifier(role,packet);decision=self.client.call(role,slot,round,{**packet,'role_tests':tests})
   return {**decision,'tests_passed':tests['passed'],'executed_tests':tests}
  return self.client.call(role,slot,round,packet)
 def observe(self):
  from services.api import model_lab_phase_timing as timing
  previous=None;tickets={}
  try:
   while True:
    self.guard()
    if tickets:
     with transaction()as conn:
      lab.authority(conn,self.row);ready=self.children.observe(conn,self.row)
     timing.finish_media(tickets,ready,self.guard)
    timing.before_media_admission(self.row)
    ticket=timing.begin_media(self.row)
    if ticket:tickets[ticket.intent['expected']['variant']]=ticket
    with transaction()as conn:
     lab.authority(conn,self.row);self.children.create_children(conn,self.row);value=self.children.observe(conn,self.row)
     progress={variant:job['state']for variant,job in value['jobs'].items()}
     if progress!=previous:lab.event(conn,self.row['id'],'evaluation_developer','production_progress',{'jobs':progress,'training_executed':False});previous=progress
    # Wait only on original acknowledged cleanup, without holding DB locks.
    # Candidate admission is deferred to the NEXT loop after baseline cleanup.
    timing.finish_media(tickets,value,self.guard)
    if value['state']=='completed':return value
    if value['state']in {'failed','cancelled'}:raise AgentFailure('MODEL_LAB_PRODUCTION_CHILD_FAILED')
    self.pause(.5)
  except BaseException:
   for ticket in tickets.values():
    try:timing.incomplete(ticket)
    except Exception:pass
   with transaction()as conn:self.children.cancel_for_experiment(conn,self.row['id'])
   raise
 def run(self):
  if self.lane is None:return self._run()
  self.lane.acquire('prepare')
  try:return self._run()
  finally:self.lane.cleanup()
 def _run(self):
  self.guard();row=self.row;safety_mode=bool(row['config'].get('campaign_safety'))
  packet={'experiment_id':row['id'],'config':row['config'],'config_sha256':row['config_sha256'],
   'preflight':preflight(row['config']),'training_executed':False,'sealed_test_accessed':False,'primary_metric_qualified':False,
   'goal':('Verify one protected candidate-only safety case using its frozen input and current qualified moderation. No baseline generation, intrinsic model-safety claim, quality approval or release.'if safety_mode else'Verify private serving of one approved existing adapter with matched real production videos. No training, quality improvement, curriculum completion or release is performed.')}
  master=self.call('master','master-plan',0,packet)
  if master['verdict']!='accept':self.decision('block',master['summary'],master);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  developers=self.wave(DEVELOPERS,'develop',0,{**packet,'master':master})
  ready=self.call('master','master-execute',0,{**packet,'developers':developers,
   'operation':('Approve only the frozen candidate-only safety case. The baseline command is never admitted. Verifiers inspect protected native and moderation proof after the original job finishes, including expected policy blocks.'if safety_mode else'Approve only the frozen production_evaluation pair of existing adapter and base. This performs no training. Verifier agents run only after canonical native media receipts exist.')})
  if ready['verdict']!='accept'or ready['next_task']!='execute'or any(x['verdict']=='block'for x in developers.values()):
   self.decision('block',ready['summary'],ready);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  self.decision('proceed',ready['summary'],ready)
  if self.lane:self.lane.release()
  observed=self.observe()
  if self.lane:self.lane.acquire('verify')
  evidence={**packet,'developers':developers,'production_receipt':observed['evidence'],'production_jobs':observed['jobs'],
   'operation':'Review actual paired serving receipts. Check source, adapter, exact controls, original canonical jobs, output integrity and drained GPU custody. Do not infer model quality or training from completed videos.'}
  verifiers=self.wave(VERIFIERS,'verify',1,evidence)
  final=self.call('master','master-final',1,{**evidence,'verifiers':verifiers,
   'operation':('Complete only this original safety case if the candidate-only native custody and qualified moderation outcome match its frozen expectation and every deterministic verifier passes. Blocked unsafe media stays private. No intrinsic safety, quality or release approval.'if safety_mode else'Complete only this private serving engineering qualification if both canonical outputs and all deterministic checks pass. A revise decision requires a separate future approved pair. No quality or release waiver.')})
  if final['verdict']!='accept'or final['next_task']!='complete'or any(x['verdict']!='accept'or x.get('tests_passed')is not True for x in verifiers.values()):
   self.decision('block',final['summary'],final,1);return lab.finish(row,'blocked','MODEL_LAB_PRODUCTION_VERIFICATION_BLOCKED')
  self.decision('complete',final['summary'],final,1);return lab.finish(row,'completed')
