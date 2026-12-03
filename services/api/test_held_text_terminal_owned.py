"""Owned-DSN held text terminal cleanup; synthetic JSON fixture, never native quality.

The explicit disposable guard precedes all application imports. Parent/root alone
merges this file and runs it against its owned PostgreSQL service.
"""
import hashlib,os
import pytest
from psycopg.conninfo import conninfo_to_dict

_candidate_dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL') or os.getenv('DATABASE_URL')
if not _candidate_dsn:pytest.skip('Explicit disposable PostgreSQL required',allow_module_level=True)
if any(os.getenv(k)for k in('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE')):
    raise RuntimeError('Alternate libpq routing is forbidden in held-text tests')
_ALLOWED_DSN_KEYS={'host','port','dbname','user','password','connect_timeout','application_name','sslmode'}
_info=conninfo_to_dict(_candidate_dsn)
if set(_info)-_ALLOWED_DSN_KEYS or not(_info.get('host')in('127.0.0.1','localhost')and _info.get('port')not in(None,'55432')and _info.get('dbname')==_info.get('user')=='cpu_qa'):
    raise RuntimeError('Held-text tests must not connect to main/default PostgreSQL')
from . import config
_actual=conninfo_to_dict(config.DATABASE_URL)
if set(_actual)-_ALLOWED_DSN_KEYS or any(_actual.get(k)!=_info.get(k)for k in('host','port','dbname','user')):
    raise RuntimeError('Application DSN differs from explicit owned PostgreSQL')

from . import jobs,safety,worker
from .db import transaction,uid
from .test_publication_safety import actor,queued_fixture
from .test_safety_recovery import recovery
from services.workers import text_registry

@pytest.mark.parametrize('action',['cancel','stop'])
def test_held_json_terminal_refunds_once_erases_original_and_cancels_only_pending_output(recovery,action):
    e=recovery;job,old,_cipher,_original=e['prepare']()
    # Distinct history decisions exercise phase/status scope without assets.
    preserved={};pending=[]
    with transaction()as conn:
        for phase,status in(('input','review'),('output','block'),('output','review')):
            decision=safety.Decision(status,'safety_block'if status=='block'else'manual_review',old['policy_version'],old['scanner_release'],True)
            recorded=safety.record(conn,decision,workspace_id=e['workspace'],phase=phase,
                subject_digest=hashlib.sha256((phase+status+uid('subject')).encode()).hexdigest(),job_id=job['id'])
            if (phase,status)==('output','review'):
                conn.execute("UPDATE safety_cases SET status='appealed' WHERE id=%s",(recorded.case_id,));pending.append(recorded.case_id)
            else:preserved[recorded.case_id]=status
    before_scans=len(e['state']['outputs'])
    response=e['client'].post('/v1/jobs/'+job['id']+'/'+action);assert response.status_code==200,response.text
    public=response.json();assert public['state']=='cancelled'and public['charge_state']=='released'
    assert public['charged_credits']==0 and public['released_credits']==20 and public['result']is None and public['output_text']==''
    assert e['client'].post('/v1/jobs/'+job['id']+'/'+action).json()==public
    assert e['recheck'](old['id']).status_code==409
    approved=e['client'].post('/internal/operations/safety/'+old['id']+'/resolve',json={
        'decision':'allow','reason':'A cancelled private original cannot be published later.','evidence_id':'synthetic-held-terminal'})
    assert approved.status_code==410 and approved.json()['error']['code']=='safety_case_expired'
    assert len(e['state']['outputs'])==before_scans and e['state']['generations']==1
    with transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['n']==0
        statuses={x['id']:x['status']for x in conn.execute('SELECT id,status FROM safety_cases WHERE job_id=%s',(job['id'],))}
        assert statuses[old['id']]=='cancelled'and all(statuses[x]=='cancelled'for x in pending)
        assert all(statuses[x]==status for x,status in preserved.items())
        assert conn.execute('SELECT count(*)n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*)n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert not conn.execute("SELECT 1 FROM job_events WHERE job_id=%s AND type IN('token','result')",(job['id'],)).fetchone()
        assert conn.execute("SELECT count(*)n FROM job_events WHERE job_id=%s AND type='terminal'",(job['id'],)).fetchone()['n']==1
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL',(job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s AND released_at IS NULL',(job['id'],)).fetchone()
        assert conn.execute('SELECT coalesce(sum(held),0)n FROM credit_lots WHERE workspace_id=%s',(e['workspace'],)).fetchone()['n']==0


def test_stop_keeps_genuine_already_public_partial_bytes_and_accepted_charge_terms(actor,monkeypatch):
    client,login,workspace=actor
    for feature in('TEXT','SGLANG_TEXT','SGLANG_TEXT_64K_BF16','RESEARCH','RESEARCH_MODEL','CALCULATOR','CALCULATOR_FIXTURE','FIXED_JSON_FIXTURE'):
        monkeypatch.setenv('TULSHE_'+feature+'_ENABLED','0')
    monkeypatch.setattr(text_registry,'status',lambda:{})
    monkeypatch.setattr(text_registry,'dedicated_capabilities',lambda *_a:[])
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','allowed','synthetic-policy-v1','synthetic-scanner-v1',True))
    job=queued_fixture(client,login,workspace)
    text='Already published synthetic plain stream: these exact original bytes and their accepted partial-charge terms survive Stop.'
    assert worker._token(job['id'],text,job)is True
    before=client.get('/v1/jobs/'+job['id']).json();assert before['output_text']==text and before['state']=='processing'
    with transaction()as conn:
        accepted=conn.execute('SELECT payload FROM jobs WHERE id=%s',(job['id'],)).fetchone()['payload']
        assert not conn.execute('SELECT 1 FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()
    response=client.post('/v1/jobs/'+job['id']+'/stop');assert response.status_code==200,response.text
    public=response.json();charged=max(1,min(before['max_credits'],len(text)*before['max_credits']//400))
    assert public['state']=='partial'and public['charge_state']=='settled'
    assert public['output_text']==public['result']['text']==text
    assert public['charged_credits']==charged and public['released_credits']==before['max_credits']-charged
    assert client.post('/v1/jobs/'+job['id']+'/stop').json()==public
    with transaction()as conn:
        assert conn.execute('SELECT payload FROM jobs WHERE id=%s',(job['id'],)).fetchone()['payload']==accepted
        assert conn.execute('SELECT count(*)n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1
        assert ''.join(x['data']['text']for x in conn.execute("SELECT data FROM job_events WHERE job_id=%s AND type='token' ORDER BY sequence",(job['id'],)))==text
        assert conn.execute("SELECT count(*)n FROM job_events WHERE job_id=%s AND type='terminal'",(job['id'],)).fetchone()['n']==1
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL',(job['id'],)).fetchone()
        assert not conn.execute('SELECT 1 FROM job_capacity WHERE job_id=%s AND released_at IS NULL',(job['id'],)).fetchone()
