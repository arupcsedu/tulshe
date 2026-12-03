"""Automatic publication races in explicit owned-PG; no native or moderation quality."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
import hashlib,time
import pytest
import httpx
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

from . import billing,crypto,fixed_json,jobs,safety,worker
from .db import transaction,uid,jsonb,now
# This module enforces the explicit loopback cpu_qa disposable DSN before fixtures.
from .test_safety_recovery import recovery,assert_retained,assert_published
from .test_publication_safety import actor

_REAL_SCAN=safety.scan

def queued(env,*,capability='text-standard',parameters=None):
    client=env['client'];project=client.post('/v1/projects',json={'name':'Automatic required safety race'}).json()
    response=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':capability,
        'input':{'prompt':'Return an original bounded answer.'},'parameters':parameters if parameters is not None else{
            'output_preset':'answer-json-v1','max_output_tokens':512}})
    assert response.status_code==201,response.text
    accepted=response.json();response=client.post('/v1/jobs',json={'quote_id':accepted['id']},headers={'Idempotency-Key':uid('auto_safety')})
    assert response.status_code==202,response.text
    job=response.json();claimed=worker.claim(job_id=job['id']);assert claimed is not None
    return job,claimed

def held_original(env,job):
    assert_retained(env,job)
    public=env['client'].get('/v1/jobs/'+job['id']).json();ident=public['error']['details']['case_id']
    assert public['error']['code']=='safety_review_required' and public['error']['details']['reason_code']=='unqualified_scanner'
    with transaction()as conn:
        case=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(ident,)).fetchone()
        assert case['qualified']is False and case['status']=='review'
        import os
        assert case['policy_version']==os.environ['TULSHE_SAFETY_POLICY_VERSION']
        assert case['scanner_release']==os.environ['TULSHE_SAFETY_SCANNER_RELEASE']
        assert conn.execute('SELECT count(*) AS n FROM safety_cases WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        retained=conn.execute('SELECT result_ciphertext FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()['result_ciphertext']
        result=crypto.open_json(retained,context='quarantined-job:'+env['workspace']+':'+job['id'])
    assert result['text']==env['state']['outputs'][0]['text']
    assert hashlib.sha256(result['text'].encode()).hexdigest()==case['subject_digest']
    assert len(env['state']['outputs'])==1 # Retention did not scan again or infer.
    return case,result

@pytest.mark.parametrize('change',['policy','scanner','both'])
def test_automatic_allow_rotating_during_scanner_response_is_retained_not_published(recovery,change):
    e=recovery;e['ready']();original_scan=safety.scan;changed=[]
    def race(*args,phase,**kwargs):
        decision=original_scan(*args,phase=phase,**kwargs)
        if phase=='output' and not changed:
            changed.append(True)
            if change in{'policy','both'}:e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
            if change in{'scanner','both'}:e['monkeypatch'].setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-recovery-scanner-v2')
        return decision
    e['monkeypatch'].setattr(safety,'scan',race)
    job,claimed=queued(e);worker.execute(claimed)
    case,result=held_original(e,job)
    response=e['recheck'](case['id']);assert response.status_code==200,response.text
    assert_published(e,job,result)

@pytest.mark.parametrize('change',['policy','scanner'])
def test_automatic_allow_rotating_after_real_credit_lot_wait_rolls_back_all_positive_writes(recovery,change):
    e=recovery;e['ready']();job,claimed=queued(e);settle=billing.settle;entered=Event();pids=[]
    def waiting(conn,current,charged):
        if current['id']==job['id'] and charged>0:pids.append(conn.info.backend_pid);entered.set()
        return settle(conn,current,charged)
    e['monkeypatch'].setattr(billing,'settle',waiting)
    with ThreadPoolExecutor(max_workers=1)as pool:
        with transaction()as blocker:
            blocker.execute('SELECT l.id FROM credit_lots l JOIN reservations r ON r.lot_id=l.id WHERE r.job_id=%s FOR UPDATE OF l',(job['id'],)).fetchall()
            future=pool.submit(worker.execute,claimed);assert entered.wait(3)
            until=time.monotonic()+3
            while time.monotonic()<until:
                if blocker.execute('SELECT %s=ANY(pg_blocking_pids(%s)) AS blocked',(blocker.info.backend_pid,pids[0])).fetchone()['blocked']:break
                time.sleep(.01)
            else:raise AssertionError('Automatic publication did not wait on the actual owned credit lot')
            if change=='policy':e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
            else:e['monkeypatch'].setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-recovery-scanner-v2')
        future.result(timeout=5)
    case,result=held_original(e,job)
    with transaction()as conn:
        assert conn.execute('SELECT usage FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['usage']is None
        lease=conn.execute('SELECT close_reason FROM execution_leases WHERE job_id=%s',(job['id'],)).fetchone()
        assert lease['close_reason']=='safety_hold'
    response=e['recheck'](case['id']);assert response.status_code==200,response.text
    assert_published(e,job,result)


def test_unqualified_automatic_allow_is_review_even_with_current_pins(recovery):
    e=recovery;e['ready']();original=safety.scan
    def bad_qualification(*args,phase,**kwargs):
        decision=original(*args,phase=phase,**kwargs)
        if phase=='output':return safety.Decision('allow','allowed',decision.policy_version,decision.scanner_release,False)
        return decision
    e['monkeypatch'].setattr(safety,'scan',bad_qualification)
    job,claimed=queued(e);worker.execute(claimed);case,result=held_original(e,job)
    e['monkeypatch'].setattr(safety,'scan',original)
    response=e['recheck'](case['id']);assert response.status_code==200,response.text
    assert_published(e,job,result)


def test_existing_development_bypass_stays_explicit_and_unqualified(recovery):
    e=recovery;e['monkeypatch'].setenv('TULSHE_SAFETY_MODE','development')
    e['monkeypatch'].setattr(safety,'scan',_REAL_SCAN)
    job,claimed=queued(e);worker.execute(claimed)
    public=e['client'].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='completed' and public['charged_credits']==20
    assert public['result']['provenance']['safety']=={
        'status':'allow','reason_code':'allowed','policy_version':'development-bypass-v1',
        'scanner_release':None,'qualified':False,'case_id':None}
    assert e['state']['generations']==1 and e['state']['outputs']==[]


def test_provided_automatic_artifact_allow_becomes_scanning_on_policy_rotation(recovery):
    # Metadata-only stand-in for _publish's already-validated asset. No bytes are
    # decoded or qualified by this test; it proves readiness cannot survive the
    # late safety-policy boundary, including supplied automatic decisions.
    e=recovery;job,claimed=queued(e,capability='speech-standard',parameters={'duration_seconds':1})
    asset_id=uid('safety_asset');checksum=hashlib.sha256(b'original-synthetic-metadata-fixture').hexdigest();expiry=now()+timedelta(days=1)
    manifest={'asset_id':asset_id,'sha256':checksum,'size_bytes':1,'mime_type':'audio/wav','expires_at':expiry.isoformat()}
    result={'assets':[manifest],'provenance':{'synthetic':True,'scope':'metadata-only-owned-safety-test'}}
    with transaction()as conn:
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready','synthetic.wav','audio/wav',1,%s,%s,%s,%s)",
            (asset_id,e['workspace'],claimed['payload']['project_id'],checksum,e['workspace']+'/'+asset_id,jsonb({'manifest':manifest}),expiry))
        decision=safety.record(conn,safety.Decision('allow','allowed','synthetic-recovery-policy-v1','synthetic-recovery-scanner-v1',True),
            workspace_id=e['workspace'],phase='output',subject_digest=checksum,job_id=job['id'],asset_id=asset_id)
        original_case=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(decision.case_id,)).fetchone()
        e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
        worker._finish(conn,claimed,result,safety_decision=decision)
    public=e['client'].get('/v1/jobs/'+job['id']).json()
    assert public['state']=='validating' and public['result']is None and public['charge_state']=='reserved'
    new_id=public['error']['details']['case_id']
    with transaction()as conn:
        assert conn.execute('SELECT status FROM assets WHERE id=%s',(asset_id,)).fetchone()['status']=='scanning'
        retained=conn.execute('SELECT * FROM quarantined_results WHERE job_id=%s',(job['id'],)).fetchone()
        assert retained['asset_id']==asset_id
        current=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(new_id,)).fetchone()
        prior=conn.execute('SELECT * FROM safety_cases WHERE id=%s',(decision.case_id,)).fetchone()
        assert current['asset_id']==asset_id and current['subject_digest']==checksum and current['expires_at']==original_case['expires_at']
        assert current['policy_version']=='synthetic-recovery-policy-v2' and current['qualified']is False
        assert prior['status']=='cancelled' and prior['policy_version']==original_case['policy_version'] and prior['expires_at']==original_case['expires_at']
        assert conn.execute('SELECT count(*) AS n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==0
        assert conn.execute("SELECT count(*) AS n FROM job_events WHERE job_id=%s AND type IN ('token','result')",(job['id'],)).fetchone()['n']==0
    assert e['state']['generations']==0


@pytest.mark.parametrize('phase',['input','output'])
@pytest.mark.parametrize('change',['policy','scanner'])
def test_actual_scan_boundary_rejects_old_allow_after_http_policy_rotation(recovery,tmp_path,phase,change):
    e=recovery;token=tmp_path/'automatic-scanner.token';token.write_text('synthetic-private-scanner-token-'*2);token.chmod(0o600)
    e['monkeypatch'].setenv('TULSHE_SAFETY_URL','http://127.0.0.1:18009')
    e['monkeypatch'].setenv('TULSHE_SAFETY_TOKEN_FILE',str(token))
    subject=hashlib.sha256(b'original controlled safety text').hexdigest()
    def response(request):
        assert request.method=='POST' and request.url.path=='/v1/scan'
        if change=='policy':e['monkeypatch'].setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-recovery-policy-v2')
        else:e['monkeypatch'].setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-recovery-scanner-v2')
        return httpx.Response(200,json={'subject_digest':subject,'policy_version':'synthetic-recovery-policy-v1',
            'scanner_release':'synthetic-recovery-scanner-v1','qualified':True,'status':'allow','reason_code':'allowed'})
    decision=_REAL_SCAN(subject,workspace_id=e['workspace'],phase=phase,text='original controlled safety text',_transport=httpx.MockTransport(response))
    assert decision.status=='review' and decision.reason_code=='unqualified_scanner' and decision.qualified is False
    assert decision.policy_version==('synthetic-recovery-policy-v2'if change=='policy'else'synthetic-recovery-policy-v1')
    assert decision.scanner_release==('synthetic-recovery-scanner-v2'if change=='scanner'else'synthetic-recovery-scanner-v1')
    assert e['state']['generations']==0


@pytest.mark.parametrize('boundary',['scan','billing'])
def test_required_allow_cannot_become_development_bypass_mid_publication(recovery,boundary):
    e=recovery;e['ready']();changed=[]
    if boundary=='scan':
        original=safety.scan
        def rotate(*args,phase,**kwargs):
            decision=original(*args,phase=phase,**kwargs)
            if phase=='output'and not changed:
                changed.append(True);e['monkeypatch'].setenv('TULSHE_SAFETY_MODE','development')
            return decision
        e['monkeypatch'].setattr(safety,'scan',rotate)
    else:
        original=billing.settle
        def rotate(conn,current,charged):
            result=original(conn,current,charged)
            if charged and not changed:
                changed.append(True);e['monkeypatch'].setenv('TULSHE_SAFETY_MODE','development')
            return result
        e['monkeypatch'].setattr(billing,'settle',rotate)
    job,claimed=queued(e);worker.execute(claimed)
    case,result=held_original(e,job)
    assert e['client'].get('/v1/safety/cases/'+case['id']).json()['recheckable']is False
    e['monkeypatch'].setenv('TULSHE_SAFETY_MODE','required')
    response=e['recheck'](case['id']);assert response.status_code==200,response.text
    assert_published(e,job,result)
