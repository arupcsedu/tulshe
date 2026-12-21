"""Real public-job mapping with synthetic stored JSON; no SQL/model execution."""
from copy import deepcopy
from datetime import timedelta

import pytest

from services.api import jobs,fixed_json as api_json
from services.workers import fixed_json
from . import agent_jobs,preview_decisions as protocol
from .test_preview_decisions import registered,published_row,decision,packet
from .test_private_preview_roles import preview_row
from services.api.test_model_lab_private_video_preview_controls import preview_binding


@pytest.mark.parametrize('verdict',['accept','revise','block'])
@pytest.mark.parametrize('role,slot',[('master','master-plan'),('training_developer','develop-training_developer'),
    ('data_verifier','verify-data_verifier'),('training_verifier','verify-training_verifier'),
    ('evaluation_verifier','verify-evaluation_verifier'),('master','master-final')])
def test_real_public_job_preserves_canonical_structured_text_and_decision(preview_row,registered,monkeypatch,role,slot,verdict):
    projected=packet(preview_row,role,slot);action=protocol.expected_action(role,slot)
    value=decision(role,action,verdict)
    stored=published_row(value,protocol.preset(action)['preset_id']);before=deepcopy(stored)
    # Only the current-authority lookup is an inert seam; the actual publication
    # result schema/profile/text identity validator and public_job mapping run.
    monkeypatch.setattr(api_json,'assert_current',lambda _accepted:deepcopy(stored['payload']['output_profile']))
    assert api_json.validate_publication(stored['payload'],stored['result'])==value
    public=jobs.public_job(stored)
    assert public['output_text']==public['result']['text']==fixed_json.canonical_text(value,preset_id=protocol.preset(action)['preset_id'])
    assert public['result']['structured_output']['value']==value
    assert public['output_profile']==stored['payload']['output_profile']
    assert 'output_json'not in public
    assert agent_jobs.preview_output_decision(public,stored,role,projected)==value
    assert stored==before


@pytest.mark.parametrize('damage',['no_structured_result','no_result','text_mismatch','result_text_mismatch',
    'value_mismatch','profile_mismatch','public_profile_mismatch','selected_preset_mismatch',
    'synthetic_profile','output_json_only','expired','content_removed'])
def test_selected_registered_format_cannot_fall_back_to_plain_or_foreign_output(preview_row,registered,damage):
    projected=packet(preview_row,'master','master-final')
    value=decision('master','complete');stored=published_row(value,protocol.preset('complete')['preset_id'])
    if damage=='no_structured_result':stored['result'].pop('structured_output')
    elif damage=='no_result':stored['result']=None
    elif damage=='text_mismatch':stored['output_text']=' '+stored['output_text']
    elif damage=='result_text_mismatch':stored['result']['text']=' '+stored['result']['text']
    elif damage=='value_mismatch':stored['result']['structured_output']['value']['summary']='Different retained decision'
    elif damage=='profile_mismatch':stored['result']['structured_output']['output_profile']['tokenizer_digest']='0'*64
    elif damage=='selected_preset_mismatch':stored['payload']['parameters']['output_preset']=protocol.preset('execute')['preset_id']
    elif damage=='synthetic_profile':stored['payload']['output_profile']['synthetic']=True
    elif damage=='output_json_only':
        stored['output_text']='';stored['result']={'output_json':value}
    elif damage=='expired':stored['created_at']-=timedelta(days=2)
    elif damage=='content_removed':stored['payload']['content_removed']=True
    public=jobs.public_job(stored)
    if damage=='public_profile_mismatch':public['output_profile']['tokenizer_digest']='0'*64
    with pytest.raises(agent_jobs.AgentFailure,match='PREVIEW_STRUCTURED_RESULT'):
        agent_jobs.preview_output_decision(public,stored,'master',projected)
