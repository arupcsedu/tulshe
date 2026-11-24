"""One fixed public JSON preset; pure validation, never model qualification.

Native activation requires independently supplied exact parser AND tokenizer
profiles. The distinct synthetic profile is only a CPU fixture identity.
"""
from copy import deepcopy
from types import SimpleNamespace
import hashlib
import json
import re

from .text_parsing import PARSER, PINS, ParserError, qualified, schema_digest, validate

PRESET_ID='answer-json-v1'
TOKENIZER_PROTOCOL='fixed-json-request-v1'
CANCEL_TERMS='Cancellation before a complete validated JSON result releases the hold; incomplete JSON is never delivered.'
PARTIAL_TERMS='Only a complete validated JSON object is delivered and charged within the quoted maximum. Malformed, truncated or incomplete JSON is not a usable partial result.'
SCHEMA={'type':'object','properties':{'answer':{'type':'string','maxLength':4096}},
        'required':['answer'],'additionalProperties':False}
SCHEMA_SHA256=schema_digest(SCHEMA)
SYSTEM_INSTRUCTION=('Return only one JSON object matching this exact public schema, without markdown or extra text: '
                    +json.dumps(SCHEMA,sort_keys=True,separators=(',',':')))
TOKENIZER_POLICY={'version':1,'protocol':TOKENIZER_PROTOCOL,'system_instruction':SYSTEM_INSTRUCTION,
                  'schema_sha256':SCHEMA_SHA256,'template':'exact-chat-template-with-generation-prompt',
                  'response_format':'grammar-metadata-only','reasoning':'disabled'}


def digest(value):
    try:return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    except (ValueError,TypeError,RecursionError,UnicodeError):raise FixedJSONError('OUTPUT_PROFILE_INVALID') from None


TOKENIZER_POLICY_SHA256=digest(TOKENIZER_POLICY)


class FixedJSONError(ValueError):
    def __init__(self,code):self.code=code;super().__init__('The fixed JSON output profile is unavailable or invalid.')


def require(condition,code='OUTPUT_PROFILE_INVALID'):
    if not condition:raise FixedJSONError(code)


def schema_definition():return deepcopy(SCHEMA)


def preset_descriptor(*,synthetic=False):
    return {'preset_id':PRESET_ID,'label':'Answer JSON · synthetic fixture' if synthetic else 'Answer JSON',
            'schema_sha256':SCHEMA_SHA256,'cancel_terms':CANCEL_TERMS,'partial_terms':PARTIAL_TERMS}


def _config(value):
    if isinstance(value,dict):return SimpleNamespace(**value)
    return value


def _thinking_disabled(value):
    return isinstance(value,dict) and set(value)=={'enable_thinking'} and value['enable_thinking'] is False


def runtime_settings(configuration):
    """Bind parser, template options and admission ceilings as one exact profile."""
    config=_config(configuration)
    settings={name:getattr(config,name,default) for name,default in {
        'max_input_tokens':8000,'max_output_tokens':2000,'context_window':10000,
        'reserved_context_tokens':0,'concurrency':1}.items()}
    require(all(type(value) is int and value>0 for name,value in settings.items()
                if name!='reserved_context_tokens'),'OUTPUT_PROFILE_INVALID')
    require(type(settings['reserved_context_tokens']) is int
            and 0<=settings['reserved_context_tokens']<settings['context_window'],'OUTPUT_PROFILE_INVALID')
    settings['parser_settings']=getattr(config,'parser_settings',{})
    settings['chat_template_kwargs']=getattr(config,'chat_template_kwargs',{})
    require(isinstance(settings['parser_settings'],dict) and isinstance(settings['chat_template_kwargs'],dict),
            'OUTPUT_PROFILE_INVALID')
    return deepcopy(settings)


