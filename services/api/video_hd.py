"""Canonical admission and one-attempt publication for explicit native HD video."""
import re
from pathlib import Path

from . import config, db, jobs
from .errors import fail
from services.workers.media.native import video_hd as native
from services.workers.media.native.validation import MediaError


def capabilities(plan, retention_days, **kwargs):
    """Expose only each exact enabled and healthy native HD runtime profile."""
    return native.capabilities(plan, retention_days, **kwargs)


def validate_inputs(inputs, parameters, capability_id=native.CAPABILITY_720):
    """Validate fixed controls before any quote, reservation or model admission."""
    if not isinstance(inputs, dict) or set(inputs) - {'prompt', 'asset_ids'} or inputs.get('asset_ids'):
        fail(422, 'unsupported_conditioning', 'This native HD profile accepts a descriptive text prompt only.')
    if 'asset_ids' in inputs and inputs['asset_ids'] != []:
        fail(422, 'unsupported_conditioning', 'This native HD profile accepts no attached assets.')
    try:
        return native.settings(inputs.get('prompt'), parameters, capability_id=capability_id)
    except MediaError as error:
        fail(422, error.code.lower(), str(error))


def validate_quote(conn, workspace_id, body, capability):
    """Quote hook matching the existing conditioned-video calling convention."""
    del conn, workspace_id
    if not isinstance(capability, dict) or capability.get('route') != native.ROUTE:
        fail(422, 'unsupported_capability', 'Select an exact native HD engineering profile.')
    return validate_inputs(body.get('input'), body.get('parameters', {}), capability.get('id'))


def _limits(capability_id):
    candidates = native.capabilities('creator', 1, health={}, include_disabled=True)
    return next(cap['limits'] for cap in candidates if cap['id'] == capability_id)


def validate_admission(quote, capability):
    """Fail closed when a quoted native HD geometry, release or limit changed."""
    keys = ('id', 'model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest')
    quoted = {**quote, 'id': quote.get('capability_id')}
    if (capability.get('id') not in native.PROFILES or capability.get('route') != native.ROUTE or
        any(quoted.get(key) != capability.get(key) for key in keys) or quote.get('limits') != capability.get('limits')):
        fail(409, 'release_withdrawn', 'The exact quoted native HD profile or its execution limits changed.')


def _validate_manifest(metadata, quote):
    capability_id = quote['capability_id']; p = native.profile(capability_id)
    required = {key: quote[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest')}
    required.update(capability_id=capability_id, upstream_revision=native.REVISION,
        duration_limit_seconds=5, num_inference_steps=10, base_transformer_evaluations=10,
        sr_transformer_evaluations=0, generation_chains=1, audio_present=True,
        input_training_included=False, synthetic=False, qualified=False, final_resize='none',
        cuda_synchronized_before_release=True, **native.geometry(capability_id))
    if not isinstance(metadata, dict) or any(type(metadata.get(key)) is not type(value) or metadata.get(key) != value
                                             for key, value in required.items()):
        raise MediaError('MANIFEST_MISMATCH', 'The native HD result differs from accepted pins, geometry, crop or forward counts.')
    raw, final, child = (metadata.get(key) for key in ('raw_generated_frames', 'final_frames', 'child_execution'))
    if (not isinstance(raw, dict) or raw.get('shape') != [121, p['raw_height'], p['width'], 3] or
        raw.get('dtype') not in {'float16', 'float32', 'float64'} or
        not re.fullmatch(r'[0-9a-f]{64}', str(raw.get('sha256'))) or
        not isinstance(final, dict) or final.get('shape') != [121, p['height'], p['width'], 3] or
        final.get('dtype') != 'uint8' or not re.fullmatch(r'[0-9a-f]{64}', str(final.get('sha256'))) or
        not isinstance(child, dict) or child.get('reaped') is not True or
        child.get('cuda_synchronized_before_exit') is not True or child.get('forced') is not False):
        raise MediaError('MANIFEST_MISMATCH', 'Actual raw frames, encoder pixels or confirmed CUDA drain are missing.')
    for key in ('torch_peak_allocated_bytes', 'torch_peak_reserved_bytes'):
        value = metadata.get(key)
        if type(value) is not int or not 0 <= value <= native.MAX_TORCH_BYTES:
            raise MediaError('MANIFEST_MISMATCH', 'The native HD result exceeds its admitted Torch memory bound.')
    return metadata


def generate(job, output_path, *, cancelled):
    """Record one durable intent; never replay an uncertain native generation."""
    from .worker import LeaseLost, _owns
    from services.workers.media.native.video_hd_client import generate_video_hd

    q = job['payload']; capability_id = q.get('capability_id'); p = native.profile(capability_id)
    expected = {'route': native.ROUTE, 'mode': 'video', 'environment_profile': 'gpu-staging',
        'model_id': native.MODEL, 'release_id': p['release_id'], 'checkpoint_digest': native.CHECKPOINT,
        'adapter_digest': native.source_digest()}
    if any(q.get(key) != value for key, value in expected.items()) or q.get('limits') != _limits(capability_id):
        raise MediaError('RELEASE_MISMATCH', 'The accepted native HD pins, geometry or execution limits changed.')
    parameters = validate_inputs(q['input'], q['parameters'], capability_id)
    if cancelled():
        raise InterruptedError('Cancelled before native HD dispatch.')
    with db.transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
        current = jobs.internal_job(conn, job['workspace_id'], job['id'], True)
        if not _owns(conn, job):
            raise LeaseLost('Native HD dispatch lease was superseded')
        if current['cancel_requested'] or current['state'] in config.TERMINAL:
            raise InterruptedError('Cancelled before native HD dispatch.')
        inserted = conn.execute(
            'INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) '
            'VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',
            (job['id'], job['workspace_id'], q['route'], q['input_digest'], job.get('_lease_token')),
        ).fetchone()
        if not inserted:
            raise MediaError('ATTEMPT_EXISTS', 'A durable native HD intent already exists; never redispatch after failover.')
    metadata = generate_video_hd(q['input']['prompt'], parameters, output_path, job_id=job['id'],
        workspace_id=job['workspace_id'], request_id=job['id'], capability_id=capability_id,
        model_id=q['model_id'], release_id=q['release_id'], checkpoint_digest=q['checkpoint_digest'],
        runtime_image_digest=q['runtime_image_digest'], adapter_digest=q['adapter_digest'], cancelled=cancelled)
    _validate_manifest(metadata, q)
    native.validate_video(Path(output_path), capability_id=capability_id, expected=metadata)
    if cancelled():
        raise InterruptedError('Cancelled before native HD publication.')
    return metadata


def purge(job_id, workspace_id, *, capability_id):
    """Purge the original exact profile even when public admission is disabled."""
    from services.workers.media.native.video_hd_client import purge_video_hd
    native.profile(capability_id)
    return purge_video_hd(job_id, workspace_id, capability_id=capability_id)
