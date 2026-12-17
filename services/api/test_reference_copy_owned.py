"""Owned PostgreSQL reference-copy contracts with explicit CPU codec seams.

Root runs this module through the owned_postgres wrapper. Real image bytes,
workspace isolation, lineage, crypto and ledger invariants are exercised. The
isolated transcoder/validator and moderation responses are synthetic; these
fixtures make no native generation, sandbox-security or quality qualification.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib
from pathlib import Path
import re
from types import SimpleNamespace

from fastapi import HTTPException
from PIL import Image, ImageOps
import pytest

from .test_operations import environment
from .test_video_planning_owned import _owned_database_boundary
from . import assets, billing, config, db, reference_copy, safety, video_planning
from services.asset_processing import client as processor


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def copies(environment, monkeypatch):
    monkeypatch.setenv('TULSHE_STORAGE_BACKEND', 'local')
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION', '1')
    monkeypatch.setenv('TULSHE_CRYPTO_BACKEND', 'local')
    state = SimpleNamespace(env=environment, status='allow', encodes=[], validations=[])

    def validate(row, path, **_kwargs):
        path = Path(path)
        assert path.stat().st_size == row['size_bytes']
        assert digest(path) == row['checksum']
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            image.load()
            assert image.format in {'PNG', 'JPEG'}
            assert row['mime_type'] == {'PNG': 'image/png', 'JPEG': 'image/jpeg'}[image.format]
            width, height = image.size
        state.validations.append((row['id'], width, height))
        return {'width': width, 'height': height, 'full_decode': True,
                '_sandbox': {'image_id': 'synthetic-owned-codec', 'policy': 'fixture-v1',
                             'network': 'none', 'full_decode': True}}

    def encode(arguments, *, inputs=None, output=None, timeout=180,
               max_output_bytes=20 * 1024 * 1024, **_kwargs):
        # This deliberately synthetic encode replaces the isolated client only.
        # It still parses the requested scale and writes an actual decodable PNG.
        arguments = [str(value) for value in arguments]
        source = Path(arguments[arguments.index('-i') + 1])
        # Output PNG threading must be bounded separately from input decoding
        # so the encoder fits the real codec cell's finite process budget.
        encoder = arguments.index('-c:v')
        assert '-threads' in arguments[encoder:] and arguments[encoder+1:encoder+4] == ['png', '-threads', '2']
        target = Path(output if output is not None else arguments[-1])
        expression = arguments[arguments.index('-vf') + 1]
        match = re.fullmatch(r'(scale|crop)=(\d+):(\d+)(?::force_original_aspect_ratio=increase)?,setsar=1', expression)
        assert match, 'The copy must request an explicit bounded scale or crop.'
        operation = match.group(1)
        requested_width, requested_height = map(int, match.groups()[1:])
        assert 32 <= requested_width <= 2048 and 32 <= requested_height <= 2048
        assert ('force_original_aspect_ratio=increase' in expression) == (operation == 'scale')
        assert 0 < timeout <= 180 and 0 < max_output_bytes <= 20 * 1024 * 1024
        with Image.open(source) as image:
            image.load()
            original = image.size
            oriented = ImageOps.exif_transpose(image).convert('RGB')
            factor = max(requested_width / oriented.width, requested_height / oriented.height)
            width, height = ((round(oriented.width * factor), round(oriented.height * factor))
                             if operation == 'scale' else (requested_width, requested_height))
            assert 32 <= width <= 2048 and 32 <= height <= 2048
            if operation == 'scale':
                oriented.resize((width, height)).save(target, format='PNG')
            else:
                assert width <= oriented.width and height <= oriented.height and not width % 32 and not height % 32
                left, top = (oriented.width-width)//2, (oriented.height-height)//2
                oriented.crop((left, top, left+width, top+height)).save(target, format='PNG')
        assert target.stat().st_size <= max_output_bytes
        state.encodes.append({'source': str(source), 'target': str(target),
                              'original': original, 'oriented': oriented.size,
                              'requested': (requested_width, requested_height),
                              'size': (width, height), 'operation': operation})
        return {'synthetic': True}

    monkeypatch.setattr(assets, 'validate_content', validate)
    monkeypatch.setattr(processor, 'run_ffmpeg', encode)
    monkeypatch.setattr(reference_copy, 'run_ffmpeg', encode, raising=False)
    monkeypatch.setattr(safety, 'scan', lambda *_args, **_kwargs:
        safety.Decision(state.status, 'synthetic-reference-copy', 'policy-v1', 'scanner-v1', True))
    with db.transaction() as conn:
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('copyA','workspaceA','Owned copy'),('copyOther','workspaceA','Other project'),('copyB','workspaceB','Foreign project')")
        billing.grant(conn, 'workspaceA', 'allowance', 1000, 'reference-copy-owned-fixture')
    state.add = lambda ident, **kwargs: add_source(ident, **kwargs)
    state.add('copySource', dimensions=(4032, 2048))
    state.add('smallSource', dimensions=(64, 64))
    state.add('foreignSource', workspace='workspaceB', project='copyB', dimensions=(64, 64))
    return state


def add_source(ident, *, dimensions=(64, 64), workspace='workspaceA', project='copyA',
               metadata=None, mime='image/png', contents=None, orientation=None):
    path = config.DATA_ROOT / 'objects' / workspace / ident
    path.parent.mkdir(parents=True, exist_ok=True)
    if contents is None:
        image = Image.new('RGB', dimensions, (31, 83, 127))
        arguments = {}
        if orientation is not None:
            assert mime == 'image/jpeg'
            exif = Image.Exif(); exif[274] = orientation
            arguments['exif'] = exif
        image.save(path, format='JPEG' if mime == 'image/jpeg' else 'PNG', **arguments)
    else:
        path.write_bytes(contents)
    raw = path.read_bytes()
    details = {'storage_backend': 'local', 'width': dimensions[0], 'height': dimensions[1],
               'full_decode': True, **(metadata or {})}
    with db.transaction() as conn:
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready',%s,%s,%s,%s,%s,%s,%s)",
                     (ident, workspace, project, ident+'.png', mime, len(raw),
                      hashlib.sha256(raw).hexdigest(), workspace+'/'+ident, db.jsonb(details),
                      db.now()+timedelta(days=1)))
    return path


def create(ident='copySource'):
    with db.transaction() as conn:
        workspace = conn.execute("SELECT w.*,m.role FROM workspaces w JOIN memberships m ON m.workspace_id=w.id WHERE w.id='workspaceA' AND m.user_id='owner'").fetchone()
        return reference_copy.create(conn, {'user_id': 'owner'}, workspace, ident)


def row(ident):
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM assets WHERE id=%s', (ident,)).fetchone()


def financials():
    with db.transaction() as conn:
        return {**{table: conn.execute('SELECT count(*) n FROM '+table).fetchone()['n']
                   for table in ('jobs', 'quotes', 'reservations', 'journals', 'postings',
                                 'model_preparations', 'video_prompt_plans', 'video_prompt_plan_stages')},
                'wallet': billing.credits(conn, 'workspaceA', 'creator')}


def test_reference_copy_is_cached_private_bounded_and_zero_charge(copies):
    original = deepcopy(row('copySource'))
    original_path = assets.path_for(original)
    original_bytes = original_path.read_bytes()
    before = financials()
    first, repeated = create(), create()
    assert first['id'] == repeated['id'] and first['id'] != original['id']
    assert first['state'] == 'ready' and first['mime_type'] == 'image/png'
    derivative = row(first['id'])
    assert derivative['workspace_id'] == original['workspace_id']
    assert derivative['project_id'] == original['project_id']
    assert derivative['expires_at'] <= original['expires_at']
    assert derivative['metadata'].get('encryption')
    manifest = derivative['metadata']['manifest']
    assert manifest['purpose'] == 'video-reference-copy-v1'
    assert first['manifest'] is None and first['reference_copy'] == manifest
    source = manifest['source_assets']
    assert len(source) == 1
    for key, value in {'asset_id': original['id'], 'workspace_id': original['workspace_id'],
                       'project_id': original['project_id'], 'sha256': original['checksum'],
                       'mime_type': original['mime_type'], 'size_bytes': original['size_bytes']}.items():
        assert source[0][key] == value
    with assets.plaintext(derivative) as clear:
        assert digest(clear) == derivative['checksum']
        with Image.open(clear) as image:
            image.load()
            width, height = image.size
            assert image.format == 'PNG' and 32 <= width <= 2048 and 32 <= height <= 2048
            assert max(width, height) == 2048
            assert abs(width / height - 4032 / 2048) < .003
    assert len(copies.encodes) == 1
    assert len(copies.validations) >= 2  # Original and produced copy were both decoded.
    assert financials() == before
    assert row('copySource') == original and original_path.read_bytes() == original_bytes


@pytest.mark.parametrize('mime', ['image/png', 'image/jpeg'])
def test_reference_copy_accepts_uploaded_png_and_jpeg(copies, mime):
    copies.add('formatSource', dimensions=(80, 48), mime=mime)
    result = create('formatSource')
    assert result['state'] == 'ready' and result['mime_type'] == 'image/png'
    with assets.plaintext(row(result['id'])) as clear:
        with Image.open(clear) as image:
            image.load()
            assert image.size == (80, 48)


def test_reference_copy_applies_real_jpeg_exif6_without_changing_original(copies):
    source_path = copies.add('orientedSource', dimensions=(4032, 3024),
                             mime='image/jpeg', orientation=6)
    source_bytes = source_path.read_bytes()
    original = deepcopy(row('orientedSource'))
    with Image.open(source_path) as image:
        assert image.size == (4032, 3024) and image.getexif()[274] == 6
    before = financials()
    result = create('orientedSource')
    assert result['state'] == 'ready' and result['mime_type'] == 'image/png'
    assert copies.encodes[-1]['oriented'] == (3024, 4032)
    assert copies.encodes[-1]['requested'] == (1536, 1536)
    assert copies.encodes[-1]['size'] == (1536, 2048)
    with assets.plaintext(row(result['id'])) as clear:
        with Image.open(clear) as image:
            image.load()
            assert image.format == 'PNG' and image.size == (1536, 2048)
            assert image.getexif().get(274) in (None, 1)
    assert source_path.read_bytes() == source_bytes and row('orientedSource') == original
    assert financials() == before


@pytest.mark.parametrize('source', ['foreignSource', 'missing'])
def test_reference_copy_rejects_other_workspace_or_missing_source(copies, source):
    before = financials()
    with pytest.raises(HTTPException):
        create(source)
    assert copies.encodes == [] and financials() == before


@pytest.mark.parametrize('manifest', [
    {'job_id': 'private-generated-output', 'native_private_pins': {'workspace_namespace': 'workspaceA'}},
    {'purpose': 'video-reference-copy-v1', 'source_assets': []},
])
def test_reference_copy_rejects_generated_private_or_derived_sources(copies, manifest):
    copies.add('derivedSource', metadata={'manifest': manifest})
    before = financials()
    with pytest.raises(HTTPException):
        create('derivedSource')
    assert copies.encodes == [] and financials() == before


@pytest.mark.parametrize('dimensions', [(31, 64), (4097, 64), (4096, 4096)])
def test_reference_copy_rejects_original_bounds_before_encoding(copies, dimensions):
    copies.add('outOfBounds', dimensions=dimensions)
    before = financials()
    with pytest.raises(HTTPException):
        create('outOfBounds')
    assert copies.encodes == [] and financials() == before


@pytest.mark.parametrize('change', ['deleted', 'expired', 'hash', 'project'])
def test_reference_copy_cannot_outlive_or_escape_its_original(copies, change):
    result = create()
    with db.transaction() as conn:
        if change == 'deleted':
            conn.execute("UPDATE assets SET status='deleted' WHERE id='copySource'")
        elif change == 'expired':
            conn.execute("UPDATE assets SET expires_at=now()-interval '1 second' WHERE id='copySource'")
        elif change == 'hash':
            conn.execute("UPDATE assets SET checksum=repeat('f',64) WHERE id='copySource'")
        else:
            conn.execute("UPDATE assets SET project_id='copyOther' WHERE id='copySource'")
    before = financials()
    with db.transaction() as conn, pytest.raises(HTTPException):
        assets.get_asset(conn, 'workspaceA', result['id'])
    assert financials() == before


@pytest.mark.parametrize('decision', ['review', 'block'])
def test_reference_copy_cannot_publish_pending_or_blocked_safety(copies, decision):
    copies.status = decision
    before = financials()
    result = create()
    assert result['state'] == ('scanning' if decision == 'review' else 'rejected')
    repeated = create()
    assert repeated['id'] == result['id'] and repeated['state'] == result['state']
    assert len(copies.encodes) == 1
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) n FROM assets WHERE metadata->'manifest'->>'purpose'='video-reference-copy-v1' AND status='ready'").fetchone()['n'] == 0
    assert financials() == before


@pytest.mark.parametrize('source', ['copySource', 'foreignSource', 'corruptSource'])
def test_invalid_video_source_is_rejected_before_any_plan_or_admission(copies, source):
    if source == 'corruptSource':
        copies.add(source, contents=b'explicitly-invalid-image')
    before = financials()
    with db.transaction() as conn, pytest.raises(HTTPException):
        workspace = conn.execute("SELECT w.*,m.role FROM workspaces w JOIN memberships m ON m.workspace_id=w.id WHERE w.id='workspaceA' AND m.user_id='owner'").fetchone()
        video_planning.create(conn, {'user_id': 'owner'}, workspace,
            {'prompt': 'A blue cube slowly rotates in a softly lit studio.',
             'capability_id': 'video-ltx25', 'project_id': 'copyA',
             'reference_asset_id': source, 'master_offset_ms': 0,
             'parameters': {'duration_seconds': 1, 'seed': 42}},
            'reference-copy-early-invalid-'+source)
    assert financials() == before
