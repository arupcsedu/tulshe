"""Bounded server-owned JSON formats, independent of runtime qualification."""
from copy import deepcopy
import hashlib
import json

DEFAULT_PRESET_ID = 'answer-json-v1'
PRESET_IDS = (DEFAULT_PRESET_ID, 'outline-json-v1')


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
                                     ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def _definition(preset_id,label,schema,prefix):
    fingerprint=_digest(schema)
    instruction=prefix+json.dumps(schema,sort_keys=True,separators=(',',':'))
    policy={'version':1,'protocol':'fixed-json-request-v1','system_instruction':instruction,
            'schema_sha256':fingerprint,'template':'exact-chat-template-with-generation-prompt',
            'response_format':'grammar-metadata-only','reasoning':'disabled'}
    return {'preset_id':preset_id,'label':label,'schema':schema,'schema_sha256':fingerprint,
            'system_instruction':instruction,'tokenizer_policy_sha256':_digest(policy)}


_PRESETS = {
    DEFAULT_PRESET_ID: _definition(DEFAULT_PRESET_ID,'Answer JSON',
        {'type':'object','properties':{'answer':{'type':'string','maxLength':4096}},
         'required':['answer'],'additionalProperties':False},
        'Return only one JSON object matching this exact public schema, without markdown or extra text: '),
    'outline-json-v1': _definition('outline-json-v1','Outline JSON',
        {'type':'object','properties':{
            'answer':{'type':'string','minLength':1,'maxLength':4096},
            'title':{'type':'string','minLength':1,'maxLength':160},
            'bullets':{'type':'array','minItems':1,'maxItems':8,
                       'items':{'type':'string','minLength':1,'maxLength':512}}},
         'required':['answer','title','bullets'],'additionalProperties':False},
        'Give a concise outline. Put the main answer in answer, a short heading in title, and one to eight brief points in bullets. Return only one JSON object matching this exact public schema, without markdown or extra text: '),
}


def get_preset(preset_id=DEFAULT_PRESET_ID):
    """Return detached literals; callers cannot register schemas or mutate policy."""
    if not isinstance(preset_id,str) or preset_id not in _PRESETS:
        raise ValueError('Unknown server-owned JSON preset')
    return deepcopy(_PRESETS[preset_id])
