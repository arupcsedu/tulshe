"""Public progress is bounded telemetry, never an arbitrary private payload."""
import json
from pathlib import Path
import jsonschema,pytest

SCHEMA=json.loads((Path(__file__).parents[1]/'openapi.json').read_text())['components']['schemas']['JobProgress']
VALID={'phase':'denoising','completed_units':16,'total_units':80}

@pytest.mark.parametrize('change',[{'phase':''},{'phase':'x'*65},{'completed_units':True},{'completed_units':-1},{'completed_units':1000001},{'total_units':0},{'total_units':1000001},{'prompt':'private input must not enter telemetry'},{'job_id':'private native health identity is projected separately'}])
def test_unbounded_or_private_fields_cannot_be_a_public_progress_object(change):
 assert not jsonschema.Draft202012Validator(SCHEMA).is_valid({**VALID,**change})

def test_progress_can_reach_all_native_forward_returns_before_encoding_finishes():
 jsonschema.Draft202012Validator(SCHEMA).validate({**VALID,'phase':'encoding','completed_units':80})
