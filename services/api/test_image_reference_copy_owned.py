"""Real owned database/crypto/lineage; synthetic bounded CPU codec seams."""
from copy import deepcopy

from fastapi import HTTPException
from PIL import Image
import pytest

from . import assets, db, reference_copy
from .test_reference_copy_owned import copies, environment, row, financials
from .test_video_planning_owned import _owned_database_boundary


def create(ident='copySource', *, policy=reference_copy.IMAGE_POLICY):
    with db.transaction() as conn:
        workspace = conn.execute("SELECT w.*,m.role FROM workspaces w JOIN memberships m "
                                 "ON m.workspace_id=w.id WHERE w.id='workspaceA' AND m.user_id='owner'").fetchone()
        return reference_copy.create(conn, {'user_id':'owner'}, workspace, ident, policy=policy)


@pytest.mark.parametrize('dimensions,orientation,expected', [
    ((4032,2048), None, (1024,512)),
    ((2048,4032), None, (512,1024)),
    ((1501,997), None, (1024,672)),
    ((80,48), None, (64,32)),
    ((64,64), None, (64,64)),
    *[((4032,3024), exif, (768,1024) if exif >= 5 else (1024,768)) for exif in range(1,9)],
])
def test_automatic_image_reference_is_oriented_grid_aligned_and_cached(copies, dimensions, orientation, expected):
    source_path = copies.add('imageOriginal', dimensions=dimensions,
                             mime='image/jpeg' if orientation else 'image/png', orientation=orientation)
    original = deepcopy(row('imageOriginal')); original_bytes = source_path.read_bytes(); before = financials()
    result = create('imageOriginal')
    assert result['state'] == 'ready' and result['mime_type'] == 'image/png'
    assert result['manifest'] is None and result['reference_copy']['purpose'] == reference_copy.IMAGE_POLICY
    assert result['reference_copy']['policy_version'] == reference_copy.IMAGE_POLICY
    assert result['reference_copy']['no_crop'] is False
    assert result['reference_copy']['original_sources_unchanged'] is True
    assert result['technical'] == {'width':expected[0],'height':expected[1]}
    assert create('imageOriginal')['id'] == result['id']
    derivative = row(result['id'])
    assert derivative['metadata']['encryption'] and derivative['expires_at'] <= original['expires_at']
    with assets.plaintext(derivative) as clear, Image.open(clear) as image:
        image.load(); assert image.size == expected and image.getexif().get(274) in (None,1)
    assert row('imageOriginal') == original and source_path.read_bytes() == original_bytes
    assert len(copies.encodes) == 2 and financials() == before


def test_image_and_video_copies_have_distinct_cached_policies(copies):
    image = create(); video = create(policy=reference_copy.POLICY)
    assert image['id'] != video['id']
    assert image['reference_copy']['no_crop'] is False and video['reference_copy']['no_crop'] is True
    assert create()['id'] == image['id'] and create(policy=reference_copy.POLICY)['id'] == video['id']
    assert len(copies.encodes) == 3


def test_prepared_reference_is_accepted_by_single_image_native_binding(copies, monkeypatch):
    from . import image_edit
    # Native-profile pin validation has its own contract tests. This case checks
    # real derived-source lookup, lineage, decoded geometry and frozen handles.
    monkeypatch.setattr(image_edit,'_profile',lambda cap:None)
    copied=create()
    with db.transaction() as conn:
        refs=image_edit.resolve(conn,'workspaceA','copyA',{'prompt':'Paint the object blue.',
                                'asset_ids':[],'reference_asset_id':copied['id']},{})
        ref=refs['reference']
        assert ref['asset_id']==copied['id'] and ref['sha256']==copied['sha256']
        assert (ref['width'],ref['height'])==(1024,512)
        from services.workers.image.reference import validate_refs
        assert validate_refs(refs,'workspaceA')==ref


@pytest.mark.parametrize('source', ['foreignSource','missing'])
def test_image_copy_cannot_cross_scope(copies, source):
    before = financials()
    with pytest.raises(HTTPException): create(source)
    assert not copies.encodes and financials() == before


@pytest.mark.parametrize('change', ['deleted','expired','hash','project','manifest'])
def test_image_copy_follows_source_revocation_and_immutable_policy(copies, change):
    result = create()
    with db.transaction() as conn:
        if change == 'deleted': conn.execute("UPDATE assets SET status='deleted' WHERE id='copySource'")
        elif change == 'expired': conn.execute("UPDATE assets SET expires_at=now()-interval '1 second' WHERE id='copySource'")
        elif change == 'hash': conn.execute("UPDATE assets SET checksum=repeat('f',64) WHERE id='copySource'")
        elif change == 'project': conn.execute("UPDATE assets SET project_id='copyOther' WHERE id='copySource'")
        else: conn.execute("UPDATE assets SET metadata=jsonb_set(metadata,'{manifest,no_crop}','true') WHERE id=%s",(result['id'],))
    with db.transaction() as conn, pytest.raises(HTTPException): assets.get_asset(conn,'workspaceA',result['id'])


@pytest.mark.parametrize('decision', ['review','block'])
def test_image_copy_safety_is_never_bypassed(copies, decision):
    copies.status = decision; before = financials(); result = create()
    assert result['state'] == ('scanning' if decision == 'review' else 'rejected')
    assert create()['id'] == result['id'] and len(copies.encodes) == 2 and financials() == before


def test_image_copy_rejects_derivative_and_too_narrow_original(copies):
    result = create()
    with pytest.raises(HTTPException): create(result['id'])
    copies.add('narrow', dimensions=(32,4096))
    with pytest.raises(HTTPException): create('narrow')


def test_image_copy_transcoder_failure_is_cached_and_never_ready(copies, monkeypatch):
    from services.asset_processing import client
    monkeypatch.setattr(client,'run_ffmpeg',lambda *a,**kw: (_ for _ in ()).throw(ValueError('synthetic')))
    result = create()
    assert result['state'] == 'rejected' and create()['id'] == result['id']


@pytest.mark.parametrize('stage', ['encode','intermediate_scan'])
def test_codec_outage_rolls_back_copy_and_recovers_without_new_source(copies, monkeypatch, stage):
    from services.asset_processing import client
    before=financials()
    with monkeypatch.context() as patch:
        if stage=='encode':
            patch.setattr(client,'run_ffmpeg',lambda *a,**kw: (_ for _ in ()).throw(client.SandboxUnavailable('synthetic')))
        else:
            validate=assets.validate_content
            def scan(row,path):
                if row['mime_type']=='image/png' and row['id']!='copySource':
                    raise client.SandboxUnavailable('synthetic')
                return validate(row,path)
            patch.setattr(assets,'validate_content',scan)
        with pytest.raises(HTTPException) as caught: create()
        assert caught.value.status_code==503 and caught.value.detail['code']=='reference_processor_unavailable'
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM assets WHERE metadata->'manifest'->>'purpose'=%s",(reference_copy.IMAGE_POLICY,)).fetchone()['n']==0
    result=create()
    assert result['state']=='ready' and financials()==before
