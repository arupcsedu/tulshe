"""Lost-activity finalization revokes publication without starting inference."""
import httpx,pytest
from services.worker_control import temporal_worker as temporal
from services.api import worker
from services.api.db import transaction
from services.api import runtime_cleanup
from services.workers.media.native import conditioned_client as native

@pytest.mark.asyncio
@pytest.mark.parametrize('cancel_requested',[False,True])
async def test_native_finalizer_fences_live_lease_settles_once_and_preserves_purge_retry(long_world,monkeypatch,cancel_requested):
    admitted=long_world['admit'](long_world['quote'](),'lost-activity');claimed=worker.claim(job_id=admitted['id']);assert claimed['_lease_token']
    monkeypatch.setattr(worker,'execute',lambda *_:pytest.fail('Finalizer started another inference'))
    if cancel_requested:
        with transaction() as conn:conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(admitted['id'],))
    expected='cancelled' if cancel_requested else 'failed'
    assert await temporal.fail_native_job(admitted['id'])==expected
    assert await temporal.fail_native_job(admitted['id'])==expected
    assert worker._progress(claimed,{'phase':'denoising','completed_units':1,'total_units':80}) is False
    with transaction() as conn:
        job=conn.execute('SELECT * FROM jobs WHERE id=%s',(admitted['id'],)).fetchone();outbox=conn.execute('SELECT * FROM outbox WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert job['state']==expected and job['charged_credits']==0 and job['released_credits']==20
        assert outbox['done'] and outbox['lease_token']is None and outbox['lease_until']is None
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+admitted['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT state FROM runtime_purges WHERE job_id=%s',(admitted['id'],)).fetchone()['state']=='pending'
    replies=iter([{'deleted':True,'pending':True},{'deleted':True,'pending':False}]);methods=[]
    monkeypatch.setattr(native,'configuration',lambda target:({'base_url':'http://127.0.0.1:18110'},'synthetic-purge-service-key-'*3))
    def respond(request):
        assert request.headers['x-workspace-id']=='workspaceA';methods.append(request.method)
        return httpx.Response(200,json=next(replies))
    original=native.purge_conditioned
    monkeypatch.setattr(native,'purge_conditioned',lambda *a,**k:original(*a,**k,_transport=httpx.MockTransport(respond)))
    assert runtime_cleanup.cleanup()==0
    with transaction() as conn:
        receipt=conn.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert receipt['state']=='pending' and receipt['attempts']==1
    assert runtime_cleanup.cleanup()==1 and methods==['DELETE','DELETE']
    with transaction() as conn:
        receipt=conn.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(admitted['id'],)).fetchone()
        assert receipt['state']=='done' and receipt['attempts']==2
