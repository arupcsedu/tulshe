"""Two-reference admission/publication guards; explicit integration is required.

No serving or cleanup feature flag is consulted here. Current source rights,
safety, scope and retention are checked at every caller-owned boundary. Historic
asset access checks source authority without renewing model serving permission.
"""
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from datetime import datetime
import re

from fastapi import HTTPException
from .db import now
from .errors import fail
from services.workers.image import pair_reference as pair
from services.workers.image import reference as single
from services.workers.image.registry import MODELS
from services.workers.image.validation import ImageError, settings

CAPABILITY = pair.CAPABILITY
RELEASE = pair.RELEASE
TARGET = pair.TARGET
ROUTE = 'native-diffusers-pair-image'
LIMITS = {'max_input_tokens': 8000, 'max_images': 1, 'max_width': 1024, 'max_height': 1024,
          'max_pixels': 1048576, 'dimension_multiple': 32, 'max_steps': 4,
          'max_output_bytes': 8388608, 'max_execution_seconds': 180,
          'max_reference_images': 2, 'max_reference_bytes': pair.MAX_REFERENCE_BYTES,
          'max_total_reference_bytes': pair.MAX_TOTAL_REFERENCE_BYTES,
          'max_total_reference_pixels': pair.MAX_TOTAL_REFERENCE_PIXELS,
          'min_reference_dimension': 32, 'max_reference_width': 1024, 'max_reference_height': 1024,
          'reference_dimension_multiple': 32, 'reference_mime_types': ['image/png', 'image/jpeg'],
          'supports_masks': False}
_VISITING = ContextVar('image_pair_source_access', default=())
_DEPENDENCY_CHECKS = ContextVar('image_pair_dependency_checks', default=None)
MAX_DEPENDENCY_CHECKS = 64


@contextmanager
def _dependency_check():
    """One finite budget across every branch of a top-level source access.

    Do not memoize a prior authorization: repeated checks still see current
    source authority, but a compact shared DAG cannot multiply SQL work without
    a bound. Ordinary non-pair assets outside a pair traversal remain a no-op.
    """
    checks = _DEPENDENCY_CHECKS.get()
    token = None
    if checks is None:
        checks = [0]
        token = _DEPENDENCY_CHECKS.set(checks)
    try:
        checks[0] += 1
        if checks[0] > MAX_DEPENDENCY_CHECKS:
            fail(410, 'image_pair_source_unavailable', 'The recorded image dependency history exceeds this access profile.')
        yield
    finally:
        if token is not None:
            _DEPENDENCY_CHECKS.reset(token)


def selected(value):
    return type(value) is dict and value.get('capability_id', value.get('id')) == CAPABILITY


def _same(value, expected):
    if type(value) is not type(expected):
        return False
    if type(expected) is dict:
        return set(value) == set(expected) and all(_same(value[k], v) for k, v in expected.items())
    if type(expected) is list:
        return len(value) == len(expected) and all(_same(a, b) for a, b in zip(value, expected))
    return value == expected


def _profile(value):
    model = MODELS[pair.BASE_CAPABILITY]
    expected = {'mode': 'image', 'route': ROUTE, 'environment_profile': 'gpu-staging',
                'model_id': model['model_id'], 'release_id': RELEASE,
                'checkpoint_digest': model['checkpoint_digest'], 'checkpoint_revision': model['revision'],
                'runtime_version': 'diffusers==0.37.0', 'conditioning_adapter_digest': pair.source_digest(),
                'limits': LIMITS}
    if (not selected(value) or any(not _same(value.get(k), v) for k, v in expected.items())
            or not re.fullmatch('sha256:[a-f0-9]{64}', str(value.get('runtime_image_digest', '')))
            or value.get('conditioning') is not None):
        fail(409, 'image_pair_profile_changed', 'The accepted two-reference profile changed. Request a fresh quote.')


