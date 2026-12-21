"""Pure phase-schema, registered-format and client-body controls.

The private registry file is an explicit synthetic fixture. No native parser
profile is created/qualified; no model, provider, DB or GPU is contacted.
"""
from copy import deepcopy
from contextlib import contextmanager
import json

import pytest

from services.api.db import digest
from services.api.db import now
from services.workers import json_presets, fixed_json, text_client
from services.workers.text_parsing import check_schema,validate
from . import agent_jobs,preview_decisions as protocol,production_orchestrator as flow,roles
from .test_private_preview_roles import preview_row,evidence
from services.api.test_model_lab_private_video_preview_controls import preview_binding


@pytest.fixture
def registered(tmp_path,monkeypatch):
    path=tmp_path/'synthetic-preview-decision-formats.json'
    path.write_text(json.dumps(protocol.registry_document(),ensure_ascii=False));path.chmod(0o600)
    monkeypatch.setenv(json_presets.REGISTRY_ENV,str(path))
    return path


def packet(value,role,slot):
    return flow.agent_packet(role,slot,evidence(value))


def decision(role,action,verdict='accept'):
    return {'role':role,'summary':'Synthetic protocol decision, no model was called.',
        'verdict':verdict,'feedback':[],'next_task':action if verdict=='accept'else verdict}


def published_row(value,preset_id):
    """Synthetic native-shaped stored record, never an activated profile.

    Inert pins let the real immutable-output identity validator run. No fixture
    key/value is published to a runtime or treated as qualification evidence.
    """
    from services.workers import text_registry
    from services.workers.text_parsing import PARSER
    profile=fixed_json.fixture_output_profile(preset_id=preset_id)
    profile.update(synthetic=False,engine='vllm',model_id=text_registry.MODEL_ID,
        release_id=text_registry.RELEASE_ID,checkpoint_digest='a'*64,tokenizer_digest='b'*64,
        template_digest='c'*64,image_digest='sha256:'+'d'*64,upstream_revision='e'*40,
        parser_id=PARSER,parser_profile_id='synthetic_phase_output_only',
        tokenizer_protocol=fixed_json.TOKENIZER_PROTOCOL,
        tokenizer_policy_sha256=json_presets.get_preset(preset_id)['tokenizer_policy_sha256'])
    text=fixed_json.canonical_text(value,preset_id=preset_id)
    return {'id':'synthetic-completed-job','workspace_id':'workspaceA','user_id':'synthetic-operator',
        'state':'completed','event_cursor':0,'created_at':now(),'error':None,
        'output_text':text,'result':{'text':text,'structured_output':{'value':deepcopy(value),'output_profile':deepcopy(profile)}},
        'payload':{'capability_id':'text-qwen35-9b','mode':'text','model_id':text_registry.MODEL_ID,
            'route':'native-vllm-text','release_id':text_registry.RELEASE_ID,'price_version':'synthetic-only',
            'limits':{'max_input_tokens':8000,'max_output_tokens':512},'retention_days':1,
            'parameters':{'max_output_tokens':512,'output_preset':preset_id},'output_profile':profile}}


def test_two_fixed_stage_formats_are_closed_detached_and_not_qualification():
    document=protocol.registry_document();assert document['version']==1 and len(document['formats'])==2
    ids=[]
    for action,entry in zip(['execute','complete'],document['formats']):
        check_schema(entry['schema']);validate(entry['fixture_value'],entry['schema'])
        assert entry['fixture_value']['verdict']=='revise'
        assert set(entry)=={'label','instruction','schema','fixture_value'}
        assert entry['schema']['additionalProperties']is False
        assert entry['schema']['properties']['role']['enum']==list(roles.ROLE_IDS)
        assert entry['schema']['properties']['verdict']['enum']==['accept','revise','block']
        assert entry['schema']['properties']['next_task']['enum']==[action,'revise','block']
        definition=protocol.preset(action)
        assert definition['preset_id']=='registered-json-'+digest({'version':1,**entry})
        assert definition['schema_sha256']==digest(entry['schema'])
        ids.append(definition['preset_id'])
        entry['schema']['properties']['verdict']['enum']=['accept']
        assert protocol.format_definition(action)['schema']['properties']['verdict']['enum']==['accept','revise','block']
    assert len(set(ids))==2
    assert json_presets.PRESET_IDS==('answer-json-v1','outline-json-v1')


