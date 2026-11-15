"""Read-only supplier invoice/usage joins; credit and fiat units stay separate."""
import os
from pathlib import Path
from fastapi import APIRouter,Request,Query
from .db import transaction,audit
from .operations import operator
from .errors import fail

router=APIRouter()

def join_operations(conn,report):
    rows=[]
    for operation in report['operations']:
        item={**operation};issues=[]
        job=conn.execute('SELECT id,workspace_id,state,charge_state,max_credits,charged_credits,released_credits,payload FROM jobs WHERE id=%s',(operation['job_id'],)).fetchone()
        if not job:
            item['customer_ledger']=None;issues.append('unmatched_customer_job')
        elif job['workspace_id']!=operation['workspace_id']:
            item['customer_ledger']=None;issues.append('workspace_binding_mismatch')
        else:
            actual=conn.execute("SELECT COALESCE(sum(p.credits) FILTER(WHERE p.account='held'),0) held,COALESCE(sum(p.credits) FILTER(WHERE p.account='spent'),0) spent FROM journals j JOIN postings p ON p.journal_id=j.id WHERE j.job_id=%s",(job['id'],)).fetchone()
            journals=conn.execute('SELECT j.id,j.operation_id,COALESCE(sum(p.credits),0) balance,count(p.id) posting_count FROM journals j LEFT JOIN postings p ON p.journal_id=j.id WHERE j.job_id=%s GROUP BY j.id ORDER BY j.id',(job['id'],)).fetchall()
            settlements=[row for row in journals if row['operation_id']=='settle:'+job['id']]
            if any(row['balance']!=0 or row['posting_count']<2 for row in journals):issues.append('journal_integrity')
            if len(settlements)>1 or actual['spent']!=job['charged_credits']:issues.append('credit_projection_drift')
            if operation['reservation_id']!=job['id']:issues.append('reservation_binding_mismatch')
            if operation['model_id']!=job['payload']['model_id']:issues.append('model_binding_mismatch')
            expected_held=job['max_credits'] if job['charge_state']=='reserved' else 0
            if actual['held']!=expected_held:issues.append('credit_hold_drift')
            item['customer_ledger']={key:job[key] for key in ['state','charge_state','max_credits','charged_credits','released_credits']}
            item['customer_ledger'].update(held_credits=actual['held'],posted_spent_credits=actual['spent'],settlement_count=len(settlements),journals_balanced=all(row['balance']==0 for row in journals))
            item['supplier_spend_after_customer_release']=bool(operation['fiat_amount_minor'] is not None and operation['fiat_amount_minor']>0 and job['charge_state']=='released')
        if operation['fiat_amount_minor'] is not None and operation['fiat_amount_minor']>operation['max_spend_minor']:issues.append('supplier_spend_over_cap')
        if operation['actual_units'] is not None:
            if operation['actual_unit']!=operation['accepted_unit']:issues.append('supplier_unit_changed')
            elif operation['actual_units']>operation['accepted_units']:issues.append('supplier_usage_over_cap')
        item['issues']=issues;item['needs_attention']=bool(issues or operation['invoice_allocation_reconciling'] or operation['acceptance_reconciling'])
        rows.append(item)
    return {'schema_version':'1.0.0','operations':rows,'next_cursor':report['next_cursor'],'page_count':len(rows),'attention_count':sum(row['needs_attention'] for row in rows),'read_only':True,'credit_fiat_conversion':False}

@router.get('/internal/operations/provider-reconciliation')
def reconcile(request:Request,cursor:str|None=None,limit:int=Query(100,ge=1,le=1000)):
    from services.provider_gateway.reporting import operation_report
    from services.provider_gateway.gateway import ProviderError
    with transaction() as conn:
        user=operator(conn,request)
        value=os.getenv('TULSHE_PROVIDER_EVIDENCE_DB')
        if not value:fail(503,'provider_evidence_unconfigured','Configure the approved private supplier evidence store before reconciliation.')
        path=Path(value).resolve()
        try:report=operation_report(path,cursor=cursor,limit=limit)
        except ProviderError as error:fail(503,'provider_evidence_unavailable','The configured supplier evidence could not be read safely.',reason_code=error.code)
        result=join_operations(conn,report)
        audit(conn,None,user['user_id'],'provider.reconciliation_read',detail={'page_count':result['page_count'],'attention_count':result['attention_count']})
        return result
