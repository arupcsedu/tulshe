"""Actual pinned Qwen public API smoke and controlled PostgreSQL failover checks."""
import json,os
import time
from uuid import uuid4
import psycopg
import pytest
from q0.test_ledger_integration import reconcile
from q0.test_assets import reserve,put
from q0.test_public_api import error_code

REAL='text-qwen35-9b'


def quote(owner,project,*,capability='auto',prompt='Reply with exactly the words verification complete.',parameters=None,extra_input=None):
    return owner.request('POST','/v1/quotes',json={'project_id':project['id'],'capability_id':capability,'mode_group':'text','task_type':'text','difficulty':'standard','selection':'auto' if capability=='auto' else 'explicit','input':{'prompt':prompt,**(extra_input or {})},'parameters':parameters if parameters is not None else {'max_output_tokens':64}})


def wait(owner,ident):
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        response=owner.request('GET',f'/v1/jobs/{ident}');assert response.status_code==200,response.text
        job=response.json()
        if job['state'] in {'completed','partial','cancelled','failed'}:return job
        time.sleep(.025)
    raise AssertionError(f'Native text did not finish: {job}')


def event_list(owner,ident,after=None):
    response=owner.request('GET',f'/v1/jobs/{ident}/events?follow=false',headers={'Last-Event-ID':after} if after else {})
    assert response.status_code==200,response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]


def test_auto_uses_real_available_cell_and_fixture_manual_override_remains_exact(wallet_factory):
    owner=wallet_factory(allowance=1000);project=owner.create_project()
    cap=next(c for c in owner.capabilities() if c['id']==REAL)
    assert cap['available'] and cap['environment_profile']=='gpu-staging' and cap['qualified'] is False
    response=quote(owner,project);assert response.status_code==201,response.text
    resolved=response.json();assert resolved['capability_id']==REAL
    assert resolved['model_id']=='Qwen/Qwen3.5-9B' and resolved['route']=='native-vllm-text'
    for name in ['release_id','checkpoint_digest','runtime_image_digest']:assert resolved[name]==cap[name]
    fixture=quote(owner,project,capability='text-standard')
    assert fixture.status_code==201 and fixture.json()['capability_id']=='text-standard' and fixture.json()['environment_profile']=='cpu-dev',fixture.text
    assert owner.request('GET','/v1/billing/credits').json()['held_credits']==0


