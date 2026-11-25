"""Bounded server-owned JSON formats, independent of runtime qualification."""
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

from .text_parsing import check_schema, validate

DEFAULT_PRESET_ID = 'answer-json-v1'
PRESET_IDS = (DEFAULT_PRESET_ID, 'outline-json-v1')
REGISTRY_ENV = 'TULSHE_JSON_FORMAT_REGISTRY_FILE'
REGISTERED_ID = r'registered-json-[a-f0-9]{64}'
MAX_REGISTRY_BYTES = 1048576
MAX_REGISTERED_FORMATS = 16
MAX_SCHEMA_BYTES = 32768
MAX_FIXTURE_BYTES = 32768
MAX_SAFE_INTEGER = 9007199254740991


def _canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),
                      ensure_ascii=False,allow_nan=False)


def _digest(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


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


def _pairs(items):
    value = {}
    for key, part in items:
        if key in value:
            raise ValueError('Duplicate registered-format JSON key')
        value[key] = part
    return value


def _integer(value):
    if len(value.lstrip('-')) > 128:
        raise ValueError('Registered-format integer is too large')
    return int(value)


def _invalid_constant(_value):
    raise ValueError('Registered-format JSON must contain finite values')


def validate_interoperable_numbers(value):
    """Keep registered schemas and values exact across Python and JSON clients."""
    if type(value) is int:
        if not -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER:
            raise ValueError('Registered JSON integer exceeds the interoperable range')
    elif type(value) is float:
        if not math.isfinite(value) or value.is_integer() and abs(value) > MAX_SAFE_INTEGER:
            raise ValueError('Registered JSON number exceeds the interoperable range')
    elif isinstance(value,dict):
        for part in value.values():validate_interoperable_numbers(part)
    elif isinstance(value,list):
        for part in value:validate_interoperable_numbers(part)
    return value


def _integer_bounds(schema):
    kinds=schema['type'] if isinstance(schema['type'],list) else [schema['type']]
    if 'integer' in kinds and not {'minimum','maximum'} <= set(schema):
        raise ValueError('Registered integer schemas require explicit safe bounds')
    if 'object' in kinds:
        for child in schema['properties'].values():_integer_bounds(child)
    if 'array' in kinds:_integer_bounds(schema['items'])


def _registered_definition(value):
    if (not isinstance(value,dict)
            or set(value) != {'label','instruction','schema','fixture_value'}
            or not isinstance(value['label'],str) or not 1 <= len(value['label']) <= 96
            or not value['label'].strip()
            or not isinstance(value['instruction'],str)
            or not 1 <= len(value['instruction']) <= 4096 or not value['instruction'].strip()):
        raise ValueError('Invalid registered JSON format')
    # Check every string's Unicode and every numeric value before schema work.
    validate_interoperable_numbers(value)
    fingerprint = _digest({'version':1,**value})
    schema_json = _canonical(value['schema'])
    if len(schema_json.encode()) > MAX_SCHEMA_BYTES:
        raise ValueError('Registered JSON schema exceeds its bound')
    schema = check_schema(value['schema'])
    _integer_bounds(schema)
    fixture_json = _canonical(value['fixture_value'])
    if len(fixture_json.encode()) > MAX_FIXTURE_BYTES:
        raise ValueError('Registered JSON fixture exceeds its bound')
    validate(value['fixture_value'],schema)
    preset = _definition('registered-json-'+fingerprint,value['label'],schema,
        value['instruction']+' Return only one JSON object matching this exact public schema, without markdown or extra text: ')
    preset.update(version=2,format_sha256=fingerprint,schema_json=schema_json,
                  fixture_value=deepcopy(value['fixture_value']))
    return preset


def _registered():
    """Read only trusted private data; invalid custom configuration grants none.

    No cache: deletion, replacement or a changed definition withdraws authority
    at the next quote/dispatch/publication check. Builtin identities do not rely
    on this optional file and remain available if it is malformed.
    """
    name = os.getenv(REGISTRY_ENV)
    if not name:
        return {}
    try:
        if len(name) > 4096:
            raise ValueError('Registered-format path exceeds its bound')
        descriptor = os.open(Path(name),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(descriptor,'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                    or info.st_uid != os.getuid() or info.st_size > MAX_REGISTRY_BYTES):
                raise ValueError('Registered-format file must be private and bounded')
            raw = stream.read(MAX_REGISTRY_BYTES+1)
        if len(raw) > MAX_REGISTRY_BYTES:
            raise ValueError('Registered-format file exceeds its bound')
        data = json.loads(raw.decode('utf-8'),object_pairs_hook=_pairs,
                          parse_int=_integer,parse_constant=_invalid_constant)
        if (not isinstance(data,dict) or set(data) != {'version','formats'}
                or type(data['version']) is not int or data['version'] != 1
                or not isinstance(data['formats'],list)
                or len(data['formats']) > MAX_REGISTERED_FORMATS):
            raise ValueError('Invalid registered-format file')
        formats = {}
        for entry in data['formats']:
            preset = _registered_definition(entry)
            if preset['preset_id'] in formats:
                raise ValueError('Duplicate registered JSON format')
            formats[preset['preset_id']] = preset
        return formats
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,
            UnicodeError,OverflowError):
        return {}


def preset_ids():
    """Current server-approved identities, with unchanged builtin ordering."""
    return (*PRESET_IDS,*_registered())


def get_preset(preset_id=DEFAULT_PRESET_ID):
    """Return detached literals; callers cannot register schemas or mutate policy."""
    if not isinstance(preset_id,str):
        raise ValueError('Unknown server-owned JSON preset')
    if preset_id in _PRESETS:
        return deepcopy(_PRESETS[preset_id])
    if not re.fullmatch(REGISTERED_ID,preset_id):
        raise ValueError('Unknown server-owned JSON preset')
    preset = _registered().get(preset_id)
    if preset is None:
        raise ValueError('Unknown server-owned JSON preset')
    return deepcopy(preset)
