"""Deletion/expiry removes private content without altering financial receipts."""
import hashlib
from datetime import timedelta
from . import assets,safety,worker
from .db import transaction,now,jsonb
from .test_publication_safety import actor,queued_fixture

def allow(monkeypatch):
    monkeypatch.setattr(safety,'scan',lambda *args,**kwargs:safety.Decision('allow','allowed','synthetic-retention-v1','synthetic-scanner-v1',True))

def test_deleted_project_erases_content_preserving_settlement(actor,monkeypatch):
    allow(monkeypatch);client,login,workspace=actor
    job=queued_fixture(client,login,workspace);worker.execute(job)
    with transaction() as conn:
        before=conn.execute('SELECT id,operation_id,metadata FROM journals WHERE job_id=%s ORDER BY id',(job['id'],)).fetchall()
    assert client.delete('/v1/projects/'+job['project_id']).status_code==200
    from .retention import cleanup
    assert cleanup()['jobs']==1
    assert cleanup()['jobs']==0
    with transaction() as conn:
        erased=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
        assert erased['output_text']=='' and erased['result'] is None and erased['payload']['input']=={'prompt':'','asset_ids':[]}
        assert erased['payload']['release_id']==job['payload']['release_id'] and erased['charged_credits']==20
        assert not conn.execute('SELECT 1 FROM job_events WHERE job_id=%s',(job['id'],)).fetchone()
        assert conn.execute('SELECT id,operation_id,metadata FROM journals WHERE job_id=%s ORDER BY id',(job['id'],)).fetchall()==before
        assert conn.execute('SELECT name,timeline FROM projects WHERE id=%s',(job['project_id'],)).fetchone()=={'name':'Deleted project','timeline':{}}

def test_expiry_masks_replay_before_cleanup_and_archive_preserves_content(actor,monkeypatch):
    allow(monkeypatch);client,login,workspace=actor
    from . import jobs
    with monkeypatch.context() as clock:
        clock.setattr(jobs,'now',lambda:now()-timedelta(days=35))
        old=queued_fixture(client,login,workspace);worker.execute(old)
    archived=queued_fixture(client,login,workspace);worker.execute(archived)
    with transaction() as conn:
        conn.execute("UPDATE jobs SET created_at=now()-interval '35 days' WHERE id=%s",(old['id'],))
        conn.execute('UPDATE projects SET is_archived=true WHERE id=%s',(archived['project_id'],))
    snapshot=client.get('/v1/jobs/'+old['id']).json()
    assert snapshot['result'] is None and snapshot['output_text']=='' and snapshot['error']['code']=='job_content_expired'
    assert client.get('/v1/jobs/'+old['id']+'/events?follow=false').status_code==410
    from .retention import cleanup
    assert cleanup()['jobs']==1
    assert client.get('/v1/jobs/'+archived['id']).json()['output_text']

def test_old_plaintext_conversion_recovers_cleanup_and_preserves_exact_bytes(actor,monkeypatch):
    allow(monkeypatch);client,_,workspace=actor
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','0')
    clear=b'Public synthetic old plaintext asset.\n';checksum=hashlib.sha256(clear).hexdigest()
    project=client.post('/v1/projects',json={'name':'Envelope conversion fixture'}).json()
    reserved=client.post('/v1/assets/uploads',json={'project_id':project['id'],'filename':'public.txt','mime_type':'text/plain','size_bytes':len(clear),'sha256':checksum}).json()
    assert client.put(reserved['upload_url'],content=clear,headers={'Content-Type':'text/plain'}).status_code==200
    response=client.post('/v1/assets/'+reserved['asset']['id']+'/complete',json={});assert response.status_code==200,response.text
    with transaction() as conn:old=conn.execute('SELECT * FROM assets WHERE id=%s',(reserved['asset']['id'],)).fetchone()
    old_path=assets.path_for(old);assert old_path.read_bytes()==clear
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1')
    from . import rekey_assets
    real_cleanup=rekey_assets.cleanup_previous
    def interrupted(*args):raise OSError('Synthetic crash after committed conversion')
    monkeypatch.setattr(rekey_assets,'cleanup_previous',interrupted)
    try:rekey_assets.convert()
    except OSError:pass
    else:raise AssertionError('Synthetic cleanup interruption must surface')
    with transaction() as conn:new=conn.execute('SELECT * FROM assets WHERE id=%s',(old['id'],)).fetchone()
    assert new['object_key']!=old['object_key'] and old['object_key'] in new['metadata']['previous_object_keys']
    assert old_path.exists() and assets.path_for(new).read_bytes().startswith(b'TULSHEE1')
    with assets.plaintext(new) as path:assert path.read_bytes()==clear
    monkeypatch.setattr(rekey_assets,'cleanup_previous',real_cleanup)
    assert real_cleanup()==1 and not old_path.exists()
    assert rekey_assets.convert()['converted']==0
    delivered=client.get(client.get('/v1/assets/'+old['id']+'/download').json()['url'])
    assert delivered.status_code==200 and delivered.content==clear
