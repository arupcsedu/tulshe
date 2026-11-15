"""Independent full-content portability and branch transaction boundaries."""
from contextlib import contextmanager
from datetime import timedelta
import hashlib,io,json,time,zipfile
from pathlib import Path
import pytest
from services.api import assets,data_export,jobs,worker
from services.api.db import now
from q19.test_publication_controls import upload


def test_zip_contains_only_current_authorized_original_bytes_and_scrubs_all_temporary_files(isolated):
    h=isolated;job=h.queued();worker.execute(job);payload=b'Independent original portability marker.'
    asset=upload(h,payload,project={'id':job['project_id']})
    _,_,foreign=h.new_actor();assert h.client.post('/v1/auth/step-up',headers=foreign).status_code==200
    assert h.client.get('/v1/account/export/archive?workspace_id='+h.workspace_id,headers=foreign).status_code==404
    response=h.client.get('/v1/account/export/archive?project_id='+job['project_id'])
    assert response.status_code==200,response.text[:300]
    assert response.headers['content-type']=='application/zip' and 'no-store' in response.headers['cache-control']
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names=archive.namelist();assert set(names)=={'account.json','assets/'+asset['id']+'.txt'}
        assert all(not Path(name).is_absolute() and '..' not in Path(name).parts for name in names)
        content=json.loads(archive.read('account.json'));assert content['user_id']==h.user_id
        assert content['jobs'][0]['input']['prompt']==job['payload']['input']['prompt']
        assert content['jobs'][0]['result']['text'] and any(row['type']=='token' for row in content['job_events'])
        assert archive.read('assets/'+asset['id']+'.txt')==payload
        for forbidden in ['token_hash','encrypted_token','csrf_token','object_key','revocation_secret']:
            assert forbidden not in json.dumps(content)
    assert list(h.clear_root.iterdir())==[]


def test_export_expired_job_cannot_recover_a_prompt_masked_by_normal_status(isolated,monkeypatch):
    h=isolated
    with monkeypatch.context() as historical:
        historical.setattr(jobs,'now',lambda:now()-timedelta(days=200))
        job=h.queued();worker.execute(job)
    with h.db() as conn:conn.execute("UPDATE jobs SET created_at=now()-interval '200 days' WHERE id=%s",(job['id'],))
    assert h.client.get('/v1/jobs/'+job['id']).json()['error']['code']=='job_content_expired'
    response=h.client.get('/v1/account/export');assert response.status_code==200,response.text
    exported=next(row for row in response.json()['jobs'] if row['id']==job['id'])
    assert exported['input'] is None and exported['result'] is None and exported['output_text']==''
    assert not [row for row in response.json()['job_events'] if row['job_id']==job['id']]


@pytest.mark.parametrize('change',['session','membership','asset'])
def test_archive_rechecks_authority_and_asset_after_slow_reads_and_removes_unreleased_zip(isolated,monkeypatch,change):
    h=isolated;asset=upload(h,b'Private bounded export race fixture.');original=assets.plaintext;triggered=[]
    @contextmanager
    def changed(row):
        with original(row) as clear:
            if not triggered:
                triggered.append(True)
                with h.db() as conn:
                    if change=='session':conn.execute('UPDATE sessions SET revoked_at=now() WHERE token_hash=%s',(hashlib.sha256(h.session['token'].encode()).hexdigest(),))
                    elif change=='membership':conn.execute('DELETE FROM memberships WHERE workspace_id=%s AND user_id=%s',(h.workspace_id,h.user_id))
                    else:conn.execute("UPDATE assets SET status='deleted' WHERE id=%s",(asset['id'],))
            yield clear
    monkeypatch.setattr(assets,'plaintext',changed)
    response=h.client.get('/v1/account/export/archive')
    assert response.status_code in {401,404,409},response.text
    assert triggered and list(h.clear_root.iterdir())==[]


def test_archive_large_file_limit_is_checked_before_decrypt_and_failure_leaves_no_zip(isolated,monkeypatch):
    h=isolated;upload(h,b'A'*4096);monkeypatch.setattr(data_export,'MAX_BYTES',2048)
    def forbidden(*args,**kwargs):raise AssertionError('Over-budget export began decrypting')
    monkeypatch.setattr(assets,'plaintext',forbidden)
    response=h.client.get('/v1/account/export/archive')
    assert response.status_code==413 and response.json()['error']['code']=='data_export_too_large'
    assert list(h.clear_root.iterdir())==[]


