"""Independent target bounds and atomic long-job reservations; no worker calls."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from services.api import capacity,jobs
from services.api.db import transaction
from services.workers.media.native.conditioned_protocol import settings

@pytest.mark.parametrize('field',['max_execution_seconds','execution_budget_seconds','timeout_seconds','deadline_seconds'])
def test_public_parameters_cannot_escalate_target_budget(long_world,field):
    with pytest.raises(HTTPException) as error:long_world['quote'](parameters={field:50000})
    assert error.value.status_code==422
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0

def test_target_estimates_reserve_full_faithful_budget(long_world):
    wan=long_world['quote']();audio=long_world['quote'](target='kandinsky6-master-audio')
    assert wan['limits']['max_execution_seconds']==3000 and audio['limits']['max_execution_seconds']==600
    assert capacity.requirements(wan)['estimated_gpu_millis']==3000000
    assert capacity.requirements(audio)['estimated_gpu_millis']==600000
    assert settings('wan22-performer',wan['input']['prompt'],wan['parameters'])['num_inference_steps']==40

@pytest.mark.parametrize('bad',[True,0,2999,3001,3000.0,'3000',None])
def test_malformed_declared_budget_cannot_create_a_credit_hold(long_world,bad):
    long_world['caps'][0]['limits']['max_execution_seconds']=bad
    with pytest.raises(HTTPException):
        accepted=long_world['quote']();long_world['admit'](accepted,'malformed-budget')
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*) n FROM outbox').fetchone()['n']==0
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==0

def test_racing_three_million_ms_admissions_never_overreserve_or_leave_rejected_hold(long_world):
    first=long_world['admit'](long_world['quote'](),'long-first')
    candidates=[long_world['quote'](),long_world['quote'](workspace='workspaceB')]
    def attempt(index):
        try:return ('accepted',long_world['admit'](candidates[index],'long-race-'+str(index))['id'])
        except HTTPException as error:return ('rejected',error.status_code,error.detail['code'])
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(attempt,range(2)))
    assert sum(r[0]=='accepted' for r in results)==1 and ('rejected',429,'overloaded') in results
    with transaction() as conn:
        rows=conn.execute('SELECT estimated_gpu_millis FROM job_capacity WHERE released_at IS NULL').fetchall()
        assert len(rows)==2 and sum(r['estimated_gpu_millis'] for r in rows)==6000000
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==2
        assert conn.execute('SELECT count(*) n FROM outbox').fetchone()['n']==2
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==40
        assert conn.execute("SELECT max_admitted_gpu_millis FROM resource_pools WHERE id='gpu-image'").fetchone()['max_admitted_gpu_millis']==6000000
        jobs.terminal(conn,'workspaceA',first['id'],'cancelled')
    with transaction() as conn:
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==20
