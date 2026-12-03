"""Owned-PG recovery mechanics; synthetic scanner/JSON fixture, never native quality."""
from copy import deepcopy
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import hashlib,time
import pytest
import os
from copy import deepcopy
from types import SimpleNamespace
import pytest
from psycopg.conninfo import conninfo_to_dict

_candidate_dsn=os.getenv('TULSHE_VERIFY_DATABASE_URL') or os.getenv('DATABASE_URL')
if not _candidate_dsn:pytest.skip('Explicit disposable PostgreSQL required',allow_module_level=True)
if any(os.getenv(k)for k in ('PGHOSTADDR','PGOPTIONS','PGSERVICE','PGSERVICEFILE')):
    raise RuntimeError('Alternate libpq routing is forbidden in owned cache tests')
_ALLOWED_DSN_KEYS={'host','port','dbname','user','password','connect_timeout','application_name','sslmode'}
_info=conninfo_to_dict(_candidate_dsn)
if set(_info)-_ALLOWED_DSN_KEYS or not(_info.get('host')in('127.0.0.1','localhost')and _info.get('port')not in(None,'55432')and _info.get('dbname')==_info.get('user')=='cpu_qa'):
    raise RuntimeError('Owned cache tests must not connect to the main/default database')


from . import config
_actual=conninfo_to_dict(config.DATABASE_URL)
if set(_actual)-_ALLOWED_DSN_KEYS or any(_actual.get(k)!=_info.get(k)for k in('host','port','dbname','user')):
    raise RuntimeError('Imported application DSN must match the explicit owned database')

from . import config,crypto,identity,billing,jobs,safety,worker,fixed_json
from .db import transaction,uid,jsonb,now
from .test_publication_safety import actor
from services.workers import text_registry,fixed_json as json_protocol

@pytest.fixture
def recovery(actor,monkeypatch):
    client,login,workspace=actor
    monkeypatch.setattr(config,'PROFILE','cpu-dev')
    monkeypatch.setenv('TULSHE_FIXED_JSON_FIXTURE_ENABLED','1')
    monkeypatch.setenv('TULSHE_SAFETY_MODE','required')
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-recovery-scanner-v1')
    monkeypatch.setattr(text_registry,'status',lambda:{})
    state={'status':'review','reason':'scanner_unavailable','qualified':False,'generations':0,'outputs':[]}
    def scan(subject_digest,*,workspace_id,phase,text=None,**_kwargs):
        import os
        policy=os.environ['TULSHE_SAFETY_POLICY_VERSION'];scanner=os.environ['TULSHE_SAFETY_SCANNER_RELEASE']
        if phase=='input':return safety.Decision('allow','allowed',policy,scanner,True)
        state['outputs'].append({'subject_digest':subject_digest,'workspace_id':workspace_id,'text':text,'policy':policy,'scanner':scanner})
        return safety.Decision(state['status'],state['reason'],policy,scanner,state['qualified'])
    monkeypatch.setattr(safety,'scan',scan)
    original=fixed_json.fixture_result
    def generate(accepted):
        state['generations']+=1
        return original(accepted)
    monkeypatch.setattr(fixed_json,'fixture_result',generate)
    project=client.post('/v1/projects',json={'name':'Required safety recovery mechanics'}).json()
    def prepare(reason='scanner_unavailable'):
        state.update(status='review',reason=reason,qualified=reason=='manual_review')
        quoted=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-standard',
            'input':{'prompt':'Return one original short answer.'},'parameters':{'output_preset':'answer-json-v1','max_output_tokens':512}})
        assert quoted.status_code==201,quoted.text
        admitted=client.post('/v1/jobs',json={'quote_id':quoted.json()['id']},headers={'Idempotency-Key':uid('recovery')})
        assert admitted.status_code==202,admitted.text
        job=admitted.json();claimed=worker.claim(job_id=job['id']);assert claimed is not None
        worker.execute(claimed)
        held=client.get('/v1/jobs/'+job['id']).json()
        assert held['state']=='validating' and held['charge_state']=='reserved' and not held['output_text'] and held['result']is None
        ident=held['error']['details']['case_id']
        with transaction()as conn:
            case=dict(conn.execute('SELECT * FROM safety_cases WHERE id=%s',(ident,)).fetchone())
            retained=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['result_ciphertext']
            result=crypto.open_json(retained,context='quarantined-job:'+workspace+':'+job['id'])
        return job,case,retained,result
    def ready():state.update(status='allow',reason='allowed',qualified=True)
    def recheck(ident):return client.post('/v1/safety/cases/'+ident+'/recheck',json={},headers={'X-Operations-Token':''})
    return {'client':client,'login':login,'workspace':workspace,'state':state,'prepare':prepare,'ready':ready,'recheck':recheck,'monkeypatch':monkeypatch}