def _source(conn, workspace, project_id, ident):
    if type(ident) is not str or not re.fullmatch('[A-Za-z0-9_.:-]{1,160}', ident):
        fail(422, 'unsupported_conditioning', 'Choose exactly two accepted images from this project.')
    row = conn.execute("SELECT * FROM assets WHERE id=%s AND workspace_id=%s AND project_id=%s "
                       "AND status='ready' AND expires_at>clock_timestamp()", (ident, workspace, project_id)).fetchone()
    if not row:
        fail(422, 'asset_not_ready', 'An accepted source is unavailable in this project or is still being checked.')
    # Fail closed even if a stale/repaired row still says ready after withdrawal.
    if conn.execute("SELECT 1 FROM rights_withdrawals WHERE kind='asset' AND subject_id=%s "
                    "AND workspace_id=%s LIMIT 1", (ident, workspace)).fetchone():
        fail(422, 'image_source_withdrawn', 'An accepted source no longer has current usage rights.')
    from .assets import assert_safe
    assert_safe(conn, row)
    metadata = row.get('metadata')
    if type(metadata) is not dict or ('manifest' in metadata and type(metadata['manifest']) is not dict):
        fail(422, 'unsupported_conditioning', 'A source requires validated image metadata.')
    metadata = metadata.get('manifest') or metadata
    ref = {'asset_id': row['id'], 'workspace_id': workspace, 'project_id': project_id,
           'sha256': row['checksum'], 'mime_type': row['mime_type'], 'size_bytes': row['size_bytes'],
           'width': metadata.get('width'), 'height': metadata.get('height'),
           'expires_at': row['expires_at'].isoformat()}
    try:
        single.validate_refs({'reference': ref}, workspace)
        if ref['size_bytes'] > pair.MAX_REFERENCE_BYTES:
            raise ImageError('REFERENCE_LIMIT', 'The source exceeds the pair recipe byte bound.')
    except (ImageError, KeyError, TypeError, AttributeError):
        fail(422, 'unsupported_conditioning', 'Use two validated bounded PNG/JPEG images with aligned dimensions.')
    return row, ref


def _resolve_sources(conn, workspace, project_id, inputs):
    if (type(inputs) is not dict or set(inputs) != {'prompt', 'asset_ids'}
            or type(inputs.get('asset_ids')) is not list or len(inputs['asset_ids']) != 2):
        fail(422, 'unsupported_conditioning', 'Choose exactly two ordered images without audio, masks or other inputs.')
    ids = inputs['asset_ids']
    if any(type(ident) is not str for ident in ids) or ids[0] == ids[1]:
        fail(422, 'unsupported_conditioning', 'Choose two distinct original reference images.')
    values = tuple(_source(conn, workspace, project_id, ident) for ident in ids)
    refs = {'references': [ref for _row, ref in values]}
    try:
        pair.validate_refs(refs, workspace)
    except ImageError:
        fail(422, 'unsupported_conditioning', 'The two sources exceed the accepted pair limits or are duplicates.')
    return refs, tuple(row for row, _ref in values)


def resolve(conn, workspace, project_id, inputs, capability):
    _profile(capability)
    return _resolve_sources(conn, workspace, project_id, inputs)[0]


def validate_quote(conn, workspace, body, capability):
    _profile(capability)
    inputs = body.get('input')
    prompt = inputs.get('prompt') if type(inputs) is dict else None
    if type(prompt) is not str or not prompt.strip() or '\x00' in prompt:
        fail(422, 'invalid_input', 'Enter an image instruction and choose two reference images.')
    try:
        length = len(prompt.encode('utf-8'))
    except UnicodeError:
        fail(422, 'invalid_input', 'Enter an instruction using valid UTF-8 text.')
    if length > 7872:
        fail(422, 'input_limit_exceeded', 'The instruction exceeds the accepted image text limit.')
    try:
        settings(body.get('parameters', {}), MODELS[pair.BASE_CAPABILITY])
    except ImageError as error:
        fail(422, error.code.lower(), str(error))
    return resolve(conn, workspace, body['project_id'], inputs, capability)


