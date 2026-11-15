"""PostgreSQL source scoping and immutable conditioned-quote admission."""
from datetime import timedelta
import pytest
from fastapi import HTTPException
from .test_operations import environment
from . import db,jobs,conditioning,assets,safety,identity

@pytest.fixture
def conditioned(environment,monkeypatch):
    from services.workers.media.native import conditioned_registry as registry
    from services.workers.media.native.conditioned_protocol import PROFILES,adapter_digest
    from services.workers.media.native.conditioned import TARGETS
    profile=PROFILES['kandinsky6-image'];spec=TARGETS['kandinsky6-image']
    health={'ready':True,'target':'kandinsky6-image','release_id':profile['release_id'],'model_id':spec['model_id'],'upstream_revision':spec['revision'],'adapter_digest':adapter_digest(),'checkpoint_digest':profile['checkpoint_digest'],'runtime_image_digest':'sha256:'+'c'*64}
    monkeypatch.setattr(registry,'status',lambda target:health if target=='kandinsky6-image' else {})
    monkeypatch.setattr(safety,'scan',lambda *a,**k:safety.Decision('allow','allowed','test-policy','test-scanner',True))
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('projectA','workspaceA','Synthetic conditioning'),('projectB','workspaceB','Synthetic conditioning')")
        for ident,workspace,project,mime,meta in [('imageA','workspaceA','projectA','image/png',{'width':864,'height':480}),('imageB','workspaceB','projectB','image/png',{'width':864,'height':480}),('audioA','workspaceA','projectA','audio/wav',{'probe':{'format':{'duration':'8.0'},'streams':[{'codec_type':'audio','codec_name':'pcm_s16le','sample_rate':'48000','channels':2}]}})]:
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,100,%s,%s,%s,%s)",(ident,workspace,project,ident,mime,'a'*64,workspace+'/'+ident,db.jsonb(meta),db.now()+timedelta(days=1)))
    return environment,{'project_id':'projectA','capability_id':profile['id'],'input':{'prompt':'A synthetic still-life scene.','asset_ids':[],'reference_asset_id':'imageA'},'parameters':{'duration_seconds':5}}

def test_conditioned_quote_freezes_sources_and_rejects_changed_expiry(conditioned):
    env,body=conditioned
    with db.transaction() as conn:
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        user={'user_id':'owner','token_hash':identity.token_hash(env['sessions']['owner']['token'])}
        q=jobs.quote(conn,workspace,user,body)
        assert q['conditioning_refs']['reference']['asset_id']=='imageA' and q['conditioning_adapter_digest']
        assert q['conditioning_refs']['duration_ms']==5000
        conn.execute("UPDATE assets SET expires_at=expires_at-interval '1 hour' WHERE id='imageA'")
    with db.transaction() as conn,pytest.raises(HTTPException) as caught:jobs.admit(conn,workspace,user,q['id'],'changed-expiry')
    assert caught.value.detail['code']=='conditioning_changed'

@pytest.mark.parametrize('change,code',[
    ({'reference_asset_id':'imageB'},'asset_not_ready'),
    ({'reference_asset_id':None},'unsupported_conditioning'),
    ({'asset_ids':['imageA']},'unsupported_conditioning'),
    ({'master_asset_id':'audioA','master_offset_ms':4000},'unsupported_conditioning'),
])
def test_conditioned_input_failures_precede_reservation(conditioned,change,code):
    _,body=conditioned;body['input'].update(change)
    with db.transaction() as conn,pytest.raises(HTTPException) as caught:
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        jobs.validate_quote(conn,workspace,body)
    assert caught.value.detail['code']==code
    with db.transaction() as conn:assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n']==0

def test_editor_only_master_is_frozen_and_deleting_reference_revokes_derivative(conditioned):
    _,body=conditioned;body['input'].update(master_asset_id='audioA',master_offset_ms=2500)
    with db.transaction() as conn:
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        cap=jobs.validate_quote(conn,workspace,body)
        refs=conditioning.resolve(conn,'workspaceA','projectA',body['input'],cap)
        assert cap['conditioning']['model_conditions_on_audio'] is False and refs['master_offset_ms']==2500
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES('derived','workspaceA','projectA','ready','derived.mp4','video/mp4',100,%s,'workspaceA/derived',%s,now()+interval '1 day')",('b'*64,db.jsonb({'manifest':{'source_assets':[{'asset_id':'imageA','sha256':'a'*64}]}})))
        removed=assets.tombstone(conn,'workspaceA','imageA')
        assert {row['id'] for row in removed}=={'imageA','derived'}

