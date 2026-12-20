"""Bounded CPU metadata/control tests, never native or model qualification."""
from copy import deepcopy
import pytest

from services.api import model_lab_production as production
from services.api.db import digest
from . import production_orchestrator as flow
from .agent_jobs import prompt,AgentFailure
from .test_production_orchestrator import row

SLOTS=(('master','master-plan'),*((role,'develop-'+role)for role in flow.DEVELOPERS),
 ('master','master-execute'),*((role,'verify-'+role)for role in flow.VERIFIERS),('master','master-final'))


def decision(role,*,tests=None):
 value={'role':role,'summary':'সিন্থেটিক সিদ্ধান্ত🙂'*55,'feedback':['f'*500]*4,
  'verdict':'accept','next_task':'complete','evidence':{'canonical_job_id':'job_'+role,
   'decision_sha256':'d'*64}}
 if tests is not None:value.update(tests_passed=tests['passed'],executed_tests=tests)
 return value


def packet(kind='pair'):
 cfg=row()['config'];pair=cfg['production'];cfg['agent_capability_id']='text-qwen35-9b'
 pair['runtime']={'runtime_image_digest':'sha256:'+'4'*64,'executor_digest':'5'*64,
  'physical_device':0,'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'}
 pair['settings']={'huge_unabridged_metadata':'x'*50000}
 pair['prompt']='একটি মূল জ্যামিতিক দৃশ্য🙂'*70
 pair['prompt_digest']=__import__('hashlib').sha256(pair['prompt'].encode()).hexdigest()
 variants=['baseline','candidate']
 if kind=='base-only':
  cfg['campaign_pair']={'run_id':'run','control_kind':'base-only'}
  pair['campaign_scope']={'control_kind':'base-only','run_id':'run','sample_id':'sample'}
  pair['command_digests']={'baseline':'1'*64};variants=['baseline']
 elif kind=='safety':
  cfg['campaign_safety']={'run_id':'run','batch_id':'batch','case_intent_id':'case-intent','case_digest':'a'*64}
  pair['safety_scope']={**cfg['campaign_safety'],'case_id':'case','candidate_digest':pair['adapter_sha256']}
  pair['campaign_scope']={'control_kind':'adapter-pair','run_id':'run','sample_id':'case'}
  variants=['candidate']
 evidence={'paired_native_completed':kind=='pair','baseline_control_completed':kind=='base-only',
  'quality_qualified':False,'release_qualified':False}
 if kind=='safety':evidence['protected_case_outcome']={'resolved':True,'outcome':'output_block','protected':True,
  'job_id':'job_candidate','case_id':'case','case_digest':'a'*64,'adapter_sha256':pair['adapter_sha256'],
  'safety_case_id':'scan','protected_scan_id':'protected-scan','output_sha256':'7'*64,
  'native_receipt_sha256':'8'*64,'request_digest':'9'*64,'settings_digest':pair['settings_digest'],
  'qualified_policy_result':True,'native_process_drained':True,'prior_profile_restored':True,
  'quality_qualified':False,'release_qualified':False}
 result={'experiment_id':'lab_cpu_fixture','config':cfg,'config_sha256':digest(cfg),
  'preflight':flow.preflight(cfg),'training_executed':False,'sealed_test_accessed':False,
  'primary_metric_qualified':False,'goal':'Synthetic metadata stress only; no real video exists.',
  'production_receipt':evidence,'production_jobs':{variant:{'id':'job_'+variant,'state':'completed',
   'asset_id':'asset_'+variant,'output_sha256':'6'*64,'charge_state':'settled',
   'charged_credits':225,'released_credits':0}for variant in variants},
  'developers':{role:decision(role)for role in flow.DEVELOPERS}}
 result['verifiers']={role:decision(role,tests=flow.verifier(role,result))for role in flow.VERIFIERS}
 return result


@pytest.mark.parametrize('kind',['pair','base-only','safety'])
@pytest.mark.parametrize('role,slot',SLOTS)
def test_all_nine_role_envelopes_are_bounded_with_maximal_decisions_and_unicode(kind,role,slot):
 full=packet(kind);before=deepcopy(full)
 if role in flow.VERIFIERS:full['role_tests']=flow.verifier(role,full);before=deepcopy(full)
 assert len(prompt(role,full).encode())>32000
 view=flow.agent_packet(role,slot,full)
 assert len(prompt(role,view).encode())<=flow.MAX_AGENT_PROMPT_BYTES
 assert full==before and view['full_packet_digest']==digest(full)
 assert view['config_sha256']==full['config_sha256']
 assert view['pins']['adapter_sha256']==full['config']['production']['adapter_sha256']
 assert view['pins']['reference_digest']is None and view['pins']['command_digests']==full['config']['production']['command_digests']
 assert view['production_jobs']==full['production_jobs']
 assert view['runtime']['physical_device']==0
 assert view['requested_action']==('execute'if slot in{'master-plan','master-execute'}or slot.startswith('develop-')else'complete')
 if role in flow.VERIFIERS:assert view['role_tests']==full['role_tests']
 if kind=='safety':
  assert view['expected_variants']==['candidate']and set(view['production_jobs'])=={'candidate'}
  assert view['production_receipt']['protected_case_outcome']==full['production_receipt']['protected_case_outcome']
 elif kind=='base-only':assert view['expected_variants']==['baseline']and set(view['production_jobs'])=={'baseline'}
 else:assert view['expected_variants']==['baseline','candidate']
 scene=view['scene_prompt']
 if scene['included_complete']:assert scene['text']==full['config']['production']['prompt']
 else:assert 'text'not in scene and scene['digest']==full['config']['production']['prompt_digest']and 'not truncated'in scene['reason']


