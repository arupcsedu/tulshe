import hashlib,io,wave
from fastapi.testclient import TestClient
from .main import app
from .test_publication_safety import actor
from . import safety
from .db import transaction

def test_branch_copies_exact_bytes_remaps_timeline_and_keeps_deletion_lineage(actor,monkeypatch):
    client,_,workspace=actor
    monkeypatch.setattr(safety,'scan',lambda *args,**kwargs:safety.Decision('allow','allowed','synthetic-branch-v1','synthetic-scanner-v1',True))
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1')
    project=client.post('/v1/projects',json={'name':'Original timeline'}).json()
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as output:output.setnchannels(1);output.setsampwidth(2);output.setframerate(8000);output.writeframes(b'\0\0'*8000)
    clear=buffer.getvalue();reserve=client.post('/v1/assets/uploads',json={'project_id':project['id'],'filename':'original.wav','mime_type':'audio/wav','size_bytes':len(clear),'sha256':hashlib.sha256(clear).hexdigest()}).json();original=reserve['asset']['id']
    assert client.put(reserve['upload_url'],content=clear,headers={'Content-Type':'audio/wav'}).status_code==200
    assert client.post('/v1/assets/'+original+'/complete',json={}).status_code==200
    timeline={'clips':[{'asset_id':original,'duration_ms':500}],'master_asset_id':original,'width':256,'height':256}
    assert client.put('/v1/projects/'+project['id']+'/timeline',json={'base_revision':1,'timeline':timeline}).status_code==200
    assert client.patch('/v1/projects/'+project['id'],json={'name':'Renamed original'}).status_code==200
    # Historical name-only revisions from the earlier foundation are supported.
    with transaction() as conn:
        conn.execute("UPDATE project_history SET snapshot=snapshot-'timeline' WHERE project_id=%s AND revision=3",(project['id'],))
        balance=conn.execute('SELECT available,held FROM credit_lots WHERE workspace_id=%s ORDER BY id',(workspace,)).fetchall()
    response=client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Branched edit','revision':3});assert response.status_code==201,response.text
    branch=response.json();copied=branch['asset_mapping'][original]
    assert branch['parent_project_id']==project['id'] and branch['parent_revision']==3
    assert copied!=original and branch['timeline']['clips'][0]['asset_id']==copied and branch['timeline']['master_asset_id']==copied
    assert client.get(client.get('/v1/assets/'+copied+'/download').json()['url']).content==clear
    with transaction() as conn:
        row=conn.execute('SELECT * FROM assets WHERE id=%s',(copied,)).fetchone();old=conn.execute('SELECT * FROM assets WHERE id=%s',(original,)).fetchone()
        assert row['expires_at']<=old['expires_at'] and row['metadata']['encryption'] and row['checksum']==old['checksum']
        assert conn.execute('SELECT available,held FROM credit_lots WHERE workspace_id=%s ORDER BY id',(workspace,)).fetchall()==balance
    assert client.delete('/v1/projects/'+project['id']).status_code==200
    assert client.get('/v1/projects/'+branch['id']).status_code==200
    assert client.get('/v1/assets/'+copied).status_code==404

def test_cross_workspace_branch_and_invalid_revision_or_name_are_denied(actor):
    client,_,_=actor
    project=client.post('/v1/projects',json={'name':'Private branch source'}).json()
    assert client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Missing','revision':99}).status_code==404
    assert client.post('/v1/projects/'+project['id']+'/branches',json={'name':'  '}).status_code==422
    with TestClient(app) as other:
        login=other.post('/v1/auth/dev-session',json={'user_id':'user_bob'}).json()
        other.headers.update({'Authorization':'Bearer '+login['token'],'X-Workspace-ID':'workspace_beta'})
        assert other.post('/v1/projects/'+project['id']+'/branches',json={'name':'Denied'}).status_code==404