def native_output_profile(configuration):
    """Derive immutable pins only from an explicitly qualified native profile."""
    try:
        config=_config(configuration)
        require(getattr(config,'cache_mode','disabled')=='disabled','OUTPUT_PROFILE_UNAVAILABLE')
        require(_thinking_disabled(getattr(config,'chat_template_kwargs',{})),'OUTPUT_PROFILE_MISMATCH')
        parser=qualified(config)
        require(SCHEMA_SHA256 in parser['json_schema_digests'],'OUTPUT_PRESET_UNQUALIFIED')
        require(config.engine in {'vllm','sglang'},'OUTPUT_PROFILE_UNAVAILABLE')
        pins={name:getattr(config,name) for name in PINS}
        require(all(isinstance(pins[name],str) and 1<=len(pins[name])<=160 for name in PINS))
        require(all(re.fullmatch(r'[a-f0-9]{64}',pins[name]) for name in ['checkpoint_digest','tokenizer_digest','template_digest']))
        require(re.fullmatch(r'sha256:[a-f0-9]{64}',pins['image_digest']) and re.fullmatch(r'[a-f0-9]{40}',pins['upstream_revision']))
        fixed=getattr(config,'fixed_json_profile',{})
        require(isinstance(fixed,dict) and set(fixed)=={'version','enabled','qualified','preset_id','pins',
            'parser_profile_sha256','runtime_settings_sha256','tokenizer_protocol','tokenizer_policy_sha256','grammar_only_response_format','evidence_sha256'},
            'OUTPUT_PROFILE_UNAVAILABLE')
        require(type(fixed['version']) is int and fixed['version']==1 and fixed['enabled'] is True
                and fixed['qualified'] is True and fixed['preset_id']==PRESET_ID,'OUTPUT_PROFILE_UNAVAILABLE')
        require(fixed['pins']==pins and fixed['parser_profile_sha256']==digest(parser)
                and fixed['runtime_settings_sha256']==digest(runtime_settings(config))
                and fixed['tokenizer_protocol']==TOKENIZER_PROTOCOL
                and fixed['tokenizer_policy_sha256']==TOKENIZER_POLICY_SHA256
                and fixed['grammar_only_response_format'] is True,'OUTPUT_PROFILE_MISMATCH')
        require(isinstance(fixed['evidence_sha256'],str) and re.fullmatch(r'[a-f0-9]{64}',fixed['evidence_sha256']),
                'OUTPUT_PROFILE_UNAVAILABLE')
        return {'version':1,'synthetic':False,'preset_id':PRESET_ID,'schema_sha256':SCHEMA_SHA256,
            'parser_id':PARSER,'parser_profile_id':parser['profile_id'],'parser_profile_sha256':digest(parser),
            'runtime_settings_sha256':digest(runtime_settings(config)),'tokenizer_protocol':TOKENIZER_PROTOCOL,
            'tokenizer_policy_sha256':TOKENIZER_POLICY_SHA256,'tokenizer_evidence_sha256':fixed['evidence_sha256'],**pins}
    except FixedJSONError:raise
    except (ParserError,ValueError,TypeError,KeyError,AttributeError,RecursionError,UnicodeError):
        raise FixedJSONError('OUTPUT_PROFILE_UNAVAILABLE') from None


def assert_output_profile(configuration,accepted):
    current=native_output_profile(configuration)
    _identity(accepted)
    require(isinstance(accepted,dict) and digest(accepted)==digest(current),'OUTPUT_PROFILE_MISMATCH')
    return deepcopy(current)


def fixture_output_profile():
    """An unmistakable synthetic identity; never accepted by native validation."""
    return {'version':1,'synthetic':True,'preset_id':PRESET_ID,'schema_sha256':SCHEMA_SHA256,
        'parser_id':'fixed-json-fixture-v1','parser_profile_id':'synthetic_answer_json_v1',
        'parser_profile_sha256':digest({'fixture':'fixed-json-fixture-v1','schema':SCHEMA}),
        'runtime_settings_sha256':digest({'synthetic':True}),
        'tokenizer_protocol':'fixed-json-fixture-v1','tokenizer_policy_sha256':digest({'fixture':'fixed-json-fixture-v1'}),
        'tokenizer_evidence_sha256':digest({'synthetic':True,'native_qualification':False}),
        'engine':'fixture-vllm','model_id':'text-standard','release_id':'fixture-text-v1',
        'checkpoint_digest':digest({'fixture':'checkpoint'}),'tokenizer_digest':digest({'fixture':'tokenizer'}),
        'template_digest':digest({'fixture':'template'}),'image_digest':'sha256:'+digest({'fixture':'runtime'}),
        'upstream_revision':hashlib.sha1(b'fixed-json-fixture-v1',usedforsecurity=False).hexdigest()}


