"""Keep the generated public staff contract aligned with real request kinds."""
import json
from pathlib import Path
from typing import get_args
import jsonschema
from services.api.admin import ActionCreate

ROOT=Path(__file__).resolve().parents[2]


def test_all_backend_staff_actions_are_representable_in_public_contract():
    schemas=json.loads((ROOT/'contracts/openapi.json').read_text())['components']['schemas']
    actual=set(get_args(ActionCreate.model_fields['kind'].annotation))
    for name in ['AdminActionCreate','AdminActionDTO']:
        assert set(schemas[name]['properties']['kind']['enum'])==actual


def test_private_staff_request_and_completed_receipt_match_schema():
    schemas=json.loads((ROOT/'contracts/openapi.json').read_text())['components']['schemas']
    vectors=json.loads((ROOT/'contracts/fixtures/contract-vectors.json').read_text())
    rows=[row for row in vectors['snapshots'] if row['id'].startswith('private-staff-')]
    assert len(rows)==2
    for row in rows:
        jsonschema.Draft202012Validator(schemas[row['schema']]).validate(row['value'])
        if row['schema']=='AdminActionCreate':ActionCreate.model_validate(row['value'])
