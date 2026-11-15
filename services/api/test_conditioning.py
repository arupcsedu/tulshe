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
