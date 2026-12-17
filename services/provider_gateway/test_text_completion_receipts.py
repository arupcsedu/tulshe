"""Compact completion authority survives response purges and legacy migrations."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import sqlite3

import httpx
import pytest

from .text_models import TextModelGateway, TextProfile, completion_digest, packed
from .test_text_models import envelope, fake_response, profile_raw


def gateway(tmp_path, *, transport=None, clock=lambda:1000):
    profile=TextProfile.model_validate(profile_raw(tmp_path))
    calls=[]
    def supplier(request):calls.append(request);return httpx.Response(200,json=fake_response())
    value=TextModelGateway({profile.id:profile},tmp_path/'state',transport=transport or httpx.MockTransport(supplier),clock=clock)
    return value,profile,calls


def test_completion_receipt_is_bound_to_scope_and_request_and_has_no_plaintext(tmp_path):
    value,profile,calls=gateway(tmp_path);body=envelope(profile)
    result=value.generate(body);receipt=value.completion_receipt(body['request_id'],body['workspace_id'])
    assert receipt=={'state':'completed','body_hash':hashlib.sha256(packed(body)).hexdigest(),
        'profile_digest':profile.digest,'completion_sha256':completion_digest(result)}
    assert set(receipt)=={'state','body_hash','profile_digest','completion_sha256'}
    assert result['text']not in [item for item in receipt.values()if isinstance(item,str)]
    assert len(calls)==1
    with pytest.raises(Exception)as missing:value.completion_receipt(body['request_id'],'other_workspace')
    assert missing.value.code=='NOT_FOUND'


def test_metadata_read_is_readonly_and_does_not_purge_expired_text(tmp_path):
    now=[1000];value,profile,_calls=gateway(tmp_path,clock=lambda:now[0]);body=envelope(profile)
    result=value.generate(body);now[0]=2000
    before=value.path.read_bytes()
    assert value.completion_receipt(body['request_id'],body['workspace_id'])['completion_sha256']==completion_digest(result)
    assert value.path.read_bytes()==before
    with sqlite3.connect(value.path)as conn:
        assert json.loads(conn.execute('SELECT response FROM operations').fetchone()[0])['text']==result['text']


def test_safety_or_retention_purge_removes_text_but_keeps_original_completion_authority(tmp_path):
    value,profile,calls=gateway(tmp_path);body=envelope(profile)
    result=value.generate(body);before=value.completion_receipt(body['request_id'],body['workspace_id'])
    with value.connect()as conn:
        conn.execute('UPDATE operations SET response=NULL,expires=0 WHERE workspace=? AND request=?',
                     (body['workspace_id'],body['request_id']))
    value.sweep()
    assert value.completion_receipt(body['request_id'],body['workspace_id'])==before
    assert value.status(body['request_id'],body['workspace_id'])['text']is None
    restarted=TextModelGateway({profile.id:profile},tmp_path/'state',transport=httpx.MockTransport(lambda _r:pytest.fail('no upstream retry')))
    assert restarted.completion_receipt(body['request_id'],body['workspace_id'])['completion_sha256']==completion_digest(result)
    assert len(calls)==1


@pytest.mark.parametrize('mutation',['text','model','usage','finish','provider_usage'])
def test_forged_self_consistent_result_has_no_authoritative_completion_receipt(tmp_path,mutation):
    value,profile,_calls=gateway(tmp_path);body=envelope(profile);result=value.generate(body);forged=deepcopy(result)
    if mutation=='text':forged['text']='An invented answer.'
    elif mutation=='model':forged['model_id']='other-approved-alias'
    elif mutation=='usage':forged['usage']={'prompt_tokens':3,'completion_tokens':2,'total_tokens':5}
    elif mutation=='finish':forged['finish_reason']='length'
    else:forged['provider_usage']={'provider':'google','cached_input_tokens':999}
    assert completion_digest(forged)!=value.completion_receipt(body['request_id'],body['workspace_id'])['completion_sha256']


def test_legacy_completed_rows_keep_private_status_without_gaining_public_completion_authority(tmp_path):
    profile=TextProfile.model_validate(profile_raw(tmp_path));body=envelope(profile)
    result={'schema_version':'1.0.0','request_id':body['request_id'],'workspace_id':body['workspace_id'],
            'profile_id':profile.id,'model_id':profile.model_id,'state':'completed','text':'Legacy private result',
            'usage':{'prompt_tokens':3,'completion_tokens':4,'total_tokens':7},'finish_reason':'stop'}
    folder=tmp_path/'state';folder.mkdir(mode=0o700);path=folder/'text-operations.sqlite'
    with sqlite3.connect(path)as db:
        db.execute('CREATE TABLE operations(workspace TEXT,request TEXT,body_hash TEXT,profile_digest TEXT,profile_id TEXT,state TEXT,reserved_tokens INTEGER,response TEXT,expires REAL,PRIMARY KEY(workspace,request))')
        db.execute('INSERT INTO operations VALUES(?,?,?,?,?,?,?,?,?)',(body['workspace_id'],body['request_id'],
            hashlib.sha256(packed(body)).hexdigest(),profile.digest,profile.id,'completed',20,json.dumps(result),9999999999))
    path.chmod(0o600)
    value=TextModelGateway({profile.id:profile},folder,transport=httpx.MockTransport(lambda _r:pytest.fail('never retry legacy completion')))
    assert value.status(body['request_id'],body['workspace_id'])==result
    assert value.generate(body)==result
    assert value.completion_receipt(body['request_id'],body['workspace_id'])['completion_sha256']is None


def test_completed_state_digest_and_counter_release_commit_atomically(tmp_path):
    value,profile,calls=gateway(tmp_path);body=envelope(profile)
    with value.connect()as conn:
        conn.execute("CREATE TRIGGER reject_completion BEFORE UPDATE ON operations WHEN NEW.state='completed' BEGIN SELECT RAISE(ABORT,'fixture transaction failure'); END")
    with pytest.raises(sqlite3.IntegrityError):value.generate(body)
    receipt=value.completion_receipt(body['request_id'],body['workspace_id'])
    assert receipt['state']=='dispatching' and receipt['completion_sha256']is None
    with value.connect()as conn:
        assert conn.execute('SELECT output_tokens FROM profiles').fetchone()[0]==20
    assert value.generate(body)['state']=='unknown' and len(calls)==1


def test_unknown_or_interrupted_dispatch_does_not_gain_completion_authority(tmp_path):
    def supplier(request):raise httpx.ReadTimeout('fixture uncertainty',request=request)
    value,profile,_=gateway(tmp_path,transport=httpx.MockTransport(supplier));body=envelope(profile)
    assert value.generate(body)['state']=='unknown'
    receipt=value.completion_receipt(body['request_id'],body['workspace_id'])
    assert receipt['state']=='unknown' and receipt['completion_sha256']is None


def test_concurrent_constructors_serialize_the_additive_receipt_migration(tmp_path):
    profile=TextProfile.model_validate(profile_raw(tmp_path));folder=tmp_path/'state'
    def create(_):
        value=TextModelGateway({profile.id:profile},folder)
        with value.connect()as conn:return [row['name']for row in conn.execute('PRAGMA table_info(operations)')]
    with ThreadPoolExecutor(max_workers=3)as pool:columns=list(pool.map(create,range(3)))
    assert all(names.count('completion_sha256')==1 for names in columns)
