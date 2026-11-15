"""P2 local and real S3-compatible multipart integrity and capability isolation."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from psycopg import sql
from psycopg.conninfo import make_conninfo
from urllib.parse import urlsplit,urlunsplit
import httpx
import psycopg
import pytest
from q0.test_public_api import error_code

PART=5*1024*1024
PAYLOAD=b'Independent synthetic resumable plaintext.\n'*(PART//44+4)
PAYLOAD=(PAYLOAD+b'Q'*(PART+53))[:PART+53]


def reserve(owner,payload=PAYLOAD,**changes):
    project=owner.create_project()
    body={'project_id':project['id'],'filename':'synthetic-parts.txt','mime_type':'text/plain','size_bytes':len(payload),'sha256':hashlib.sha256(payload).hexdigest(),'multipart':True,**changes}
    response=owner.request('POST','/v1/assets/uploads',json=body)
    assert response.status_code==201,response.text
    result=response.json()
    assert result['multipart']['total_parts']==(len(payload)+PART-1)//PART
    assert result['multipart']['part_size_bytes']==PART and result['upload_url']==''
    return result


def part_link(owner,ident,number):
    response=owner.request('POST',f'/v1/assets/{ident}/parts/{number}/url')
    assert response.status_code==200,response.text
    return response.json()


def put(link,payload):
    return httpx.put(link['url'],content=payload,headers=link.get('headers',{}),timeout=30)


def finish_and_check(owner,reservation,payload=PAYLOAD):
    ident=reservation['asset']['id']
    observed=owner.request('GET',f'/v1/assets/{ident}/parts')
    assert observed.status_code==200,observed.text
    data=observed.json()
    assert [p['part_number'] for p in data['parts']]==[1,2]
    assert [p['size_bytes'] for p in data['parts']]==[PART,len(payload)-PART]
    parts=[{'part_number':p['part_number'],'etag':p['etag']} for p in data['parts']]
    done=owner.request('POST',f'/v1/assets/{ident}/complete',json={'sha256':hashlib.sha256(payload).hexdigest(),'parts':parts})
    assert done.status_code==200 and done.json()['state']=='ready',done.text
    assert owner.request('POST',f'/v1/assets/{ident}/complete',json={}).json()['state']=='ready'
    link=owner.request('GET',f'/v1/assets/{ident}/download')
    assert link.status_code==200,link.text
    delivered=httpx.get(link.json()['url'],timeout=30)
    assert delivered.status_code==200,delivered.text
    assert delivered.content==payload
    assert hashlib.sha256(delivered.content).hexdigest()==done.json()['sha256']
    assert ident not in [x['asset']['id'] for x in owner.request('GET','/v1/assets/uploads').json()['items']]
    return ident


def test_local_parts_resume_out_of_order_retry_and_exact_manifest(wallet_factory):
    owner=wallet_factory();reservation=reserve(owner);ident=reservation['asset']['id']
    assert ident in [x['asset']['id'] for x in owner.request('GET','/v1/assets/uploads').json()['items']]
    second=part_link(owner,ident,2)
    assert put(second,PAYLOAD[PART:]).status_code==200
    assert put(second,PAYLOAD[PART:]).status_code==200
    incomplete=owner.request('POST',f'/v1/assets/{ident}/complete',json={})
    assert incomplete.status_code==409 and error_code(incomplete)=='upload_incomplete',incomplete.text
    first=part_link(owner,ident,1)
    assert put(first,PAYLOAD[:PART]).status_code==200
    invalid=owner.request('POST',f'/v1/assets/{ident}/complete',json={'parts':[{'part_number':1,'etag':'"invented"'},{'part_number':2,'etag':'"invented"'}]})
    assert invalid.status_code==409 and error_code(invalid)=='part_manifest_mismatch',invalid.text
    finish_and_check(owner,reservation)
    assert put(first,PAYLOAD[:PART]).status_code==409
    assert owner.request('POST',f'/v1/assets/{ident}/abort').status_code==409


def test_part_size_conflicts_bad_tokens_and_cross_tenant_fail_before_publication(wallet_factory):
    owner,other=wallet_factory(),wallet_factory();reservation=reserve(owner);ident=reservation['asset']['id']
    for suffix in ['parts','parts/1/url','abort','complete']:
        method='GET' if suffix=='parts' else 'POST'
        denied=other.request(method,f'/v1/assets/{ident}/{suffix}',**({'json':{}} if suffix=='complete' else {}))
        assert denied.status_code==404,denied.text
    for number in [0,3,-1]:
        assert owner.request('POST',f'/v1/assets/{ident}/parts/{number}/url').status_code==422
    link=part_link(owner,ident,2)
    assert put(link,PAYLOAD[PART:][:-1]).status_code==422
    assert put(link,PAYLOAD[PART:]+b'X').status_code==413
    assert put(link,PAYLOAD[PART:]).status_code==200
    assert put(link,b'X'*len(PAYLOAD[PART:])).status_code==409
    forged={**link,'url':link['url'].replace('/parts/2/','/parts/1/')}
    assert put(forged,PAYLOAD[:PART]).status_code==403
    assert owner.request('GET',f'/v1/assets/{ident}/download').status_code==409
    assert owner.request('POST',f'/v1/assets/{ident}/abort').status_code==200
    assert put(link,PAYLOAD[PART:]).status_code==409


def test_whole_object_checksum_denies_mixed_valid_parts(wallet_factory):
    owner=wallet_factory();reservation=reserve(owner);ident=reservation['asset']['id']
    assert put(part_link(owner,ident,1),b'Z'*PART).status_code==200
    assert put(part_link(owner,ident,2),PAYLOAD[PART:]).status_code==200
    completed=owner.request('POST',f'/v1/assets/{ident}/complete',json={})
    assert completed.status_code==200 and completed.json()['state']=='rejected',completed.text
    assert owner.request('GET',f'/v1/assets/{ident}/download').status_code==409


def test_expired_upload_denies_renewed_part_and_completion(wallet_factory,verification_dsn):
    owner=wallet_factory();reservation=reserve(owner);ident=reservation['asset']['id'];link=part_link(owner,ident,1)
    with psycopg.connect(verification_dsn) as conn:conn.execute("UPDATE upload_sessions SET expires_at=now()-interval '1 second' WHERE asset_id=%s",(ident,))
    assert owner.request('POST',f'/v1/assets/{ident}/parts/1/url').status_code==410
    assert owner.request('POST',f'/v1/assets/{ident}/complete',json={}).status_code==410
    assert put(link,PAYLOAD[:PART]).status_code==410


def test_concurrent_same_part_replay_converges_and_completion_is_immutable(wallet_factory):
    owner=wallet_factory();reservation=reserve(owner);ident=reservation['asset']['id'];link=part_link(owner,ident,1)
    with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:put(link,PAYLOAD[:PART]),range(2)))
    assert [r.status_code for r in responses]==[200,200],[(r.status_code,r.text) for r in responses]
    assert put(part_link(owner,ident,2),PAYLOAD[PART:]).status_code==200
    with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:owner.request('POST',f'/v1/assets/{ident}/complete',json={}),range(2)))
    assert all(r.status_code==200 and r.json()['state']=='ready' for r in responses),[(r.status_code,r.text) for r in responses]


def test_catalog_and_server_advertise_one_effective_upload_ceiling(wallet_factory):
    owner=wallet_factory();feed=owner.request('GET','/v1/capabilities').json();ceiling=feed['uploads']['max_size_bytes']
    assert ceiling==20*1024*1024
    response=owner.request('POST','/v1/assets/uploads',json={'project_id':owner.create_project()['id'],'filename':'too-large.txt','mime_type':'text/plain','size_bytes':ceiling+1,'sha256':'0'*64,'multipart':True})
    assert response.status_code==422,response.text


def test_real_s3_parts_resume_and_signed_puts_publish_same_hash(s3_owner):
    owner=s3_owner;reservation=reserve(owner);ident=reservation['asset']['id']
    first,second=part_link(owner,ident,1),part_link(owner,ident,2)
    assert 'X-Amz-Signature' in first['url'] and 'uploadId=' in first['url']
    assert put(second,PAYLOAD[PART:]).status_code==200
    assert owner.request('POST',f'/v1/assets/{ident}/complete',json={}).status_code==409
    assert put(first,PAYLOAD[:PART]).status_code==200
    assert put(first,PAYLOAD[:PART]).status_code==200
    finish_and_check(owner,reservation)


def test_real_s3_multipart_abort_is_idempotent_and_late_presign_bytes_are_reaped(s3_owner,verification_dsn,tmp_path,monkeypatch):
    owner=s3_owner;reservation=reserve(owner);ident=reservation['asset']['id'];link=part_link(owner,ident,1)
    assert put(link,PAYLOAD[:PART]).status_code==200
    assert owner.request('POST',f'/v1/assets/{ident}/abort').status_code==200
    assert owner.request('POST',f'/v1/assets/{ident}/abort').status_code==200
    assert owner.request('POST',f'/v1/assets/{ident}/complete',json={}).status_code==404
    assert owner.request('POST',f'/v1/assets/{ident}/parts/2/url').status_code==404
    late=put(link,PAYLOAD[:PART])
    assert late.status_code in {200,400,403,404},late.text
    # SeaweedFS permits a late signed part PUT after Abort. Public access remains
    # denied, and retryable cleanup must remove those exact orphan part bytes.
    from services.api import config
    from services.api.cleanup import cleanup
    from services.api.object_store import S3Store
    schema='qa_upload_cleanup_'+uuid4().hex
    with psycopg.connect(verification_dsn) as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    isolated=make_conninfo(verification_dsn,options=f'-csearch_path={schema}')
    monkeypatch.setattr(config,'DATABASE_URL',isolated);monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
    monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(tmp_path/'lineage'))
    store=S3Store()
    try:
        from services.api.db import migrate
        migrate()
        with psycopg.connect(isolated) as conn:
            conn.execute('INSERT INTO workspaces SELECT * FROM public.workspaces WHERE id=%s',(owner.workspace_id,))
            conn.execute('INSERT INTO projects SELECT * FROM public.projects WHERE id=%s',(reservation['asset']['project_id'],))
            for table,key in [('assets','id'),('upload_sessions','asset_id')]:
                conn.execute(sql.SQL('INSERT INTO {} SELECT * FROM public.{} WHERE {}=%s').format(sql.Identifier(table),sql.Identifier(table),sql.Identifier(key)),(ident,))
        assert cleanup()==1
        try:remote=store.client.list_parts(Bucket=store.bucket,Key=f'{owner.workspace_id}/{ident}',UploadId=reservation['multipart']['upload_id'])
        except Exception as failure:
            assert getattr(failure,'response',{}).get('Error',{}).get('Code') in {'NoSuchUpload','404'}
        else:assert remote.get('Parts',[])==[],remote
        with psycopg.connect(isolated) as conn:
            assert conn.execute('SELECT transport_cleaned FROM upload_sessions WHERE asset_id=%s',(ident,)).fetchone()[0] is False
            # Model the last presign expiring only in this isolated QA schema.
            conn.execute("UPDATE upload_sessions SET last_link_expires_at=now()-interval '1 second' WHERE asset_id=%s",(ident,))
            conn.execute("UPDATE assets SET metadata=metadata||jsonb_build_object('upload_link_expires_at',(now()-interval '1 second')::text) WHERE id=%s",(ident,))
        cleanup()
        with psycopg.connect(isolated) as conn:assert conn.execute('SELECT transport_cleaned FROM upload_sessions WHERE asset_id=%s',(ident,)).fetchone()[0] is True
    finally:
        with psycopg.connect(verification_dsn) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