@pytest.mark.parametrize('role,slot',flow.AGENT_SLOTS)
@pytest.mark.parametrize('verdict',['accept','revise','block'])
def test_every_original_phase_preserves_all_genuine_verdict_branches(preview_row,role,slot,verdict):
    projected=packet(preview_row,role,slot);before=deepcopy(projected)
    contract=protocol.packet_contract(role,projected)
    action=protocol.expected_action(role,slot)
    value=decision(role,action,verdict);original=deepcopy(value)
    validate(value,contract['schema'])
    assert protocol.validate_decision(value,role,contract)==original and value==original
    assert projected==before
    rendered=agent_jobs.prompt(role,projected,scope=roles.PRIVATE_PREVIEW_SCOPE)
    assert 'For THIS phase, accept requires next_task="'+action+'"'in rendered
    assert len(rendered.encode())<=flow.MAX_AGENT_PROMPT_BYTES


@pytest.mark.parametrize('action,other',[('execute','complete'),('complete','execute')])
def test_wrong_phase_action_is_rejected_without_rewriting_even_when_verdict_accepts(action,other):
    contract={'expected_action':action,'schema':protocol.format_definition(action)['schema']}
    value=decision('master',other);before=deepcopy(value)
    with pytest.raises(ValueError):validate(value,contract['schema'])
    with pytest.raises(protocol.DecisionContractError):protocol.validate_decision(value,'master',contract)
    assert value==before


@pytest.mark.parametrize('verdict,wrong',[('accept','revise'),('accept','block'),
    ('revise','execute'),('revise','block'),('block','complete'),('block','revise')])
def test_inconsistent_verdict_task_pair_remains_failure_not_normalized(verdict,wrong):
    contract={'expected_action':'execute','schema':protocol.format_definition('execute')['schema']}
    value={**decision('master','execute',verdict),'next_task':wrong};before=deepcopy(value)
    with pytest.raises(protocol.DecisionContractError):protocol.validate_decision(value,'master',contract)
    assert value==before


def test_wrong_role_is_rejected_even_if_the_shared_schema_permits_its_enum_value():
    contract={'expected_action':'complete','schema':protocol.format_definition('complete')['schema']}
    value=decision('master','complete');validate(value,contract['schema'])
    with pytest.raises(protocol.DecisionContractError):protocol.validate_decision(value,'training_verifier',contract)


@pytest.mark.parametrize('role,slot',flow.AGENT_SLOTS)
def test_new_preview_body_mandatorily_selects_exact_registered_stage_format(preview_row,registered,role,slot):
    projected=packet(preview_row,role,slot);before=deepcopy(preview_row)
    body=agent_jobs.Client(preview_row,lambda:None)._body(role,projected,slot=slot)
    action=protocol.expected_action(role,slot)
    assert body['parameters']=={'max_output_tokens':512,'output_preset':protocol.preset(action)['preset_id']}
    assert 'response_format'not in body['parameters']
    assert text_client._parameters(body['parameters'])==body['parameters']
    assert body['capability_id']=='text-qwen35-9b'and body['selection']=='explicit'
    assert projected['full_packet_digest']in body['input']['prompt']
    assert preview_row==before
    # Registration alone never qualifies even one native runtime/profile.
    with pytest.raises(fixed_json.FixedJSONError):
        fixed_json.native_output_profile({},preset_id=body['parameters']['output_preset'])


def test_missing_or_withdrawn_registry_has_no_plain_text_fallback(preview_row,registered,monkeypatch):
    projected=packet(preview_row,'master','master-final')
    registered.unlink()
    with pytest.raises(agent_jobs.AgentFailure,match='PRESET_UNREGISTERED'):
        agent_jobs.Client(preview_row,lambda:None)._body('master',projected,slot='master-final')
    monkeypatch.delenv(json_presets.REGISTRY_ENV)
    with pytest.raises(agent_jobs.AgentFailure,match='PRESET_UNREGISTERED'):
        agent_jobs.Client(preview_row,lambda:None)._body('master',projected,slot='master-final')


@pytest.mark.parametrize('damage',['role_task_stage','top_stage','wrong_role','foreign_config',
    'foreign_parent','foreign_profile','foreign_scope','actual_slot','no_marker'])
def test_caller_data_cannot_select_a_different_phase_or_original_parent(preview_row,registered,damage):
    projected=packet(preview_row,'master','master-final');slot='master-final'
    if damage=='role_task_stage':projected['role_task']['requested_decision']='execute'
    elif damage=='top_stage':projected['requested_action']='execute'
    elif damage=='wrong_role':projected['role_task']['role_id']='training_verifier'
    elif damage=='foreign_config':projected['config_sha256']='0'*64
    elif damage=='foreign_parent':projected['experiment_id']='some-other-parent'
    elif damage=='foreign_profile':projected['private_video_preview']['profile_id']='some-other-profile'
    elif damage=='foreign_scope':projected['preview_scope']['source_pair_digest']='0'*64
    elif damage=='actual_slot':slot='master-execute'
    elif damage=='no_marker':preview_row['config'].pop('private_video_preview')
    with pytest.raises(agent_jobs.AgentFailure):
        agent_jobs.Client(preview_row,lambda:None)._body('master',projected,slot=slot)


