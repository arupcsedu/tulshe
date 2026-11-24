"""Independent public API/ledger and actual TextClient HTTP integration."""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
import json
import threading
import time

import jsonschema
import psycopg
import pytest
from .fixtures import ANSWER,OUTLINE,HASHES,VALUES,SCHEMAS,native_profile,digest,policy,messages,response_format,packed


def quote(h,preset=OUTLINE,*,parameters=None,prompt='An independent bounded outline question.',**extra):
    parameters=({'max_output_tokens':2000,**({'output_preset':preset} if preset else {})} if parameters is None else parameters)
    return h.client.post('/v1/quotes',json={'project_id':h.project,'capability_id':h.capability,'input':{'prompt':prompt},'parameters':parameters,**extra})
def admit(h,q,key=None):return h.client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':key or uuid4().hex})
def read(h,ident):
    response=h.client.get('/v1/jobs/'+ident);assert response.status_code==200,response.text
    return response.json()
def execute(h,ident):
    from services.api import worker
    job=worker.claim(h.queue,ident);assert job and job['id']==ident
    worker.execute(job);return read(h,ident)
def events(h,ident):
    response=h.client.get('/v1/jobs/'+ident+'/events?follow=false');assert response.status_code==200,response.text
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
def totals(h):
    with h.db.transaction() as conn:
        return {key:conn.execute(query).fetchone()['n'] for key,query in {'quotes':'SELECT count(*) n FROM quotes','jobs':'SELECT count(*) n FROM jobs',
            'attempts':'SELECT count(*) n FROM inference_attempts','holds':'SELECT COALESCE(sum(held),0) n FROM credit_lots',
            'settlements':"SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'"}.items()}
def no_output(h,ident,state='failed'):
    value=read(h,ident);assert value['state']==state and value['result'] is None and not value.get('output_text')
    assert value['charged_credits']==0 and value['released_credits']==20
    assert not any(row['type'] in {'token','result'} for row in events(h,ident))
    return value

def start(h,ident):
    from services.api import worker
    job=worker.claim(h.queue,ident);assert job
    thread=threading.Thread(target=worker.execute,args=(job,),daemon=True);h.threads.append(thread);thread.start()
    assert h.started.wait(5),'Actual private HTTP stream never started'
    return thread


def test_catalog_advertises_independently_registered_profiles_on_only_the_enabled_native_route(studio):
    h=studio;catalog=h.client.get('/v1/capabilities').json()['capabilities']
    supported=[row for row in catalog if row.get('output_presets')]
    assert [row['id'] for row in supported]==[h.capability]
    cap=supported[0]
    assert [row['preset_id'] for row in cap['output_presets']]==[ANSWER,OUTLINE]
    assert {row['preset_id']:row['schema_sha256'] for row in cap['output_presets']}==HASHES
    assert cap['parameters']['output_preset']['enum']==[ANSWER,OUTLINE]
    for row in cap['output_presets']:assert 'pins' not in row and 'qualified' not in row and 'evidence_sha256' not in row
    assert not h.calls['forbidden']


@pytest.mark.parametrize('preset',[ANSWER,OUTLINE])
def test_both_native_routes_freeze_literal_profiles_tokenize_full_request_and_publish_once(studio,preset):
    h=studio;q=quote(h,preset);assert q.status_code==201,q.text
    q=q.json();assert q['output_profile']==native_profile(h.cfg,preset)
    assert q['output_profile']['tokenizer_policy_sha256']==digest(policy(preset))
    accepted=admit(h,q,'stable-key');assert accepted.status_code==202,accepted.text
    assert admit(h,q,'stable-key').json()['id']==accepted.json()['id']
    done=execute(h,accepted.json()['id']);assert done['state']=='completed' and done['charged_credits']==20
    assert done['result']['structured_output']['value']==VALUES[preset]
    assert done['output_profile']==done['result']['structured_output']['output_profile']==q['output_profile']
    assert done['result']['text']==packed(VALUES[preset])
    stream=events(h,done['id']);assert not any(row['type']=='token' for row in stream)
    assert sum(row['type']=='result' for row in stream)==1
    assert totals(h)=={'quotes':1,'jobs':1,'attempts':1,'holds':0,'settlements':1}
    assert len(h.calls['engine'])==len(h.calls['closed'])==1
    assert set(h.calls['configuration'])==set(h.calls['credentials'])=={h.runtime_profile}
    body=h.calls['engine'][0];assert body['response_format']==response_format(preset)
    assert body['messages']==messages(preset,q['input']['prompt'])
    assert body['chat_template_kwargs']=={'enable_thinking':False}
    assert body['max_tokens']==2000 and not h.calls['forbidden']


