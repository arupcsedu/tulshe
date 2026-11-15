"""A pending original supplier operation must keep its Temporal workflow alive."""
import uuid

import pytest

from services.api import jobs,safety,worker
from services.api.db import transaction,jsonb
from services.api.test_publication_safety import actor
from services.worker_control import temporal_worker as temporal


@pytest.mark.asyncio
@pytest.mark.parametrize('route',['live-provider-runway','live-provider-vertex-lyria'])
@pytest.mark.parametrize('complete',[False,True])
async def test_provider_pending_retains_hold_and_retries_original_while_terminal_returns(actor,monkeypatch,route,complete):
    client,login,workspace=actor
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','pending-policy','pending-scanner',True))
    project=client.post('/v1/projects',json={'name':'Synthetic orchestration projection'}).json()
    quoted=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':'text-standard','input':{'prompt':'Public synthetic pending-operation control fixture.'},'parameters':{}})
    assert quoted.status_code==201
    submitted=client.post('/v1/jobs',json={'quote_id':quoted.json()['id']},headers={'Idempotency-Key':uuid.uuid4().hex});assert submitted.status_code in {200,201,202}
    ident=submitted.json()['id']
    # Only the workflow's post-execution projection is under test. The source
    # fixture is synthetic and this stub never constructs a provider gateway.
    with transaction() as conn:
        payload=conn.execute('SELECT payload FROM jobs WHERE id=%s',(ident,)).fetchone()['payload'];payload['route']=route
        payload['mode']='video' if route=='live-provider-runway' else 'song'
        payload['limits']={**payload['limits'],'max_provider_units_ms':5000 if route=='live-provider-runway' else 32800}
        conn.execute('UPDATE jobs SET payload=%s WHERE id=%s',(jsonb(payload),ident))
    executions=[]
    def execute(row):
        executions.append(row['id'])
        with transaction() as conn:
            if complete:jobs.terminal(conn,workspace,ident,'completed',20,result={'text':'Synthetic terminal fixture.'})
            else:conn.execute('UPDATE jobs SET reconciling=true WHERE id=%s',(ident,))
    monkeypatch.setattr(worker,'execute',execute);monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_:None)
    if complete:assert await temporal.execute_existing_job(ident)=='completed'
    else:
        with pytest.raises(RuntimeError,match='original provider operation still requires reconciliation'):
            await temporal.execute_existing_job(ident)
    assert executions==[ident]
    with transaction() as conn:
        row=conn.execute('SELECT state,charge_state,charged_credits,released_credits,reconciling FROM jobs WHERE id=%s',(ident,)).fetchone()
        assert row['state']==('completed' if complete else 'processing')
        assert row['charge_state']==('settled' if complete else 'reserved')
        assert row['charged_credits']==(20 if complete else 0) and row['released_credits']==0
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()['n']==0
        if not complete:jobs.terminal(conn,workspace,ident,'cancelled')
