"""Nonce-owned PostgreSQL hosted-text custody; mocked suppliers, no GPUs."""
import copy
import hashlib
import json
import os

import httpx
import jsonschema
import pytest
from fastapi import HTTPException

if os.getenv('TULSHE_EXTERNAL_TEXT_OWNED_TEST') != '1':
    pytest.skip('Explicit owned hosted-text test opt-in required',allow_module_level=True)
if os.getenv('TULSHE_JOB_ACTIVITY_OWNED_TEST') != '1':
    raise RuntimeError('The standard nonce-owned PostgreSQL custody guard is required')

from .test_job_activity_owned import owned_custody
from .test_operations import environment
from .test_external_text import configure,quote_body,write_private
from . import billing,capacity,chats,crypto,db,external_text as ext,jobs,runtime_cleanup,safety,worker


@pytest.fixture(autouse=True)
def root_owned_custody(owned_custody):
    pass


@pytest.fixture
def world(environment,monkeypatch):
    path,raw=configure(environment['tmp']/'operator')
    monkeypatch.setenv('TULSHE_EXTERNAL_TEXT_ENABLED','1')
    monkeypatch.setenv('TULSHE_EXTERNAL_TEXT_PROFILES_FILE',str(path))
    monkeypatch.setenv('TULSHE_MODEL_PREPARATION_ENABLED','0')
    state={'scenario':'complete','posts':[],'phase_hook':None}
    def scanner(*args,phase,**kwargs):
        if state['phase_hook']:state['phase_hook'](phase)
        return safety.Decision('review' if state['scenario']=='review'and phase=='output'else 'allow',
            'synthetic-hosted-owned','policy-v1','scanner-v1',True)
    monkeypatch.setattr(safety,'scan',scanner)
    with db.transaction()as conn:
        conn.execute("UPDATE workspaces SET provider_allowlist='[\"openai\",\"anthropic\",\"google\"]'::jsonb WHERE id='workspaceA'")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('hosted_project','workspaceA','Synthetic hosted text')")
        billing.grant(conn,'workspaceA','paid',1000,'hosted-paid')
        billing.grant(conn,'workspaceA','allowance',5000,'hosted-allowance')
    def vendor(request):
        state['posts'].append(request)
        if state['scenario']=='unknown':raise httpx.ReadTimeout('Synthetic acceptance unknown')
        if state['scenario']=='lease-lost':
            with db.transaction()as conn:conn.execute("UPDATE outbox SET lease_token='newer-worker',lease_until=now()+interval '120 seconds'")
        if request.url.host=='api.anthropic.com':
            return httpx.Response(200,json={'type':'message','role':'assistant','model':'anthropic-approved',
                'stop_reason':'end_turn','content':[{'type':'text','text':'A completed synthetic answer.'}],
                'usage':{'input_tokens':10,'output_tokens':2}})
        if request.url.host=='generativelanguage.googleapis.com':
            return httpx.Response(200,json={'modelVersion':'google-approved','candidates':[{'content':{'role':'model',
                'parts':[{'text':'A completed synthetic answer.'}]},'finishReason':'STOP'}],
                'usageMetadata':{'promptTokenCount':10,'candidatesTokenCount':2,'thoughtsTokenCount':1,'totalTokenCount':13}})
        assert request.url.host=='api.openai.com'
        return httpx.Response(200,json={'model':'openai-approved','choices':[{'finish_reason':'stop','message':{
            'role':'assistant','content':'A completed synthetic answer.'}}],
            'usage':{'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}})
    original=ext.runtime_for
    monkeypatch.setattr(ext,'runtime_for',lambda quote,**_kw:original(quote,transport=httpx.MockTransport(vendor)))
    def quote(provider='openai',body_patch=None):
        cap=next(c for c in ext.capabilities('creator',30)if c['provider']==provider)
        body={**quote_body(cap),'capability_id':cap['id'],'project_id':'hosted_project'}
        if body_patch:body.update(body_patch)
        with db.transaction()as conn:
            workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn,workspace,{'user_id':'owner'},body)
    def admit(quote):
        with db.transaction()as conn:
            return jobs.admit(conn,conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone(),
                              {'user_id':'owner'},quote['id'],'hosted-'+quote['id'])
    return {'state':state,'raw':raw,'file':path,'quote':quote,'admit':admit,**environment}


def read_job(ident):
    with db.transaction()as conn:return jobs.get_job(conn,'workspaceA',ident)


@pytest.mark.parametrize('provider',['openai','anthropic','google'])
def test_paid_native_protocol_response_publishes_contract_usage_once_and_purges_payload(world,provider):
    q=world['quote'](provider);job=world['admit'](q)
    assert q['funding_source']=='paid'and q['environment_profile']=='provider-staging'
    assert capacity.requirements(q)['pool_id']=='external-text'and capacity.physical_device(q)is None
    claim=worker.claim(queue='provider');assert claim['id']==job['id'];worker.execute(claim)
    row=read_job(job['id']);assert row['state']=='completed'and row['charged_credits']==20 and not row['reconciling']
    public=jobs.public_job(row);result=public['result']
    assert public['output_text']=='A completed synthetic answer.'and result['usage']['authoritative']is True
    assert result['usage']['input_tokens']==10 and result['usage']['output_tokens']==(3 if provider=='google'else 2)
    assert result['provenance']['amount_minor']is None and result['provenance']['fiat_reconciling']is True
    schema=json.loads((ext.config.ROOT/'contracts/openapi.json').read_text())['components']['schemas']['JobUsage']
    jsonschema.validate(result['usage'],schema)
    with db.transaction()as conn:
        assert {r['source']for r in conn.execute('SELECT l.source FROM reservations r JOIN credit_lots l ON l.id=r.lot_id WHERE r.job_id=%s',(job['id'],)).fetchall()}=={'paid'}
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']==1
    assert len(world['state']['posts'])==1
    assert runtime_cleanup.cleanup()==1
    gateway=ext.runtime_for(q);receipt=gateway.completion_receipt(job['id']+'_external_text','workspaceA')
    assert receipt['state']=='completed'and receipt['completion_sha256']
    with gateway.connect()as conn:assert conn.execute('SELECT response FROM operations').fetchone()[0]is None


def test_unknown_acceptance_and_cancellation_hold_without_repeating_supplier(world):
    world['state']['scenario']='unknown';job=world['admit'](world['quote']());worker.execute(worker.claim(queue='provider'))
    for _ in range(2):
        with db.transaction()as conn:conn.execute('UPDATE outbox SET lease_until=NULL,lease_token=NULL WHERE job_id=%s',(job['id'],))
        worker.execute(worker.claim(queue='provider'))
    with db.transaction()as conn:
        conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
        conn.execute('UPDATE outbox SET lease_until=NULL,lease_token=NULL WHERE job_id=%s',(job['id'],))
    worker.execute(worker.claim(queue='provider'));row=read_job(job['id'])
    assert row['state']=='processing'and row['reconciling']and row['charged_credits']==0 and row['charge_state']=='reserved'
    assert row['result']is None and row['output_text']==''and len(world['state']['posts'])==1


def test_cancel_before_dispatch_refunds_without_supplier_intent(world):
    job=world['admit'](world['quote']())
    with db.transaction()as conn:conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
    worker.execute(worker.claim(queue='provider'));row=read_job(job['id'])
    assert row['state']=='cancelled'and row['released_credits']==20 and not world['state']['posts']
    with db.transaction()as conn:assert conn.execute('SELECT count(*) n FROM inference_attempts').fetchone()['n']==0


def test_newer_worker_recovers_original_completed_supplier_receipt_without_redispatch(world):
    world['state']['scenario']='lease-lost';job=world['admit'](world['quote']());worker.execute(worker.claim(queue='provider'))
    row=read_job(job['id']);assert row['state']=='processing'and row['charged_credits']==0
    world['state']['scenario']='complete'
    with db.transaction()as conn:conn.execute('UPDATE outbox SET lease_until=NULL,lease_token=NULL WHERE job_id=%s',(job['id'],))
    worker.execute(worker.claim(queue='provider'));row=read_job(job['id'])
    assert row['state']=='completed'and row['charged_credits']==20 and len(world['state']['posts'])==1


@pytest.mark.parametrize('boundary',['scanner','settlement'])
def test_profile_withdrawal_during_safety_or_billing_rolls_back_output_and_refunds(world,monkeypatch,boundary):
    changed=False
    def withdraw():
        nonlocal changed
        if changed:return
        changed=True;raw=copy.deepcopy(world['raw']);raw[0]['price_credits']+=1
        write_private(world['file'],{'schema_version':'1.0.0','profiles':raw})
    if boundary=='scanner':world['state']['phase_hook']=lambda phase:withdraw()if phase=='output'else None
    else:
        original=billing.settle
        def settle(conn,job,credits):
            result=original(conn,job,credits)
            if credits:withdraw()
            return result
        monkeypatch.setattr(billing,'settle',settle)
    job=world['admit'](world['quote']());worker.execute(worker.claim(queue='provider'));row=read_job(job['id'])
    assert row['state']=='failed'and row['charged_credits']==0 and row['released_credits']==20 and row['output_text']==''and row['result']is None
    assert len(world['state']['posts'])==1
    with db.transaction()as conn:assert conn.execute("SELECT count(*) n FROM job_events WHERE job_id=%s AND type='token'",(job['id'],)).fetchone()['n']==0


@pytest.mark.parametrize('tamper',[False,True])
def test_safety_held_original_survives_payload_purge_and_rejects_forged_completion(world,tamper):
    world['state']['scenario']='review';q=world['quote']();job=world['admit'](q);worker.execute(worker.claim(queue='provider'))
    assert read_job(job['id'])['state']=='validating';assert runtime_cleanup.cleanup()==1
    with db.transaction()as conn:
        case=conn.execute("SELECT * FROM safety_cases WHERE job_id=%s AND phase='output'",(job['id'],)).fetchone()
        if tamper:
            held=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()
            result=crypto.open_json(held['result_ciphertext'],context='quarantined-job:workspaceA:'+job['id'])
            result['text']='Forged provider response.'
            result['provenance']['response_sha256']=hashlib.sha256(ext.packed({'text':result['text'],
                'usage':result['provenance']['usage'],'model_id':result['provenance']['model_id']})).hexdigest()
            sealed=crypto.seal_json(result,context='quarantined-job:workspaceA:'+job['id'])
            conn.execute('UPDATE quarantined_results SET result_ciphertext=%s WHERE job_id=%s',(db.jsonb(sealed),job['id']))
            case['subject_digest']=hashlib.sha256(result['text'].encode()).hexdigest()
        worker.resolve_quarantined(conn,case,{'status':'allow','policy_version':'policy-v1'})
    row=read_job(job['id'])
    assert row['state']==('failed'if tamper else 'completed')and row['charged_credits']==(0 if tamper else 20)
    assert len(world['state']['posts'])==1


def test_no_transfer_without_current_consent_allowlist_paid_balance_and_profile(world):
    cap=ext.capabilities('creator',30)[0];body=quote_body(cap);body['consent']['accepted']=False
    with pytest.raises(HTTPException):world['quote'](body_patch={'consent':body['consent']})
    q=world['quote']()
    with db.transaction()as conn:conn.execute("UPDATE workspaces SET provider_allowlist='[]'::jsonb WHERE id='workspaceA'")
    with pytest.raises(HTTPException):world['admit'](q)
    with db.transaction()as conn:assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==0
    assert not world['state']['posts']


def test_hosted_chat_continues_with_eligible_history_and_omits_expired_assistant_sources(world):
    with db.transaction()as conn:
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        chat=chats.create(conn,{'user_id':'owner'},workspace,{'project_id':'hosted_project'},'hosted-private-chat')
    cap=ext.capabilities('creator',30)[0]
    def turn_and_quote(prompt,key):
        with db.transaction()as conn:
            workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            turn=chats.add_turn(conn,{'user_id':'owner'},workspace,chat['id'],
                {'prompt':prompt,'mode':'text','capability_id':cap['id']},key)['turn']
            body=quote_body(cap);body.update(project_id='hosted_project',capability_id=cap['id'],chat_id=chat['id'],chat_turn_id=turn['id'])
            body['input']['prompt']=prompt
            return jobs.quote(conn,workspace,{'user_id':'owner'},body)
    first=world['admit'](turn_and_quote('Remember the user key Alpha.','hosted-turn-1'))
    worker.execute(worker.claim(queue='provider'));assert read_job(first['id'])['state']=='completed'
    second_quote=turn_and_quote('Continue this same conversation.','hosted-turn-2')
    assert 'Previous assistant: A completed synthetic answer.'in second_quote['input']['prompt']
    assert second_quote['chat']['chat_id']==chat['id']and second_quote['chat']['context']['sources'][0]['job_id']==first['id']
    second=world['admit'](second_quote);worker.execute(worker.claim(queue='provider'));assert read_job(second['id'])['state']=='completed'
    assert 'Previous assistant: A completed synthetic answer.'in json.loads(world['state']['posts'][-1].content)['messages'][0]['content']
    with db.transaction()as conn:conn.execute("UPDATE jobs SET created_at=now()-interval '31 days' WHERE id=%s",(first['id'],))
    third=turn_and_quote('Continue without expired assistant output.','hosted-turn-3')
    assert 'Previous assistant: A completed synthetic answer.'not in third['input']['prompt']
    with db.transaction()as conn:
        unavailable=jobs.public_job(jobs.get_job(conn,'workspaceA',second['id']),conn=conn)
        assert unavailable['result']is None and unavailable['error']['code']=='chat_context_unavailable'