def test_post_execution_free_text_is_referenced_not_silently_sliced():
 full=packet();view=flow.agent_packet('master','master-final',full)
 assert view['developer_references']['digest']==digest(full['developers'])
 assert view['developer_references']['canonical_job_ids']=={role:value['evidence']['canonical_job_id']for role,value in full['developers'].items()}
 for role,value in full['verifiers'].items():
  assert view['verifiers'][role]['executed_tests']==value['executed_tests']
  assert view['verifiers'][role]['decision_sha256']==value['evidence']['decision_sha256']
 assert 'summary'not in view['verifiers']['data_verifier']and 'feedback'not in view['verifiers']['data_verifier']
 assert 'referenced by digest'in view['evidence_view']


def test_full_cpu_verification_precedes_projection_and_cannot_be_overridden(monkeypatch):
 full=packet();full['production_jobs']['candidate'].pop('output_sha256')
 class Client:
  def call(self,role,slot,round,view):
   assert view['full_packet_digest']==digest({**full,'role_tests':flow.verifier(role,full)})
   assert view['role_tests']['checks']['both_mp4_assets_exist']is False
   return decision(role)
 value={'config':full['config']}
 result=flow.ProductionOrchestrator(value,lambda:None,client=Client(),lane=object()).call('evaluation_verifier','verify-evaluation_verifier',1,full)
 assert result['tests_passed']is False and result['executed_tests']==flow.verifier('evaluation_verifier',full)


@pytest.mark.parametrize('damage',['essential_identity','role_tests','config_digest'])
def test_oversized_or_changed_core_fails_before_client_admission(damage):
 full=packet()
 if damage=='essential_identity':
  full['config']['production']['approved_pair_id']='x'*50000;full['config_sha256']=digest(full['config'])
 elif damage=='role_tests':full['role_tests']={'checks':{'x'*50000:True}}
 else:full['config_sha256']='0'*64
 class Client:
  def call(self,*_):pytest.fail('Oversized evidence reached client/admission')
 with pytest.raises(AgentFailure,match='AGENT_PACKET'):
  flow.ProductionOrchestrator({'config':full['config']},lambda:None,client=Client(),lane=object()).call('master','master-final',1,full)


def test_other_agent_profiles_keep_the_existing_exact_packet():
 full=packet();full['config']['agent_capability_id']='text-qwen38-27b-64k-bf16'
 assert flow.agent_packet('master','master-plan',full)is full


def test_only_nine_original_production_slots_are_accepted():
 full=packet()
 with pytest.raises(AgentFailure,match='AGENT_PACKET'):
  flow.agent_packet('master','master-final-retry',full)


@pytest.mark.parametrize('kind',['pair','base-only','safety'])
@pytest.mark.parametrize('role,slot',SLOTS)
def test_role_skill_operation_goal_stage_and_exact_limits_are_preserved(kind,role,slot):
 full=packet(kind);cfg=full['config'];pair=cfg['production']
 full['goal']='Verify only private fixed serving of an existing approved adapter. No training, quality winner, release, scientific closure or human-review waiver.'
 full['operation']='Check only original canonical serving and delivery evidence; block actual missing authority, failed tests or invalid safety proof.'
 cfg['parameters']={'max_credits':630,'max_execution_seconds':1200,'max_storage_bytes':16*1024**2,
  'unrelated_internal_metadata':'not projected'}
 from services.workers.media.native import story_video_spec
 pair['parameters']=story_video_spec.settings('video-ltx25',pair['prompt'],pair['parameters'])
 pair['settings'].update(frame_rate=24,output_frames=120,native_frames=121)
 cfg['policy'].update(quality_qualified=False,release_qualified=False)
 full['config_sha256']=digest(cfg);before=deepcopy(full)
 if role in flow.VERIFIERS:full['role_tests']=flow.verifier(role,full);before=deepcopy(full)
 view=flow.agent_packet(role,slot,full)
 assert view['operation']=='production_evaluation' and view['stage_request']==full['operation']
 assert view['goal']==full['goal'] and view['policy']['production_eligible']is False
 assert view['policy']['quality_qualified']is False and view['policy']['release_qualified']is False
 assert view['budgets']=={k:cfg['parameters'][k]for k in('max_credits','max_execution_seconds','max_storage_bytes')}
 assert view['delivery']=={'frame_rate':24,'output_frames':120,'native_frames':121}
 assert view['parameters']['width']==854 and view['parameters']['height']==480
 assert 'unrelated_internal_metadata'not in view['budgets']
 assert full==before and len(prompt(role,view).encode())<=12000
 if kind=='safety':assert view['expected_variants']==['candidate']and view['campaign_safety']==cfg['campaign_safety']
 elif kind=='base-only':assert view['expected_variants']==['baseline']
 else:assert view['expected_variants']==['baseline','candidate']


@pytest.mark.parametrize('field',['goal','operation'])
def test_oversize_coordinator_prose_is_rejected_not_silently_dropped(field):
 full=packet();full[field]='essential coordinator scope '*5000
 with pytest.raises(AgentFailure,match='AGENT_PACKET_TOO_LARGE'):
  flow.agent_packet('master','master-final',full)


def test_historical_pair_read_does_not_reload_current_projection_or_profile(monkeypatch):
 full=packet();original=row();original['config']=full['config']
 monkeypatch.setattr(production,'_document',lambda:pytest.fail('Historical pair reloaded current authority'))
 saved=deepcopy(original['config']['production'])
 assert production.get_pair(None,original)==saved
 returned=production.get_pair(None,original);returned['prompt']='changed local copy'
 assert original['config']['production']==saved
