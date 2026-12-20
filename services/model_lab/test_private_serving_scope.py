"""Prospective private role/config controls; no model or real DB qualification."""
from copy import deepcopy
from pathlib import Path
import pytest

from services.api import model_lab as lab,model_lab_production as production,model_lab_phase_timing as timing
from services.api.db import digest
from . import roles,production_orchestrator as flow
from .agent_jobs import Client,prompt
from .test_production_agent_packet import packet
from .test_production_orchestrator import row,api,Children
from .test_orchestrator import Calls

SCOPE='private-serving-v1'


def opted_pair():
 return {'agent_scope':SCOPE,'agent_manifest_digest':digest(roles.manifest(SCOPE))}


def test_legacy_and_campaign_manifests_keep_their_original_directory_and_meaning():
 for scope,directory in [(None,'agents/model_lab'),('campaign-v1','agents/model_lab_campaign_v1')]:
  manifest=roles.manifest(scope)
  assert len(manifest)==7 and {r['id']for r in manifest}==set(roles.ROLE_IDS)
  assert all(r['skill_file']==directory+'/'+r['id']+'/SKILL.md'for r in manifest)
  assert all(r['responsibility']==next(spec[3]for spec in roles.ROLE_SPECS if spec[0]==r['id'])for r in manifest)
 legacy=production.agent_configuration({})
 assert legacy=={'manifest':roles.manifest(),'digest':digest(roles.manifest())}and 'scope'not in legacy


def test_new_manifest_is_explicit_seven_roles_and_pinned_private_scope():
 value=production.agent_configuration(opted_pair())
 assert value=={'scope':SCOPE,'manifest':roles.manifest(SCOPE),'digest':digest(roles.manifest(SCOPE))}
 assert len(value['manifest'])==7 and all(r['skill_file'].startswith('agents/model_lab_private_serving_v1/')for r in value['manifest'])
 assert all('serving'in r['responsibility'].lower()for r in value['manifest'])
 assert len(timing.SOURCE_FILES)==len(set(timing.SOURCE_FILES))
 assert {'services/model_lab/roles.py','services/api/model_lab_production.py'}<=set(timing.SOURCE_FILES)
 assert {r['skill_file']for r in value['manifest']}<=set(timing.SOURCE_FILES)
 for role in roles.ROLE_IDS:
  text=roles.instructions(role,SCOPE)
  assert 'production_evaluation'in text and 'private-serving-v1'in text
  assert 'false'in text and 'block'in text and 'private reasoning'in text
  assert 'For dataset campaigns'not in text and 'Multiface'not in text


@pytest.mark.parametrize('change',['missing_scope','missing_digest','stale_digest','unknown_scope','evaluation_sample',
 'campaign_scope','campaign_pair','campaign_safety'])
def test_scope_is_not_inferred_or_extended_to_scientific_flows(change):
 pair=opted_pair()
 if change=='missing_scope':pair.pop('agent_scope')
 elif change=='missing_digest':pair.pop('agent_manifest_digest')
 elif change=='stale_digest':pair['agent_manifest_digest']='0'*64
 elif change=='unknown_scope':pair['agent_scope']='campaign-v1'
 else:pair[change]={}
 with pytest.raises(ValueError,match='PRODUCTION_PRIVATE_AGENT_'):production.agent_configuration(pair)


@pytest.mark.parametrize('key',['campaign_pair','campaign_safety'])
@pytest.mark.parametrize('marker',[{}, {'run_id':'original'}])
def test_private_scope_rejected_before_campaign_or_safety_authority_delegation(monkeypatch,key,marker):
 from services.model_lab import campaign_pairs
 from services.api import model_lab_campaign_safety
 monkeypatch.setattr(campaign_pairs,'authority',lambda *a,**k:pytest.fail('Private scope reached scientific pair authority'))
 monkeypatch.setattr(model_lab_campaign_safety,'authority',lambda *a,**k:pytest.fail('Private scope reached safety authority'))
 value={'config':{'agents':{'scope':SCOPE},key:marker}}
 with pytest.raises(ValueError,match='PRODUCTION_PRIVATE_AGENT_SCOPE'):production._matches(None,value,lock=False)