def test_archive_requires_fresh_stepup_and_memory_backed_private_storage(isolated,monkeypatch,tmp_path):
    h=isolated
    with h.db() as conn:conn.execute('DELETE FROM session_stepups WHERE token_hash=%s',(hashlib.sha256(h.session['token'].encode()).hexdigest(),))
    assert h.client.get('/v1/account/export/archive').status_code==403
    assert h.client.post('/v1/auth/step-up').status_code==200
    monkeypatch.setenv('TULSHE_PLAINTEXT_TMPDIR',str(tmp_path/'on-disk'))
    response=h.client.get('/v1/account/export/archive');assert response.status_code==503,response.text
    assert not (tmp_path/'on-disk').exists()


def test_branch_pins_historical_timeline_remaps_metadata_and_deletes_descendant_bytes_access(isolated):
    h=isolated;project=h.project();first=upload(h,b'Independent immutable branch bytes.',project=project)
    assert h.client.patch('/v1/projects/'+project['id'],json={'name':'Later source revision'}).status_code==200
    before=h.client.get('/v1/billing/credits').json()
    branch=h.client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Independent branch','revision':1})
    assert branch.status_code==201,branch.text
    value=branch.json();copy=value['asset_mapping'][first['id']]
    assert value['parent_project_id']==project['id'] and value['parent_revision']==1
    assert value['timeline']['clips']==[] and copy!=first['id']
    with h.db() as conn:
        copied=conn.execute('SELECT * FROM assets WHERE id=%s',(copy,)).fetchone();old=conn.execute('SELECT * FROM assets WHERE id=%s',(first['id'],)).fetchone()
        manifest=copied['metadata']['manifest'];assert manifest['asset_id']==copy and manifest['project_id']==value['id']
        assert manifest['source_assets']==[{'asset_id':first['id'],'sha256':first['sha256']}]
        assert copied['expires_at']<=old['expires_at'] and copied['metadata']['encryption'] and copied['checksum']==old['checksum']
        assert copied['metadata']['encryption']['plaintext_sha256']==first['sha256']
    link=h.client.get('/v1/assets/'+copy+'/download').json()['url'];assert h.client.get(link).content==b'Independent immutable branch bytes.'
    nested=h.client.post('/v1/projects/'+value['id']+'/branches',json={'name':'Descendant branch'});assert nested.status_code==201,nested.text
    descendant=nested.json()['asset_mapping'][copy]
    assert h.client.get('/v1/billing/credits').json()==before
    assert h.client.delete('/v1/projects/'+project['id']).status_code==200
    assert h.client.get('/v1/projects/'+value['id']).status_code==200
    for ident in [copy,descendant]:assert h.client.get('/v1/assets/'+ident+'/download').status_code==404
    assert h.client.get(link).status_code==404


def test_branch_copy_failure_rolls_back_rows_ciphertexts_and_private_scratch(isolated,monkeypatch):
    h=isolated;project=h.project();upload(h,b'First immutable source.',project=project);upload(h,b'Second immutable source.',project=project)
    before={path for path in (h.root/'objects').rglob('*') if path.is_file()};original=assets.persist_validated;calls=[]
    def fail_second(*args,**kwargs):
        calls.append(True)
        if len(calls)==2:raise OSError('Synthetic interrupted second private object write')
        return original(*args,**kwargs)
    monkeypatch.setattr(assets,'persist_validated',fail_second)
    response=h.client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Interrupted copy'})
    assert response.status_code==500 and 'Synthetic interrupted' not in response.text
    with h.db() as conn:
        assert conn.execute('SELECT count(*) n FROM projects WHERE workspace_id=%s',(h.workspace_id,)).fetchone()['n']==1
        assert conn.execute('SELECT count(*) n FROM assets WHERE workspace_id=%s',(h.workspace_id,)).fetchone()['n']==2
    assert {path for path in (h.root/'objects').rglob('*') if path.is_file()}==before
    assert list(h.clear_root.iterdir())==[]


def test_branch_rejects_foreign_scope_bad_revision_and_unbounded_asset_batch(isolated):
    h=isolated;project=h.project();_,_,foreign=h.new_actor()
    assert h.client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Foreign'},headers=foreign).status_code==404
    assert h.client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Missing revision','revision':999}).status_code==404
    assert h.client.post('/v1/projects/'+project['id']+'/branches',json={'name':'  '}).status_code==422
    with h.db() as conn:
        for index in range(101):conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at) VALUES(%s,%s,%s,'ready','bounded.txt','text/plain',1,%s,%s,now()+interval '1 day')",('qa-branch-'+str(index),h.workspace_id,project['id'],'a'*64,'qa-copy-object-'+str(index)))
    response=h.client.post('/v1/projects/'+project['id']+'/branches',json={'name':'Too large'})
    assert response.status_code==413 and response.json()['error']['code']=='project_copy_too_large'
    assert list(h.clear_root.iterdir())==[]
