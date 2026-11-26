"""Independent, default-off BF16 64K public text authority. Never self-qualifies."""
from copy import deepcopy
import os
import re
import httpx
from . import sglang_text as standard, text_registry
from .text_adapter import TextAdapterError

ROUTE='native-sglang-text-64k-bf16'
CAPABILITY_ID='text-qwen38-27b-64k-bf16'
RUNTIME_PROFILE='research64k_bf16'
ENABLE_FLAG='TULSHE_SGLANG_TEXT_64K_BF16_ENABLED'
ENVIRONMENT='gpu-staging-64k-bf16'
DEADLINE_SECONDS=600
STREAM_READ_TIMEOUT_SECONDS=120
LIMITS={'max_input_tokens':63486,'max_output_tokens':2048,'context_window':65536,
        'reserved_context_tokens':2,'max_prompt_utf8_bytes':262144,
        'max_prompt_utf16_units':262144,'max_execution_seconds':DEADLINE_SECONDS}
MODEL_PIN={**standard.MODEL_PIN,'release_id':'qwen38-27b-37561816-sglang-0519-bf16-64k-v1'}
PINS={'engine':'sglang',**{key:value for key,value in MODEL_PIN.items()if key!='runtime_image_digest'},
      'image_digest':MODEL_PIN['runtime_image_digest']}
TOKENIZER_POLICY=deepcopy(standard.TOKENIZER_POLICY)
TOKENIZER_POLICY_SHA256=standard.digest(TOKENIZER_POLICY)
digest=standard.digest
_require=standard._require

def runtime_settings(configuration):
    settings=standard.runtime_settings(configuration)
    return {**settings,'execution_deadline_seconds':DEADLINE_SECONDS,
            'stream_read_timeout_seconds':STREAM_READ_TIMEOUT_SECONDS}

def _validated(configuration):
    _require(isinstance(configuration,dict)and configuration)
    cfg=deepcopy(configuration)
    _require(digest({key:cfg.get(key)for key in PINS})==digest(PINS))
    cfg['base_url']=text_registry.private_origin(cfg.get('base_url'))
    cfg['tokenizer_base_url']=text_registry.private_origin(cfg.get('tokenizer_base_url'))
    settings=runtime_settings(cfg)
    _require(all(settings[key]==value for key,value in{
        'max_input_tokens':63486,'max_output_tokens':2048,'context_window':65536,
        'reserved_context_tokens':2,'concurrency':1,'idle_timeout_seconds':120,
        'cache_mode':'disabled','workspace_namespace':None,'deployment_cell_id':None,
        'health_path':'/health','chat_template_kwargs':{'enable_thinking':False},
        'parser_settings':{}}.items()))
    _require(settings['chat_template_kwargs'].get('enable_thinking')is False)
    record=cfg.get('public_text_profile')
    _require(isinstance(record,dict)and set(record)==standard._RECORD_FIELDS)
    _require(type(record['version'])is int and record['version']==1 and record['enabled']is True
        and record['qualified']is True and record['route']==ROUTE
        and record['capability_id']==CAPABILITY_ID and record['precision']=='bfloat16')
    _require(digest(record['pins'])==digest(PINS)and digest(record['limits'])==digest(LIMITS)
        and record['runtime_settings_sha256']==digest(settings)
        and record['tokenizer_policy_sha256']==TOKENIZER_POLICY_SHA256)
    for field in('runtime_settings_sha256','tokenizer_policy_sha256','tokenizer_evidence_sha256','evidence_sha256'):
        _require(isinstance(record[field],str)and re.fullmatch('[a-f0-9]{64}',record[field]))
    cfg['text_profile_sha256']=digest(record)
    return cfg

def configuration(expected_profile_sha256=None):
    try:
        _require(os.getenv(ENABLE_FLAG)=='1')
        cfg=_validated(text_registry.configuration(RUNTIME_PROFILE))
        if expected_profile_sha256 is not None:
            _require(isinstance(expected_profile_sha256,str)and re.fullmatch('[a-f0-9]{64}',expected_profile_sha256)
                and expected_profile_sha256==cfg['text_profile_sha256'],'TEXT_PROFILE_MISMATCH')
        return cfg
    except TextAdapterError:raise
    except(OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):
        raise TextAdapterError('TEXT_PROFILE_UNAVAILABLE','The independent BF16 64K profile is unavailable.')from None

def assert_current(value):
    _require(isinstance(value,dict)and value.get('route')==ROUTE
        and value.get('capability_id',value.get('id'))==CAPABILITY_ID,'TEXT_PROFILE_MISMATCH')
    cfg=configuration(value.get('text_profile_sha256'))
    _require(value.get('text_profile_sha256')==cfg['text_profile_sha256']
        and digest(value.get('limits'))==digest(LIMITS)
        and all(value.get(key)==expected for key,expected in MODEL_PIN.items()),'TEXT_PROFILE_MISMATCH')
    return cfg

def capability(retention_days):
    ready=False;cfg={}
    try:
        cfg=configuration();secret=text_registry.token(RUNTIME_PROFILE)
        _require(isinstance(secret,str)and 32<=len(secret)<=4096)
        with httpx.Client(base_url=cfg['base_url'],timeout=httpx.Timeout(.35,read=3),trust_env=False,
                          follow_redirects=False)as client:
            headers={'Authorization':'Bearer '+secret}
            standard._discovery_response(client,'/health',headers)
            import json
            data=json.loads(standard._discovery_response(client,'/v1/models',headers))
        _require(isinstance(data,dict)and isinstance(data.get('data'),list)and 1<=len(data['data'])<=128
            and all(isinstance(row,dict)and isinstance(row.get('id'),str)and 1<=len(row['id'])<=512 for row in data['data'])
            and any(row['id']==MODEL_PIN['model_id']for row in data['data']))
        configuration(cfg['text_profile_sha256']);ready=True
    except(TextAdapterError,httpx.HTTPError,OSError,ValueError,TypeError,AttributeError):cfg={}
    return {'id':CAPABILITY_ID,'name':'Qwen3.8 27B · 64K BF16','label':'Qwen3.8 27B · 64K BF16',
        'mode':'text','route':ROUTE,**MODEL_PIN,**({'text_profile_sha256':cfg['text_profile_sha256']}if cfg else{}),
        'price_credits':20,'readiness':'dev_ready'if ready else'blocked','available':ready,'qualified':False,
        'auto_eligible':False,'unavailable_code':None if ready else'route_unavailable',
        'unavailable_reason':None if ready else'The separately qualified BF16 64K text profile is unavailable.',
        'environment_profile':ENVIRONMENT,'languages':['en'],'inputs':['text'],'outputs':['text'],
        'supports_reference_images':False,'external':False,'paid_only':False,'retention_days':retention_days,
        'provider':None,'provider_details':{},'limits':deepcopy(LIMITS),
        'parameters':{'max_output_tokens':{'type':'integer','minimum':1,'maximum':2048,'default':512,'title':'Maximum output tokens'}},
        'limitation':'Plain text only, with up to 63,486 input tokens and 2,048 output tokens inside a 65,536-token context. One execution may take up to ten minutes. This is a provisional engineering profile, not a measured latency or quality guarantee.',
        'price_scope':'Existing provisional engineering text credits; no measured fiat or production cost qualification.'}