def test_changed_actual_skill_bytes_invalidate_original_manifest_before_new_admission(tmp_path,monkeypatch):
 original=roles.ROOT
 for role in roles.ROLE_IDS:
  relative='agents/model_lab_private_serving_v1/'+role+'/SKILL.md'
  target=tmp_path/relative;target.parent.mkdir(parents=True);target.write_bytes((original/relative).read_bytes())
 monkeypatch.setattr(roles,'ROOT',tmp_path)
 pair=opted_pair();assert production.agent_configuration(pair)['digest']==pair['agent_manifest_digest']
 target=roles.skill_path('evaluation_verifier',SCOPE);target.write_text(target.read_text()+'\nChanged prospective skill.\n')
 with pytest.raises(ValueError,match='MANIFEST_CHANGED'):production.agent_configuration(pair)


@pytest.mark.parametrize('capability',['text-qwen35-9b','text-qwen38-27b-64k-bf16'])
@pytest.mark.parametrize('role,slot',flow.AGENT_SLOTS)
def test_actual_client_render_uses_private_role_scope_for_both_packet_routes(capability,role,slot):
 full=packet();cfg=full['config'];cfg['agent_capability_id']=capability;cfg['project_id']='synthetic-project'
 cfg['production'].update(opted_pair());cfg['agents']=production.agent_configuration(cfg['production'])
 full['config_sha256']=digest(cfg)
 view=flow.agent_packet(role,slot,full)
 rendered=Client({'id':full['experiment_id'],'workspace_id':'synthetic-workspace','operator_id':'synthetic-operator',
  'operation':'production_evaluation','config':cfg},lambda:None)._body(role,view)['input']['prompt']
 assert rendered==prompt(role,view,scope=SCOPE)
 assert rendered.startswith(roles.instructions(role,SCOPE))
 assert 'For dataset campaigns'not in rendered
 assert cfg['agents']['digest']==cfg['production']['agent_manifest_digest']
 if capability=='text-qwen35-9b':assert len(rendered.encode())<=flow.MAX_AGENT_PROMPT_BYTES


def test_post_generation_verifier_veto_stays_binding_despite_master_accept(api):
 value=row();value['config']['production'].update(opted_pair());value['config']['agents']=production.agent_configuration(value['config']['production'])
 value['config_sha256']=digest(value['config']);client=Calls();original=client.call
 def block(role,slot,round,packet):
  decision=original(role,slot,round,packet)
  if slot=='verify-evaluation_verifier':decision.update(verdict='block',next_task='block')
  return decision
 client.call=block;children=Children()
 flow.ProductionOrchestrator(value,lambda:None,client=client,children=children,pause=lambda _:None).run()
 assert len(client.log)==9 and children.create_calls==2
 assert api[-1][0]=='finish'and api[-1][1][1]=='blocked'


def test_valid_private_serving_fixture_can_complete_while_qualification_stays_false(api):
 value=row();value['config']['production'].update(opted_pair())
 value['config']['agents']=production.agent_configuration(value['config']['production'])
 value['config']['policy'].update(quality_qualified=False,release_qualified=False)
 value['config_sha256']=digest(value['config']);before=deepcopy(value['config']);client=Calls()
 flow.ProductionOrchestrator(value,lambda:None,client=client,children=Children(),pause=lambda _:None).run()
 assert len(client.log)==9 and api[-1][1][1]=='completed'and value['config']==before
 assert all(value['config']['policy'][k]is False for k in ['production_eligible','quality_qualified','release_qualified'])
 assert all(value['config']['production'][k]is False for k in ['quality_qualified','release_qualified'])


def test_private_scope_cannot_override_full_deterministic_verifier_failure(monkeypatch):
 full=packet();full['config']['production'].update(opted_pair())
 full['config']['agents']=production.agent_configuration(full['config']['production']);full['config_sha256']=digest(full['config'])
 full['production_jobs']['candidate'].pop('output_sha256')
 class ClientDouble:
  def call(self,role,slot,round,view):
   assert view['role_tests']['passed']is False
   return {'verdict':'accept','next_task':'complete','tests_passed':True}
 result=flow.ProductionOrchestrator({'config':full['config']},lambda:None,client=ClientDouble(),lane=object()).call(
  'evaluation_verifier','verify-evaluation_verifier',1,full)
 assert result['tests_passed']is False and result['executed_tests']['passed']is False
