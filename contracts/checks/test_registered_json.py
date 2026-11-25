"""Lossless registered object carriers and exact public profile versions."""
import json
from copy import deepcopy
from pathlib import Path

import jsonschema

from contracts.checks.run import projection

ROOT=Path(__file__).resolve().parents[2]
SCHEMAS=json.loads((ROOT/'contracts/openapi.json').read_text())['components']['schemas']
VECTORS=json.loads((ROOT/'contracts/fixtures/contract-vectors.json').read_text())['snapshots']


def test_registered_carrier_projection_preserves_all_custom_keys_and_nested_values():
    schema=SCHEMAS['FixedJSONValue']
    value={'count':3,'answer':{'nested':True},'optional':None,'items':[{'task':'বাংলা · Café · 🎵','done':False}]}
    assert projection(value,schema,SCHEMAS)==value
    assert projection({'items':[]},schema,SCHEMAS)!=projection({},schema,SCHEMAS)


def test_registered_profile_requires_v2_identity_and_embedded_schema():
    schema=SCHEMAS['FixedJSONOutputProfile']
    profile=deepcopy(next(row['value'] for row in VECTORS if row['id']=='registered-json-0-profile'))
    validator=jsonschema.Draft202012Validator(schema)
    assert validator.is_valid(profile)
    for key in ('format_sha256','schema_json'):
        changed=deepcopy(profile);del changed[key]
        assert not validator.is_valid(changed)
    changed=deepcopy(profile);changed['version']=1
    assert not validator.is_valid(changed)
    changed=deepcopy(profile);changed['preset_id']='unapproved-schema'
    assert not validator.is_valid(changed)


def test_legacy_profile_keeps_v1_fields_and_forbids_registered_additions():
    schema=SCHEMAS['FixedJSONOutputProfile']
    profile=deepcopy(next(row['value']['output_profile'] for row in VECTORS if row['id']=='job-fixed-json'))
    validator=jsonschema.Draft202012Validator(schema)
    assert validator.is_valid(profile)
    for key,value in [('format_sha256','a'*64),('schema_json','{}'),('version',2)]:
        changed={**profile,key:value}
        assert not validator.is_valid(changed)