def test_outline_only_withdrawal_preserves_answer_identity_plain_text_and_new_answer_execution(studio):
    h=studio
    from services.workers import fixed_json
    before=fixed_json.native_output_profile(h.cfg)
    expected=deepcopy(h.cfg);del h.cfg['fixed_json_profiles'][OUTLINE]
    assert fixed_json.native_output_profile(h.cfg)==before==native_profile(expected,ANSWER)
    catalog=h.client.get('/v1/capabilities').json()['capabilities']
    cap=next(row for row in catalog if row['id']==h.capability)
    assert [row['preset_id'] for row in cap['output_presets']]==[ANSWER]
    assert quote(h).status_code==422 and totals(h)['holds']==0
    for preset in [ANSWER,None]:
        response=quote(h,preset);assert response.status_code==201,response.text
        admitted=admit(h,response.json());assert admitted.status_code==202,admitted.text
        done=execute(h,admitted.json()['id']);assert done['state']=='completed' and done['charged_credits']==20
    assert totals(h)['jobs']==2 and totals(h)['settlements']==2 and not h.calls['forbidden']


@pytest.mark.parametrize('alter',['missing','legacy_alias','wrong_schema','wrong_policy','unqualified'])
def test_outline_cannot_borrow_answer_or_mismatched_attestation_authority(studio,alter):
    h=studio
    if alter=='missing':h.cfg['fixed_json_profiles']={}
    elif alter=='legacy_alias':h.cfg['fixed_json_profiles'][OUTLINE]=deepcopy(h.cfg['fixed_json_profile'])
    elif alter=='wrong_schema':h.cfg['fixed_json_profiles'][OUTLINE]['preset_id']=ANSWER
    elif alter=='wrong_policy':h.cfg['fixed_json_profiles'][OUTLINE]['tokenizer_policy_sha256']=digest(policy(ANSWER))
    else:h.cfg['fixed_json_profiles'][OUTLINE]['qualified']=False
    response=quote(h);assert response.status_code==422,response.text
    assert totals(h)=={'quotes':0,'jobs':0,'attempts':0,'holds':0,'settlements':0}
    assert not h.calls['tokenizer'] and not h.calls['engine']
    assert quote(h,ANSWER).status_code==201


def test_caller_cannot_supply_profile_schema_tools_or_preset_substitution(studio):
    h=studio
    for parameters in [{'output_preset':'unknown-json'},{'output_preset':OUTLINE,'json_schema':SCHEMAS[OUTLINE]},
        {'output_preset':OUTLINE,'response_format':response_format(ANSWER)},{'output_preset':OUTLINE,'tools':[]},
        {'output_preset':OUTLINE,'tool_choice':'auto'}]:
        response=quote(h,parameters=parameters);assert response.status_code==422,response.text
    response=quote(h,output_profile=native_profile(h.cfg,OUTLINE));assert response.status_code==422
    assert totals(h)=={'quotes':0,'jobs':0,'attempts':0,'holds':0,'settlements':0}
    assert not h.calls['engine']


def test_immutable_quote_cannot_have_its_outline_profile_replaced(studio):
    h=studio;q=quote(h).json()
    with pytest.raises(psycopg.Error),h.db.transaction() as conn:
        value=conn.execute('SELECT payload FROM quotes WHERE id=%s',(q['id'],)).fetchone()['payload']
        value['output_profile']=native_profile(h.cfg,ANSWER)
        conn.execute('UPDATE quotes SET payload=%s WHERE id=%s',(h.db.jsonb(value),q['id']))
    with h.db.transaction() as conn:
        retained=conn.execute('SELECT payload FROM quotes WHERE id=%s',(q['id'],)).fetchone()['payload']
    assert retained['output_profile']==q['output_profile']==native_profile(h.cfg,OUTLINE)
    assert totals(h)['jobs']==totals(h)['attempts']==totals(h)['holds']==0
    from services.api import fixed_json
    swapped={**retained,'output_profile':native_profile(h.cfg,ANSWER)}
    with pytest.raises(fixed_json.protocol.FixedJSONError):fixed_json.assert_current(swapped)


