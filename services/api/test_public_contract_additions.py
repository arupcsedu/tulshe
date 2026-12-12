"""Pure public activity/deployment contract controls; no services or generation."""
from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator, ValidationError

from tools.contracts import schemas
from . import catalog


def validate(name, value):
    Draft202012Validator({'$ref':'#/components/schemas/'+name,
        'components':{'schemas':schemas}}).validate(value)


def activity():
    return {'id':'activity_fixture','sequence':1,'agent':'Research',
        'label':'Capture sources','status':'completed',
        'summary':'Captured attributed source excerpts within the accepted source policy.',
        'tool_name':'Wikipedia summaries','source_ids':['source_fixture'],
        'decision_summary':'Only retained verified excerpts can support this report.'}


def test_public_activity_accepts_bounded_explanations_but_rejects_private_reasoning_and_unknown_fields():
    row=activity();validate('JobActivity',row)
    for change in ({'reasoning':'Private hidden reasoning'}, {'raw_prompt':'Private input'},
                   {'summary':'x'*801}, {'sequence':0}, {'sequence':True},
                   {'source_ids':['source_'+str(n)for n in range(11)]}):
        with pytest.raises(ValidationError):validate('JobActivity',{**row,**change})


def test_activity_events_require_typed_rows_and_snapshot_activity_stays_bounded():
    event={'id':'job_fixture:1','job_id':'job_fixture','sequence':1,'type':'activity',
        'data':{'activity':activity()},'created_at':'2026-12-11T20:00:00Z'}
    validate('JobEvent',event)
    missing=deepcopy(event);missing['data']={}
    with pytest.raises(ValidationError):validate('JobEvent',missing)
    validate('JobEvent',{**event,'type':'token','data':{'text':'Public result text'}})
    schema={**schemas['Job']['properties']['agent_activity'],'components':{'schemas':schemas}}
    Draft202012Validator(schema).validate([activity()for _ in range(64)])
    with pytest.raises(ValidationError):Draft202012Validator(schema).validate([activity()for _ in range(65)])


def test_catalog_publishes_the_actual_allowlisted_deployment_profile(monkeypatch):
    for name in ('two-a100','legacy-four-a100'):
        monkeypatch.setenv('TULSHE_GPU_PROFILE',name)
        payload=catalog._finish([])
        assert payload['deployment_profile']==name
        validate('Capabilities',payload)
    with pytest.raises(ValidationError):
        validate('Capabilities',{'schema_version':'1.0.0','capabilities':[],
            'deployment_profile':'unbounded-gpu-fleet'})


def test_wan_preparation_contract_extends_only_the_reviewed_explicit_profile():
    validate('ModelPreparationCreate',{'capability_id':'video-wan22-performer'})
    validate('PreparationDescriptor',{'available':True,'profile_id':'wan22-performer-v1',
        'estimated_wait_seconds':600,'max_wait_seconds':900})
    for ident in ('video-ltx','video-kandinsky-native1080','arbitrary-native-model'):
        with pytest.raises(ValidationError):validate('ModelPreparationCreate',{'capability_id':ident})

def test_ltx_preparation_contract_accepts_only_the_exact_audio_profile():
    validate('ModelPreparationCreate',{'capability_id':'video-ltx25-audio'})
    validate('PreparationDescriptor',{'available':True,'profile_id':'ltx25-audio-v1',
        'estimated_wait_seconds':600,'max_wait_seconds':900})
    for ident in ('video-ltx25','video-ltx25-text','video-ltx25-image'):
        with pytest.raises(ValidationError):validate('ModelPreparationCreate',{'capability_id':ident})
