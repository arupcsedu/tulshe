from .test_publication_safety import actor,queued_fixture
from . import safety,worker
from .db import transaction
from .provider_reconciliation import join_operations

def test_supplier_amounts_join_immutable_credits_without_conversion_or_writes(actor,monkeypatch):
    client,login,workspace=actor
    # This test qualifies only its injected scanner authority, never moderation
    # quality. Required publication must still match the exact current pins.
    policy='synthetic-reconcile-v1';scanner='synthetic-reconcile-scanner-v1';scans=[]
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION',policy)
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE',scanner)
    def scan(*args,phase,workspace_id,**kwargs):
        assert workspace_id==workspace
        decision=safety.Decision('allow','allowed',policy,scanner,True)
        scans.append((phase,decision));return decision
    monkeypatch.setattr(safety,'scan',scan)
    job=queued_fixture(client,login,workspace);worker.execute(job)
    assert client.get('/v1/jobs/'+job['id']).json()['state']=='completed'
    assert any(phase=='output' for phase,_ in scans)
    for _,decision in scans:safety.assert_automatic_output_current(decision)
    operation={'workspace_id':workspace,'job_id':job['id'],'request_id':'synthetic-provider-request','reservation_id':job['id'],'model_id':job['payload']['model_id'],'status':'completed','accepted_units':5,'accepted_unit':'seconds','actual_units':5,'actual_unit':'seconds','fiat_amount_minor':50,'currency':'USD','max_spend_minor':65,'invoice_allocation_reconciling':False,'acceptance_reconciling':False}
    with transaction() as conn:
        before=conn.execute('SELECT id,operation_id,metadata FROM journals WHERE job_id=%s ORDER BY id',(job['id'],)).fetchall()
        report=join_operations(conn,{'operations':[operation],'next_cursor':None})
        row=report['operations'][0]
        assert row['fiat_amount_minor']==50 and row['customer_ledger']['charged_credits']==20 and not report['credit_fiat_conversion']
        assert row['customer_ledger']['held_credits']==0 and row['customer_ledger']['journals_balanced'] and not row['issues']
        bad=join_operations(conn,{'operations':[{**operation,'workspace_id':'wrong-workspace'},{**operation,'job_id':'missing-job'},{**operation,'fiat_amount_minor':80,'actual_units':7}],'next_cursor':None})
        assert bad['operations'][0]['customer_ledger'] is None and 'workspace_binding_mismatch' in bad['operations'][0]['issues']
        assert bad['operations'][1]['issues']==['unmatched_customer_job']
        assert {'supplier_spend_over_cap','supplier_usage_over_cap'}<=set(bad['operations'][2]['issues'])
        assert conn.execute('SELECT id,operation_id,metadata FROM journals WHERE job_id=%s ORDER BY id',(job['id'],)).fetchall()==before

def test_unconfigured_evidence_is_explicit_and_private_operator_is_required(actor,monkeypatch):
    client,_,_=actor
    monkeypatch.delenv('TULSHE_PROVIDER_EVIDENCE_DB',raising=False)
    response=client.get('/internal/operations/provider-reconciliation')
    assert response.status_code==503 and response.json()['error']['code']=='provider_evidence_unconfigured'
    client.headers.pop('X-Operations-Token')
    assert client.get('/internal/operations/provider-reconciliation').status_code==401
