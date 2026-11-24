"""Independent literal schemas/policies and synthetic private HTTP facts.

No production preset registry or owner test helper supplies expected values.
The in-memory attestations below never become deployment qualification records.
"""
from copy import deepcopy
import hashlib
import json

ANSWER='answer-json-v1';OUTLINE='outline-json-v1'
SCHEMAS={ANSWER:{'type':'object','properties':{'answer':{'type':'string','maxLength':4096}},'required':['answer'],'additionalProperties':False},
 OUTLINE:{'type':'object','properties':{'answer':{'type':'string','minLength':1,'maxLength':4096},
 'title':{'type':'string','minLength':1,'maxLength':160},'bullets':{'type':'array','minItems':1,'maxItems':8,'items':{'type':'string','minLength':1,'maxLength':512}}},
 'required':['answer','title','bullets'],'additionalProperties':False}}
HASHES={ANSWER:'3d2d881ceee329e1ebde091027eb7aecd874f2446b5fc7e3bc822d21377d15cc',
 OUTLINE:'52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a'}
PIN_NAMES=('engine','model_id','release_id','checkpoint_digest','tokenizer_digest','template_digest','image_digest','upstream_revision')
PARSER='openai-chat-delta-json-v1'
SECRET='independent-outline-private-http-token-only-20261124'
DECOY='independent-outline-forbidden-decoy-token-only-20261124'
TEXT='Independent JSON: বাংলা e\u0301 🙂 <script>globalThis.__outlineXss=1</script>'
VALUES={ANSWER:{'answer':TEXT},OUTLINE:{'answer':TEXT,'title':'Outline · বাংলা 🙂','bullets':['First · e\u0301','<img src=x onerror="globalThis.__outlineXss=1">']}}
SG_PINS={'engine':'sglang','model_id':'Qwen/Qwen3.8-27B','release_id':'qwen38-27b-37561816-sglang-0519',
 'checkpoint_digest':'08178da8ece36df9cdc65e6de0535788cf6b205ed1a61020bde3b2910c607566',
 'upstream_revision':'37561816e66b5b9153b1b64c10968c18c1e6f4a0',
 'tokenizer_digest':'0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3',
 'template_digest':'af16f654968d47d09a6c604e00370b12dbc21f76456f59c9e98b82e84d9f6375',
 'image_digest':'sha256:2e2a89d9ceaba3acea105e3d095fefa4eb175e780351dfb64f541b4e15a9840d'}


def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def digest(value):return hashlib.sha256(packed(value).encode()).hexdigest()
def instruction(preset):
    prefix='Give a concise outline. Put the main answer in answer, a short heading in title, and one to eight brief points in bullets. ' if preset==OUTLINE else ''
    return prefix+'Return only one JSON object matching this exact public schema, without markdown or extra text: '+packed(SCHEMAS[preset])
def messages(preset,prompt):return [{'role':'system','content':instruction(preset)},{'role':'user','content':prompt}]
def policy(preset):return {'version':1,'protocol':'fixed-json-request-v1','system_instruction':instruction(preset),'schema_sha256':HASHES[preset],
 'template':'exact-chat-template-with-generation-prompt','response_format':'grammar-metadata-only','reasoning':'disabled'}
def response_format(preset):return {'type':'json_schema','json_schema':{'name':'schema_'+HASHES[preset][:16],'schema':deepcopy(SCHEMAS[preset]),'strict':True}}
def runtime_settings(cfg):return {key:deepcopy(cfg[key]) for key in ('max_input_tokens','max_output_tokens','context_window','reserved_context_tokens','concurrency','parser_settings','chat_template_kwargs')}

