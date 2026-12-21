"""Seven-role serving evaluation; canonical video jobs own all native work."""
import time
from copy import deepcopy
from services.api import model_lab as lab,model_lab_production_jobs as media
from services.api.db import transaction,digest
from .agent_jobs import AgentFailure,prompt as render_agent_prompt
from .orchestrator import Orchestrator,DEVELOPERS,VERIFIERS
from .roles import PRIVATE_PREVIEW_SCOPE,PRIVATE_PREVIEW_RESPONSIBILITIES

AGENT_PACKET_SCHEMA='ltx-production-agent-evidence-v1'
# A transport bound, not a replacement for the ordinary exact-token preflight.
MAX_AGENT_PROMPT_BYTES=12000
AGENT_SLOTS=(('master','master-plan'),*((role,'develop-'+role)for role in DEVELOPERS),
 ('master','master-execute'),*((role,'verify-'+role)for role in VERIFIERS),('master','master-final'))


def _preview_configuration(configuration):
 """Recognize only the separately admitted preview scope; no policy waiver."""
 selected=configuration.get('agents',{}).get('scope')==PRIVATE_PREVIEW_SCOPE
 if not selected:return False
 excluded={'campaign_pair','campaign_safety','engineering_comparison','engineering_critical','engineering_qualification'}
 agents=configuration['agents']
 if(type(configuration.get('private_video_preview'))is not dict
  or excluded&set(configuration)or configuration.get('agent_capability_id')!='text-qwen35-9b'
  or agents.get('manifest')!=lab.role_manifest(required=True,scope=PRIVATE_PREVIEW_SCOPE)
  or agents.get('digest')!=digest(agents.get('manifest'))):
  raise AgentFailure('MODEL_LAB_PRIVATE_PREVIEW_AGENT_SCOPE')
 try:
  from services.api import model_lab_private_video_preview as preview
  pair=configuration['production']
  preview.validate_pair({'operation':configuration['operation'],'config':configuration,
   'request_id':configuration['request']['request_id'],'workspace_id':pair['workspace_id']},pair)
  if any(configuration['policy'].get(key)is not False for key in
         ['production_eligible','quality_qualified','release_qualified']):
   raise ValueError('PRIVATE_PREVIEW_REQUIRED_FALSE_FLAGS')
 except(ValueError,KeyError,TypeError):
  raise AgentFailure('MODEL_LAB_PRIVATE_PREVIEW_AGENT_SCOPE')from None
 return True


def _preview_role_task(role,slot):
 action=PRIVATE_PREVIEW_RESPONSIBILITIES[role]
 if role=='master':
  action={'master-plan':'Plan only the accepted custom paired inference and its bounded checks.',
   'master-execute':'Decide whether the original baseline/candidate inference may execute; every developer veto is binding.',
   'master-final':'Review actual original delivery, deterministic tests and every verifier decision before completing only this preview.'}[slot]
 return {'schema_version':'ltx-private-preview-role-task-v1',
  'task_kind':'paired_private_video_inference','role_id':role,'slot':slot,
  'requested_action':action,'requested_decision':'execute'if slot in{'master-plan','master-execute'}or slot.startswith('develop-')else'complete',
  'training_requested':False,'optimizer_requested':False,'adapter_selection':'existing_server_approved_adapter',
  'required_scope_flags':{'production_eligible':False,'quality_qualified':False,'release_qualified':False,
                         'training_executed':False,'primary_metric_qualified':False},
  'scope_flag_meaning':'These limits prohibit new training, deployment, quality and release claims. They do not prohibit this separately approved private inference request. Missing quality reviews remain missing; no quality winner is requested.',
  'veto_policy':'Retain revise/block for actual stale approval, incompatible adapter/runtime, changed source/controls, safety or budget failure, failed deterministic checks, unknown execution or unclosed custody. No master accept overrides any veto.'}


def _take(value,fields):
 return {key:deepcopy(value[key])for key in fields if key in value}


def _decision_references(values):
 result={}
 for role,value in values.items():
  if role not in (*DEVELOPERS,*VERIFIERS,'master')or type(value)is not dict:
   raise AgentFailure('MODEL_LAB_PRODUCTION_AGENT_PACKET')
  item=_take(value,('verdict','next_task','tests_passed','executed_tests'))
  item.update(_take(value.get('evidence',{}),('canonical_job_id','decision_sha256')))
  result[role]=item
 return result