def test_plain_text_never_silently_ignores_conditioning_fields(conditioned):
    _,body=conditioned;body['capability_id']='text-standard'
    with db.transaction() as conn,pytest.raises(HTTPException) as caught:
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
        jobs.validate_quote(conn,workspace,body)
    assert caught.value.detail['code']=='unsupported_conditioning'

def test_exact_model_reference_dimensions_are_enforced_before_admission(conditioned):
    _,body=conditioned
    cap={'conditioning':{'target':'kandinsky6-image'},'limits':{'reference_exact_width':1024,'reference_exact_height':704}}
    with db.transaction() as conn:
        with pytest.raises(HTTPException) as caught:conditioning.resolve(conn,'workspaceA','projectA',body['input'],cap)
        assert caught.value.detail['code']=='unsupported_conditioning'
        conn.execute("UPDATE assets SET metadata=%s WHERE id='imageA'",(db.jsonb({'width':1024,'height':704}),))
        assert conditioning.resolve(conn,'workspaceA','projectA',body['input'],cap)['reference']['asset_id']=='imageA'
        assert conn.execute('SELECT count(*) n FROM reservations').fetchone()['n']==0

def test_project_asset_unready_listing_is_scoped_metadata_only(conditioned):
    from .editing import router
    env,_=conditioned;env['client'].app.include_router(router)
    with db.transaction() as conn:
        conn.execute("UPDATE assets SET status='scanning',metadata=metadata||%s WHERE id='imageA'",(db.jsonb({'safety_case_id':'case-fixture'}),))
        conn.execute("UPDATE assets SET status='rejected' WHERE id='audioA'")
    url='/v1/projects/projectA/assets'
    assert env['client'].get(url,headers=env['headers']()).json()['items']==[]
    response=env['client'].get(url+'?include_unready=true',headers=env['headers']())
    assert response.status_code==200
    rows={row['id']:row for row in response.json()['items']}
    assert set(rows)=={'imageA','audioA'} and rows['imageA']['state']=='scanning'
    assert rows['imageA']['safety_case_id']=='case-fixture'
    assert all(not ({'object_key','url','token','encryption'}&row.keys()) for row in rows.values())
    assert env['client'].get(url+'?include_unready=true',headers=env['headers']('other','workspaceB')).status_code==404

def test_private_purge_stays_durable_until_native_attempt_finishes(conditioned,monkeypatch):
    import httpx
    from . import runtime_cleanup
    from .billing import grant
    from services.workers.media.native import conditioned_client as native
    env,body=conditioned
    with db.transaction() as conn:
        workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA' FOR UPDATE").fetchone()
        grant(conn,'workspaceA','allowance',1000,'synthetic-purge-fixture',db.now()+timedelta(days=1))
        user={'user_id':'owner','token_hash':identity.token_hash(env['sessions']['owner']['token'])}
        q=jobs.quote(conn,workspace,user,body);job=jobs.admit(conn,workspace,user,q['id'],'native-purge-fixture')
        jobs.terminal(conn,'workspaceA',job['id'],'cancelled')
    replies=iter([{'deleted':True,'pending':True},{'deleted':True,'pending':False}]);methods=[]
    monkeypatch.setattr(native,'configuration',lambda target:({'base_url':'http://127.0.0.1:18108'},'synthetic-purge-service-key-'*3))
    def respond(request):methods.append(request.method);return httpx.Response(200,json=next(replies))
    original=native.purge_conditioned
    monkeypatch.setattr(native,'purge_conditioned',lambda *a,**k:original(*a,**k,_transport=httpx.MockTransport(respond)))
    assert runtime_cleanup.cleanup()==0
    with db.transaction() as conn:
        row=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
        assert row['state']=='pending' and row['attempts']==1
    assert runtime_cleanup.cleanup()==1
    with db.transaction() as conn:
        row=conn.execute('SELECT * FROM runtime_purges WHERE job_id=%s',(job['id'],)).fetchone()
        assert row['state']=='done' and row['attempts']==2 and row['last_error_class'] is None
    assert methods==['DELETE','DELETE']