@pytest.mark.skipif(os.getenv('TULSHE_VERIFY_LIVE_TEXT')!='1',reason='Explicit bounded native text GPU reservation required')
def test_actual_native_text_stream_usage_pins_idempotency_and_canonical_intent(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=1000);response=quote(owner,owner.create_project())
    assert response.status_code==201,response.text
    accepted=response.json();key='q15-native-'+uuid4().hex
    first,second=owner.submit(accepted,key),owner.submit(accepted,key)
    assert first.status_code==second.status_code==202,(first.text,second.text)
    assert first.json()['id']==second.json()['id'];ident=first.json()['id']
    job=wait(owner,ident);assert job['state']=='completed',job
    result=job['result'];usage=result['usage'];provenance=result['provenance']
    assert result['text'].strip() and result['text']==job['output_text']
    assert usage['authoritative'] is True and usage['input_tokens']>0 and 0<usage['output_tokens']<=64
    assert provenance['synthetic'] is False and provenance['environment_profile']=='gpu-staging' and provenance['qualified'] is False
    for name in ['model_id','release_id','checkpoint_digest','runtime_image_digest']:assert provenance[name]==accepted[name],name
    assert provenance['upstream_revision']==accepted['checkpoint_revision']
    assert provenance['cache_mode']=='disabled' and provenance['tokenizer_digest'] and provenance['template_digest']
    events=event_list(owner,ident);tokens=[e for e in events if e['type']=='token']
    assert tokens and ''.join(e['data']['text'] for e in tokens)==result['text']
    assert len([e for e in events if e['type']=='terminal'])==1
    resumed=event_list(owner,ident,tokens[0]['id'])
    assert all(e['sequence']>tokens[0]['sequence'] for e in resumed)
    assert job['charged_credits']==20 and job['released_credits']==0
    with psycopg.connect(verification_dsn) as conn:
        intent=conn.execute('SELECT workspace_id,state,usage FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()
        assert intent==(owner.workspace_id,'completed',usage)
        assert conn.execute('SELECT count(*) FROM journals WHERE operation_id=%s',('settle:'+ident,)).fetchone()[0]==1
    reconcile(verification_dsn,owner.workspace_id)


@pytest.mark.skipif(os.getenv('TULSHE_VERIFY_LIVE_TEXT')!='1',reason='Explicit bounded native text GPU reservation required')
def test_real_native_stop_preserves_partial_and_releases_hold_without_authoritative_final_usage(wallet_factory,verification_dsn):
    owner=wallet_factory(allowance=1000)
    response=quote(owner,owner.create_project(),prompt='Write a numbered list of twenty different colors, with one short sentence for each color.',parameters={'max_output_tokens':64})
    assert response.status_code==201,response.text
    accepted=response.json();key='q15-stop-'+uuid4().hex;sent=owner.submit(accepted,key)
    assert sent.status_code==202,sent.text
    ident=sent.json()['id'];first_token=None
    with owner.client.stream('GET',f'/v1/jobs/{ident}/events',timeout=30) as stream:
        assert stream.status_code==200
        for line in stream.iter_lines():
            if line.startswith('data: '):
                event=json.loads(line[6:])
                if event['type']=='token':
                    first_token=event
                    stopped=owner.request('POST',f'/v1/jobs/{ident}/stop')
                    break
    assert first_token is not None
    assert stopped.status_code==200,stopped.text
    partial=wait(owner,ident)
    assert partial['state']=='partial',partial
    assert partial['output_text'] and partial['result']['text']==partial['output_text']
    assert partial['charged_credits']==0 and partial['released_credits']==accepted['max_credits']
    retry=owner.submit(accepted,key)
    assert retry.status_code==202 and retry.json()['id']==ident,retry.text
    assert len([e for e in event_list(owner,ident) if e['type']=='terminal'])==1
    reconcile(verification_dsn,owner.workspace_id)


@pytest.mark.parametrize('parameters',[{'voice':'stock'},{'instrumental':True},{'temperature':.5},{'max_output_tokens':True},{'max_output_tokens':2001}])
def test_undeclared_native_parameters_fail_before_reservation(wallet_factory,parameters):
    owner=wallet_factory(allowance=1000);before=owner.request('GET','/v1/billing/credits').json()
    response=quote(owner,owner.create_project(),parameters=parameters)
    assert response.status_code==422,response.text
    assert owner.request('GET','/v1/jobs').json()['items']==[]
    assert owner.request('GET','/v1/billing/credits').json()==before


@pytest.mark.parametrize('extra',[{'lyrics':'Unqualified lyrics'},{'style':'Unqualified style'},{'master_offset_ms':100}])
def test_unqualified_native_input_fields_are_not_silently_ignored(wallet_factory,extra):
    owner=wallet_factory(allowance=1000);response=quote(owner,owner.create_project(),extra_input=extra)
    assert response.status_code==422,response.text


def test_ready_owned_native_attachment_is_rejected_before_dispatch(wallet_factory):
    owner=wallet_factory(allowance=1000);payload=b'Independent native text attachment boundary.';project,reservation=reserve(owner,payload)
    assert put(reservation,payload).status_code==200
    ident=reservation['asset']['id'];assert owner.request('POST',f'/v1/assets/{ident}/complete',json={}).json()['state']=='ready'
    response=quote(owner,project,extra_input={'asset_ids':[ident]})
    assert response.status_code==422 and error_code(response)=='unsupported_conditioning',response.text
    assert owner.request('GET','/v1/billing/credits').json()['held_credits']==0


@pytest.mark.parametrize('prefix',['','Preserved text before the controlled host loss.'])
def test_postgres_dispatch_intent_prevents_new_host_reinference_without_local_journal(controlled,verification_dsn,monkeypatch,tmp_path,prefix):
    from services.api import worker
    from services.workers import text_client
    monkeypatch.setenv('TULSHE_TEXT_ENABLED','1')
    owner,job,queue=controlled(capability_id=REAL);old=worker.claim(queue,job['id'])
    with psycopg.connect(verification_dsn) as conn:
        conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s)',(job['id'],owner.workspace_id,old['payload']['route'],old['payload']['input_digest'],old['_lease_token']))
    if prefix:assert worker._token(job['id'],prefix,old)
    with psycopg.connect(verification_dsn) as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(job['id'],))
    new=worker.claim(queue,job['id']);assert new['_lease_token']!=old['_lease_token']
    unused_local_journal=tmp_path/'fresh-host.sqlite';monkeypatch.setenv('TULSHE_TEXT_ATTEMPT_DB',str(unused_local_journal))
    calls=[]
    def forbidden(*args,**kwargs):calls.append(True);raise AssertionError('Duplicate inference reached a new host')
    monkeypatch.setattr(text_client,'generate_text',forbidden)
    worker.execute(new)
    terminal=owner.request('GET',f"/v1/jobs/{job['id']}").json()
    assert terminal['state']==('partial' if prefix else 'failed'),terminal
    assert terminal['charged_credits']==0 and terminal['released_credits']==20
    assert terminal['output_text']==prefix
    assert calls==[] and not unused_local_journal.exists()
    with psycopg.connect(verification_dsn) as conn:
        intent=conn.execute('SELECT count(*),min(state),min(lease_token) FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()
        assert intent==(1,terminal['state'],old['_lease_token'])
    reconcile(verification_dsn,owner.workspace_id)