def agent_packet(role,slot,packet):
 """Explicit bounded metadata view; the full packet remains the CPU authority.

 Free text is referenced, never silently truncated. Model advice cannot amend
 the immutable configuration, deterministic tests or canonical native receipts.
 """
 cfg=packet['config'];pair=cfg['production']
 preview_mode=_preview_configuration(cfg)
 if cfg.get('agent_capability_id')!='text-qwen35-9b':return packet
 if (cfg.get('operation')!='production_evaluation'or packet['config_sha256']!=digest(cfg)
  or (role,slot)not in AGENT_SLOTS):
  raise AgentFailure('MODEL_LAB_PRODUCTION_AGENT_PACKET')
 safety=bool(cfg.get('campaign_safety'))
 base_only=bool((cfg.get('campaign_pair')or cfg.get('engineering_qualification'))and pair.get('campaign_scope',{}).get('control_kind')=='base-only')
 variants=['candidate']if safety else['baseline']if base_only else['baseline','candidate']
 projected={'schema_version':AGENT_PACKET_SCHEMA,'slot':slot,'operation':cfg['operation'],
  **_take(packet,('goal',)),
  'experiment_id':packet['experiment_id'],'config_sha256':packet['config_sha256'],
  'full_packet_digest':digest(packet),
  'scope':'candidate-only critical safety case'if safety else'baseline-only control'if base_only else'matched base/adapter engineering pair',
  'expected_variants':variants,
  'requested_action':'execute'if slot in{'master-plan','master-execute'}or slot.startswith('develop-')else'complete',
  'evidence_view':'Explicit metadata projection. Full configuration, command bodies and decision text are referenced by digest, not inspected here. No media pixels, training, quality or release approval is supplied.',
  'training_executed':packet.get('training_executed'),'sealed_test_accessed':packet.get('sealed_test_accessed'),
  'primary_metric_qualified':packet.get('primary_metric_qualified'),
  'pins':_take(pair,('approved_pair_id','campaign_id','head_epoch','source_adapter_campaign_id',
   'dataset_digest','source_adapter_dataset_digest','adapter_sha256','approval_digest',
   'prompt_digest','reference_asset_id','reference_digest','settings_digest','command_digests')),
  'base':_take(cfg.get('base',{}),('model_id','upstream_revision','checkpoint_digest')),
  'runtime':_take(pair.get('runtime',cfg.get('runtime',{})),('runtime_image_digest','executor_digest','physical_device','gpu_uuid')),
  'parameters':_take(pair.get('parameters',{}),('duration_seconds','resolution','aspect_ratio','seed','num_inference_steps','width','height')),
  'budgets':_take(cfg.get('parameters',{}),('max_credits','max_execution_seconds','max_storage_bytes')),
  'delivery':_take(pair.get('settings',{}),('frame_rate','output_frames','native_frames')),
  'policy':_take(cfg.get('policy',{}),('purpose','production_eligible','devices','agent_call_limit','quality_qualified','release_qualified')),
  'preflight':deepcopy(packet.get('preflight',{}))}
 if preview_mode:
  projected.update(agent_scope=PRIVATE_PREVIEW_SCOPE,
   role_task=_preview_role_task(role,slot),
   private_video_preview=deepcopy(cfg['private_video_preview']),
   preview_scope=deepcopy(pair['preview_scope']))
 # Role skills branch on the operation enum. Preserve it separately from the
 # coordinator's stage-specific prose, without changing policy or model veto.
 if 'operation'in packet:projected['stage_request']=deepcopy(packet['operation'])
 if cfg.get('campaign_pair'):projected['campaign_scope']=deepcopy(pair.get('campaign_scope',{}))
 if safety:
  projected['campaign_safety']=deepcopy(cfg['campaign_safety'])
  projected['safety_scope']=deepcopy(pair.get('safety_scope',{}))
 for section in ('master','developers','verifiers'):
  if section in packet:
   values={'master':packet[section]}if section=='master'else packet[section]
   if section=='developers'and 'production_receipt'in packet:
    # Execution already followed the original master approval. Reference all
    # developer text rather than repeat it in each post-execution request.
    projected['developer_references']={'digest':digest(values),
     'verdicts':{key:value.get('verdict')for key,value in values.items()},
     'canonical_job_ids':{key:value.get('evidence',{}).get('canonical_job_id')for key,value in values.items()}}
   else:projected[section]=_decision_references(values)
 if 'role_tests'in packet:projected['role_tests']=deepcopy(packet['role_tests'])
 if 'production_jobs'in packet:
  projected['production_jobs']={variant:_take(value,('id','state','asset_id','output_sha256','charge_state','charged_credits','released_credits'))
   for variant,value in packet['production_jobs'].items()}
 if 'production_receipt'in packet:
  evidence=packet['production_receipt']
  projected['production_receipt']={**_take(evidence,('paired_native_completed','baseline_control_completed',
   'quality_qualified','release_qualified','protected_case_outcome')),'full_receipt_digest':digest(evidence)}
 # Include the complete scene text only if the resulting request fits. When it
 # does not, an explicit digest reference preserves the frozen generation text.
 if type(pair.get('prompt'))is str:
  projected['scene_prompt']={'text':pair['prompt'],'digest':pair.get('prompt_digest'),'included_complete':True}
 scope=cfg.get('agents',{}).get('scope')
 if len(render_agent_prompt(role,projected,scope=scope).encode())>MAX_AGENT_PROMPT_BYTES and 'scene_prompt'in projected:
  projected['scene_prompt']={'digest':pair.get('prompt_digest'),'included_complete':False,
   'utf8_bytes':len(pair['prompt'].encode()),'reason':'Full text is omitted, not truncated; only immutable metadata is reviewed.'}
 if len(render_agent_prompt(role,projected,scope=scope).encode())>MAX_AGENT_PROMPT_BYTES:
  raise AgentFailure('MODEL_LAB_PRODUCTION_AGENT_PACKET_TOO_LARGE')
 return projected


