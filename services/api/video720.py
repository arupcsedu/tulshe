"""Canonical admission, one-attempt custody and publication for upscaled720 AV."""
from pathlib import Path

from . import config, db, jobs
from .errors import fail
from services.workers.media.native import video720 as native
from services.workers.media.native.validation import MediaError


def validate_inputs(inputs, parameters):
    if not isinstance(inputs, dict) or set(inputs) - {'prompt', 'asset_ids'} or inputs.get('asset_ids'):
        fail(422, 'unsupported_conditioning', 'This upscaled video profile accepts a descriptive text prompt only.')
    if 'asset_ids' in inputs and inputs['asset_ids'] != []:
        fail(422, 'unsupported_conditioning', 'This video profile accepts no attached assets.')
    try:
        return native.settings(inputs.get('prompt'), parameters)
    except MediaError as error:
        fail(422, error.code.lower(), str(error))


def generate(job, output_path, *, cancelled):
    from .worker import LeaseLost, _owns
    from services.workers.media.native.video720_client import generate_video720

    q = job['payload']
    expected = {'route': native.ROUTE, 'capability_id': native.CAPABILITY,
                'mode': 'video', 'environment_profile': 'gpu-staging',
                'model_id': native.MODEL, 'release_id': native.RELEASE,
                'checkpoint_digest': native.CHECKPOINT, 'adapter_digest': native.source_digest()}
    if any(q.get(key) != value for key, value in expected.items()):
        raise MediaError('RELEASE_MISMATCH', 'The accepted upscaled video pins differ from this adapter.')
    limits = native.capabilities('creator', 1, health={}, include_disabled=True)[0]['limits']
    if q.get('limits') != limits:
        raise MediaError('RELEASE_MISMATCH', 'The accepted video component pins or execution limits changed.')
    parameters = validate_inputs(q['input'], q['parameters'])
    if cancelled():
        raise InterruptedError('Cancelled before upscaled video dispatch.')
    with db.transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
        current = jobs.internal_job(conn, job['workspace_id'], job['id'], True)
        if not _owns(conn, job):
            raise LeaseLost('Upscaled video dispatch lease was superseded')
        if current['cancel_requested'] or current['state'] in config.TERMINAL:
            raise InterruptedError('Cancelled before upscaled video dispatch.')
        inserted = conn.execute(
            'INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) '
            'VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',
            (job['id'], job['workspace_id'], q['route'], q['input_digest'], job.get('_lease_token')),
        ).fetchone()
        if not inserted:
            raise MediaError('ATTEMPT_EXISTS', 'A durable video intent already exists; never redispatch after failover.')
    metadata = generate_video720(
        q['input']['prompt'], parameters, output_path, job_id=job['id'], workspace_id=job['workspace_id'],
        request_id=job['id'], model_id=q['model_id'], release_id=q['release_id'],
        checkpoint_digest=q['checkpoint_digest'], runtime_image_digest=q['runtime_image_digest'],
        adapter_digest=q['adapter_digest'], cancelled=cancelled,
    )
    required = {key: q[key] for key in ('model_id', 'release_id', 'checkpoint_digest',
                                        'runtime_image_digest', 'adapter_digest')}
    required.update(duration_limit_seconds=5, num_inference_steps=10, sr_evaluations=12,
                    sr_steps_per_tile=2, sr_tiles=6, frame_count=121, audio_present=True,
                    native_720_generation=False, input_training_included=False,
                    component_pins=q['limits']['component_pins'])
    if not isinstance(metadata, dict) or any(type(metadata.get(key)) is not type(value) or metadata.get(key) != value
                                             for key, value in required.items()):
        raise MediaError('MANIFEST_MISMATCH', 'The video result differs from accepted pins or the fixed upscale pipeline.')
    native.validate_video(Path(output_path), expected=metadata)
    if cancelled():
        raise InterruptedError('Cancelled before upscaled video publication.')
    return metadata


def purge(job_id, workspace_id):
    from services.workers.media.native.video720_client import purge_video720
    return purge_video720(job_id, workspace_id)