def _identity(value):
    fields={'version','synthetic','preset_id','schema_sha256','parser_id','parser_profile_id',
            'parser_profile_sha256','runtime_settings_sha256','tokenizer_protocol','tokenizer_policy_sha256',
            'tokenizer_evidence_sha256',*PINS}
    require(isinstance(value,dict) and set(value)==fields,'OUTPUT_PROFILE_MISMATCH')
    require(type(value['version']) is int and value['version']==1 and type(value['synthetic']) is bool
            and value['preset_id']==PRESET_ID and value['schema_sha256']==SCHEMA_SHA256,'OUTPUT_PROFILE_MISMATCH')
    if value['synthetic']:
        require(digest(value)==digest(fixture_output_profile()),'OUTPUT_PROFILE_MISMATCH');return
    require(isinstance(value['engine'],str) and value['engine'] in {'vllm','sglang'} and value['parser_id']==PARSER
            and value['tokenizer_protocol']==TOKENIZER_PROTOCOL
            and value['tokenizer_policy_sha256']==TOKENIZER_POLICY_SHA256,'OUTPUT_PROFILE_MISMATCH')
    for name in ['schema_sha256','parser_profile_sha256','runtime_settings_sha256','tokenizer_policy_sha256',
                 'tokenizer_evidence_sha256','checkpoint_digest','tokenizer_digest','template_digest']:
        require(isinstance(value[name],str) and re.fullmatch(r'[a-f0-9]{64}',value[name]),'OUTPUT_PROFILE_MISMATCH')
    require(isinstance(value['parser_profile_id'],str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,63}',value['parser_profile_id'])
            and all(isinstance(value[name],str) and 1<=len(value[name])<=160 for name in PINS)
            and re.fullmatch(r'sha256:[a-f0-9]{64}',value['image_digest'])
            and re.fullmatch(r'[a-f0-9]{40}',value['upstream_revision']),'OUTPUT_PROFILE_MISMATCH')


def validate_value(value):
    try:
        validate(value,SCHEMA)
        # Reject invalid Unicode before persistence or browser serialization.
        json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
        return deepcopy(value)
    except (ParserError,ValueError,TypeError,KeyError,RecursionError,UnicodeError):
        raise FixedJSONError('STRUCTURED_INVALID') from None


def canonical_text(value):
    return json.dumps(validate_value(value),sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)


def validate_result(value,expected_profile):
    _identity(expected_profile)
    require(isinstance(value,dict) and set(value)=={'value','output_profile'},'STRUCTURED_INVALID')
    require(isinstance(expected_profile,dict) and isinstance(value['output_profile'],dict)
            and digest(value['output_profile'])==digest(expected_profile),'OUTPUT_PROFILE_MISMATCH')
    require(expected_profile.get('preset_id')==PRESET_ID and expected_profile.get('schema_sha256')==SCHEMA_SHA256,
            'OUTPUT_PROFILE_MISMATCH')
    return validate_value(value['value'])


def messages(prompt):
    require(isinstance(prompt,str) and prompt.strip() and len(prompt)<=32000,'INVALID_INPUT')
    return [{'role':'system','content':SYSTEM_INSTRUCTION},{'role':'user','content':prompt}]


def parser_parameters():
    return {'response_format':{'type':'json_schema','json_schema':{
        'name':'schema_'+SCHEMA_SHA256[:16],'schema':schema_definition(),'strict':True}}}


def validate_tokenizer_request(request,configuration,accepted):
    """Account only actual chat-template text; grammar metadata adds no tokens."""
    profile=assert_output_profile(configuration,accepted);config=_config(configuration)
    require(isinstance(request,dict) and set(request)=={'model','messages','stream','stream_options',
            'max_tokens','temperature','top_p','chat_template_kwargs','response_format'},'TOKENIZER_PROFILE_REQUIRED')
    require(request['model']==config.model_id and request['stream'] is True
            and isinstance(request['stream_options'],dict) and set(request['stream_options'])=={'include_usage'}
            and request['stream_options']['include_usage'] is True
            and digest(request['response_format'])==digest(parser_parameters()['response_format'])
            and _thinking_disabled(request['chat_template_kwargs'])
            and _thinking_disabled(getattr(config,'chat_template_kwargs',{})),'TOKENIZER_PROFILE_REQUIRED')
    rendered=request['messages']
    require(isinstance(rendered,list) and len(rendered)==2 and isinstance(rendered[1],dict)
            and set(rendered[1])=={'role','content'} and rendered[1]['role']=='user','TOKENIZER_PROFILE_REQUIRED')
    require(rendered==messages(rendered[1]['content']),'TOKENIZER_PROFILE_REQUIRED')
    require(type(request['max_tokens']) is int and 0<request['max_tokens']<=getattr(config,'max_output_tokens',2000),'TOKEN_LIMIT')
    for name in ['temperature','top_p']:
        value=request[name]
        require(type(value) in {int,float} and (0<=value<=2 if name=='temperature' else 0<value<=1),'TOKENIZER_PROFILE_REQUIRED')
    return rendered,profile,digest(request)
