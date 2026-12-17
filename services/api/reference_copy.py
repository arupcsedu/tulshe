"""Immutable conditioning copies of already accepted image uploads.

The ordinary no-network codec cell owns decoding/transcoding. Copies retain
their original upload's scope, safety lineage and maximum lifetime; no native
model, quote, credit reservation or generation job is involved.
"""
from pathlib import Path
from contextlib import ExitStack,contextmanager
import hashlib
import re
import tempfile

from .db import jsonb, now, uid
from .errors import fail

POLICY = 'video-reference-copy-v1'
IMAGE_POLICY = 'image-reference-copy-v1'
POLICIES = {POLICY, IMAGE_POLICY}
MAX_BYTES = 20 * 1024 * 1024


def eligible(row):
    metadata = row.get('metadata') or {}
    width, height = metadata.get('width'), metadata.get('height')
    return (row.get('status') == 'ready' and metadata.get('manifest') is None
            and row.get('expires_at') is not None and row['expires_at'] > now()
            and row.get('mime_type') in {'image/png', 'image/jpeg'}
            and type(row.get('size_bytes')) is int and 0 < row['size_bytes'] <= MAX_BYTES
            and type(width) is int and type(height) is int
            and 32 <= width <= 4096 and 32 <= height <= 4096 and width * height <= 16000000
            and min(width,height) * min(2048,max(width,height)) // max(width,height) >= 32
            and metadata.get('full_decode') is True)


def _original(conn, workspace, ident, *, project=None, checksum=None):
    from . import assets
    row = conn.execute('SELECT * FROM assets WHERE id=%s AND workspace_id=%s', (ident, workspace)).fetchone()
    if (not row or row['status'] != 'ready' or row['expires_at'] <= now()
            or project is not None and row['project_id'] != project
            or checksum is not None and row['checksum'] != checksum):
        fail(422, 'reference_source_unavailable', 'The original image upload is unavailable or changed.')
    if (row['metadata'].get('manifest') is not None or row['mime_type'] not in {'image/png', 'image/jpeg'}
            or type(row['size_bytes']) is not int or not 0 < row['size_bytes'] <= MAX_BYTES
            or not re.fullmatch('[a-f0-9]{64}', str(row['checksum']))):
        fail(422, 'reference_copy_source', 'Choose an accepted original PNG or JPEG upload of at most 20 MiB.')
    assets.assert_safe(conn, row)
    return row


@contextmanager
def _decoded_original(row):
    from . import assets
    from services.asset_processing.client import SandboxUnavailable
    with ExitStack() as stack:
        try:
            path=stack.enter_context(assets.plaintext(row))
            metadata=assets.validate_content(row,path)
        except SandboxUnavailable:
            fail(503,'reference_processor_unavailable','The isolated image processor is unavailable. Retry when media validation is ready.')
        except (OSError,ValueError,RuntimeError):
            fail(422,'reference_copy_source','The original image failed full integrity and format validation.')
        yield path,metadata


def assert_current(conn, row):
    """Bounded one-parent check; generated/copy origins cannot be laundered."""
    manifest = row.get('metadata', {}).get('manifest')
    if not isinstance(manifest, dict) or manifest.get('purpose') not in POLICIES:
        return
    policy = manifest['purpose']
    sources = manifest.get('source_assets')
    if (manifest.get('policy_version') != policy
            or manifest.get('original_sources_unchanged') is not True
            or manifest.get('no_crop') is not (policy == POLICY)
            or type(sources) is not list or len(sources) != 1
            or type(sources[0]) is not dict):
        fail(409, 'reference_copy_changed', 'The reference-copy lineage is invalid.')
    source = sources[0]
    if (set(source) != {'asset_id', 'workspace_id', 'project_id', 'sha256', 'mime_type', 'size_bytes'}
            or source.get('workspace_id') != row['workspace_id'] or source.get('project_id') != row['project_id']
            or type(source.get('asset_id')) is not str or not 1 <= len(source['asset_id']) <= 160
            or not re.fullmatch('[a-f0-9]{64}',str(source.get('sha256')))
            or source.get('mime_type') not in {'image/png','image/jpeg'}
            or type(source.get('size_bytes')) is not int or not 0 < source['size_bytes'] <= MAX_BYTES
            or source.get('asset_id') == row['id']):
        fail(409, 'reference_copy_changed', 'The reference-copy lineage is invalid.')
    original = _original(conn, row['workspace_id'], source.get('asset_id'),
                         project=row['project_id'], checksum=source.get('sha256'))
    if (any(original[key] != source[field] for key, field in
            [('mime_type', 'mime_type'), ('size_bytes', 'size_bytes')])
            or row['expires_at'] > original['expires_at']):
        fail(409, 'reference_copy_changed', 'The original reference image changed.')


