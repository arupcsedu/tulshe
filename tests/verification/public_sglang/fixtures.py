"""CPU-only private SG service facts. Never install these as operator evidence."""
from copy import deepcopy
import json

CAPABILITY='text-qwen38-27b'
ROUTE='native-sglang-text'
SECRET='synthetic-sg-private-service-token-only-20261124'
DECOY_SECRET='synthetic-interactive-decoy-token-only-20261124'
ANSWER='Independent SG fixture: বাংলা e\u0301 🙂 <script>globalThis.__sgXss=1</script>'


def configuration(origin='http://127.0.0.1:18431',tokenizer_origin=None,*,json_enabled=True):
    from services.workers import sglang_text as sg,fixed_json as fixed
    from services.workers.text_parsing import PINS,PARSER
    cfg={**deepcopy(sg.PINS),'base_url':origin,'tokenizer_base_url':tokenizer_origin or origin,
        'max_input_tokens':30000,'max_output_tokens':2500,'context_window':32768,
        'reserved_context_tokens':0,'concurrency':1,'cache_mode':'disabled',
        'cache_tiers':{'prefix':'disabled','radix':'disabled','host':'disabled','storage':'disabled','public_prefix':'disabled'},
        'workspace_namespace':None,'deployment_cell_id':None,'chat_template_kwargs':{'enable_thinking':False},
        'parser_settings':{'grammar_backend':'synthetic-cpu-only','reasoning_mode':'disabled'},
        'health_path':'/health','idle_timeout_seconds':20}
    cfg['public_text_profile']={'version':1,'enabled':True,'qualified':True,
        'route':ROUTE,'capability_id':CAPABILITY,'precision':'bfloat16',
        'pins':{key:cfg[key] for key in sg.PINS},
        'runtime_settings_sha256':sg.digest(sg.runtime_settings(cfg)),
        'limits':{'max_input_tokens':8000,'max_output_tokens':2000},
        'tokenizer_policy_sha256':sg.TOKENIZER_POLICY_SHA256,
        'tokenizer_evidence_sha256':'b'*64,'evidence_sha256':'c'*64}
    if json_enabled:
        parser={'version':1,'profile_id':'independent_sg_cpu_parser','parser_id':PARSER,
            'pins':{name:cfg[name] for name in PINS},'runtime_settings':deepcopy(cfg['parser_settings']),
            'enabled':True,'qualified':True,'evidence_sha256':'d'*64,
            'json_schema_digests':[fixed.SCHEMA_SHA256],'tool_schema_digests':{},'parallel_tool_calls':False}
        cfg['parser_profile']=parser
        cfg['fixed_json_profile']={'version':1,'enabled':True,'qualified':True,'preset_id':fixed.PRESET_ID,
            'pins':{name:cfg[name] for name in PINS},'parser_profile_sha256':fixed.digest(parser),
            'runtime_settings_sha256':fixed.digest(fixed.runtime_settings(cfg)),
            'tokenizer_protocol':fixed.TOKENIZER_PROTOCOL,'tokenizer_policy_sha256':fixed.TOKENIZER_POLICY_SHA256,
            'grammar_only_response_format':True,'evidence_sha256':'e'*64}
    return cfg


def tokens(messages,*,body=None,override=None):
    """Injected deterministic identities; this is not a native tokenizer claim."""
    count=override if override is not None else 5+(len(json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()) if body is not None else sum(len(row['content'].encode()) for row in messages))
    return list(range(count))


def chunks(body,*,answer=ANSWER,invalid=False,truncated=False,override=None):
    structured='response_format' in body
    value={'answer':answer}
    if invalid:value['unauthorized_tool']={'name':'not-permitted'}
    text=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False) if structured else answer
    split=max(1,len(text)//2)
    input_count=len(tokens(body['messages'],body=body if structured else None,override=override))
    rows=[{'choices':[{'delta':{'content':text[:split]},'finish_reason':None}]},
          {'choices':[{'delta':{'content':text[split:]},'finish_reason':None}]},
          {'choices':[{'delta':{},'finish_reason':'length' if truncated else 'stop'}]},
          {'choices':[],'usage':{'prompt_tokens':input_count,'completion_tokens':5,'total_tokens':input_count+5}}]
    return [('data: '+json.dumps(row,ensure_ascii=False)+'\n\n').encode() for row in rows]+[b'data: [DONE]\n\n']
