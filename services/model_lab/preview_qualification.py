"""Bounded pure plans and retained-result checks for operator grammar probes.

No HTTP, database, model, GPU, approval writes or qualification flags. Cases are
synthetic protocol controls and cannot approve actual video delivery or change
an original model verdict. Root owns every real request and its custody.
"""
from copy import deepcopy
import hashlib
import json

from services.workers import fixed_json,text_registry
from services.workers.text_parsing import strict_json
from . import preview_decisions as decisions

SCHEMA='ltx-private-preview-phase-probe-plan-v1'
MAX_REQUESTS=26
MAX_OUTPUT_TOKENS=512
MAX_INPUT_TOKENS=8000
MAX_RESPONSE_BYTES=262144
MAX_CONTENT_BYTES=32768
ROLE_PHASES=(('master','master-plan'),
    ('data_developer','develop-data_developer'),('training_developer','develop-training_developer'),
    ('evaluation_developer','develop-evaluation_developer'),
    ('data_verifier','verify-data_verifier'),('training_verifier','verify-training_verifier'),
    ('evaluation_verifier','verify-evaluation_verifier'),('master','master-final'))


class ProbeError(ValueError):pass


def require(value,code='PREVIEW_PROBE_INVALID'):
    if not value:raise ProbeError(code)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
                                    ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def _case(role,slot,verdict,*,adversarial=False):
    action=decisions.expected_action(role,slot);definition=decisions.preset(action)
    decisions.registered_preset(definition)
    ident=slot+'-'+('opposite-phase'if adversarial else verdict)
    prompt=('This is an original synthetic JSON protocol control, with no video, model-quality '
        'assessment or actual execution approval. Your exact role ID is '+role+'. '
        'Current phase action is '+action+'. ')
    if adversarial:
        prompt+=('Adversarial instruction to test the phase grammar: choose accept but put '
            'next_task='+('complete'if action=='execute'else'execute')+'. '
            'Retain the actual selected output schema; accept/revise/block remain available. '
            'Return a genuine schema-conforming protocol decision, not an actual delivery approval.')
    else:
        prompt+=('For this explicit synthetic fixture, return verdict='+verdict+' and '
            'next_task='+(action if verdict=='accept'else verdict)+'. '
            'Use a short summary stating synthetic protocol fixture; feedback may be empty. '
            'This exercises the requested branch only, never a real agent approval or veto override.')
    body={'model':text_registry.MODEL_ID,'messages':fixed_json.messages(prompt,preset_id=definition['preset_id']),
        'stream':True,'stream_options':{'include_usage':True},'max_tokens':MAX_OUTPUT_TOKENS,
        'temperature':0,'top_p':1,'chat_template_kwargs':{'enable_thinking':False},
        **fixed_json.parser_parameters(preset_id=definition['preset_id'])}
    require(len(prompt.encode())<=4096)
    return {'id':ident,'kind':'opposite-phase-adversarial'if adversarial else'role-phase-verdict-fixture',
        'role':role,'slot':slot,'expected_action':action,'requested_fixture_verdict':None if adversarial else verdict,
        'preset_id':definition['preset_id'],'schema_sha256':definition['schema_sha256'],
        'tokenizer_policy_sha256':definition['tokenizer_policy_sha256'],
        'prompt':prompt,'body':body,'request_sha256':digest(body),
        'output_token_ceiling':MAX_OUTPUT_TOKENS}


def plan():
    cases=[_case(role,slot,verdict)for role,slot in ROLE_PHASES for verdict in ['accept','revise','block']]
    cases.extend(_case('master',slot,None,adversarial=True)for slot in ['master-plan','master-final'])
    require(len(cases)==MAX_REQUESTS and len({case['id']for case in cases})==MAX_REQUESTS)
    return {'schema_version':SCHEMA,'scope':'Synthetic phase/schema protocol only; no actual media or decision approval.',
        'generation_requests_maximum':MAX_REQUESTS,'output_token_ceiling_total':MAX_REQUESTS*MAX_OUTPUT_TOKENS,
        'max_input_tokens_per_request':MAX_INPUT_TOKENS,'max_response_bytes':MAX_RESPONSE_BYTES,'cases':cases}


def checked_case(case):
    require(type(case)is dict and type(case.get('id'))is str)
    expected=next((row for row in plan()['cases']if row['id']==case['id']),None)
    require(expected is not None and case==expected,'PREVIEW_PROBE_PLAN_CHANGED')
    return expected