def validate_accepted(conn, quote):
    try:
        current = resolve(conn, quote['workspace_id'], quote['project_id'], quote['input'], quote)
    except HTTPException as error:
        if error.status_code in {404, 410, 422}:
            fail(409, 'image_pair_source_changed', 'An accepted source changed, expired or became unavailable.')
        raise
    if not _same(current, quote.get('conditioning_refs')):
        fail(409, 'image_pair_source_changed', 'The ordered source binding changed. Request a fresh quote.')
    return current


def source_expiry(quote):
    try:
        refs = pair.validate_refs(quote.get('conditioning_refs'), quote['workspace_id'])
        return min(datetime.fromisoformat(ref['expires_at'].replace('Z', '+00:00')) for ref in refs)
    except (ImageError, KeyError, ValueError, TypeError):
        fail(409, 'image_pair_source_changed', 'The two accepted source expiries are unavailable or expired.')


@contextmanager
def local_references(quote):
    """Stage both originals with existing authenticated-decryption primitives."""
    from . import assets
    from .db import transaction
    with transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (quote['workspace_id'],))
        validate_accepted(conn, quote)
        _refs, rows = _resolve_sources(conn, quote['workspace_id'], quote['project_id'], quote['input'])
    with ExitStack() as stack:
        local = tuple(single.TransportReference(row['id'], row['workspace_id'],
                      stack.enter_context(assets.plaintext(row)), row['mime_type'], row['checksum']) for row in rows)
        pair.local_bytes(local, quote['conditioning_refs'], quote['workspace_id'])
        # Materialization/decryption may have waited for another storage owner.
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (quote['workspace_id'],))
            validate_accepted(conn, quote)
        yield local


def validate_output_binding(quote, metadata):
    _profile(quote)
    source_expiry(quote)
    try:
        controls = settings(quote.get('parameters'), MODELS[pair.BASE_CAPABILITY])
    except ImageError:
        fail(409, 'image_pair_result_invalid', 'The accepted image controls are unavailable.')
    expected = {**pair.manifest(quote['conditioning_refs'], quote['workspace_id']),
                'model_id': quote['model_id'], 'release_id': RELEASE,
                'checkpoint_digest': quote['checkpoint_digest'], 'upstream_revision': quote['checkpoint_revision'],
                'runtime_image_digest': quote['runtime_image_digest'], 'upstream_pipeline_sha256': pair.PIPELINE_SHA256,
                'synthetic': False, 'environment_profile': 'gpu-staging', 'qualified': False,
                'human_reviewed': False, 'quality_qualified': False, 'generation_chains': 1,
                'input_training_included': False, 'mime_type': 'image/png',
                **{key: controls[key] for key in ('width', 'height', 'num_inference_steps', 'seed')}}
    if type(metadata) is not dict or any(not _same(metadata.get(k), v) for k, v in expected.items()):
        fail(409, 'image_pair_result_invalid', 'The output changed its accepted sources or native model identity.')


def validate_publication(conn, quote, metadata):
    validate_accepted(conn, quote)
    validate_output_binding(quote, metadata)
    try:
        expiry = datetime.fromisoformat(metadata['expires_at'].replace('Z', '+00:00'))
        if expiry.tzinfo is None or not now() < expiry <= source_expiry(quote):
            raise ValueError()
    except (KeyError, TypeError, ValueError, AttributeError):
        fail(409, 'image_pair_result_invalid', 'The output cannot outlive either accepted source.')


def validate_result_publication(conn, quote, result):
    manifests = result.get('assets') if type(result) is dict else None
    if type(manifests) is not list or len(manifests) != 1:
        fail(409, 'image_pair_result_invalid', 'Exactly one original pair-reference image is required.')
    validate_publication(conn, quote, manifests[0])


