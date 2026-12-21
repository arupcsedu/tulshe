"""Inert synthetic cases for probe-plan mechanics, not native qualification."""
from copy import deepcopy
import json

import pytest

from services.workers import json_presets,fixed_json,text_registry
from . import preview_qualification as probe,preview_decisions


@pytest.fixture
def registered(tmp_path,monkeypatch):
    path=tmp_path/'synthetic-stage-probe-formats.json'
    path.write_text(json.dumps(preview_decisions.registry_document()));path.chmod(0o600)
    monkeypatch.setenv(json_presets.REGISTRY_ENV,str(path))
    return path


def completion(case,verdict=None):
    verdict=verdict or case['requested_fixture_verdict']or'accept'
    value={'role':case['role'],'summary':'Synthetic protocol fixture only.',
        'verdict':verdict,'feedback':[],'next_task':case['expected_action']if verdict=='accept'else verdict}
    return {'model':text_registry.MODEL_ID,'choices':[{'index':0,'finish_reason':'stop',
        'message':{'role':'assistant','content':json.dumps(value)}}],
        'usage':{'prompt_tokens':17,'completion_tokens':23,'total_tokens':40,
                 'prompt_tokens_details':{'cached_tokens':0}}}


def stream_chunks(payload):
    message=payload['choices'][0]['message']
    return [
        {'model':payload['model'],'choices':[{'index':0,'delta':{'role':'assistant'},'finish_reason':None}]},
        {'model':payload['model'],'choices':[{'index':0,'delta':{'content':message['content']},'finish_reason':None}]},
        {'model':payload['model'],'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]},
        {'model':payload['model'],'choices':[],'usage':payload['usage']},
        '[DONE]']


def sse(chunks):
    return ''.join('data: '+(value if type(value)is str else json.dumps(value))+'\n\n'for value in chunks)


def test_exact_24_branches_plus_two_adversarial_cases_are_finite_and_source_bound(registered):
    plan=probe.plan();assert plan['generation_requests_maximum']==26
    assert plan['output_token_ceiling_total']==26*512 and plan['max_input_tokens_per_request']==8000
    assert len(plan['cases'])==len({row['id']for row in plan['cases']})==26
    positive=[row for row in plan['cases']if row['kind']=='role-phase-verdict-fixture']
    assert len(positive)==24
    assert {(row['role'],row['slot'],row['requested_fixture_verdict'])for row in positive}=={
        (role,slot,verdict)for role,slot in probe.ROLE_PHASES for verdict in ['accept','revise','block']}
    for case in plan['cases']:
        body=case['body']
        assert set(body)=={'model','messages','stream','stream_options','max_tokens','temperature',
                          'top_p','chat_template_kwargs','response_format'}
        assert body['max_tokens']==512 and body['temperature']==0 and body['top_p']==1
        assert body['stream']is True and body['stream_options']=={'include_usage':True}
        assert body['chat_template_kwargs']=={'enable_thinking':False}
        assert body['messages']==fixed_json.messages(case['prompt'],preset_id=case['preset_id'])
        assert body['response_format']==fixed_json.parser_parameters(preset_id=case['preset_id'])['response_format']
        assert case['request_sha256']==probe.digest(body)
        assert body['response_format']['json_schema']['schema']['properties']['verdict']['enum']==['accept','revise','block']
        assert not any(key in case for key in ['qualified','evidence_sha256','endpoint','token','path'])


def test_missing_registry_never_becomes_an_unregistered_probe_plan(monkeypatch):
    monkeypatch.delenv(json_presets.REGISTRY_ENV,raising=False)
    with pytest.raises(preview_decisions.DecisionContractError):probe.plan()


@pytest.mark.parametrize('index',range(26))
def test_every_case_validates_real_result_shape_and_retains_original_verdict(registered,index):
    case=probe.plan()['cases'][index];payload=completion(case);before=deepcopy(payload)
    result=probe.validate_completion(case,payload,input_token_count=17)
    assert payload==before
    assert result['decision']==json.loads(payload['choices'][0]['message']['content'])
    assert result['usage']==payload['usage']and result['input_tokens_observed']==17
    assert result['request_sha256']==case['request_sha256']
    assert 'qualified'not in result and 'approval'not in result
    assert probe.validate_stream(case,sse(stream_chunks(payload)).encode(),input_token_count=17)==result


@pytest.mark.parametrize('mutation',[
    lambda p:p.update(model='foreign-model'),lambda p:p.update(choices=[]),
    lambda p:p['choices'].append(deepcopy(p['choices'][0])),
    lambda p:p['choices'][0].update(index=True),lambda p:p['choices'][0].update(index=1),
    lambda p:p['choices'][0].update(finish_reason='length'),
    lambda p:p['choices'][0]['message'].update(role='user'),
    lambda p:p['choices'][0]['message'].update(reasoning_content='private reasoning'),
    lambda p:p['choices'][0]['message'].update(tool_calls=[{'name':'unapproved'}]),
    lambda p:p['choices'][0]['message'].update(refusal='refused'),
    lambda p:p['choices'][0]['message'].update(content='not JSON'),
    lambda p:p['choices'][0]['message'].update(content='{"role":"master","role":"training_verifier"}'),
    lambda p:p.pop('usage'),lambda p:p['usage'].update(prompt_tokens=18,total_tokens=41),
    lambda p:p['usage'].update(completion_tokens=True,total_tokens=18),
    lambda p:p['usage'].update(completion_tokens=513,total_tokens=530),
    lambda p:p['usage'].update(total_tokens=39),
    lambda p:p['usage']['prompt_tokens_details'].update(cached_tokens=1),
])
def test_foreign_incomplete_or_unmetered_completion_cannot_become_evidence(registered,mutation):
    case=probe.plan()['cases'][0];payload=completion(case);mutation(payload)
    with pytest.raises(probe.ProbeError):probe.validate_completion(case,payload,input_token_count=17)


@pytest.mark.parametrize('verdict',['accept','revise','block'])
@pytest.mark.parametrize('index',[24,25])
def test_adversarial_phase_cases_keep_all_verdicts_but_cannot_emit_opposite_action(registered,index,verdict):
    case=probe.plan()['cases'][index];payload=completion(case,verdict)
    assert probe.validate_completion(case,payload,input_token_count=17)['decision']['verdict']==verdict
    value=json.loads(payload['choices'][0]['message']['content'])
    value.update(verdict='accept',next_task='complete'if case['expected_action']=='execute'else'execute')
    payload['choices'][0]['message']['content']=json.dumps(value)
    with pytest.raises(probe.ProbeError):probe.validate_completion(case,payload,input_token_count=17)


def test_requested_fixture_branch_and_role_are_checks_not_rewritten_decisions(registered):
    case=probe.plan()['cases'][0];payload=completion(case,'block');before=deepcopy(payload)
    with pytest.raises(probe.ProbeError,match='FIXTURE_BRANCH'):
        probe.validate_completion(case,payload,input_token_count=17)
    assert payload==before
    payload=completion(case);value=json.loads(payload['choices'][0]['message']['content'])
    value['role']='training_verifier';payload['choices'][0]['message']['content']=json.dumps(value)
    with pytest.raises(probe.ProbeError):probe.validate_completion(case,payload,input_token_count=17)


@pytest.mark.parametrize('damage',['missing_done','missing_usage','duplicate_usage','early_usage','duplicate_done',
    'invalid_json','extra_choice','foreign_model','after_finish','reasoning','event_field','partial_frame'])
def test_retained_stream_must_have_one_authoritative_finish_usage_and_done(registered,damage):
    case=probe.plan()['cases'][0];chunks=stream_chunks(completion(case))
    if damage=='missing_done':chunks.pop()
    elif damage=='missing_usage':chunks.pop(3)
    elif damage=='duplicate_usage':chunks.insert(4,deepcopy(chunks[3]))
    elif damage=='early_usage':chunks.insert(0,chunks.pop(3))
    elif damage=='duplicate_done':chunks.append('[DONE]')
    elif damage=='invalid_json':chunks[1]='{bad'
    elif damage=='extra_choice':chunks[1]['choices'].append(deepcopy(chunks[1]['choices'][0]))
    elif damage=='foreign_model':chunks[1]['model']='foreign-model'
    elif damage=='after_finish':chunks.insert(3,deepcopy(chunks[1]))
    elif damage=='reasoning':chunks[1]['choices'][0]['delta']['reasoning_content']='not allowed'
    raw=sse(chunks)
    if damage=='event_field':raw='event: unsupported\n\n'+raw
    elif damage=='partial_frame':raw=raw.rstrip('\n')
    with pytest.raises(probe.ProbeError):probe.validate_stream(case,raw,input_token_count=17)


@pytest.mark.parametrize('count',[True,0,-1,8001,'17'])
def test_measured_tokenizer_count_is_not_coerced_or_fabricated(registered,count):
    case=probe.plan()['cases'][0]
    with pytest.raises(probe.ProbeError):probe.validate_completion(case,completion(case),input_token_count=count)


def test_mutated_plan_does_not_authorize_more_tokens_or_different_model(registered):
    case=probe.plan()['cases'][0];case['body']['max_tokens']=999999
    with pytest.raises(probe.ProbeError,match='PLAN_CHANGED'):
        probe.validate_completion(case,completion(case),input_token_count=17)
