from pathlib import Path
import hashlib
from fastapi import HTTPException
import pytest
from .test_publication_safety import actor,queued_fixture
from . import safety,worker,rights
from .db import transaction,jsonb
from ml import test_lineage as lineage_fixtures
from ml.lineage import LineageStore
from ml.pretrained_registry import Registry


def dependency(tmp_path,source,account=None):
    lineage=LineageStore(tmp_path/'lineage');registry=Registry(tmp_path/'registry');helper=lineage_fixtures.LineageTests()
    manifest,objects=helper.dataset(source=source,account=account);dataset=lineage.register_dataset(manifest,objects);release='pretrained-release-'+'8'*16
    helper.registered(registry,dataset,release);lineage.index_release(registry,release,dataset,'public-synthetic')
    return lineage,registry,release


def test_asset_withdrawal_masks_history_before_outbox_retry_and_retires_signed_release(actor,monkeypatch,tmp_path):
    client,login,workspace=actor
    monkeypatch.setattr(safety,'scan',lambda *args,**kwargs:safety.Decision('allow','allowed','synthetic-rights-v1','synthetic-scanner-v1',True))
    job=queued_fixture(client,login,workspace);worker.execute(job)
    clear=b'Original synthetic rights source.\n'
    reservation=client.post('/v1/assets/uploads',json={'project_id':job['project_id'],'filename':'rights.txt','mime_type':'text/plain','size_bytes':len(clear),'sha256':hashlib.sha256(clear).hexdigest()}).json();source=reservation['asset']['id']
    assert client.put(reservation['upload_url'],content=clear,headers={'Content-Type':'text/plain'}).status_code==200
    assert client.post('/v1/assets/'+source+'/complete',json={}).status_code==200
    lineage,registry,release=dependency(tmp_path,source)
    monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(lineage.root));monkeypatch.setenv('TULSHE_TRAINED_REGISTRY',str(registry.root))
    with transaction() as conn:
        payload={**job['payload'],'route':'trained-smollm-cpu','release_id':release}
        conn.execute('UPDATE jobs SET payload=%s WHERE id=%s',(jsonb(payload),job['id']))
        journals=conn.execute('SELECT id,operation_id,metadata FROM journals WHERE job_id=%s ORDER BY id',(job['id'],)).fetchall()
    assert client.get('/v1/jobs/'+job['id']).json()['output_text']
    assert client.delete('/v1/assets/'+source).status_code==200
    result=client.get('/v1/jobs/'+job['id']).json()
    assert result['result'] is None and result['output_text']=='' and result['error']['code']=='result_withdrawn'
    assert client.get('/v1/jobs/'+job['id']+'/events?follow=false').status_code==503
    assert not lineage.is_withdrawn(release)  # Database event blocks before the file consumer runs.
    with transaction() as conn:
        assert rights.withdrawn(conn,payload)
        with pytest.raises(HTTPException) as denied:rights.assert_allowed(conn,payload)
        assert denied.value.detail['code']=='release_retired'
    assert rights.cleanup()==1 and lineage.is_withdrawn(release)
    assert rights.cleanup()==0
    with transaction() as conn:
        assert conn.execute('SELECT id,operation_id,metadata FROM journals WHERE job_id=%s ORDER BY id',(job['id'],)).fetchall()==journals
        assert conn.execute('SELECT state FROM rights_withdrawals WHERE subject_id=%s',(source,)).fetchone()['state']=='done'
    assert release in registry.state()['retired']


def test_account_withdrawal_is_durable_and_unrelated_public_release_is_unaffected(actor,monkeypatch,tmp_path):
    client,login,_=actor
    lineage,registry,release=dependency(tmp_path,'synthetic-account-source',login['user']['id'])
    monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(lineage.root));monkeypatch.setenv('TULSHE_TRAINED_REGISTRY',str(registry.root))
    assert client.delete('/v1/account').status_code==200
    with transaction() as conn:
        assert rights.withdrawn(conn,{'route':'trained-smollm-cpu','release_id':release})
        assert not rights.withdrawn(conn,{'route':'trained-smollm-cpu','release_id':'pretrained-release-'+'9'*16})
    assert rights.cleanup()==1 and lineage.is_withdrawn(release)
    assert release in registry.state()['retired']