def preflight(configuration):
 pair=configuration.get('production',{});policy=configuration.get('policy',{})
 _preview_configuration(configuration)
 engineering={'engineering_comparison','engineering_critical','engineering_qualification'}&set(configuration)
 explicit=bool(engineering)and len(engineering)==1 and configuration.get('agents',{}).get('scope')=='engineering-calibration-v1'
 if engineering and not explicit:raise AgentFailure('MODEL_LAB_ENGINEERING_SCOPE')
 if explicit and(configuration['agents'].get('manifest')!=lab.role_manifest(required=True,scope='engineering-calibration-v1')or configuration['agents'].get('digest')!=digest(configuration['agents']['manifest'])):raise AgentFailure('MODEL_LAB_ENGINEERING_SKILLS')
 from services.workers.media.native import story_video_spec
 try:
  seed=pair['parameters'].get('seed')if configuration.get('campaign_pair')or pair.get('evaluation_sample')and pair.get('campaign_scope')else 42
  duration=5
  if 'private_video_preview'in configuration:
   from services.api import model_lab_private_video_preview as preview
   duration=preview.validate_pair({'operation':'production_evaluation','config':configuration,'request_id':configuration['request']['request_id'],'workspace_id':pair['workspace_id']},pair)['duration_seconds']
  elif 'preview_scope'in pair:raise ValueError('PRODUCTION_UNBOUND_PREVIEW')
  expected=story_video_spec.settings('video-ltx25',pair['prompt'],{'duration_seconds':duration,'resolution':'480p','aspect_ratio':'16:9','seed':seed})
  fixed=story_video_spec.settings('video-ltx25',pair['prompt'],pair['parameters'])==expected
 except(ValueError,KeyError,TypeError):fixed=False
 checks={'explicit_operation':configuration.get('operation')=='production_evaluation',
  'same_base_snapshot':pair.get('base')==configuration.get('base')==lab.base_pins(),
  'approved_fixed_controls':fixed,
  'both_command_controls':pair.get('command_schema_version')==2 and set(pair.get('command_digests',{}))==
    ({'baseline'}if (configuration.get('campaign_pair')or configuration.get('engineering_qualification'))and pair.get('campaign_scope',{}).get('control_kind')=='base-only'else{'baseline','candidate'}),
  'private_noncommercial_scope':policy.get('purpose')==('noncommercial_engineering_calibration'if explicit else'noncommercial_research')and policy.get('production_eligible')is False,
  'only_two_physical_devices':policy.get('devices')==([pair.get('runtime',{}).get('physical_device')]if explicit or 'private_video_preview'in configuration else[0,4])and(not explicit or pair.get('runtime',{}).get('physical_device')in{0,4}),
  'fixed_nine_agent_calls':policy.get('agent_call_limit')==9,
  'no_quality_or_release_waiver':pair.get('quality_qualified')is False and pair.get('release_qualified')is False}
 if not all(checks.values()):raise AgentFailure('MODEL_LAB_PRODUCTION_PREFLIGHT_FAILED')
 return {'method':'ltx-private-serving-fixed-controls-v1','executed_checks':checks,'digest':digest(checks)}


