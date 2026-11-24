"""Independent durable staff snapshots through real public ASGI and PostgreSQL."""
from datetime import timedelta
import hashlib
import json
import time
from uuid import uuid4

import pytest


def enqueue(studio,key=None,parameters=None):
    response=studio.client.post('/v1/admin/actions',headers={**studio.headers('user_operator'),'Idempotency-Key':key or uuid4().hex},
        json={'kind':'operations.execution_report','parameters':parameters or {}})
    assert response.status_code==202,response.text
    return response.json()


def capture(studio,parameters=None,key=None):
    from services.api import admin
    action=enqueue(studio,key,parameters)
    assert admin.run_once()
    response=studio.client.get('/v1/admin/actions/'+action['id'],headers=studio.headers('user_operator'))
    assert response.status_code==200,response.text
    assert response.json()['state']=='completed',response.text
    return action


def report(studio,action,query='?limit=100',user='user_operator'):
    return studio.client.get('/v1/admin/actions/'+action['id']+'/execution-report'+query,headers=studio.headers(user))


def export(studio,action,user='user_operator'):
    return studio.client.get('/v1/admin/actions/'+action['id']+'/execution-report/export',headers=studio.headers(user))


def completed_jobs(studio,count):
    jobs=[]
    for _ in range(count):
        job=studio.create();studio.run_job(job);jobs.append(job)
    return jobs


def test_snapshot_pages_export_and_distinct_denominator_stay_frozen_after_new_job(studio):
    completed_jobs(studio,3)
    before=studio.client.get('/v1/billing/credits',headers=studio.headers()).json()
    action=capture(studio);first=report(studio,action,'?limit=1')
    assert first.status_code==200,first.text
    page=first.json();assert len(page['items'])==1 and page['row_count']==3 and page['next_cursor']
    assert page['summary']['lease_count']==3 and page['summary']['recorded_job_count']==3
    assert page['summary']['completed_job_count']==3
    assert page['summary']['native_kernel_seconds'] is None and page['summary']['actual_fiat_usd'] is None
    assert page['summary']['estimated_usd'] is None and page['summary']['estimate_status']=='not_applicable'
    original=export(studio,action);assert original.status_code==200,original.text
    original=original.json();assert len(original['items'])==3
    assert all('lease_token_sha256' not in row for row in original['items'])
    after=studio.client.get('/v1/billing/credits',headers=studio.headers()).json()
    for key in ['available_credits','held_credits','transactions','lots']:assert before[key]==after[key]
    completed_jobs(studio,1)
    cursor=page['next_cursor'];ids=[row['id'] for row in page['items']]
    while cursor:
        response=report(studio,action,'?limit=1&cursor='+cursor);assert response.status_code==200,response.text
        next_page=response.json();assert next_page['snapshot_id']==page['snapshot_id']
        assert next_page['summary']==page['summary'] and next_page['row_count']==3
        ids.extend(row['id'] for row in next_page['items']);cursor=next_page['next_cursor']
    assert len(ids)==len(set(ids))==3
    assert set(ids)=={row['id'] for row in original['items']}
    assert export(studio,action).json()==original
    repeated=report(studio,action,'?limit=1').json()
    assert {key:value for key,value in repeated.items() if key!='next_cursor'}=={key:value for key,value in page.items() if key!='next_cursor'}
    assert repeated['next_cursor']
    assert report(studio,action,'?limit=1&cursor='+repeated['next_cursor']).json()['items']==original['items'][1:2]
    assert original['scope']=={'lookback_hours':24,'workspace_id':None,'pool_id':None}


def test_action_and_overview_return_compact_descriptor_without_raw_rows_or_lease_credentials(studio,monkeypatch):
    from services.api import admin
    monkeypatch.setattr(admin,'training_snapshot',lambda:{'available':False,'local_only':True,'production_eligible':False,'releases':[],'profiles':[],'warm_cells':[],'routing':{'warm':[]}})
    monkeypatch.setattr(admin,'cache_snapshot',lambda:{'configured':False,'profiles':[]})
    job=completed_jobs(studio,1)[0];action=capture(studio)
    status=studio.client.get('/v1/admin/actions/'+action['id'],headers=studio.headers('user_operator'))
    overview=studio.client.get('/v1/admin/overview',headers=studio.headers('user_operator'))
    assert status.status_code==overview.status_code==200
    descriptor=status.json()['result'];assert descriptor['row_count']==1
    assert 'items' not in descriptor and 'rows' not in descriptor
    visible=status.text+overview.text
    for private in [job['id'],'lease_token_sha256','An independent CPU lease verification prompt.']:assert private not in visible
    assert 'items' not in next(row for row in overview.json()['actions'] if row['id']==action['id'])['result']