def normalize(source, output, *, width, height, policy=POLICY, asset_id='reference-normalization'):
    """CPU-only canonicalization through the actual isolated decoder boundary.

    Caller owns a fresh private output directory. No database, safety decision,
    persisted asset or native model is created by this bounded codec helper.
    """
    from . import assets
    from services.asset_processing.client import run_ffmpeg
    if policy not in POLICIES:
        raise ValueError('reference_copy_policy')
    image_copy = policy == IMAGE_POLICY
    maximum = 1024 if image_copy else 2048
    if (any(type(value) is not int or not 32 <= value <= 4096 for value in (width,height))
            or width * height > 16000000):
        raise ValueError('reference_copy_dimensions')
    longest = max(width,height)
    shorter = min(width,height) if longest <= maximum else min(width,height) * maximum // longest
    if shorter < 32:
        raise ValueError('reference_copy_dimensions')
    source, output = Path(source), Path(output)
    run_ffmpeg(['-v', 'error', '-xerror', '-nostdin', '-threads', '2', '-filter_threads', '1',
                '-i', str(source), '-map', '0:v:0', '-vf',
                f'scale={shorter}:{shorter}:force_original_aspect_ratio=increase,setsar=1',
                '-frames:v', '1', '-c:v', 'png', '-threads', '2', '-pix_fmt', 'rgb24',
                '-map_metadata', '-1', '-map_chapters', '-1', str(output)],
               inputs=[source], output=output, timeout=60, max_output_bytes=MAX_BYTES)
    size = output.stat().st_size
    if not 0 < size <= MAX_BYTES: raise ValueError('reference_copy_size')
    if image_copy:
        # First normalize display orientation and preserve aspect.
        # The fully decoded intermediate gives the actual oriented
        # dimensions, including mirrored JPEG EXIF orientations.
        intermediate = {'id': asset_id, 'mime_type': 'image/png', 'size_bytes': size,
                        'checksum': hashlib.sha256(output.read_bytes()).hexdigest()}
        oriented = assets.validate_content(intermediate, output)
        oriented_width, oriented_height = oriented.get('width'), oriented.get('height')
        if (oriented.get('full_decode') is not True
                or any(type(value) is not int or not 32 <= value <= maximum
                       for value in (oriented_width, oriented_height))):
            raise ValueError('reference_copy_dimensions')
        crop_width, crop_height = oriented_width // 32 * 32, oriented_height // 32 * 32
        normalized = output.with_name(output.stem + '-normalized.png')
        output.rename(normalized)
        run_ffmpeg(['-v', 'error', '-xerror', '-nostdin', '-threads', '2', '-filter_threads', '1',
                    '-i', str(normalized), '-map', '0:v:0', '-vf',
                    f'crop={crop_width}:{crop_height},setsar=1',
                    '-frames:v', '1', '-c:v', 'png', '-threads', '2', '-pix_fmt', 'rgb24',
                    '-map_metadata', '-1', '-map_chapters', '-1', str(output)],
                   inputs=[normalized], output=output, timeout=60, max_output_bytes=MAX_BYTES)
        size = output.stat().st_size
        if not 0 < size <= MAX_BYTES:
            raise ValueError('reference_copy_size')
    checksum = hashlib.sha256(output.read_bytes()).hexdigest()
    validated = assets.validate_content({'id':asset_id,'mime_type':'image/png','size_bytes':size,'checksum':checksum}, output)
    if (validated.get('full_decode') is not True
            or any(type(validated.get(key)) is not int or not 32 <= validated[key] <= maximum
                   or image_copy and validated[key] % 32 for key in ('width', 'height'))):
        raise ValueError('reference_copy_dimensions')
    return {'size_bytes':size,'checksum':checksum,'metadata':validated}


