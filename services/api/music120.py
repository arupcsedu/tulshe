"""Canonical custody for the opt-in, fixed two-minute native music profile."""
from pathlib import Path

from . import config, db, jobs
from .errors import fail
from services.workers.media.native import music120 as native
from services.workers.media.native.validation import MediaError


def validate_inputs(inputs, parameters):
    """Reject unsupported conditioning before a quote or credit reservation."""
    if not isinstance(inputs, dict):
        fail(422, 'invalid_input', 'A music prompt is required.')
    if set(inputs) - {'prompt', 'lyrics', 'style', 'asset_ids'} or inputs.get('asset_ids'):
        fail(422, 'unsupported_conditioning', 'This music profile accepts text, lyrics and style only.')
    if 'asset_ids' in inputs and inputs['asset_ids'] != []:
        fail(422, 'unsupported_conditioning', 'This music profile accepts no attached assets.')
    try:
        return native.settings(inputs.get('prompt'), parameters,
                               lyrics=inputs.get('lyrics', ''), style=inputs.get('style', ''))
    except MediaError as error:
        fail(422, error.code.lower(), str(error))


def generate(job, output_path, *, cancelled):
    """Fence one immutable native submission and return verified artifact metadata."""
    from .worker import LeaseLost, _owns
    from services.workers.media.native.music120_client import generate_song120

    q = job['payload']
    expected = {'route': native.ROUTE, 'capability_id': native.CAPABILITY,
                'mode': 'song', 'environment_profile': 'gpu-staging',
                'model_id': native.MODEL, 'release_id': native.RELEASE,
                'checkpoint_digest': native.CHECKPOINT, 'adapter_digest': native.source_digest()}
    if any(q.get(key) != value for key, value in expected.items()):
        raise MediaError('RELEASE_MISMATCH', 'The accepted two-minute music pins differ from this adapter.')
    parameters = validate_inputs(q['input'], q['parameters'])
    if cancelled():
        raise InterruptedError('Cancelled before two-minute music dispatch.')
    with db.transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
        current = jobs.internal_job(conn, job['workspace_id'], job['id'], True)
        if not _owns(conn, job):
            raise LeaseLost('Two-minute music dispatch lease was superseded')
        if current['cancel_requested'] or current['state'] in config.TERMINAL:
            raise InterruptedError('Cancelled before two-minute music dispatch.')
        inserted = conn.execute(
            'INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) '
            'VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',
            (job['id'], job['workspace_id'], q['route'], q['input_digest'], job.get('_lease_token')),
        ).fetchone()
        if not inserted:
            raise MediaError('ATTEMPT_EXISTS', 'A durable music intent already exists; never redispatch after failover.')
    metadata = generate_song120(
        q['input']['prompt'], parameters, output_path, job_id=job['id'],
        workspace_id=job['workspace_id'], request_id=job['id'],
        lyrics=q['input'].get('lyrics', ''), style=q['input'].get('style', ''),
        model_id=q['model_id'], release_id=q['release_id'],
        checkpoint_digest=q['checkpoint_digest'], runtime_image_digest=q['runtime_image_digest'],
        cancelled=cancelled,
    )
    required = {key: q[key] for key in ('model_id', 'release_id', 'checkpoint_digest',
                                        'runtime_image_digest', 'adapter_digest')}
    required.update(duration_limit_seconds=120, num_inference_steps=8)
    if not isinstance(metadata, dict) or any(metadata.get(key) != value for key, value in required.items()):
        raise MediaError('MANIFEST_MISMATCH', 'The native music result differs from the accepted pins or fixed controls.')
    native.validate_audio(Path(output_path).read_bytes(), expected=metadata)
    if cancelled():
        raise InterruptedError('Cancelled before two-minute music publication.')
    return metadata


def purge(job_id, workspace_id):
    """Deletion stays available after public feature withdrawal."""
    from services.workers.media.native.music120_client import purge_music120
    return purge_music120(job_id, workspace_id)