def test_full_request_input_budget_is_rechecked_at_admission_without_a_hold(studio):
    h=studio;h.override=8000;response=quote(h);assert response.status_code==201,response.text
    h.override=8001
    assert quote(h).status_code==422
    rejected=admit(h,response.json());assert rejected.status_code in {409,422},rejected.text
    assert totals(h)=={'quotes':1,'jobs':0,'attempts':0,'holds':0,'settlements':0}
    assert not h.calls['engine']


@pytest.mark.parametrize('tamper',['schema','policy','request','context'])
def test_private_tokenizer_cannot_swap_answer_profile_or_request_identity(studio,tamper):
    h=studio
    def changed(value):
        if tamper=='schema':value['output_profile']['schema_sha256']=HASHES[ANSWER]
        elif tamper=='policy':value['output_profile']['tokenizer_policy_sha256']=digest(policy(ANSWER))
        elif tamper=='request':value['request_sha256']='0'*64
        else:value['max_model_len']+=1
    h.transform=changed
    response=quote(h);assert response.status_code==422,response.text
    assert totals(h)['holds']==totals(h)['jobs']==0 and not h.calls['engine']


def test_outline_withdrawal_during_private_tokenization_cannot_mint_a_quote(studio):
    h=studio;h.before_tokenize=lambda:h.cfg['fixed_json_profiles'].clear()
    assert quote(h).status_code==422
    assert totals(h)=={'quotes':0,'jobs':0,'attempts':0,'holds':0,'settlements':0}
    assert not h.calls['engine']


def test_outline_withdrawal_after_capacity_wait_rolls_back_admission(studio,monkeypatch):
    from services.api import capacity
    h=studio;q=quote(h).json();original=capacity.check
    def changed(*args,**kwargs):
        result=original(*args,**kwargs);h.cfg['fixed_json_profiles'].clear();return result
    monkeypatch.setattr(capacity,'check',changed)
    assert admit(h,q).status_code==409
    assert totals(h)=={'quotes':1,'jobs':0,'attempts':0,'holds':0,'settlements':0}


@pytest.mark.parametrize('mode',['invalid','truncated','wrong_shape','duplicate_keys'])
def test_bad_native_outline_is_never_a_partial_result_or_a_charge(studio,mode):
    h=studio
    if mode=='wrong_shape':h.output=packed(VALUES[ANSWER])
    elif mode=='duplicate_keys':h.output='{"answer":"one","answer":"two","title":"x","bullets":["y"]}'
    else:h.mode=mode
    q=quote(h);assert q.status_code==201,q.text
    admitted=admit(h,q.json()).json();execute(h,admitted['id']);no_output(h,admitted['id'])
    assert totals(h)['settlements']==1 and len(h.calls['engine'])==1
    h.cfg['fixed_json_profiles'].clear();h.cfg['fixed_json_profiles'][OUTLINE]=deepcopy(h.cfg['fixed_json_profile'])
    no_output(h,admitted['id']) # Restoring unrelated metadata never revives fragments.


@pytest.mark.parametrize('endpoint',['cancel','stop'])
def test_running_outline_cancel_or_stop_discards_every_fragment_and_settles_once(studio,endpoint):
    h=studio;h.release.clear();q=quote(h).json();admitted=admit(h,q).json();thread=start(h,admitted['id'])
    assert not any(row['type'] in {'token','result'} for row in events(h,admitted['id']))
    response=h.client.post('/v1/jobs/'+admitted['id']+'/'+endpoint);assert response.status_code==200,response.text
    h.release.set();thread.join(timeout=8);assert not thread.is_alive()
    no_output(h,admitted['id'],'cancelled')
    assert totals(h)['attempts']==totals(h)['settlements']==1 and len(h.calls['engine'])==1


def test_outline_withdrawal_during_stream_fails_closed_without_breaking_completed_answer_history(studio):
    h=studio;answer=admit(h,quote(h,ANSWER).json()).json();execute(h,answer['id'])
    h.started.clear();h.release.clear();outline=admit(h,quote(h).json()).json();thread=start(h,outline['id'])
    assert not any(row['type'] in {'token','result'} for row in events(h,outline['id']))
    h.cfg['fixed_json_profiles'].clear();h.release.set();thread.join(timeout=8);assert not thread.is_alive()
    no_output(h,outline['id'])
    previous=read(h,answer['id']);assert previous['state']=='completed' and previous['result']['structured_output']['value']==VALUES[ANSWER]
    assert quote(h,ANSWER).status_code==201 and quote(h,None).status_code==201