def create(conn, user, workspace, ident, *, policy=POLICY):
    from . import assets, config, safety
    from .chat_access import assert_asset
    from .jobs import project
    from services.asset_processing.client import SandboxUnavailable
    if policy not in POLICIES:
        fail(422, 'reference_copy_policy', 'Choose a supported reference-copy policy.')
    image_copy = policy == IMAGE_POLICY
    maximum = 1024 if image_copy else 2048
    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (workspace['id'],))
    assert_asset(conn, workspace['id'], user['user_id'], ident)
    original = _original(conn, workspace['id'], ident)
    owner = project(conn, workspace['id'], original['project_id'])
    if owner.get('is_archived'):
        fail(409, 'project_archived', 'Restore this project before making a reference copy.')
    cached = conn.execute("SELECT * FROM assets WHERE workspace_id=%s AND project_id=%s "
                          "AND metadata->'manifest'->>'purpose'=%s "
                          "AND metadata->'manifest'->>'policy_version'=%s "
                          "AND metadata->'manifest'->'source_assets' @> %s "
                          "ORDER BY created_at,id LIMIT 1",
                          (workspace['id'], original['project_id'], policy, policy,
                           jsonb([{'asset_id': ident, 'sha256': original['checksum']}]))).fetchone()
    if cached:
        if cached['status'] not in {'ready', 'scanning', 'rejected'} or cached['expires_at'] <= now():
            fail(410, 'reference_copy_unavailable', 'This original upload\'s reference copy is no longer available.')
        assert_current(conn, cached)
        return assets.public_asset(cached)

    # Validate the original through the full isolated decoder before allocating
    # even an uncharged derivative row. Uploaded dimensions are only hints.
    with _decoded_original(original) as (source,metadata):
        width, height = metadata.get('width'), metadata.get('height')
        if (metadata.get('full_decode') is not True or type(width) is not int or type(height) is not int
                or not 32 <= width <= 4096 or not 32 <= height <= 4096 or width * height > 16000000):
            fail(422, 'reference_copy_dimensions', 'Use a fully decoded image between 32 and 4096 pixels per side, at most 16 megapixels.')
        longest = max(width, height)
        if min(width, height) * min(maximum, longest) // longest < 32:
            fail(422, 'reference_copy_dimensions', 'The complete image is too narrow for this model reference.')
        copied = uid('asset')
        lineage = {'asset_id': ident, 'workspace_id': original['workspace_id'], 'project_id': original['project_id'],
                   'sha256': original['checksum'], 'mime_type': original['mime_type'], 'size_bytes': original['size_bytes']}
        manifest = {'purpose': policy, 'policy_version': policy, 'source_assets': [lineage],
                    'original_sources_unchanged': True, 'no_crop': not image_copy}
        initial = {'manifest': manifest}
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) "
                     "VALUES(%s,%s,%s,'scanning',%s,'image/png',1,%s,%s,%s,%s)",
                     (copied, workspace['id'], original['project_id'], 'image-reference.png' if image_copy else 'video-reference.png', '0' * 64,
                      workspace['id'] + '/' + copied, jsonb(initial), original['expires_at']))
        row = conn.execute('SELECT * FROM assets WHERE id=%s', (copied,)).fetchone()
        scratch = config.DATA_ROOT / 'scratch-reference'; scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix='copy-', dir=scratch) as directory:
            output = Path(directory) / 'reference.png'
            try:
                converted = normalize(source, output, width=width, height=height, policy=policy, asset_id=copied)
                size, checksum, validated = converted['size_bytes'], converted['checksum'], converted['metadata']
                row.update(size_bytes=size, checksum=checksum)
                decision = safety.scan(checksum, workspace_id=workspace['id'], phase='upload', artifact_path=output,
                                       metadata={'sha256': checksum, 'size_bytes': size, 'mime_type': 'image/png', **validated})
                decision = safety.record(conn, decision, workspace_id=workspace['id'], phase='upload',
                                         subject_digest=checksum, asset_id=copied)
                row['metadata'] = {**initial, **validated, 'safety': decision.public(), 'safety_case_id': decision.case_id}
                state = 'rejected' if decision.status == 'block' else 'ready' if decision.status == 'allow' else 'scanning'
                if state != 'rejected':
                    _, key, stored_metadata = assets.persist_validated(row, output)
                    row.update(object_key=key, metadata=stored_metadata)
                else:
                    row['metadata']['rejection_reason'] = 'The reference copy failed safety validation.'
            except SandboxUnavailable:
                # An offline codec/broker is recoverable. Roll back the new
                # derivative row instead of caching a permanent false rejection.
                fail(503, 'reference_processor_unavailable', 'The isolated image processor is unavailable. Retry image preparation when media validation is ready.')
            except Exception:
                state = 'rejected'
                row['metadata'] = {**initial, 'rejection_reason': 'The reference copy failed integrity, format or safety validation.'}
            conn.execute('UPDATE assets SET status=%s,size_bytes=%s,checksum=%s,object_key=%s,metadata=%s WHERE id=%s',
                         (state, row['size_bytes'], row['checksum'], row['object_key'], jsonb(row['metadata']), copied))
    assert_current(conn, row)
    return assets.public_asset(conn.execute('SELECT * FROM assets WHERE id=%s', (copied,)).fetchone())