def configuration(engine='vllm'):
    pins=deepcopy(SG_PINS) if engine=='sglang' else {'engine':'vllm','model_id':'Qwen/Qwen3.5-9B','release_id':'qwen35-9b-c2022362-vllm-0191',
        'checkpoint_digest':'a'*64,'tokenizer_digest':'b'*64,'template_digest':'c'*64,'image_digest':'sha256:'+'d'*64,'upstream_revision':'e'*40}
    cfg={**pins,'base_url':'http://127.0.0.1:18461','tokenizer_base_url':'http://127.0.0.1:18462',
        'max_input_tokens':30000,'max_output_tokens':2500,'context_window':32768,'reserved_context_tokens':0,'concurrency':1,
        'cache_mode':'disabled','cache_tiers':{'prefix':'disabled','radix':'disabled','host':'disabled','storage':'disabled','public_prefix':'disabled'},
        'workspace_namespace':None,'deployment_cell_id':None,'chat_template_kwargs':{'enable_thinking':False},
        'parser_settings':{'grammar_backend':'independent-synthetic-only','reasoning_mode':'disabled'},'health_path':'/health','idle_timeout_seconds':20}
    parser={'version':1,'profile_id':'independent_outline_parser','parser_id':PARSER,'pins':{key:cfg[key] for key in PIN_NAMES},
        'runtime_settings':deepcopy(cfg['parser_settings']),'enabled':True,'qualified':True,'evidence_sha256':'f'*64,
        'json_schema_digests':[HASHES[ANSWER],HASHES[OUTLINE]],'tool_schema_digests':{},'parallel_tool_calls':False}
    cfg['parser_profile']=parser
    def attestation(preset):return {'version':1,'enabled':True,'qualified':True,'preset_id':preset,'pins':{key:cfg[key] for key in PIN_NAMES},
        'parser_profile_sha256':digest(parser),'runtime_settings_sha256':digest(runtime_settings(cfg)),'tokenizer_protocol':'fixed-json-request-v1',
        'tokenizer_policy_sha256':digest(policy(preset)),'grammar_only_response_format':True,'evidence_sha256':'e'*64}
    cfg['fixed_json_profile']=attestation(ANSWER)
    cfg['fixed_json_profiles']={OUTLINE:attestation(OUTLINE)}
    if engine=='sglang':
        settings={key:deepcopy(cfg[key]) for key in ('base_url','tokenizer_base_url','max_input_tokens','max_output_tokens','context_window',
            'reserved_context_tokens','concurrency','cache_mode','cache_tiers','workspace_namespace','deployment_cell_id','chat_template_kwargs',
            'parser_settings','health_path','idle_timeout_seconds')}
        plain_policy={'version':1,'protocol':'plain-text-request-v1','messages':'one-authorized-user-message','add_generation_prompt':True,
            'add_special_tokens':False,'chat_template_kwargs':{'enable_thinking':False}}
        cfg['public_text_profile']={'version':1,'enabled':True,'qualified':True,'route':'native-sglang-text','capability_id':'text-qwen38-27b',
            'precision':'bfloat16','pins':pins,'runtime_settings_sha256':digest(settings),'limits':{'max_input_tokens':8000,'max_output_tokens':2000},
            'tokenizer_policy_sha256':digest(plain_policy),'tokenizer_evidence_sha256':'b'*64,'evidence_sha256':'c'*64}
    return cfg


def native_profile(cfg,preset):
    return {'version':1,'synthetic':False,'preset_id':preset,'schema_sha256':HASHES[preset],'parser_id':PARSER,
        'parser_profile_id':cfg['parser_profile']['profile_id'],'parser_profile_sha256':digest(cfg['parser_profile']),
        'runtime_settings_sha256':digest(runtime_settings(cfg)),'tokenizer_protocol':'fixed-json-request-v1',
        'tokenizer_policy_sha256':digest(policy(preset)),'tokenizer_evidence_sha256':'e'*64,**{key:cfg[key] for key in PIN_NAMES}}


def token_ids(body,override=None):
    # Explicit deterministic CPU transport fixture, not a model tokenizer.
    count=override if override is not None else 5+(len(packed(body).encode()) if 'response_format' in body else sum(len(row['content'].encode()) for row in body['messages']))
    return list(range(count))


def preset_for(body):
    fingerprint=digest(body['response_format']['json_schema']['schema'])
    return next(preset for preset,expected in HASHES.items() if fingerprint==expected)


def frames(body,*,mode='valid',text=None,override=None):
    structured='response_format' in body
    value=deepcopy(VALUES[preset_for(body)]) if structured else None
    if mode=='invalid' and value is not None:value['unauthorized_tool']={'name':'private-command'}
    text=text if text is not None else packed(value) if structured else TEXT
    split=max(1,len(text)//2)
    count=len(token_ids(body,override))
    rows=[{'choices':[{'delta':{'content':text[:split]},'finish_reason':None}]},
        {'choices':[{'delta':{'content':text[split:]},'finish_reason':None}]},
        {'choices':[{'delta':{},'finish_reason':'length' if mode=='truncated' else 'stop'}]},
        {'choices':[],'usage':{'prompt_tokens':count,'completion_tokens':20,'total_tokens':count+20}}]
    return [('data: '+json.dumps(row,ensure_ascii=False)+'\n\n').encode() for row in rows]+[b'data: [DONE]\n\n']