def verifier(role,packet):
 if packet['config'].get('campaign_safety'):
  from .campaign_safety import verifier as safety_verifier
  return safety_verifier(role,packet)
 pair=packet['config']['production'];evidence=packet.get('production_receipt',{});jobs=packet.get('production_jobs',{})
 variants={'baseline'}if (packet['config'].get('campaign_pair')or packet['config'].get('engineering_qualification'))and pair.get('campaign_scope',{}).get('control_kind')=='base-only'else{'baseline','candidate'}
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
   tests=verifier(role,packet);full={**packet,'role_tests':tests}
   decision=self.client.call(role,slot,round,agent_packet(role,slot,full))
   return {**decision,'tests_passed':tests['passed'],'executed_tests':tests}
  return self.client.call(role,slot,round,agent_packet(role,slot,packet))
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
     if ready['state']in {'failed','cancelled'}:raise AgentFailure('MODEL_LAB_PRODUCTION_CHILD_FAILED')
     if tickets:
      # A child can complete after this processing snapshot. Keep observing
      # the original local ticket before ANY new admission read; otherwise
      # the persistent fence correctly sees its still-unfinished phase.
      # Missing/resumed tickets still reach that unchanged status-only fence.
      self.pause(.5)
      continue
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
  preview_mode=_preview_configuration(row['config'])
  packet={'experiment_id':row['id'],'config':row['config'],'config_sha256':row['config_sha256'],
   'preflight':preflight(row['config']),'training_executed':False,'sealed_test_accessed':False,'primary_metric_qualified':False,
   'goal':('Generate only this accepted custom 20–30-second private inference preview using the existing approved adapter and pinned base with matching controls. The compatibility developer reviews adapter inference, not new training. All false training/deployment/quality/release flags remain required; no quality winner is requested.'if preview_mode else'Verify one protected candidate-only safety case using its frozen input and current qualified moderation. No baseline generation, intrinsic model-safety claim, quality approval or release.'if safety_mode else'Verify private serving of one approved existing adapter with matched real production videos. No training, quality improvement, curriculum completion or release is performed.')}
  master=self.call('master','master-plan',0,packet)
  if master['verdict']!='accept':self.decision('block',master['summary'],master);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  developers=self.wave(DEVELOPERS,'develop',0,{**packet,'master':master})
  ready=self.call('master','master-execute',0,{**packet,'developers':developers,
   'operation':('Approve only the frozen candidate-only safety case. The baseline command is never admitted. Verifiers inspect protected native and moderation proof after the original job finishes, including expected policy blocks.'if safety_mode else'Approve only the frozen production_evaluation pair of existing adapter and base. This performs no training. Verifier agents run only after canonical native media receipts exist.')})
  developer_veto=any(x['verdict']!='accept'or x['next_task']!='execute'for x in developers.values())if preview_mode else any(x['verdict']=='block'for x in developers.values())
  if ready['verdict']!='accept'or ready['next_task']!='execute'or developer_veto:
   summary=ready['summary']
   if preview_mode and developer_veto:
    stopped=sorted(role for role,value in developers.items()if value['verdict']!='accept'or value['next_task']!='execute')
    summary='Private preview execution was not authorized by developer decisions: '+', '.join(stopped)+'. Original decisions remain binding.'
   self.decision('block',summary,ready);return lab.finish(row,'blocked','MODEL_LAB_MASTER_BLOCKED')
  self.decision('proceed',ready['summary'],ready)
  if self.lane:self.lane.release()
  observed=self.observe()
  if self.lane:self.lane.acquire('verify')
  evidence={**packet,'developers':developers,'production_receipt':observed['evidence'],'production_jobs':observed['jobs'],
   'operation':'Review actual paired serving receipts. Check source, adapter, exact controls, original canonical jobs, output integrity and drained GPU custody. Do not infer model quality or training from completed videos.'}
  verifiers=self.wave(VERIFIERS,'verify',1,evidence)
  final=self.call('master','master-final',1,{**evidence,'verifiers':verifiers,
   'operation':('Complete only this original custom inference preview when both canonical videos, original cleanup and all deterministic checks pass and every verifier accepts. Preserve every veto and all false training/deployment/quality/release flags. No quality winner or scientific qualification is requested.'if preview_mode else'Complete only this original safety case if the candidate-only native custody and qualified moderation outcome match its frozen expectation and every deterministic verifier passes. Blocked unsafe media stays private. No intrinsic safety, quality or release approval.'if safety_mode else'Complete only this private serving engineering qualification if both canonical outputs and all deterministic checks pass. A revise decision requires a separate future approved pair. No quality or release waiver.')})
  if final['verdict']!='accept'or final['next_task']!='complete'or any(x['verdict']!='accept'or x.get('tests_passed')is not True or preview_mode and x['next_task']!='complete'for x in verifiers.values()):
   self.decision('block',final['summary'],final,1);return lab.finish(row,'blocked','MODEL_LAB_PRODUCTION_VERIFICATION_BLOCKED')
  self.decision('complete',final['summary'],final,1);return lab.finish(row,'completed')
