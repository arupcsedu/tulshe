"""Independent pool pinning and DB execution-slot checks; never execute workers."""
from datetime import timedelta
import pytest
from fastapi import HTTPException
from services.api.test_operations import environment
from services.api import jobs,worker,conditioning,safety
from services.api.billing import grant
from services.api.db import transaction,now

@pytest.fixture
def resource_world(environment,monkeypatch):
    with transaction() as conn:
        conn.execute("UPDATE workspaces SET plan='team' WHERE id='workspaceA'");conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('review_project','workspaceA','Public synthetic admission fixture')");grant(conn,'workspaceA','allowance',1000,'review-grant',now()+timedelta(days=1))
    common={'available':True,'readiness':'dev_ready','qualified':False,'price_credits':20,'environment_profile':'gpu-staging','languages':['en'],'external':False,'paid_only':False,'inputs':['text'],'outputs':['video'],'parameters':{},'limits':{'max_input_tokens':8000},'resource_pool_id':'gpu-image'}
    image={**common,'id':'image-flux-klein','mode':'image','model_id':'synthetic-image','route':'native-diffusers-image','release_id':'image-review','checkpoint_digest':'a'*64,'runtime_image_digest':'sha256:'+'b'*64}
    video={**common,'id':'conditioned-review','mode':'video','model_id':'synthetic-video','route':'native-conditioned-video','release_id':'video-review','checkpoint_digest':'c'*64,'runtime_image_digest':'sha256:'+'d'*64,'conditioning_adapter_digest':'e'*64,'conditioning':{'target':'kandinsky6-image'},'limits':{**common['limits'],'max_execution_seconds':600}}
    caps=[image,video];monkeypatch.setattr(jobs,'capabilities',lambda *_a,**_k:{'capabilities':caps});monkeypatch.setattr(conditioning,'validate_quote',lambda *_a:{});monkeypatch.setattr(conditioning,'validate_accepted',lambda *_a:None);monkeypatch.setattr(safety,'check_input',lambda *_a:safety.Decision('allow','synthetic','policy-fixture','scanner-fixture',True))
    return caps

def quote(capability):
    with transaction() as conn:
        ws=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        return jobs.quote(conn,ws,{'user_id':'owner'},{'project_id':'review_project','capability_id':capability,'input':{'prompt':'Public synthetic scheduling request.'},'parameters':{}})

def admit(q,key):
    with transaction() as conn:
        ws=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone();return jobs.admit(conn,ws,{'user_id':'owner'},q['id'],key)

def test_device_pool_change_invalidates_quote_before_any_credit_hold(resource_world):
    accepted=quote('conditioned-review');assert accepted['resource_pool_id']=='gpu-image'
    resource_world[1]['resource_pool_id']='gpu-media'
    with pytest.raises(HTTPException) as caught:admit(accepted,'stale-pool')
    assert caught.value.status_code==409 and caught.value.detail['code']=='release_withdrawn'
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0

def test_image_and_conditioned_video_share_execution_slot_across_worker_queues(resource_world):
    image=admit(quote('image-flux-klein'),'image-one');video=admit(quote('conditioned-review'),'video-one')
    first=worker.claim(queue='image');assert first['id']==image['id']
    assert worker.claim(queue='long-media') is None
    with transaction() as conn:
        assert {row['pool_id'] for row in conn.execute('SELECT pool_id FROM job_capacity').fetchall()}=={'gpu-image'}
        jobs.terminal(conn,'workspaceA',image['id'],'cancelled')
    # Logical cancellation permits a claim; physical CUDA ownership remains a
    # separate runtime mutex, exercised by the independent device-drain tests.
    assert worker.claim(queue='long-media')['id']==video['id']
    with transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+image['id'],)).fetchone()['n']==1