def assert_retained(env,job,*,case_id=None):
    value=env['client'].get('/v1/jobs/'+job['id']).json()
    assert value['state']=='validating' and not value['output_text'] and value['result']is None and value['charge_state']=='reserved'
    if case_id:assert value['error']['details']['case_id']==case_id
    with transaction()as conn:
        assert conn.execute('SELECT count(*) AS n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute("SELECT count(*) AS n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']==0
        assert conn.execute("SELECT count(*) AS n FROM job_events WHERE job_id=%s AND type IN ('token','result')",(job['id'],)).fetchone()['n']==0
    assert env['state']['generations']==1

def assert_published(env,job,original):
    public=env['client'].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='completed' and public['charged_credits']==20 and public['released_credits']==0
    assert public['output_text']==original['text']==public['result']['text']
    assert public['result']['structured_output']==original['structured_output']
    with transaction()as conn:
        assert conn.execute('SELECT count(*) AS n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) AS n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) AS n FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['n']==0
        assert conn.execute('SELECT sum(held) AS n FROM credit_lots WHERE workspace_id=%s',(env['workspace'],)).fetchone()['n']==0
    assert env['state']['generations']==1

@pytest.mark.parametrize('reason',['scanner_unavailable','unqualified_scanner'])
def test_owner_rechecks_original_bytes_and_once_settles_without_operator_or_generation(recovery,reason):
    e=recovery;job,old,_cipher,original=e['prepare'](reason)
    with transaction()as conn:conn.execute('UPDATE users SET is_staff=false WHERE id=%s',(e['login']['user']['id'],))
    assert e['client'].get('/v1/safety/cases/'+old['id']).json()['recheckable']is True
    e['ready']();response=e['recheck'](old['id']);assert response.status_code==200,response.text
    fresh=response.json();assert fresh['id']!=old['id'] and fresh['status']=='allow' and fresh['recheckable']is False
    assert fresh['rechecked']is True and fresh['original_case_id']==old['id']
    with transaction()as conn:
        previous=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(old['id'],)).fetchone()
        current=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(fresh['id'],)).fetchone()
        assert previous['status']=='cancelled' and previous['policy_version']==old['policy_version'] and previous['scanner_release']==old['scanner_release']
        assert previous['expires_at']==old['expires_at']==current['expires_at']
    assert [v['subject_digest']for v in e['state']['outputs']]==[old['subject_digest']]*2
    assert [v['text']for v in e['state']['outputs']]==[original['text']]*2
    assert_published(e,job,original)

@pytest.mark.parametrize('change',['policy','scanner','both'])
def test_old_output_approval_rejected_until_fresh_current_scan(recovery,change):
    e=recovery;job,old,_cipher,original=e['prepare']()
    if change in{'policy','both'}:e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
    if change in{'scanner','both'}:e['monkeypatch'].setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-recovery-scanner-v2')
    body={'decision':'allow','reason':'Synthetic old case must not bypass a policy rotation.','evidence_id':'synthetic-stale-case'}
    response=e['client'].post('/internal/operations/safety/'+old['id']+'/resolve',json=body)
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='safety_policy_changed'
    assert_retained(e,job,case_id=old['id']);e['ready']();response=e['recheck'](old['id']);assert response.status_code==200,response.text
    fresh=response.json()
    with transaction()as conn:
        row=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(fresh['id'],)).fetchone()
        assert row['subject_digest']==old['subject_digest'] and row['expires_at']==old['expires_at']
        assert (row['policy_version'],row['scanner_release'])!=(old['policy_version'],old['scanner_release'])
    assert_published(e,job,original)

