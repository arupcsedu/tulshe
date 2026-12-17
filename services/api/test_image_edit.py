"""Owned-PG reference-edit mechanics; fixtures do not qualify a native model."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta
import pytest
from fastapi import HTTPException
from .test_operations import environment
from . import assets,billing,db,image_edit,jobs,safety
from services.workers.image.registry import MODELS


@pytest.fixture
def edit_world(environment,monkeypatch):
    from services.workers.image.reference import source_digest
    model=MODELS['image-flux-klein'];adapter=source_digest()
    cap={'id':image_edit.CAPABILITY,'label':'Synthetic edit contract fixture','name':'Synthetic edit contract fixture',
         'mode':'image','route':'native-diffusers-image','model_id':model['model_id'],'release_id':image_edit.RELEASE,
         'available':True,'readiness':'dev_ready','qualified':False,'auto_eligible':False,'environment_profile':'gpu-staging',
         'price_credits':20,'retention_days':30,'supports_reference_images':True,'inputs':['text','image'],'outputs':['image'],
         'checkpoint_revision':model['revision'],'checkpoint_digest':model['checkpoint_digest'],'runtime_image_digest':'sha256:'+'c'*64,
         'conditioning_adapter_digest':adapter,'conditioning':{'target':image_edit.TARGET,'reference_image':'required','master_audio':'unsupported','performer_consent_required':False,'model_conditions_on_audio':False,'adapter_digest':adapter},
         'limits':{'max_input_tokens':8000,'max_images':1,'max_width':1024,'max_height':1024,'max_pixels':1048576,'dimension_multiple':32,'max_steps':4,'max_output_bytes':8388608,'max_execution_seconds':180},
         'parameters':{'width':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512},'height':{'type':'integer','minimum':256,'maximum':1024,'multipleOf':32,'default':512},'num_inference_steps':{'type':'integer','enum':[4],'default':4},'seed':{'type':'integer','minimum':0,'maximum':2147483647,'default':0}},
         'cancel_terms':'Synthetic contract fixture.','partial_terms':'Synthetic contract fixture.'}
    monkeypatch.setattr(jobs,'capabilities',lambda plan,workspace_id=None,**_kwargs:{'capabilities':[deepcopy(cap)]})
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','synthetic','policy-v1','scanner-v1',True))
    with db.transaction()as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('editA','workspaceA','Synthetic edit'),('editOther','workspaceA','Other project'),('editB','workspaceB','Foreign project')")
        billing.grant(conn,'workspaceA','allowance',1000,'synthetic-edit-funding')
        for ident,workspace,project in [('referenceA','workspaceA','editA'),('referenceSameWorkspace','workspaceA','editOther'),('referenceB','workspaceB','editB')]:
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready','reference.png','image/png',100,%s,%s,%s,%s)",
                         (ident,workspace,project,'a'*64,workspace+'/'+ident,db.jsonb({'width':512,'height':512}),db.now()+timedelta(days=1)))
    body={'project_id':'editA','capability_id':image_edit.CAPABILITY,'mode_group':'image','selection':'explicit',
          'input':{'prompt':'Change the synthetic geometric object to blue.','asset_ids':[],'reference_asset_id':'referenceA'},'parameters':{'width':512,'height':512,'num_inference_steps':4,'seed':42}}
    def quote(value=None):
        with db.transaction()as conn:
            workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.quote(conn,workspace,{'user_id':'owner'},deepcopy(value or body))
    def admit(q):
        with db.transaction()as conn:
            workspace=conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone()
            return jobs.admit(conn,workspace,{'user_id':'owner'},q['id'],'synthetic-edit-'+q['id'])
    return {'environment':environment,'body':body,'cap':cap,'quote':quote,'admit':admit}


def native_manifest(q):
    ref=q['conditioning_refs']['reference']
    return {'capability_id':image_edit.CAPABILITY,'conditioning_target':image_edit.TARGET,
            'model_id':q['model_id'],'release_id':q['release_id'],'checkpoint_digest':q['checkpoint_digest'],
            'runtime_image_digest':q['runtime_image_digest'],'upstream_revision':q['checkpoint_revision'],'conditioning_adapter_digest':q['conditioning_adapter_digest'],
            'reference_asset_id':ref['asset_id'],'reference_source_sha256':ref['sha256'],'reference_width':ref['width'],'reference_height':ref['height'],
            'source_assets':[{'asset_id':ref['asset_id'],'sha256':ref['sha256'],'role':'reference'}],
            'mime_type':'image/png','synthetic':False,'qualified':False,'environment_profile':'gpu-staging','input_training_included':False,
            'expires_at':(image_edit.source_expiry(q)-timedelta(hours=1)).isoformat()}


def test_quote_freezes_one_scoped_reference_without_reserving(edit_world):
    q=edit_world['quote']();ref=q['conditioning_refs']['reference']
    assert set(q['conditioning_refs'])=={'reference'}and set(ref)==image_edit.REF_FIELDS
    assert ref['asset_id']=='referenceA'and ref['workspace_id']=='workspaceA'and ref['project_id']=='editA'
    assert (ref['width'],ref['height'],ref['sha256'])==(512,512,'a'*64)
    with db.transaction()as conn:
        assert image_edit.validate_accepted(conn,q)==q['conditioning_refs']
        assert conn.execute('SELECT count(*)n FROM reservations').fetchone()['n']==0


@pytest.mark.parametrize('change',[
    {'reference_asset_id':'referenceB'},{'reference_asset_id':'referenceSameWorkspace'},{'reference_asset_id':None},
    {'asset_ids':['referenceA']},{'master_asset_id':'audio'},{'master_offset_ms':0},
    {'lyrics':''},{'style':'blue'},{'performer_consent':{'accepted':True}},
])
def test_incompatible_or_foreign_input_never_quotes_or_holds(edit_world,change):
    body=deepcopy(edit_world['body']);body['input'].update(change)
    with pytest.raises(HTTPException)as caught:edit_world['quote'](body)
    assert caught.value.status_code==422
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM quotes').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM reservations').fetchone()['n']==0


@pytest.mark.parametrize('metadata',[
    {'width':511,'height':512},{'width':16,'height':512},{'width':2048,'height':512},
    {'width':True,'height':512},{'width':512,'height':0},
])
def test_reference_dimensions_reject_implicit_crop_before_reservation(edit_world,metadata):
    with db.transaction()as conn:conn.execute("UPDATE assets SET metadata=%s WHERE id='referenceA'",(db.jsonb(metadata),))
    with pytest.raises(HTTPException)as caught:edit_world['quote']()
    assert caught.value.detail['code']=='unsupported_conditioning'
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM reservations').fetchone()['n']==0


@pytest.mark.parametrize('mutation',[
    "UPDATE assets SET checksum=repeat('b',64) WHERE id='referenceA'",
    "UPDATE assets SET expires_at=expires_at-interval '1 hour' WHERE id='referenceA'",
    "UPDATE assets SET metadata=jsonb_build_object('width',768,'height',512) WHERE id='referenceA'",
])
def test_source_changes_after_quote_fail_before_admission(edit_world,mutation):
    q=edit_world['quote']()
    with db.transaction()as conn:conn.execute(mutation)
    with pytest.raises(HTTPException)as caught:edit_world['admit'](q)
    assert caught.value.detail['code']=='image_reference_changed'
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM reservations').fetchone()['n']==0


def test_generated_image_manifest_dimensions_bind_as_reference(edit_world):
    with db.transaction()as conn:conn.execute("UPDATE assets SET metadata=%s WHERE id='referenceA'",(db.jsonb({'manifest':{'width':768,'height':512}}),))
    assert edit_world['quote']()['conditioning_refs']['reference']['width']==768


def test_reference_expiry_bounds_publication_and_source_withdrawal(edit_world):
    q=edit_world['quote']();manifest=native_manifest(q)
    with db.transaction()as conn:image_edit.validate_result_publication(conn,q,{'assets':[manifest]})
    oversized={**manifest,'expires_at':(image_edit.source_expiry(q)+timedelta(seconds=1)).isoformat()}
    with db.transaction()as conn,pytest.raises(HTTPException)as caught:image_edit.validate_publication(conn,q,oversized)
    assert caught.value.detail['code']=='image_edit_result_invalid'
    with db.transaction()as conn:conn.execute("UPDATE assets SET status='deleted' WHERE id='referenceA'")
    with db.transaction()as conn,pytest.raises(HTTPException)as caught:image_edit.validate_result_publication(conn,q,{'assets':[manifest]})
    assert caught.value.detail['code']=='image_reference_changed'


@pytest.mark.parametrize('change',[
    {'reference_source_sha256':'b'*64},{'reference_width':768},{'reference_asset_id':'referenceB'},
    {'conditioning_adapter_digest':'b'*64},{'release_id':'wrong'},{'upstream_revision':'wrong'},{'input_training_included':True},
    {'source_assets':[{'asset_id':'referenceB','sha256':'a'*64,'role':'reference'}]},
])
def test_native_result_cannot_substitute_source_model_or_training_policy(edit_world,change):
    q=edit_world['quote']();metadata=native_manifest(q);metadata.update(change)
    with pytest.raises(HTTPException)as caught:image_edit.validate_output_binding(q,metadata)
    assert caught.value.detail['code']=='image_edit_result_invalid'


def test_source_deletion_revokes_edited_descendant(edit_world):
    with db.transaction()as conn:
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES('edited','workspaceA','editA','ready','edited.png','image/png',100,%s,'workspaceA/edited',%s,now()+interval '1 day')",
                     ('b'*64,db.jsonb({'manifest':{'source_assets':[{'asset_id':'referenceA','sha256':'a'*64,'role':'reference'}]}})))
        victims=assets.tombstone(conn,'workspaceA','referenceA')
        assert {row['id']for row in victims}=={'referenceA','edited'}


def test_local_reference_is_scoped_and_plaintext_lifetime_is_bounded(edit_world,monkeypatch,tmp_path):
    q=edit_world['quote']();path=tmp_path/'synthetic-source';path.write_bytes(b'Original synthetic reference');calls=[]
    @contextmanager
    def plaintext(row):
        assert row['id']=='referenceA';calls.append('enter')
        try:yield path
        finally:calls.append('exit')
    monkeypatch.setattr(assets,'plaintext',plaintext)
    with image_edit.local_reference(q)as ref:
        assert (ref.asset_id,ref.workspace_id,ref.path,ref.mime_type,ref.sha256)==('referenceA','workspaceA',path,'image/png','a'*64)
        assert calls==['enter']
    assert calls==['enter','exit']and path.read_bytes()==b'Original synthetic reference'
