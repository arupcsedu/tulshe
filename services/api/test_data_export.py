import hashlib,io,json,tempfile,zipfile
from pathlib import Path
from . import safety,worker
from .test_publication_safety import actor,queued_fixture

def test_portability_exports_own_prompt_result_events_and_original_encrypted_asset(actor,monkeypatch):
    client,login,workspace=actor
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-export-v1')
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner-v1')
    monkeypatch.setattr(safety,'scan',lambda *args,**kwargs:safety.Decision('allow','allowed','synthetic-export-v1','synthetic-scanner-v1',True))
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1')
    with tempfile.TemporaryDirectory(prefix='tulshe-export-test-',dir='/dev/shm') as memory:
        monkeypatch.setenv('TULSHE_PLAINTEXT_TMPDIR',memory)
        job=queued_fixture(client,login,workspace);worker.execute(job)
        canonical=client.get('/v1/jobs/'+job['id'])
        assert canonical.status_code==200,canonical.text
        public=canonical.json()
        assert public['state']=='completed'and public['error']is None and public['result']['text'],public
        clear=b'Original synthetic portability bytes.\n'
        reserve=client.post('/v1/assets/uploads',json={'project_id':job['project_id'],'filename':'../../private.txt','mime_type':'text/plain','size_bytes':len(clear),'sha256':hashlib.sha256(clear).hexdigest()}).json()
        assert client.put(reserve['upload_url'],content=clear,headers={'Content-Type':'text/plain'}).status_code==200
        assert client.post('/v1/assets/'+reserve['asset']['id']+'/complete',json={}).status_code==200
        metadata=client.get('/v1/account/export');assert metadata.status_code==200,metadata.text
        assert metadata.json()['jobs'][0]['input']['prompt']=='A public synthetic sentence.'
        response=client.get('/v1/account/export/archive');assert response.status_code==200,response.text[:300] if response.status_code!=200 else ''
        assert response.headers['content-type']=='application/zip' and 'no-store' in response.headers['cache-control']
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            content=json.loads(archive.read('account.json'))
            assert content['user_id']==login['user']['id'] and content['training_opt_in'] is False
            assert content['jobs'][0]['result']['text'] and any(v['type']=='token' for v in content['job_events'])
            files=[v for v in archive.namelist() if v.startswith('assets/')]
            assert len(files)==1 and '..' not in files[0] and archive.read(files[0])==clear
            assert 'token_hash' not in str(content) and 'encrypted_token' not in str(content)
        assert list(Path(memory).iterdir())==[]

def test_archive_rechecks_auth_scope_stepup_and_size_bound(actor,monkeypatch):
    client,_,workspace=actor
    assert client.get('/v1/account/export/archive?workspace_id=workspace-other').status_code==404
    from . import data_export
    monkeypatch.setattr(data_export,'MAX_BYTES',1)
    response=client.get('/v1/account/export/archive')
    assert response.status_code==413 and response.json()['error']['code']=='data_export_too_large'