def test_failed_recheck_keeps_hold_and_original_ciphertext(recovery):
    e=recovery;job,old,cipher,_original=e['prepare']();response=e['recheck'](old['id']);assert response.status_code==200,response.text
    fresh=response.json();assert fresh['id']!=old['id'] and fresh['status']=='review' and fresh['recheckable']is True
    assert_retained(e,job,case_id=fresh['id'])
    with transaction()as conn:
        assert conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['result_ciphertext']==cipher
        assert conn.execute('SELECT expires_at FROM safety_cases WHERE id=%s',(fresh['id'],)).fetchone()['expires_at']==old['expires_at']


def test_changed_policy_manual_review_stays_manual_even_when_scanner_allows(recovery):
    e=recovery;job,old,_cipher,original=e['prepare']('manual_review');e['ready']()
    response=e['recheck'](old['id']);assert response.status_code==409 and len(e['state']['outputs'])==1
    e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
    response=e['recheck'](old['id']);assert response.status_code==200,response.text
    fresh=response.json();assert fresh['status']=='review' and fresh['recheckable']is False
    assert_retained(e,job,case_id=fresh['id'])
    with transaction()as conn:assert conn.execute('SELECT reason_code FROM safety_cases WHERE id=%s',(fresh['id'],)).fetchone()['reason_code']=='manual_review'
    response=e['client'].post('/internal/operations/safety/'+fresh['id']+'/resolve',json={
        'decision':'allow','reason':'Synthetic explicit human decision under the new current policy.','evidence_id':'synthetic-current-review'})
    assert response.status_code==200,response.text
    assert_published(e,job,original)

@pytest.mark.parametrize('denial',['scanner','operator'])
def test_blocked_or_denied_case_cannot_auto_reopen(recovery,denial):
    e=recovery;job,old,_cipher,_original=e['prepare']()
    if denial=='scanner':
        e['state'].update(status='block',reason='safety_block',qualified=True)
        response=e['recheck'](old['id']);assert response.status_code==200,response.text
        case_id=response.json()['id']
    else:
        response=e['client'].post('/internal/operations/safety/'+old['id']+'/resolve',json={
            'decision':'block','reason':'Synthetic explicit denied review cannot auto reopen.','evidence_id':'synthetic-denial'})
        assert response.status_code==200,response.text
        case_id=old['id']
    count=len(e['state']['outputs']);e['ready']();response=e['recheck'](case_id)
    assert response.status_code==409 and len(e['state']['outputs'])==count
    public=e['client'].get('/v1/jobs/'+job['id']).json();assert public['state']=='failed' and public['charged_credits']==0 and public['released_credits']==20
    assert e['state']['generations']==1

@pytest.mark.parametrize('actor_kind',['foreign','viewer','cookie_without_csrf'])
def test_recheck_needs_current_workspace_writer_and_cookie_csrf(recovery,actor_kind):
    e=recovery;job,old,_cipher,_original=e['prepare']();e['ready']();before=len(e['state']['outputs'])
    if actor_kind=='cookie_without_csrf':
        response=e['client'].post('/v1/safety/cases/'+old['id']+'/recheck',json={},headers={
            'Authorization':'','X-CSRF-Token':'','X-Operations-Token':'','Origin':'http://localhost:5173'})
        assert response.status_code==403,response.text
    else:
        with transaction()as conn:
            user=uid('safety_other');workspace=e['workspace']
            conn.execute("INSERT INTO users(id,email,name) VALUES(%s,%s,'Synthetic safety scope')",(user,user+'@example.test'))
            if actor_kind=='foreign':
                workspace=uid('safety_foreign');conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'Synthetic safety foreign','creator')",(workspace,))
            conn.execute('INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s)',(workspace,user,'viewer'if actor_kind=='viewer'else'owner'))
            session=identity.create_session(conn,user)
        response=e['client'].post('/v1/safety/cases/'+old['id']+'/recheck',json={},headers={
            'Authorization':'Bearer '+session['token'],'X-Workspace-ID':workspace,'X-Operations-Token':''})
        assert response.status_code==(404 if actor_kind=='foreign'else 403),response.text
    assert len(e['state']['outputs'])==before
    assert_retained(e,job,case_id=old['id'])