@pytest.mark.parametrize('parameters',[
    {'lookback_hours':0},{'lookback_hours':169},{'lookback_hours':True},{'lookback_hours':'24'},
    {'workspace_id':3},{'workspace_id':'../private'},{'pool_id':'x'*161},
    {'as_of':'2020-01-01T00:00:00Z'},{'rates':{'0':'1'}},{'limit':10001},{'query':'SELECT secret'}])
def test_invalid_capture_inputs_are_rejected_before_action_or_query(studio,parameters):
    response=studio.client.post('/v1/admin/actions',headers={**studio.headers('user_operator'),'Idempotency-Key':'bad'},
        json={'kind':'operations.execution_report','parameters':parameters})
    assert response.status_code==422,response.text
    with studio.db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==0


def test_cursor_is_bound_to_snapshot_action_reader_and_authentication(studio):
    completed_jobs(studio,2);one=capture(studio);two=capture(studio)
    page=report(studio,one,'?limit=1').json();cursor=page['next_cursor'];assert cursor
    tampered=('b' if cursor[0]!='b' else 'a')+cursor[1:]
    assert report(studio,one,'?limit=1&cursor='+tampered).status_code in {400,403,422}
    assert report(studio,two,'?limit=1&cursor='+cursor).status_code in {400,403,422}
    with studio.db.transaction() as conn:conn.execute("UPDATE users SET is_staff=true WHERE id='user_bob'")
    assert report(studio,one,'?limit=1&cursor='+cursor,user='user_bob').status_code in {400,403,422}
    assert report(studio,one,user='user_bob').status_code==200 # Current staff policy is global, not creator-only.
    assert report(studio,one,user='user_alice').status_code==403
    assert export(studio,one,user='user_alice').status_code==403
    studio.client.cookies.clear()
    path='/v1/admin/actions/'+one['id']+'/execution-report'
    assert studio.client.get(path).status_code==401
    assert studio.client.get(path+'/export').status_code==401


@pytest.mark.parametrize('query',['?limit=0','?limit=201','?limit=-1','?limit=foo','?cursor=private-credential'])
def test_invalid_page_requests_fail_without_truncating_a_report(studio,query):
    action=capture(studio)
    assert report(studio,action,query).status_code in {400,422}
    assert export(studio,action).json()['row_count']==0


@pytest.mark.parametrize('revocation',[
    "UPDATE users SET is_staff=false WHERE id='user_operator'",
    "UPDATE sessions SET revoked_at=clock_timestamp() WHERE user_id='user_operator'",
    "UPDATE session_stepups SET expires_at=clock_timestamp()-interval '1 second' WHERE token_hash IN (SELECT token_hash FROM sessions WHERE user_id='user_operator')",
])
def test_every_page_and_export_require_fresh_current_staff_authority(studio,revocation):
    completed_jobs(studio,1);action=capture(studio)
    assert report(studio,action).status_code==200 and export(studio,action).status_code==200
    with studio.db.transaction() as conn:conn.execute(revocation)
    assert report(studio,action).status_code in {401,403}
    assert export(studio,action).status_code in {401,403}
    assert studio.client.get('/v1/admin/actions/'+action['id'],headers=studio.headers('user_operator')).status_code in {401,403}