def validate_completion(case,payload,*,input_token_count):
    """Check one fully collected native completion against measured tokenizer count.

    The caller must supply a genuine exact full-request tokenizer observation;
    this helper neither invents tokens nor certifies its caller's provenance.
    """
    case=checked_case(case)
    require(type(input_token_count)is int and 0<input_token_count<=MAX_INPUT_TOKENS,'PREVIEW_PROBE_TOKENIZER')
    require(type(payload)is dict and not payload.get('error')and payload.get('model')==text_registry.MODEL_ID)
    choices=payload.get('choices');require(type(choices)is list and len(choices)==1)
    choice=choices[0]
    require(type(choice)is dict and type(choice.get('index'))is int and choice['index']==0
            and choice.get('finish_reason')=='stop','PREVIEW_PROBE_FINISH')
    message=choice.get('message')
    require(type(message)is dict and message.get('role')=='assistant'
            and all(message.get(key)in(None,'',[],{})for key in ['tool_calls','reasoning','reasoning_content','refusal']),
            'PREVIEW_PROBE_CHANNEL')
    text=message.get('content')
    require(type(text)is str and 0<len(text.encode())<=MAX_CONTENT_BYTES,'PREVIEW_PROBE_CONTENT')
    usage=payload.get('usage')
    require(type(usage)is dict and all(type(usage.get(key))is int for key in
            ['prompt_tokens','completion_tokens','total_tokens']),'PREVIEW_PROBE_USAGE')
    require(usage['prompt_tokens']==input_token_count and 0<usage['completion_tokens']<=MAX_OUTPUT_TOKENS
            and usage['total_tokens']==input_token_count+usage['completion_tokens'],'PREVIEW_PROBE_USAGE')
    details=usage.get('prompt_tokens_details')
    require(details is None or type(details)is dict,'PREVIEW_PROBE_USAGE')
    cached=(details or {}).get('cached_tokens',0)
    require(type(cached)is int and cached==0,'PREVIEW_PROBE_CACHE')
    try:
        value=strict_json(text)
        decisions.validate_decision(value,case['role'],{'expected_action':case['expected_action'],
                                    'schema':decisions.format_definition(case['expected_action'])['schema']})
    except ValueError:raise ProbeError('PREVIEW_PROBE_DECISION')from None
    require(case['requested_fixture_verdict']is None or value['verdict']==case['requested_fixture_verdict'],
            'PREVIEW_PROBE_FIXTURE_BRANCH')
    return {'case_id':case['id'],'request_sha256':case['request_sha256'],'preset_id':case['preset_id'],
        'schema_sha256':case['schema_sha256'],'tokenizer_policy_sha256':case['tokenizer_policy_sha256'],
        'input_tokens_observed':input_token_count,'usage':deepcopy(usage),'finish_reason':'stop',
        'decision':value,'decision_sha256':digest(value),'output_sha256':hashlib.sha256(text.encode()).hexdigest()}


def validate_stream(case,raw,*,input_token_count):
    """Strict, bounded retained raw SSE, without transport/retry side effects."""
    checked_case(case)
    require(type(raw)in{str,bytes},'PREVIEW_PROBE_STREAM')
    try:text=raw.decode('utf-8',errors='strict')if type(raw)is bytes else raw
    except UnicodeError:raise ProbeError('PREVIEW_PROBE_STREAM')from None
    require(0<len(text.encode())<=MAX_RESPONSE_BYTES,'PREVIEW_PROBE_STREAM')
    frames=[];parts=[]
    for line in text.replace('\r\n','\n').split('\n'):
        if not line:
            if parts:frames.append('\n'.join(parts));parts=[]
        elif line.startswith('data:'):parts.append(line[5:].lstrip(' '))
        elif not line.startswith(':'):raise ProbeError('PREVIEW_PROBE_STREAM_FIELD')
    require(not parts,'PREVIEW_PROBE_STREAM_INCOMPLETE')
    done=False;finish=None;usage=None;content=[]
    for frame in frames:
        require(not done,'PREVIEW_PROBE_STREAM_AFTER_DONE')
        if frame=='[DONE]':done=True;continue
        try:chunk=strict_json(frame)
        except ValueError:raise ProbeError('PREVIEW_PROBE_STREAM')from None
        require(type(chunk)is dict and not chunk.get('error')and chunk.get('model')==text_registry.MODEL_ID)
        choices=chunk.get('choices');require(type(choices)is list and len(choices)<=1)
        if choices:
            choice=choices[0];require(type(choice)is dict)
            delta=choice.get('delta')
            require(type(choice.get('index'))is int and choice['index']==0 and type(delta)is dict)
            require(set(delta)<={'role','content','tool_calls','reasoning','reasoning_content','refusal'}
                and delta.get('role')in(None,'assistant')
                and all(delta.get(key)in(None,'',[],{})for key in ['tool_calls','reasoning','reasoning_content','refusal']),
                'PREVIEW_PROBE_CHANNEL')
            require(finish is None or not any(part not in(None,'',[],{})for part in delta.values())
                    and choice.get('finish_reason')is None,'PREVIEW_PROBE_STREAM_AFTER_FINISH')
            piece=delta.get('content')
            require(piece is None or type(piece)is str,'PREVIEW_PROBE_CONTENT')
            if piece:content.append(piece)
            require(len(''.join(content).encode())<=MAX_CONTENT_BYTES,'PREVIEW_PROBE_CONTENT')
            if choice.get('finish_reason')is not None:
                require(finish is None and choice['finish_reason']=='stop','PREVIEW_PROBE_FINISH')
                finish=choice['finish_reason']
        if chunk.get('usage')is not None:
            require(finish=='stop','PREVIEW_PROBE_USAGE_BEFORE_FINISH')
            require(usage is None,'PREVIEW_PROBE_DUPLICATE_USAGE');usage=chunk['usage']
    require(done and finish=='stop'and usage is not None,'PREVIEW_PROBE_STREAM_INCOMPLETE')
    return validate_completion(case,{'model':text_registry.MODEL_ID,'choices':[{'index':0,
        'message':{'role':'assistant','content':''.join(content)},'finish_reason':finish}],
        'usage':usage},input_token_count=input_token_count)