def test_retained_output_digest_cannot_be_rewritten_before_recheck(recovery):
    e=recovery;job,old,_cipher,original=e['prepare']();e['ready']();changed=deepcopy(original)
    changed['structured_output']['value']['answer']='Changed retained bytes must not be reviewed as the original.'
    changed['text']=json_protocol.canonical_text(changed['structured_output']['value'])
    with transaction()as conn:
        sealed=crypto.seal_json(changed,context='quarantined-job:'+e['workspace']+':'+job['id'])
        conn.execute('UPDATE quarantined_results SET result_ciphertext=%s WHERE job_id=%s',(jsonb(sealed),job['id']))
    count=len(e['state']['outputs']);response=e['recheck'](old['id'])
    assert response.status_code==409 and response.json()['error']['code']=='safety_subject_changed'
    assert len(e['state']['outputs'])==count
    assert_retained(e,job,case_id=old['id'])

@pytest.mark.parametrize('outcome',['cancelled','expired'])
def test_terminal_or_expired_cases_do_not_scan_or_reopen(recovery,outcome):
    e=recovery;job,old,_cipher,_original=e['prepare']();e['ready']()
    if outcome=='cancelled':
        assert e['client'].post('/v1/jobs/'+job['id']+'/cancel').status_code==200
    else:
        with transaction()as conn:conn.execute("UPDATE safety_cases SET expires_at=now()-interval '1 second' WHERE id=%s",(old['id'],))
    assert e['client'].get('/v1/safety/cases/'+old['id']).json()['recheckable']is False
    count=len(e['state']['outputs']);response=e['recheck'](old['id']);assert response.status_code==(409 if outcome=='cancelled'else 410)
    assert len(e['state']['outputs'])==count and e['state']['generations']==1


def test_policy_change_after_real_reserved_lot_wait_rolls_back_recheck_publication(recovery):
    e=recovery;job,old,_cipher,original=e['prepare']();e['ready']();entered=Event();pids=[];settle=billing.settle
    def waiting(conn,current,charged):
        if current['id']==job['id'] and charged>0:pids.append(conn.info.backend_pid);entered.set()
        return settle(conn,current,charged)
    e['monkeypatch'].setattr(billing,'settle',waiting)
    with ThreadPoolExecutor(max_workers=1)as pool:
        with transaction()as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id WHERE r.job_id=%s FOR UPDATE OF l',(job['id'],)).fetchall()
            future=pool.submit(e['recheck'],old['id']);assert entered.wait(3)
            until=time.monotonic()+3
            while time.monotonic()<until:
                if blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) AS blocked',(blocker.info.backend_pid,pids[0])).fetchone()['blocked']:break
                time.sleep(.01)
            else:raise AssertionError('The owned publication did not wait on the actual reserved credit lot')
            e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
        response=future.result(timeout=5)
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='safety_policy_changed'
    assert_retained(e,job,case_id=old['id'])
    with transaction()as conn:
        assert conn.execute('SELECT count(*) AS n FROM safety_cases WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT status FROM safety_cases WHERE id=%s',(old['id'],)).fetchone()['status']=='review'
    response=e['recheck'](old['id']);assert response.status_code==200,response.text
    assert_published(e,job,original)


def test_recheck_does_not_accept_client_policy_or_scanner_authority(recovery):
    e=recovery;job,old,_cipher,_original=e['prepare']();e['ready']();count=len(e['state']['outputs'])
    response=e['client'].post('/v1/safety/cases/'+old['id']+'/recheck',json={'policy_version':'client-controlled'},headers={'X-Operations-Token':''})
    assert response.status_code==422 and len(e['state']['outputs'])==count
    assert_retained(e,job,case_id=old['id'])