@pytest.mark.parametrize('change',['role','stepup','cancel'])
def test_revoked_or_cancelled_capture_cannot_publish_from_an_old_read_snapshot(studio,monkeypatch,change):
    from services.api import admin,execution_reports
    completed_jobs(studio,1);action=enqueue(studio);original=execution_reports.capture
    def interrupted(parameters):
        value=original(parameters)
        with studio.db.transaction() as conn:
            if change=='role':conn.execute("UPDATE users SET is_staff=false WHERE id='user_operator'")
            elif change=='stepup':conn.execute("UPDATE session_stepups SET expires_at=clock_timestamp()-interval '1 second'")
            else:conn.execute('UPDATE admin_actions SET cancel_requested=true WHERE id=%s',(action['id'],))
        return value
    monkeypatch.setattr(execution_reports,'capture',interrupted)
    assert admin.run_once()
    with studio.db.transaction() as conn:row=conn.execute('SELECT state,result,error_code FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()
    assert row['state']==('cancelled' if change=='cancel' else 'failed')
    assert row['result'] is None


def test_expiry_erases_rows_but_keeps_idempotency_tombstone(studio,monkeypatch):
    from services.api import execution_reports,retention
    monkeypatch.setattr(execution_reports,'TTL_SECONDS',1)
    completed_jobs(studio,1);action=capture(studio,key='one-fixed-cohort')
    assert export(studio,action).status_code==200
    time.sleep(1.1)
    expired=report(studio,action)
    assert expired.status_code==410,expired.text
    assert expired.json()['error']['code']=='report_expired'
    assert export(studio,action).status_code==410
    retention.cleanup()
    with studio.db.transaction() as conn:
        row=conn.execute('SELECT * FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()
        assert row['state']=='completed' and row['idempotency_key']=='one-fixed-cohort'
        assert row['result'].get('descriptor',row['result']).get('expired') is True and 'items' not in row['result']
    replay=enqueue(studio,key='one-fixed-cohort')
    assert replay['id']==action['id'] and replay['state']=='completed'
    from services.api import admin
    assert admin.run_once() is False


@pytest.mark.parametrize('budget,maximum,job_count',[
    ('MAX_ROWS',1,2),('MAX_BYTES',128,1)])
def test_capture_limits_fail_explicitly_without_partial_aggregate(studio,monkeypatch,budget,maximum,job_count):
    from services.api import admin,execution_reports
    completed_jobs(studio,job_count);monkeypatch.setattr(execution_reports,budget,maximum)
    action=enqueue(studio);assert admin.run_once()
    response=studio.client.get('/v1/admin/actions/'+action['id'],headers=studio.headers('user_operator'))
    assert response.status_code==200,response.text
    row=response.json();assert row['state']=='failed' and row['result'] is None
    assert row['error_code'] in {'report_overflow','report_budget_exceeded','execution_report_failed'}
    assert report(studio,action).status_code in {409,404}


def test_scoped_snapshot_does_not_reuse_a_cursor_for_another_scope(studio):
    completed_jobs(studio,2)
    scoped=capture(studio,{'workspace_id':'workspace_alpha','pool_id':'cpu-interactive','lookback_hours':1})
    document=export(studio,scoped).json()
    assert document['row_count']==2
    assert document['scope']=={'workspace_id':'workspace_alpha','pool_id':'cpu-interactive','lookback_hours':1}
    assert {row['workspace_id'] for row in document['items']}=={'workspace_alpha'}
    assert {row['pool_id'] for row in document['items']}=={'cpu-interactive'}
    empty=capture(studio,{'workspace_id':'workspace_beta'})
    assert export(studio,empty).json()['row_count']==0


def test_never_dispatched_and_missing_legacy_history_stay_explicit(studio):
    queued=studio.create()
    from services.api import worker,jobs
    old=studio.create()
    # A deliberately synthesized pre-migration claim has no accounting row.
    # This is fault injection in the disposable schema, never a history backfill.
    with studio.db.transaction() as conn:
        conn.execute("UPDATE outbox SET attempts=2,done=true WHERE job_id=%s",(old['id'],))
        jobs.terminal(conn,'workspace_alpha',old['id'],'failed')
    action=capture(studio);value=export(studio,action).json()
    assert value['row_count']==0
    assert value['summary']['missing_history_job_count']==1
    assert value['summary']['never_dispatched_job_count']==1
    assert value['summary']['estimated_usd'] is None
    assert value['summary']['estimate_status']=='unavailable'
    assert studio.rows(old['id'])==[] and studio.rows(queued['id'])==[]


@pytest.mark.parametrize('budget,maximum',[('MAX_RETAINED',0),('MAX_RETAINED_BYTES',128)])
def test_admission_reserves_the_report_budget_before_enqueuing(studio,monkeypatch,budget,maximum):
    from services.api import execution_reports
    monkeypatch.setattr(execution_reports,budget,maximum)
    response=studio.client.post('/v1/admin/actions',headers={**studio.headers('user_operator'),'Idempotency-Key':'full-budget'},
        json={'kind':'operations.execution_report','parameters':{}})
    assert response.status_code==429,response.text
    assert response.json()['error']['code']=='report_budget_exceeded'
    with studio.db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM admin_actions').fetchone()['n']==0


@pytest.mark.parametrize('tamper',['extra_row_field','changed_digest','private_summary'])
def test_corrupt_stored_results_are_not_exposed_on_any_staff_surface(studio,monkeypatch,tamper):
    from services.api import admin
    monkeypatch.setattr(admin,'training_snapshot',lambda:{'available':False,'local_only':True,'production_eligible':False,'releases':[],'profiles':[],'warm_cells':[],'routing':{'warm':[]}})
    monkeypatch.setattr(admin,'cache_snapshot',lambda:{'configured':False,'profiles':[]})
    completed_jobs(studio,1);action=capture(studio)
    with studio.db.transaction() as conn:
        value=conn.execute('SELECT result FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()['result']
        if tamper=='extra_row_field':value['items'][0]['lease_token_sha256']='PRIVATE_LEASE_CREDENTIAL_HASH'
        elif tamper=='changed_digest':value['snapshot_id']='b'*64
        else:value['summary']['secret']='PRIVATE_SUMMARY_SECRET'
        conn.execute('UPDATE admin_actions SET result=%s WHERE id=%s',(studio.db.jsonb(value),action['id']))
    for response in [report(studio,action),export(studio,action)]:
        assert response.status_code==409,response.text
        assert response.json()['error']['code']=='invalid_execution_report'
        assert 'PRIVATE_' not in response.text
    for path in ['/v1/admin/actions/'+action['id'],'/v1/admin/overview']:
        response=studio.client.get(path,headers=studio.headers('user_operator'))
        assert response.status_code==200 and 'PRIVATE_' not in response.text


def test_capture_uses_one_repeatable_read_snapshot_for_rows_and_job_denominator(studio,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    import threading
    from services.api import execution_reports
    completed_jobs(studio,1)
    selected=threading.Event();release=threading.Event();original=execution_reports.transaction
    class Proxy:
        def __init__(self,conn):self.conn=conn
        def execute(self,query,*args,**kwargs):
            if isinstance(query,str) and 'SELECT j.id,j.state,COALESCE(o.attempts' in query:
                selected.set();assert release.wait(8),'Independent RR capture gate was not released'
            return self.conn.execute(query,*args,**kwargs)
    @contextmanager
    def gated_transaction():
        with original() as conn:yield Proxy(conn)
    monkeypatch.setattr(execution_reports,'transaction',gated_transaction)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(execution_reports.capture,{})
        try:
            assert selected.wait(5)
            completed_jobs(studio,1)
        finally:release.set()
        value=future.result(timeout=5)
    assert value['row_count']==1 and value['summary']['completed_job_count']==1
    assert value['summary']['recorded_job_count']==1


def synthetic_closed_lease(studio,*,offset=0,duration=10,device=0,rate='2',state='completed',placement='known',clock_anomaly=False,base=None):
    """Declared interval/rate fixture only; no GPU/model execution is implied."""
    from services.api import jobs
    job=studio.create('Explicitly synthetic allocation aggregation fixture.')
    with studio.db.transaction() as conn:
        if base is None:base=conn.execute("SELECT clock_timestamp()-interval '5 minutes' t").fetchone()['t']
        start=base+timedelta(seconds=offset);end=start+timedelta(seconds=duration)
        jobs.terminal(conn,'workspace_alpha',job['id'],state,charged=20 if state=='completed' else 0,result={'text':'Synthetic allocation fixture'} if state=='completed' else None)
        conn.execute('UPDATE outbox SET attempts=1 WHERE job_id=%s',(job['id'],))
        rated=placement=='known' and rate is not None
        row={'id':'execution_lease_'+uuid4().hex,'job_id':job['id'],'workspace_id':'workspace_alpha','claim_ordinal':1,
            'lease_token_sha256':hashlib.sha256(uuid4().bytes).hexdigest(),'route':'synthetic-allocation-fixture','capability_id':'text-standard',
            'model_id':'synthetic-model','release_id':'synthetic-release','pins_sha256':'a'*64,'task_queue':'interactive',
            'pool_id':'gpu-text','gpu_policy_profile':'two-a100','physical_device':device if placement=='known' else None,
            'placement_status':placement,'claimed_at':start,'last_confirmed_at':start,'last_expires_at':start+timedelta(seconds=max(120,duration)),
            'closed_at':end,'effective_end_at':end,'close_reason':state,'clock_anomaly':clock_anomaly,
            'rate_status':'configured' if rated else 'missing' if placement=='known' else 'unknown_placement',
            'rate_profile_id':'synthetic-fixture' if rated else None,'rate_profile_version':'fixture-1' if rated else None,
            'rate_profile_sha256':hashlib.sha256(('synthetic-rate-'+str(rate)).encode()).hexdigest() if rated else None,
            'rate_currency':'USD' if rated else None,'hourly_usd':rate if rated else None}
        conn.execute('INSERT INTO execution_leases('+','.join(row)+') VALUES('+','.join(['%s']*len(row))+')',tuple(row.values()))
    return row,base


def test_device_union_counts_failed_and_cancelled_work_once_with_exact_declared_rate(studio):
    one,base=synthetic_closed_lease(studio,offset=0,duration=10,device=0,rate='2',state='completed')
    synthetic_closed_lease(studio,offset=5,duration=10,device=0,rate='2',state='failed',base=base)
    synthetic_closed_lease(studio,offset=0,duration=3,device=4,rate='4',state='cancelled',base=base)
    action=capture(studio);value=export(studio,action).json();summary=value['summary']
    assert summary['allocation_seconds']==18
    assert summary['failed_lease_count']==summary['cancelled_lease_count']==1
    assert summary['recorded_job_count']==3 and summary['completed_job_count']==1
    assert summary['failed_job_count']==summary['cancelled_job_count']==1
    assert summary['estimated_usd']=='0.01166667'
    assert summary['estimated_usd_per_completed_job']=='0.01166667'
    assert summary['estimate_status']=='available'
    assert summary['native_kernel_seconds'] is None and summary['actual_fiat_usd'] is None
    assert {row['physical_device']:row['allocation_seconds'] for row in summary['devices']}=={0:15,4:3}
    assert all(row['rate_status']=='configured' for row in summary['devices'])


@pytest.mark.parametrize('variant',['mixed','unrated','unknown','anomalous'])
def test_incomplete_interval_or_rate_coverage_never_becomes_a_zero_cost_estimate(studio,variant):
    _,base=synthetic_closed_lease(studio,duration=10)
    kwargs={'offset':5,'duration':10,'base':base,'state':'failed'}
    if variant=='mixed':kwargs['rate']='3'
    elif variant=='unrated':kwargs['rate']=None
    elif variant=='unknown':kwargs['placement']='unknown'
    else:kwargs['clock_anomaly']=True
    synthetic_closed_lease(studio,**kwargs)
    action=capture(studio);summary=export(studio,action).json()['summary']
    assert summary['estimated_usd'] is None and summary['estimated_usd_per_completed_job'] is None
    assert summary['estimate_status']=='unavailable'
    assert summary['native_kernel_seconds'] is None and summary['actual_fiat_usd'] is None
    if variant=='mixed':assert summary['devices'][0]['rate_status']=='mixed'
    if variant=='unrated':assert summary['devices'][0]['rate_status']=='unrated'
    if variant=='unknown':assert summary['unknown_placement_lease_count']==1
    if variant=='anomalous':assert summary['anomalous_lease_count']==1


def test_explicit_declared_zero_rate_is_distinct_from_unknown_and_no_success_has_no_denominator(studio):
    synthetic_closed_lease(studio,duration=10,rate='0',state='failed')
    action=capture(studio);summary=export(studio,action).json()['summary']
    assert summary['estimate_status']=='available' and summary['estimated_usd']=='0.00000000'
    assert summary['completed_job_count']==0 and summary['estimated_usd_per_completed_job'] is None
    assert summary['actual_fiat_usd'] is None


def test_actual_public_report_responses_match_shared_schemas(studio):
    from pathlib import Path
    import jsonschema
    completed_jobs(studio,2);action=capture(studio)
    doc=json.loads((Path(__file__).resolve().parents[3]/'contracts/openapi.json').read_text())
    status=studio.client.get('/v1/admin/actions/'+action['id'],headers=studio.headers('user_operator')).json()
    pairs=[('ExecutionReportPage',report(studio,action,'?limit=1').json()),
        ('ExecutionReportExport',export(studio,action).json()),('ExecutionReportDescriptor',status['result'])]
    for name,value in pairs:
        jsonschema.Draft202012Validator({'$ref':'#/components/schemas/'+name,'components':doc['components']},format_checker=jsonschema.FormatChecker()).validate(value)


def test_real_database_capture_timeout_leaves_a_terminal_failure_in_a_writable_transaction(studio,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from services.api import admin,execution_reports
    completed_jobs(studio,1);action=enqueue(studio)
    monkeypatch.setattr(execution_reports,'QUERY_TIMEOUT_MS',100)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with studio.db.transaction() as blocker:
            blocker.execute('LOCK TABLE execution_leases IN ACCESS EXCLUSIVE MODE')
            assert pool.submit(admin.run_once).result(timeout=10)
            with studio.db.transaction() as conn:
                row=conn.execute('SELECT state,error_code,result FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()
            assert row=={'state':'failed','error_code':'report_query_timeout','result':None}
    assert report(studio,action).status_code==409


def test_report_budget_is_rechecked_before_final_publication(studio,monkeypatch):
    from services.api import admin,execution_reports
    completed_jobs(studio,1);action=enqueue(studio)
    original=execution_reports.capture
    def exhausted_after_capture(parameters):
        value=original(parameters)
        monkeypatch.setattr(execution_reports,'MAX_RETAINED',0)
        return value
    monkeypatch.setattr(execution_reports,'capture',exhausted_after_capture)
    assert admin.run_once()
    with studio.db.transaction() as conn:
        row=conn.execute('SELECT state,error_code,result FROM admin_actions WHERE id=%s',(action['id'],)).fetchone()
    assert row=={'state':'failed','error_code':'report_budget_exceeded','result':None}


def test_cursor_expiry_does_not_expire_or_recapture_the_saved_snapshot(studio,monkeypatch):
    from services.api import execution_reports
    completed_jobs(studio,2);action=capture(studio)
    monkeypatch.setattr(execution_reports,'CURSOR_SECONDS',1)
    first=report(studio,action,'?limit=1').json();cursor=first['next_cursor'];assert cursor
    time.sleep(1.05)
    rejected=report(studio,action,'?limit=1&cursor='+cursor)
    assert rejected.status_code==400 and rejected.json()['error']['code']=='invalid_cursor'
    reloaded=report(studio,action,'?limit=1')
    assert reloaded.status_code==200 and reloaded.json()['snapshot_id']==first['snapshot_id']
    assert reloaded.json()['items']==first['items']


def test_missing_outbox_is_unknown_history_not_never_dispatched_or_zero_cost(studio):
    job=studio.create()
    with studio.db.transaction() as conn:conn.execute('DELETE FROM outbox WHERE job_id=%s',(job['id'],))
    action=capture(studio);value=export(studio,action).json();summary=value['summary']
    assert value['row_count']==0 and summary['active_job_count']==1
    assert summary['missing_history_job_count']==1 and summary['never_dispatched_job_count']==0
    assert summary['estimate_status']=='unavailable' and summary['estimated_usd'] is None
    assert studio.rows(job['id'])==[]
    assert studio.client.get('/v1/billing/credits',headers=studio.headers()).json()['held_credits']==20
