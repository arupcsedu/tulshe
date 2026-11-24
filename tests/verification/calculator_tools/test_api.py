"""Independent real PG/TextClient roundtrip, budgets, authority and replay."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from uuid import uuid4
import json
import threading
import time

import jsonschema
import pytest
from .fixtures import *


def quote(h,*,parameters=None,prompt='Calculate seven divided by three using the one approved calculator.',**extra):
    return h.client.post('/v1/quotes',json={'project_id':h.project,'capability_id':h.capability,
        'input':{'prompt':prompt},'parameters':{'tool_preset':PRESET} if parameters is None else parameters,**extra})
def admit(h,q,key=None):return h.client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':key or uuid4().hex})
def create(h,**kwargs):
    q=quote(h,**kwargs);assert q.status_code==201,q.text
    result=admit(h,q.json());assert result.status_code==202,result.text
    return result.json()
def read(h,ident):
    response=h.client.get('/v1/jobs/'+ident);assert response.status_code==200,response.text
    return response.json()
def claim(h,ident):
    from services.api import worker
    result=worker.claim(h.queue,ident);assert result
    return result
def execute(h,ident):
    from services.api import worker
    worker.execute(claim(h,ident));return read(h,ident)
def start(h,ident,stage=CALL):
    from services.api import worker
    job=claim(h,ident)
    thread=threading.Thread(target=worker.execute,args=(job,),daemon=True);h.threads.append(thread);thread.start()
    assert h.started[stage].wait(5),'Private calculator stage did not begin'
    return thread

def totals(h):
    with h.db.transaction() as conn:return {key:conn.execute(query).fetchone()['n'] for key,query in {
        'jobs':'SELECT count(*) n FROM jobs','intents':'SELECT count(*) n FROM inference_attempts',
        'stages':'SELECT count(*) n FROM research_stages', 'holds':'SELECT COALESCE(sum(held),0) n FROM credit_lots',
        'settlements':"SELECT count(*) n FROM journals WHERE operation_id LIKE 'settle:%'"}.items()}
def stages(h,ident):
    with h.db.transaction() as conn:return conn.execute('SELECT * FROM research_stages WHERE job_id=%s ORDER BY stage_id',(ident,)).fetchall()
def events(h,ident,*,suspended=False):
    response=h.client.get('/v1/jobs/'+ident+'/events?follow=false')
    if suspended:
        assert response.status_code==503 and response.json()['error']['code']=='route_suspended'
        with h.db.transaction() as conn:return conn.execute('SELECT type,data FROM job_events WHERE job_id=%s ORDER BY sequence',(ident,)).fetchall()
    assert response.status_code==200,response.text
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
def no_output(h,ident,state='failed',*,suspended=False):
    value=read(h,ident);assert value['state']==state and value['result'] is None and not value.get('output_text')
    assert value['charged_credits']==0 and value['released_credits']==20
    assert not any(row['type'] in {'token','result'} for row in events(h,ident,suspended=suspended))
    return value

def expire_lease(h,ident):
    with h.db.transaction() as conn:conn.execute("UPDATE outbox SET lease_until=clock_timestamp()-interval '1 millisecond' WHERE job_id=%s",(ident,))


def test_capability_quote_and_job_bind_one_literal_tool_profile_and_exact_result(studio):
    h=studio;catalog=h.client.get('/v1/capabilities').json()['capabilities']
    cap=next(row for row in catalog if row['id']==h.capability)
    descriptor=cap['tool_presets'][0]
    assert descriptor['preset_id']==PRESET and descriptor['tool_name']==TOOL
    assert descriptor['tool_schema_sha256']==TOOL_SHA and descriptor['final_schema_sha256']==FINAL_SHA
    assert descriptor['budget_policy']==BUDGET and descriptor['tool_profile_sha256']==digest(native_profile(h.cfg))
    q=quote(h);assert q.status_code==201,q.text
    q=q.json();assert q['tool_profile']==native_profile(h.cfg) and q['tool_profile_sha256']==descriptor['tool_profile_sha256']
    first=admit(h,q,'original-admission');assert first.status_code==202,first.text
    assert admit(h,q,'original-admission').json()['id']==first.json()['id']
    done=execute(h,first.json()['id']);assert done['state']=='completed' and done['charged_credits']==20
    assert done['result']['text']==ANSWER and done['result']['tool_result']==receipt(ARGUMENTS,native_profile(h.cfg))
    assert done['tool_profile_sha256']==done['result']['tool_result']['tool_profile_sha256']==digest(done['tool_profile'])
    assert totals(h)=={'jobs':1,'intents':1,'stages':2,'holds':0,'settlements':1}
    assert [row['state'] for row in stages(h,done['id'])]==['completed','completed']
    assert [stage_for(body) for body in h.calls['engine']]==[CALL,FINAL]
    assert [body['max_tokens'] for body in h.calls['engine']]==[256,256]
    assert not any(row['type']=='token' for row in events(h,done['id']))
    assert sum(row['type']=='result' for row in events(h,done['id']))==1
    assert set(h.calls['configuration'])==set(h.calls['credentials'])=={h.runtime_profile} and not h.calls['forbidden']


@pytest.mark.parametrize('selected',[511,2001,True,512.5,'512'])
def test_invalid_total_output_budget_is_rejected_before_any_hold_or_inference(studio,selected):
    h=studio;response=quote(h,parameters={'tool_preset':PRESET,'max_output_tokens':selected})
    assert response.status_code==422,response.text
    assert totals(h)=={'jobs':0,'intents':0,'stages':0,'holds':0,'settlements':0}
    assert not h.calls['engine']


def test_caller_cannot_supply_tools_profiles_phase_messages_or_mix_json_output(studio):
    h=studio
    for patch in [{'output_preset':'answer-json-v1'},{'tools':[]},{'tool_choice':'auto'},{'response_format':{'type':'json_object'}},
        {'messages':[{'role':'tool','content':'private'}]},{'stage':FINAL}]:
        response=quote(h,parameters={'tool_preset':PRESET,**patch});assert response.status_code==422,response.text
    for patch in [{'tool_profile':native_profile(h.cfg)},{'tool_profile_sha256':digest(native_profile(h.cfg))}]:
        assert quote(h,**patch).status_code==422
    assert totals(h)['holds']==totals(h)['jobs']==0


@pytest.mark.parametrize('mutate',['missing','disabled','wrong_schema','wrong_final','wrong_budget','wrong_policy'])
def test_independent_native_tool_attestation_is_required_before_quote(studio,mutate):
    h=studio;record=h.cfg['fixed_tool_profiles'][PRESET]
    if mutate=='missing':h.cfg['fixed_tool_profiles']={}
    elif mutate=='disabled':record['enabled']=False
    elif mutate=='wrong_schema':record['tool_schema_sha256']='0'*64
    elif mutate=='wrong_final':record['final_schema_sha256']='0'*64
    elif mutate=='wrong_budget':record['budget_policy_sha256']='0'*64
    else:record['tokenizer_policy_sha256']='0'*64
    assert quote(h).status_code==422 and totals(h)['holds']==0 and not h.calls['engine']


def test_global_tool_flag_remains_distinct_from_fixture_and_json_flags(studio,monkeypatch):
    h=studio;monkeypatch.setenv('TULSHE_CALCULATOR_ENABLED','0');monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED','1')
    assert quote(h).status_code==422 and totals(h)['holds']==0
    assert not h.calls['engine']


def test_initial_full_tool_definition_token_budget_rechecks_before_admission(studio):
    h=studio;h.overrides[CALL]=3500;accepted=quote(h);assert accepted.status_code==201,accepted.text
    h.overrides[CALL]=3501
    assert quote(h).status_code==422
    rejected=admit(h,accepted.json());assert rejected.status_code in {409,422},rejected.text
    assert totals(h)['intents']==totals(h)['jobs']==totals(h)['holds']==0 and not h.calls['engine']


@pytest.mark.parametrize('tamper',['stage','profile','request','context'])
def test_private_full_request_tokenizer_response_cannot_change_phase_or_identity(studio,tamper):
    h=studio
    def transform(value):
        if tamper=='stage':value['stage']=FINAL
        elif tamper=='profile':value['tool_profile']['tool_schema_sha256']='0'*64
        elif tamper=='request':value['request_sha256']='0'*64
        else:value['max_model_len']+=1
    h.transform=transform
    assert quote(h).status_code==422 and totals(h)['holds']==0 and not h.calls['engine']


@pytest.mark.parametrize('initial,final,success',[(3500,4500,True),(3500,4501,False),(1000,6000,True),(1000,7001,False)])
def test_second_phase_borrows_unused_initial_input_but_never_exceeds_shared_8000(studio,initial,final,success):
    h=studio;h.overrides={CALL:initial,FINAL:final}
    admitted=create(h);done=execute(h,admitted['id'])
    if success:
        assert done['state']=='completed' and done['result']['usage']['input_tokens']==initial+final
        assert len(h.calls['engine'])==2
    else:
        no_output(h,admitted['id']);assert len(h.calls['engine'])==1
    assert totals(h)['settlements']==1 and totals(h)['holds']==0


@pytest.mark.parametrize('selected',[512,2000])
def test_selected_output_is_split_into_256_and_selected_minus_256(studio,selected):
    h=studio;h.output_usage={CALL:256,FINAL:selected-256}
    admitted=create(h,parameters={'tool_preset':PRESET,'max_output_tokens':selected})
    done=execute(h,admitted['id']);assert done['state']=='completed'
    assert [body['max_tokens'] for body in h.calls['engine']]==[256,selected-256]
    assert done['result']['usage']['output_tokens']==selected


@pytest.mark.parametrize('mode,phase',[('invalid_args',CALL),('unknown_tool',CALL),('invalid_final',FINAL),('truncated',CALL),('truncated',FINAL)])
def test_invalid_tool_or_final_model_output_never_becomes_a_partial_result(studio,mode,phase):
    h=studio;h.mode[phase]=mode
    admitted=create(h);execute(h,admitted['id']);no_output(h,admitted['id'])
    assert totals(h)['intents']==totals(h)['settlements']==1
    assert len(h.calls['engine'])==(1 if phase==CALL else 2)


def test_division_by_zero_is_not_checkpointed_as_a_valid_receipt_or_sent_to_final(studio):
    h=studio;h.arguments={'operation':'divide','left':7,'right':0}
    admitted=create(h);execute(h,admitted['id']);no_output(h,admitted['id'])
    rows=stages(h,admitted['id']);assert len(rows)==1 and rows[0]['stage_id']==CALL and rows[0]['state']=='dispatching'
    assert rows[0]['result_ciphertext'] is None and len(h.calls['engine'])==1


@pytest.mark.parametrize('endpoint',['cancel','stop'])
@pytest.mark.parametrize('phase',[CALL,FINAL])
def test_cancel_or_stop_during_either_phase_discards_every_model_fragment(studio,endpoint,phase):
    h=studio;h.release[phase].clear();admitted=create(h);thread=start(h,admitted['id'],phase)
    pending=read(h,admitted['id']);assert pending['result'] is None and not pending.get('output_text')
    assert not any(row['type'] in {'token','result'} for row in events(h,admitted['id']))
    response=h.client.post('/v1/jobs/'+admitted['id']+'/'+endpoint);assert response.status_code==200,response.text
    h.release[phase].set();thread.join(timeout=8);assert not thread.is_alive()
    no_output(h,admitted['id'],'cancelled')
    assert totals(h)['settlements']==1 and totals(h)['holds']==0


@pytest.mark.parametrize('loss',['profile','role','quarantine'])
def test_authority_loss_after_committed_call_prevents_final_dispatch_and_refunds(studio,loss):
    h=studio
    def change(job,stage,*args):
        if stage!=CALL:return
        if loss=='profile':h.cfg['fixed_tool_profiles'].clear()
        else:
            with h.db.transaction() as conn:
                if loss=='role':conn.execute("UPDATE memberships SET role='viewer' WHERE workspace_id='calculator_alpha' AND user_id='calculator_owner'")
                else:conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('capability',%s,true,true,'fixture-quarantine','calculator_owner')",(h.capability,))
    h.after_checkpoint=change
    admitted=create(h);execute(h,admitted['id']);no_output(h,admitted['id'],suspended=loss=='quarantine')
    assert len(h.calls['engine'])==1 and len(stages(h,admitted['id']))==1
    assert totals(h)['settlements']==1


def test_completed_call_checkpoint_replays_after_lease_loss_without_a_second_call(studio):
    from services.api import worker
    h=studio;fired=[]
    def crash(job,stage,*args):
        if stage==CALL and not fired:fired.append(True);raise worker.LeaseLost('Independent crash after committed call checkpoint')
    h.after_checkpoint=crash
    admitted=create(h);execute(h,admitted['id'])
    assert read(h,admitted['id'])['state']=='processing' and len(h.calls['engine'])==1
    with h.db.transaction() as conn:before=conn.execute('SELECT created_at,request_hash FROM inference_attempts WHERE job_id=%s',(admitted['id'],)).fetchone()
    expire_lease(h,admitted['id']);done=execute(h,admitted['id'])
    assert done['state']=='completed' and done['result']['tool_result']==receipt(ARGUMENTS,native_profile(h.cfg))
    with h.db.transaction() as conn:after=conn.execute('SELECT created_at,request_hash FROM inference_attempts WHERE job_id=%s',(admitted['id'],)).fetchone()
    assert after==before and len(set(h.calls['deadlines']))==1
    assert [stage_for(body) for body in h.calls['engine']]==[CALL,FINAL]
    assert totals(h)=={'jobs':1,'intents':1,'stages':2,'holds':0,'settlements':1}


@pytest.mark.parametrize('phase',[CALL,FINAL])
def test_unknown_dispatched_phase_is_never_reinferred_after_reclaim(studio,phase):
    h=studio;h.release[phase].clear();admitted=create(h);thread=start(h,admitted['id'],phase)
    count=len(h.calls['engine']);expire_lease(h,admitted['id']);execute(h,admitted['id'])
    h.release[phase].set();thread.join(timeout=8);assert not thread.is_alive()
    no_output(h,admitted['id'])
    assert len(h.calls['engine'])==count and totals(h)['settlements']==totals(h)['intents']==1


def test_global_intent_deadline_uses_database_time_after_a_real_job_lock_wait(studio,monkeypatch):
    from services.api import calculator_checkpoints as cp
    h=studio;admitted=create(h);claimed=claim(h,admitted['id']);original=cp.transaction;entered=threading.Event();pid={}
    @contextmanager
    def observed():
        with original() as conn:pid['value']=conn.info.backend_pid;entered.set();yield conn
    monkeypatch.setattr(cp,'transaction',observed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with h.db.transaction() as blocker:
            blocker.execute('SELECT id FROM jobs WHERE id=%s FOR UPDATE',(admitted['id'],))
            future=pool.submit(cp.open_session,claimed);assert entered.wait(3);end=time.monotonic()+5
            while not blocker.execute('SELECT cardinality(pg_blocking_pids(%s)) n',(pid['value'],)).fetchone()['n']:
                assert time.monotonic()<end;time.sleep(.01)
            released=blocker.execute('SELECT clock_timestamp() t').fetchone()['t']
        deadline,_intent,_result=future.result(timeout=5)
    with h.db.transaction() as conn:origin=conn.execute('SELECT created_at FROM inference_attempts WHERE job_id=%s',(admitted['id'],)).fetchone()['created_at']
    assert origin>=released and deadline-origin==timedelta(seconds=180)
    assert totals(h)['intents']==1 and totals(h)['stages']==0 and not h.calls['engine']


def test_checkpoint_values_are_encrypted_and_stage_context_cannot_be_swapped(studio):
    from services.api import crypto
    h=studio;admitted=create(h);done=execute(h,admitted['id']);assert done['state']=='completed'
    rows=stages(h,admitted['id']);assert {row['stage_id'] for row in rows}=={CALL,FINAL}
    for row in rows:
        encoded=packed(row['result_ciphertext']);assert ANSWER not in encoded and 'tool_result' not in encoded and 'arguments' not in encoded
        correct='calculator-stage:calculator_alpha:'+admitted['id']+':'+row['stage_id']
        decoded=crypto.open_json(row['result_ciphertext'],context=correct);assert isinstance(decoded,dict)
        for context in [correct.replace('calculator_alpha','calculator_beta'),correct.replace(admitted['id'],'different_job'),correct.replace(row['stage_id'],FINAL if row['stage_id']==CALL else CALL)]:
            with pytest.raises(ValueError):crypto.open_json(row['result_ciphertext'],context=context)


def test_actual_result_and_profile_validate_against_shared_wire_and_cannot_mix_json(studio):
    h=studio;admitted=create(h);done=execute(h,admitted['id']);assert done['state']=='completed'
    doc=json.loads((Path(__file__).resolve().parents[3]/'contracts/openapi.json').read_text())
    def check(name,value):jsonschema.Draft202012Validator({'$ref':'#/components/schemas/'+name,'components':doc['components']}).validate(value)
    check('Job',done);check('CalculatorToolProfile',done['tool_profile']);check('CalculatorToolResult',done['result']['tool_result'])
    damaged=deepcopy(done);damaged['output_profile']={}
    with pytest.raises(jsonschema.ValidationError):check('Job',damaged)
    for field in ['tool_name','tool_schema_sha256','preset_id']:
        damaged=deepcopy(done['result']['tool_result']);damaged[field]='unregistered'
        with pytest.raises(jsonschema.ValidationError):check('CalculatorToolResult',damaged)


def test_retention_erases_phase_ciphertexts_without_replaying_or_recharging(studio):
    from services.api import retention
    h=studio;admitted=create(h);done=execute(h,admitted['id']);assert done['state']=='completed'
    with h.db.transaction() as conn:conn.execute('UPDATE projects SET archived=true WHERE id=%s',(h.project,))
    retention.cleanup()
    assert all(row['state']=='completed' and row['result_ciphertext'] is None for row in stages(h,admitted['id']))
    public=h.client.get('/v1/jobs/'+admitted['id']);assert public.status_code==404 and public.json()['error']['code']=='not_found'
    assert ANSWER not in public.text
    with h.db.transaction() as conn:
        erased=conn.execute('SELECT result,output_text,payload FROM jobs WHERE id=%s',(admitted['id'],)).fetchone()
    assert erased['result'] is None and erased['output_text']=='' and erased['payload']['content_removed'] is True
    assert totals(h)['settlements']==1 and len(h.calls['engine'])==2


def wait_for_owned_lock(blocker,timeout=5):
    end=time.monotonic()+timeout
    while True:
        row=blocker.execute('SELECT pid FROM pg_locks WHERE NOT granted AND %s=ANY(pg_blocking_pids(pid)) LIMIT 1',(blocker.info.backend_pid,)).fetchone()
        if row:return row['pid']
        assert time.monotonic()<end,'Calculator never reached the owned blocking row'
        time.sleep(.01)


def test_membership_lock_wait_cannot_outlive_writer_authority_and_create_an_intent(studio,monkeypatch):
    from fastapi import HTTPException
    from services.api import calculator_checkpoints as cp,jobs
    h=studio;admitted=create(h);claimed=claim(h,admitted['id'])
    with h.db.transaction() as conn:
        writer=conn.execute("UPDATE operations_writer_fence SET lease_until=clock_timestamp()+interval '2 seconds' WHERE id=1 RETURNING active_cell,epoch,lease_until").fetchone()
    monkeypatch.setenv('TULSHE_WRITER_FENCE_REQUIRED','1');monkeypatch.setenv('TULSHE_WRITER_CELL',writer['active_cell']);monkeypatch.setenv('TULSHE_WRITER_EPOCH',str(writer['epoch']))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with h.db.transaction() as blocker:
            blocker.execute("SELECT user_id FROM memberships WHERE workspace_id='calculator_alpha' AND user_id='calculator_owner' FOR UPDATE")
            future=pool.submit(cp.open_session,claimed);wait_for_owned_lock(blocker)
            while blocker.execute('SELECT clock_timestamp()<%s valid',(writer['lease_until'],)).fetchone()['valid']:time.sleep(.02)
        try:outcome=future.result(timeout=5)
        except Exception as exc:outcome=exc
    before=totals(h)
    # Restore only this disposable writer and prove financial cleanup remains possible.
    with h.db.transaction() as conn:
        conn.execute("UPDATE operations_writer_fence SET lease_until=clock_timestamp()+interval '1 minute' WHERE id=1")
        jobs.terminal(conn,'calculator_alpha',admitted['id'],'failed')
    assert isinstance(outcome,HTTPException) and outcome.status_code==503
    assert before['intents']==before['stages']==0 and not h.calls['engine']
    assert read(h,admitted['id'])['released_credits']==20 and totals(h)['settlements']==1


def test_stage_row_wait_crossing_persisted_deadline_cannot_create_or_dispatch_final(studio):
    from services.api import calculator_checkpoints as cp
    h=studio;committed=threading.Event();release=threading.Event()
    def pause(job,stage,*args):
        if stage==CALL:committed.set();assert release.wait(8)
    h.after_checkpoint=pause;admitted=create(h);thread=start(h,admitted['id'])
    assert committed.wait(5)
    with h.db.transaction() as conn:
        origin=conn.execute("SELECT clock_timestamp()-interval '178 seconds' origin").fetchone()['origin']
        conn.execute('UPDATE inference_attempts SET created_at=%s,request_hash=%s WHERE job_id=%s',
            (origin,cp._workflow_hash(h.job['payload'],origin),admitted['id']))
    try:
        with h.db.transaction() as blocker:
            blocker.execute('SELECT stage_id FROM research_stages WHERE job_id=%s AND stage_id=%s FOR UPDATE',(admitted['id'],CALL))
            release.set();wait_for_owned_lock(blocker)
            deadline=origin+timedelta(seconds=180)
            while blocker.execute('SELECT clock_timestamp()<%s valid',(deadline,)).fetchone()['valid']:time.sleep(.02)
    finally:release.set()
    thread.join(timeout=8);assert not thread.is_alive()
    no_output(h,admitted['id'])
    assert len(h.calls['engine'])==1
    rows=stages(h,admitted['id']);assert len(rows)==1 and rows[0]['stage_id']==CALL and rows[0]['state']=='completed'
    assert totals(h)['settlements']==1 and totals(h)['holds']==0


@pytest.mark.parametrize('recovery',['completed_replay','expired_deadline','user_cancel'])
def test_held_credit_lot_wait_cannot_publish_or_charge_after_worker_lease_expires(studio,recovery):
    from services.api import worker
    h=studio;admitted=create(h);claimed=claim(h,admitted['id'])
    with h.db.transaction() as conn:
        lot=conn.execute('SELECT lot_id FROM reservations WHERE job_id=%s ORDER BY lot_id LIMIT 1',(admitted['id'],)).fetchone()['lot_id']
        expires=conn.execute("UPDATE outbox SET lease_until=clock_timestamp()+interval '4 seconds' WHERE job_id=%s RETURNING lease_until",(admitted['id'],)).fetchone()['lease_until']
    thread=threading.Thread(target=worker.execute,args=(claimed,),daemon=True);h.threads.append(thread)
    with h.db.transaction() as blocker:
        blocker.execute('SELECT id FROM credit_lots WHERE id=%s FOR UPDATE',(lot,))
        thread.start();wait_for_owned_lock(blocker)
        while blocker.execute('SELECT clock_timestamp()<%s valid',(expires,)).fetchone()['valid']:time.sleep(.02)
    thread.join(timeout=8);assert not thread.is_alive()
    current=read(h,admitted['id'])
    assert current['state']!='completed' and current['charged_credits']==0
    assert current['result'] is None and not current.get('output_text')
    assert not any(row['type'] in {'token','result'} for row in events(h,admitted['id']))
    assert current['charge_state']=='reserved' and totals(h)['settlements']==0
    assert len(stages(h,admitted['id']))==2 and all(row['state']=='completed' for row in stages(h,admitted['id']))
    # Losing the old execution lease must leave valid completed proof available
    # to a fresh owner. The original deadline remains the decision boundary.
    if recovery=='user_cancel':
        cancelled=h.client.post('/v1/jobs/'+admitted['id']+'/cancel');assert cancelled.status_code==200,cancelled.text
        final=read(h,admitted['id'])
    else:
        if recovery=='expired_deadline':
            from services.api import calculator_checkpoints as cp
            # Explicit fixture aging of the persisted origin; no deadline is
            # shortened in production and the replacement cannot renew it.
            with h.db.transaction() as conn:
                origin=conn.execute("SELECT clock_timestamp()-interval '181 seconds' origin").fetchone()['origin']
                conn.execute('UPDATE inference_attempts SET created_at=%s,request_hash=%s WHERE job_id=%s',
                    (origin,cp._workflow_hash(claimed['payload'],origin),admitted['id']))
        final=execute(h,admitted['id'])
    if recovery=='completed_replay':
        assert final['state']=='completed' and final['charged_credits']==20 and final['released_credits']==0
        assert final['result']['tool_result']==receipt(ARGUMENTS,native_profile(h.cfg))
        assert sum(row['type']=='result' for row in events(h,admitted['id']))==1
    else:
        assert final['released_credits']==20 and final['charged_credits']==0
        assert final['result'] is None and not final.get('output_text')
        assert not any(row['type'] in {'token','result'} for row in events(h,admitted['id']))
    assert totals(h)=={'jobs':1,'intents':1,'stages':2,'holds':0,'settlements':1}
    assert len(h.calls['engine'])==2


def test_invalid_final_refund_wait_cannot_settle_after_old_worker_lease_expires(studio):
    from services.api import worker
    h=studio;h.mode[FINAL]='invalid_final';admitted=create(h);claimed=claim(h,admitted['id'])
    with h.db.transaction() as conn:
        lot=conn.execute('SELECT lot_id FROM reservations WHERE job_id=%s ORDER BY lot_id LIMIT 1',(admitted['id'],)).fetchone()['lot_id']
        expires=conn.execute("UPDATE outbox SET lease_until=clock_timestamp()+interval '4 seconds' WHERE job_id=%s RETURNING lease_until",(admitted['id'],)).fetchone()['lease_until']
    thread=threading.Thread(target=worker.execute,args=(claimed,),daemon=True);h.threads.append(thread)
    with h.db.transaction() as blocker:
        blocker.execute('SELECT id FROM credit_lots WHERE id=%s FOR UPDATE',(lot,))
        thread.start();wait_for_owned_lock(blocker)
        while blocker.execute('SELECT clock_timestamp()<%s valid',(expires,)).fetchone()['valid']:time.sleep(.02)
    thread.join(timeout=8);assert not thread.is_alive()
    current=read(h,admitted['id'])
    assert current['state']=='processing' and current['charge_state']=='reserved'
    assert current['charged_credits']==current['released_credits']==totals(h)['settlements']==0
    assert current['result'] is None and not current.get('output_text')
    assert not any(row['type'] in {'token','result'} for row in events(h,admitted['id']))
    rows={row['stage_id']:row for row in stages(h,admitted['id'])}
    assert rows[CALL]['state']=='completed' and rows[FINAL]['state']=='dispatching'
    execute(h,admitted['id']);no_output(h,admitted['id'])
    assert totals(h)=={'jobs':1,'intents':1,'stages':2,'holds':0,'settlements':1}
    assert len(h.calls['engine'])==2


@pytest.mark.parametrize('resolution',['allow','withdraw','deadline','cancel','deny'])
def test_real_staff_safety_resolution_reuses_proof_and_rechecks_calculator_authority(studio,monkeypatch,resolution):
    from services.api import safety,worker,calculator_checkpoints as cp
    h=studio
    monkeypatch.setattr(safety,'scan',lambda *args,phase,**kwargs:safety.Decision(
        'allow' if phase=='input' else 'review','allowed' if phase=='input' else 'manual_review',
        'independent-calculator-policy-fixture','independent-scanner-fixture',True))
    monkeypatch.setattr(safety,'_RESOLVE',worker.resolve_quarantined)
    admitted=create(h);held=execute(h,admitted['id'])
    assert held['state']=='validating' and held['charge_state']=='reserved'
    assert held['charged_credits']==held['released_credits']==0 and held['result'] is None and not held.get('output_text')
    assert not any(row['type'] in {'token','result'} for row in events(h,admitted['id']))
    assert len(h.calls['engine'])==2 and all(row['state']=='completed' for row in stages(h,admitted['id']))
    case=held['error']['details']['case_id']
    with h.db.transaction() as conn:
        encrypted=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert encrypted and ANSWER not in packed(encrypted['result_ciphertext']) and 'tool_result' not in packed(encrypted['result_ciphertext'])
        conn.execute("UPDATE users SET is_staff=true WHERE id='calculator_owner'")
    token=h.tmp/'operations-token';token.write_text('independent-private-operations-token-fixture-32');token.chmod(0o600)
    monkeypatch.setenv('TULSHE_OPERATIONS_TOKEN_FILE',str(token));h.client.headers['X-Operations-Token']=token.read_text()
    assert h.client.post('/v1/auth/step-up').status_code==200
    if resolution=='withdraw':h.cfg['fixed_tool_profiles']={}
    elif resolution=='deadline':
        # Explicit fixture aging; staff review cannot create a new deadline.
        with h.db.transaction() as conn:
            origin=conn.execute("SELECT clock_timestamp()-interval '181 seconds' origin").fetchone()['origin']
            conn.execute('UPDATE inference_attempts SET created_at=%s,request_hash=%s WHERE job_id=%s',
                (origin,cp._workflow_hash(h.job['payload'],origin),admitted['id']))
    elif resolution=='cancel':assert h.client.post('/v1/jobs/'+admitted['id']+'/cancel').status_code==200
    body={'decision':'block' if resolution=='deny' else 'allow',
        'reason':'Independent synthetic review of the exact held calculator result.',
        'evidence_id':'independent-calculator-safety-fixture'}
    reviewed=h.client.post('/internal/operations/safety/'+case+'/resolve',json=body)
    assert reviewed.status_code==200,reviewed.text
    assert h.client.post('/internal/operations/safety/'+case+'/resolve',json=body).status_code==200
    done=read(h,admitted['id'])
    if resolution=='allow':
        assert done['state']=='completed' and done['charged_credits']==20 and done['released_credits']==0
        assert done['result']['tool_result']==receipt(ARGUMENTS,native_profile(h.cfg)) and done['output_text']==ANSWER
        assert sum(row['type']=='result' for row in events(h,admitted['id']))==1
    else:no_output(h,admitted['id'],'cancelled' if resolution=='cancel' else 'failed')
    assert len(h.calls['engine'])==2 and totals(h)=={'jobs':1,'intents':1,'stages':2,'holds':0,'settlements':1}
    with h.db.transaction() as conn:assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(admitted['id'],)).fetchone()
