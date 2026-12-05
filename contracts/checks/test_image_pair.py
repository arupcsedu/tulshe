"""The additive ordered-pair response keeps the legacy shape available."""
from copy import deepcopy
import json
from pathlib import Path
import jsonschema
import pytest

DOCUMENT=json.loads((Path(__file__).parents[1]/'openapi.json').read_text())
SCHEMA={'$ref':'#/components/schemas/ConditioningRefs','components':DOCUMENT['components']}
REF={'asset_id':'asset_pair_1','workspace_id':'workspace_alpha','project_id':'project_fixture',
     'sha256':'1'*64,'mime_type':'image/png','size_bytes':1024,'width':256,'height':256,
     'expires_at':'2026-11-15T20:00:00Z'}
PAIR={'references':[REF,{**REF,'asset_id':'asset_pair_2','sha256':'2'*64}]}

@pytest.mark.parametrize('value',[{}, {'reference':REF}, {'master':REF,'duration_ms':5000}, PAIR,
                                  {'references':list(reversed(PAIR['references']))}])
def test_legacy_and_ordered_pair_shapes_remain_valid(value):
    jsonschema.Draft202012Validator(SCHEMA).validate(value)

@pytest.mark.parametrize('change',['empty','one','three','same','mixed','master','missing_scope',
    'missing_width','bad_width','oversize','mime','unknown','boolean_size'])
def test_pair_variant_rejects_missing_bounds_or_legacy_mixtures(change):
    value=deepcopy(PAIR)
    if change=='empty':value['references']=[]
    elif change=='one':value['references'].pop()
    elif change=='three':value['references'].append({**REF,'asset_id':'third','sha256':'3'*64})
    elif change=='same':value['references'][1]=deepcopy(REF)
    elif change=='mixed':value['reference']=deepcopy(REF)
    elif change=='master':value['master_offset_ms']=0
    elif change=='missing_scope':value['references'][0].pop('project_id')
    elif change=='missing_width':value['references'][0].pop('width')
    elif change=='bad_width':value['references'][0]['width']=255
    elif change=='oversize':value['references'][0]['size_bytes']=10485761
    elif change=='mime':value['references'][0]['mime_type']='image/webp'
    elif change=='unknown':value['references'][0]['url']='https://example.invalid/private'
    elif change=='boolean_size':value['references'][0]['size_bytes']=True
    assert not jsonschema.Draft202012Validator(SCHEMA).is_valid(value)
