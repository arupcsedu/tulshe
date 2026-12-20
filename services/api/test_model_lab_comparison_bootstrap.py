"""CPU-only synthetic seams. These tests grant no execution/qualification."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import pytest
from . import model_lab_comparison_bootstrap as boot,model_lab_coordinator_timing as clock,model_lab as lab
from .db import now
from services.model_lab import comparison_bootstrap as execute,roles


@pytest.fixture
def profile(monkeypatch):
 monkeypatch.setattr(boot,'source_digest',lambda:'a'*64)
 return {'schema_version':boot.SCHEMA+'-profile','action_id':'synthetic-action','source_sha256':'a'*64,
  'expires_at':(now()+timedelta(days=3)).isoformat(),'coverage_mode':'partial',
  'scope':{**{k:'b'*64 for k in ['campaign_config_sha256','dataset_digest','budget_scope_digest','serving_authority_sha256','serving_runtime_sha256']},
   'workspace_id':'synthetic-workspace','campaign_id':'synthetic-campaign','operator_id':'synthetic-operator','head_epoch':1},
  'native':{'profile_path':'/tmp/synthetic-native-profile','profile_sha256':'c'*64,'plan_path':'/tmp/synthetic-native-plan',
   'plan_sha256':'d'*64,'case_id':'synthetic-case','native_action_id':'synthetic-native'},
  'validation_import':{'evidence_id':'synthetic-evidence','digest':'e'*64},'budget_request_sha256':'f'*64,
  'grid':[{'sample_id':'scn09600-cam00','seed':42,'prompt_sha256':'a'*64}],
  'pair_budget':{'max_credits':630,'max_execution_seconds':1800,'max_storage_bytes':32*1024**2,'retention_days':7},
  'limits':{'max_wall_seconds':2*86400,'max_credits':950,'max_storage_bytes':2*1024**3,'max_native_operations':3}}


def test_finite_profile_is_separate_from_funding_and_has_no_commands(profile):
 assert boot.validate_profile(profile)==profile
 for field in ['qualified','funded','command','callback','release_qualified','first_frame']:
  candidate=deepcopy(profile);candidate[field]=True
  with pytest.raises(ValueError):boot.validate_profile(candidate)


@pytest.mark.parametrize('section,key,value',[('limits','max_wall_seconds',True),('limits','max_wall_seconds',604801),
 ('limits','max_credits',949),('limits','max_native_operations',2),('pair_budget','max_credits',631),
 ('pair_budget','max_execution_seconds',299),('pair_budget','max_storage_bytes',0),('pair_budget','retention_days',False)])
def test_actual_finite_caps_are_required(profile,section,key,value):
 profile[section][key]=value
 with pytest.raises(ValueError):boot.validate_profile(profile)


def test_test_split_duplicates_and_unpinned_source_rejected(profile):
 for mutation in [lambda p:p['grid'][0].update(sample_id='scn09900-cam00'),
   lambda p:p['grid'].append(deepcopy(p['grid'][0])),lambda p:p.update(source_sha256='0'*64),
   lambda p:p.update(expires_at=(now()+timedelta(days=8)).isoformat())]:
  p=deepcopy(profile);mutation(p)
  with pytest.raises(ValueError):boot.validate_profile(p)


def test_metadata_catalog_never_resolves_provider_or_native_inputs(monkeypatch,profile):
 monkeypatch.setattr(boot,'catalog',lambda:{'profiles':[{'id':'opaque','path':'/tmp/synthetic','sha256':'c'*64}]})
 monkeypatch.setattr(boot.shared,'private_profile',lambda *a:profile)
 monkeypatch.setattr(boot.shared,'current_operator',lambda *a:None)
 monkeypatch.setattr(boot,'_inputs',lambda *a:pytest.fail('catalog must not read actual native/provider/media inputs'))
 result=boot.catalog_status(None,'synthetic-workspace','synthetic-operator')
 assert result['profiles'][0]['id']=='opaque'and result['profiles'][0]['preflight_only']
 assert 'path'not in str(result)and result['scientific_training_admitted']is False
 assert boot.catalog_status(None,'foreign','synthetic-operator')['profiles']==[]


def test_opaque_admission_rejects_paths_and_quality_flags():
 for extra in ['profile_path','force','qualified','command']:
  with pytest.raises(ValueError):boot.admit_catalog(None,{}, {},{'request_id':'r','profile_id':'p','expected_head_epoch':1,extra:True})


def test_distinct_audit_slots_are_sixteen_and_all_seven_real_roles():
 assert len(execute.OUTER_SLOTS)==len(set(execute.OUTER_SLOTS))==16
 assert len([s for s in execute.OUTER_SLOTS if s.startswith('audit.')])==6
 manifest=roles.manifest('engineering-calibration-v1')
 assert {r['id']for r in manifest}==set(lab.ROLE_IDS)
 assert all('engineering'in r['responsibility'].lower()or'original'in r['responsibility'].lower()for r in manifest)


def test_parallel_wave_retains_veto_and_never_creates_a_fake_result():
 observed=[]
 class Client:
  def call(self,role,slot,round,packet):
   observed.append(slot);return {'role':role,'verdict':'block'if role=='training_developer'else'accept','next_task':'block'if role=='training_developer'else'execute'}
 with pytest.raises(ValueError,match='GENUINE_AGENT_VETO'):execute._wave(Client(),execute.DEVELOPERS,'prepare',0,{})
 assert sorted(observed)==sorted('prepare.'+r for r in execute.DEVELOPERS)
 assert len(observed)==3


def test_master_cannot_complete_instead_of_authorizing_native_work():
 client=SimpleNamespace(call=lambda *a:{'verdict':'accept','next_task':'complete'})
 with pytest.raises(ValueError,match='MASTER_NEXT_TASK_VETO'):
  execute._call(client,'master','master.execute',0,{},required_next='execute')


def test_original_strong_auth_provenance_is_not_renewed(monkeypatch):
 original=now()-timedelta(hours=1);admitted=now()-timedelta(minutes=1);end=now()+timedelta(hours=1)
 row={'id':'original','profile_sha256':'a'*64,'config_sha256':'b'*64,'session_hash':'original-session',
  'config':{'admitted_at':admitted.isoformat(),'execution_expires_at':end.isoformat(),'pair_budget':{'max_execution_seconds':7200}}}
 class Conn:
  def execute(self,*a):return SimpleNamespace(fetchone=lambda:row)
 monkeypatch.setattr(boot,'current',lambda *a,**k:row)
 monkeypatch.setattr(boot,'_load',lambda *a:({}, {'stepup_expires_at':original.isoformat()}))
 parent={'operation':'engineering_bootstrap','session_hash':'original-session','config':{
  'engineering_comparison':{'collection_id':'original','profile_sha256':'a'*64,'config_sha256':'b'*64},
  'authorization':{'admitted_at':admitted.isoformat(),'admitted_stepup_expires_at':original.isoformat(),'execution_expires_at':end.isoformat()}}}
 assert boot.child_delegation(Conn(),parent,original)
 assert not lab.delegation_valid(parent['config']['authorization'],original)
 assert not boot.child_delegation(Conn(),parent,original+timedelta(seconds=1))
 parent['config']['authorization']['execution_expires_at']=(end+timedelta(seconds=1)).isoformat()
 assert not boot.child_delegation(Conn(),parent,original)


def test_long_engineering_clock_does_not_extend_other_clock_scopes():
 base={'schema_version':clock.SCHEMA+'-profile','scope':{'kind':'engineering_comparison','workspace_id':'w','operator_id':'u','campaign_id':'c','head_epoch':1,
  'budget_scope_digest':'a'*64,'collection_id':'original','config_sha256':'b'*64},'source_sha256':clock.source_digest(),
  'expires_at':(now()+timedelta(days=3)).isoformat(),'max_wall_seconds':2*86400,'cleanup_wait_seconds':60,'max_jobs':2216,'max_quoted_credits':126320}
 assert clock.validate_profile(base)==base
 base['scope']={'kind':'private_case','workspace_id':'w','operator_id':'u','campaign_id':'c','head_epoch':1,'budget_scope_digest':'a'*64,'experiment_id':'p','config_sha256':'b'*64,'pair_digest':'c'*64}
 with pytest.raises(ValueError):clock.validate_profile(base)


def test_partial_grid_and_nine_outer_calls_cannot_qualify_full_budget():
 actual={'phase':'comparison_coordinator','method_id':clock.PHASE_METHODS['comparison_coordinator'][0],
  'unit_scope':clock.PHASE_METHODS['comparison_coordinator'][1],'coverage':{'covered_parent_units':1,'covered_outer_agent_calls':16,'covered_training_actions':1}}
 schedule={'validation':{'sample_seed_units':200},'final':{'matched_pairs':200}}
 with pytest.raises(ValueError):clock.budget_coverage(actual,schedule)
 actual['coverage'].update(covered_parent_units=200,covered_outer_agent_calls=9)
 with pytest.raises(ValueError):clock.budget_coverage(actual,schedule)