def test_completed_outline_history_remains_available_after_only_outline_authority_is_withdrawn(studio):
    h=studio;admitted=admit(h,quote(h).json()).json();done=execute(h,admitted['id']);assert done['state']=='completed'
    h.cfg['fixed_json_profiles'].clear()
    historical=read(h,admitted['id']);assert historical['result']==done['result']
    assert sum(row['type']=='result' for row in events(h,admitted['id']))==1
    assert quote(h).status_code==422 and quote(h,ANSWER).status_code==201


def test_legacy_answer_empty_is_valid_but_empty_outline_answer_is_not(studio):
    h=studio;h.output='{"answer":""}'
    legacy=admit(h,quote(h,ANSWER).json()).json();done=execute(h,legacy['id'])
    assert done['state']=='completed' and done['result']['structured_output']['value']=={'answer':''} and done['charged_credits']==20
    h.output='{"answer":"","title":"x","bullets":["y"]}'
    outline=admit(h,quote(h).json()).json();execute(h,outline['id']);no_output(h,outline['id'])


def test_actual_api_result_obeys_strict_shared_value_profile_pairing(studio):
    h=studio;admitted=admit(h,quote(h).json()).json();done=execute(h,admitted['id']);assert done['state']=='completed'
    document=json.loads((Path(__file__).resolve().parents[3]/'contracts/openapi.json').read_text())
    def validate(name,value):
        jsonschema.Draft202012Validator({'$ref':'#/components/schemas/'+name,'components':document['components']}).validate(value)
    validate('Job',done);validate('StructuredOutput',done['result']['structured_output']);validate('FixedJSONOutputProfile',done['output_profile'])
    for tamper in ['answer_value','answer_profile','schema','empty_answer','missing_title','unknown_preset']:
        value=deepcopy(done['result']['structured_output'])
        if tamper=='answer_value':value['value']=deepcopy(VALUES[ANSWER])
        elif tamper=='answer_profile':value['output_profile']=native_profile(h.cfg,ANSWER)
        elif tamper=='schema':value['output_profile']['schema_sha256']=HASHES[ANSWER]
        elif tamper=='empty_answer':value['value']['answer']=''
        elif tamper=='missing_title':del value['value']['title']
        else:value['output_profile']['preset_id']='unregistered-json'
        with pytest.raises(jsonschema.ValidationError):validate('StructuredOutput',value)
    for preset in [ANSWER,OUTLINE]:
        value=native_profile(h.cfg,preset);value['schema_sha256']=HASHES[OUTLINE if preset==ANSWER else ANSWER]
        with pytest.raises(jsonschema.ValidationError):validate('FixedJSONOutputProfile',value)


def test_foreign_workspace_cannot_read_outline_value_or_replay_events(studio):
    h=studio;admitted=admit(h,quote(h).json()).json();execute(h,admitted['id'])
    session=h.client.post('/v1/auth/dev-session',json={'user_id':'outline_foreign'}).json()
    headers={'Authorization':'Bearer '+session['token'],'X-Workspace-ID':'outline_beta'}
    for path in ['/v1/jobs/'+admitted['id'],'/v1/jobs/'+admitted['id']+'/events?follow=false']:
        response=h.client.get(path,headers=headers);assert response.status_code==404,response.text
        assert VALUES[OUTLINE]['answer'] not in response.text


def test_reclaim_after_original_outline_acceptance_never_dispatches_a_second_inference(studio):
    from services.api import worker
    h=studio;h.release.clear();admitted=admit(h,quote(h).json()).json();thread=start(h,admitted['id'])
    assert len(h.calls['engine'])==1
    with h.db.transaction() as conn:
        conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(admitted['id'],))
    reclaimed=worker.claim(h.queue,admitted['id']);assert reclaimed
    worker.execute(reclaimed)
    h.release.set();thread.join(timeout=8);assert not thread.is_alive()
    no_output(h,admitted['id'])
    assert len(h.calls['engine'])==1 and totals(h)['attempts']==totals(h)['settlements']==1
    with h.db.transaction() as conn:
        rows=conn.execute('SELECT claim_ordinal,close_reason FROM execution_leases WHERE job_id=%s ORDER BY claim_ordinal',(admitted['id'],)).fetchall()
    assert [row['claim_ordinal'] for row in rows]==[1,2]
    assert rows[0]['close_reason']=='expired' and rows[1]['close_reason']=='failed'