def assert_asset_sources(conn, row):
    """Download/issued-link guard: source authority only, no serving renewal.

    Root must call this from assets.assert_safe. Both direct download and an
    already-issued signed link then traverse the same live source checks.
    """
    metadata = row.get('metadata')
    manifest = metadata.get('manifest') if type(metadata) is dict else None
    pair_asset = selected(manifest)
    if not pair_asset and _DEPENDENCY_CHECKS.get() is None:
        return
    with _dependency_check():
        if pair_asset:
            _assert_pair_asset_sources(conn, row, manifest)


def _assert_pair_asset_sources(conn, row, manifest):
    identity = (row['workspace_id'], row['id'])
    visits = _VISITING.get()
    if identity in visits or len(visits) >= 16:
        fail(410, 'image_pair_source_unavailable', 'A recorded image dependency is cyclic or exceeds its access bound.')
    token = _VISITING.set((*visits, identity))
    try:
        if (manifest.get('workspace_id') != row['workspace_id'] or manifest.get('project_id') != row['project_id']
                or manifest.get('asset_id') != row['id'] or type(manifest.get('job_id')) is not str):
            fail(410, 'image_pair_source_unavailable', 'The recorded pair-image scope is unavailable.')
        copied = manifest.get('copied_from')
        if copied is not None:
            # Existing branching copies immutable output bytes without a new
            # generation/job. Its dependency is the original output asset,
            # whose own assert_safe recursively checks both initial sources.
            if (type(copied) is not dict
                    or set(copied) != {'project_id', 'revision', 'asset_id', 'sha256', 'generated_at'}
                    or type(copied['project_id']) is not str or type(copied['revision']) is not int
                    or copied['revision'] < 1 or copied['asset_id'] == row['id']
                    or not _same(manifest.get('source_assets'),
                                 [{'asset_id': copied['asset_id'], 'sha256': copied['sha256']}])):
                fail(410, 'image_pair_source_unavailable', 'The immutable image-copy dependency changed.')
            original, ref = _source(conn, row['workspace_id'], copied['project_id'], copied['asset_id'])
            if (row.get('checksum') != copied['sha256'] or ref['sha256'] != copied['sha256']
                    or row.get('size_bytes') != original['size_bytes'] or row.get('mime_type') != original['mime_type']
                    or row['expires_at'] > original['expires_at']
                    or not _same(manifest.get('width'), ref['width'])
                    or not _same(manifest.get('height'), ref['height'])):
                fail(410, 'image_pair_source_unavailable', 'The copied image differs from its original bytes or retention.')
            return
        job = conn.execute('SELECT payload FROM jobs WHERE id=%s AND workspace_id=%s AND project_id=%s',
                           (manifest['job_id'], row['workspace_id'], row['project_id'])).fetchone()
        accepted = job['payload'] if job else None
        if not selected(accepted):
            fail(410, 'image_pair_source_unavailable', 'The original pair-image source binding is unavailable.')
        # Historic access intentionally ignores runtime source digests/flags.
        current, _rows = _resolve_sources(conn, row['workspace_id'], row['project_id'], accepted['input'])
        if (not _same(current, accepted.get('conditioning_refs'))
                or not _same(manifest.get('source_assets'), pair.manifest(current, row['workspace_id'])['source_assets'])
                or row['expires_at'] > source_expiry(accepted)):
            fail(410, 'image_pair_source_unavailable', 'An original source binding or retention limit changed.')
    except HTTPException as error:
        if error.status_code in {404, 409, 410, 422, 503}:
            fail(410, 'image_pair_source_unavailable', 'An original image source is no longer authorized or retained.')
        raise
    except (KeyError, TypeError, ValueError, AttributeError, ImageError):
        fail(410, 'image_pair_source_unavailable', 'The recorded image dependencies are unavailable.')
    finally:
        _VISITING.reset(token)