def test_historical_scopes_keep_exact_plain_text_body_and_prompt(preview_row,monkeypatch):
    cfg=preview_row['config'];cfg['agents']['scope']='private-serving-v1'
    preview_row['config_sha256']=digest(cfg)
    projected={'an_original_packet':'unchanged'}
    monkeypatch.setattr(protocol,'registered_preset',lambda *_:pytest.fail('Historical body accessed new format'))
    body=agent_jobs.Client(preview_row,lambda:None)._body('master',projected)
    assert body['parameters']=={'max_output_tokens':512}
    rendered=agent_jobs.prompt('master',projected,scope='private-serving-v1')
    assert 'Prospective private-preview stage contract'not in rendered
    assert body['input']['prompt']==rendered


@pytest.mark.parametrize('role,slot',flow.AGENT_SLOTS)
@pytest.mark.parametrize('verdict',['accept','revise','block'])
def test_actual_client_completion_retains_model_verdict_and_phase_action(preview_row,registered,monkeypatch,role,slot,verdict):
    projected=packet(preview_row,role,slot)
    value=decision(role,protocol.expected_action(role,slot),verdict);records=[]
    @contextmanager
    def inert_transaction():yield None
    monkeypatch.setattr(agent_jobs,'transaction',inert_transaction)
    monkeypatch.setattr(agent_jobs.lab,'authority',lambda *a,**k:None)
    monkeypatch.setattr(agent_jobs.lab,'record_task',lambda *a,**k:records.append((a,k)))
    stored=published_row(value,protocol.preset(protocol.expected_action(role,slot))['preset_id'])
    monkeypatch.setattr(agent_jobs.jobs,'get_job',lambda *a,**k:stored)
    client=agent_jobs.Client(preview_row,lambda:None)
    monkeypatch.setattr(client,'_admit',lambda *a,**k:'synthetic-completed-job')
    returned=client._call(role,slot,0 if protocol.expected_action(role,slot)=='execute'else 1,projected)
    assert {k:returned[k]for k in value}==value
    assert returned['evidence']['canonical_job_id']=='synthetic-completed-job'
    assert returned['evidence']['decision_sha256']==digest(value)
    assert records[-1][0][2]=='completed'


def test_actual_client_wrong_post_phase_task_is_retained_as_failure_not_normalized(preview_row,registered,monkeypatch):
    projected=packet(preview_row,'master','master-final');records=[]
    original=decision('master','execute')
    @contextmanager
    def inert_transaction():yield None
    monkeypatch.setattr(agent_jobs,'transaction',inert_transaction)
    monkeypatch.setattr(agent_jobs.lab,'authority',lambda *a,**k:None)
    monkeypatch.setattr(agent_jobs.lab,'record_task',lambda *a,**k:records.append((a,k)))
    stored=published_row(decision('master','complete'),protocol.preset('complete')['preset_id'])
    stored['id']='synthetic-original-job'
    # Explicit malformed stored-output control; no worker could publish this
    # under the healthy strict phase schema. Retain it unchanged on rejection.
    stored['output_text']=stored['result']['text']=json.dumps(original)
    stored['result']['structured_output']['value']=deepcopy(original)
    monkeypatch.setattr(agent_jobs.jobs,'get_job',lambda *a,**k:stored)
    client=agent_jobs.Client(preview_row,lambda:None)
    monkeypatch.setattr(client,'_admit',lambda *a,**k:'synthetic-original-job')
    with pytest.raises(agent_jobs.AgentFailure):client._call('master','master-final',1,projected)
    assert original['next_task']=='execute'
    assert records[-1][0][2]=='failed'
    assert records[-1][1]['evidence']=={'canonical_job_id':'synthetic-original-job'}


def test_actual_slot_mismatch_cannot_reach_even_quote_transaction(preview_row,registered,monkeypatch):
    projected=packet(preview_row,'master','master-plan')
    monkeypatch.setattr(agent_jobs,'transaction',lambda:pytest.fail('A mismatched phase reached database/quote admission'))
    with pytest.raises(agent_jobs.AgentFailure):
        agent_jobs.Client(preview_row,lambda:None)._admit('master','master-final',1,projected)
