"""Fenced public progress is bounded event data, never private model receipts."""
import copy
import pytest
from services.api import jobs,worker
from services.api.db import transaction

def value(phase='denoising',count=1,total=80):return {'phase':phase,'completed_units':count,'total_units':total}
def claimed(world):
    admitted=world['admit'](world['quote'](),'progress-job');job=worker.claim(job_id=admitted['id']);assert job and job['_lease_token'];return job
def stored(ident):
    with transaction() as conn:return conn.execute("SELECT data FROM job_events WHERE job_id=%s AND type='progress' ORDER BY sequence",(ident,)).fetchall()
def blocked(job,progress):
    try:return worker._progress(job,progress)is False
    except worker.LeaseLost:return True

def test_duplicate_and_backward_updates_do_not_amplify_events_or_public_progress(long_world):
    job=claimed(long_world);assert worker._progress(job,value('preparing',0)) is True
    for _ in range(5):worker._progress(job,value('preparing',0))
    assert worker._progress(job,value('text_encoding',0)) is True
    assert worker._progress(job,value('denoising',7)) is True
    for progress in [value('denoising',6),value('text_encoding',7),value('denoising',8,79)]:assert blocked(job,progress)
    rows=stored(job['id']);assert len(rows)==3 and rows[-1]['data']=={'progress':value('denoising',7)}
    with transaction() as conn:
        row=jobs.get_job(conn,job['workspace_id'],job['id']);public=jobs.public_job(row,conn=conn)
        assert public['progress']==value('denoising',7)
        assert 'workspace_id' not in public['progress'] and 'job_id' not in public['progress']

@pytest.mark.parametrize('invalid',[
    value('private prompt text',1),value([],1),value({},1),value('denoising',True),value('denoising',-1),value('denoising',81),value('denoising',1,0),value('denoising',1,81),value('denoising',1.0),
    {**value(),'job_id':'foreign-job'},{**value(),'prompt':'private text'},None,[],{'phase':'denoising','completed_units':1},
])
def test_invalid_private_data_never_becomes_public_event(long_world,invalid):
    job=claimed(long_world);assert blocked(job,invalid);assert stored(job['id'])==[]

@pytest.mark.parametrize('change',['missing_token','stale_token','expired_lease','foreign_workspace','cancel_requested','terminal'])
def test_progress_requires_current_owned_live_lease_and_job_scope(long_world,change):
    job=claimed(long_world);assert worker._progress(job,value('denoising',4));changed=copy.deepcopy(job)
    with transaction() as conn:
        if change=='missing_token':changed.pop('_lease_token')
        elif change=='stale_token':conn.execute("UPDATE outbox SET lease_token='different-lease' WHERE job_id=%s",(job['id'],))
        elif change=='expired_lease':conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(job['id'],))
        elif change=='foreign_workspace':changed['workspace_id']='workspaceB'
        elif change=='cancel_requested':conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],))
        else:jobs.terminal(conn,job['workspace_id'],job['id'],'cancelled')
    assert blocked(changed,value('denoising',5));assert len(stored(job['id']))==1
    if change=='terminal':
        with transaction() as conn:assert 'progress' not in jobs.public_job(jobs.get_job(conn,job['workspace_id'],job['id']),conn=conn)

def test_same_lease_cannot_publish_another_job_or_cross_workspace_snapshot(long_world):
    first=claimed(long_world);other=long_world['admit'](long_world['quote'](workspace='workspaceB'),'other-progress-job')
    forged={**first,'id':other['id'],'workspace_id':'workspaceB'}
    assert blocked(forged,value('denoising',4));assert stored(other['id'])==[]
    with transaction() as conn:
        row=jobs.get_job(conn,'workspaceB',other['id']);assert 'progress' not in jobs.public_job(row,conn=conn)

def test_expired_or_removed_content_never_republishes_cached_progress(long_world):
    job=claimed(long_world);assert worker._progress(job,value('denoising',4))
    with transaction() as conn:
        conn.execute("UPDATE jobs SET created_at=now()-interval '1000 days' WHERE id=%s",(job['id'],))
        row=jobs.get_job(conn,job['workspace_id'],job['id']);assert 'progress' not in jobs.public_job(row,conn=conn)
