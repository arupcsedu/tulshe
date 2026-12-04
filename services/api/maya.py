"""Separate Bengali stock-voice capability; unavailable until exact runtime approval."""
import os

import httpx

from services.workers.media.native import maya as native, maya_client
from services.workers.media.native.validation import MediaError

PIN_KEYS = ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest',
            'tokenizer_digest', 'template_digest')


def limits():
    return {'max_input_characters': 256, 'max_input_bytes': 1536, 'max_duration_seconds': 30,
            'max_execution_seconds': native.EXECUTION_SECONDS, 'max_output_bytes': native.MAX_BYTES,
            'sample_rate': 24000, 'channels': 1}


def status():
    if (os.getenv(native.ENV + '_ENABLED') != '1'
            or os.getenv(native.ENV + '_ENGINEERING_CANARY') != '1'):
        return {}
    try:
        cfg, token = native.configuration()
        with httpx.Client(timeout=.5, trust_env=False, follow_redirects=False) as client:
            response = client.get(cfg['base_url'] + '/healthz', headers={'Authorization': 'Bearer ' + token})
        value = response.json()
        expected = {key: cfg[key] for key in (*PIN_KEYS, 'asset_approval_digest', 'wheel_manifest_sha256')}
        expected.update(capability_id=native.CAPABILITY, resource_pool_id='gpu-media',
                        max_execution_seconds=native.EXECUTION_SECONDS, languages=['bn'], voices=list(native.VOICES),
                        resident_model_loads=0, models_loaded=False, qualified=False,
                        engineering_only=True, human_reviewed=False)
        if (response.status_code != 200 or type(value) is not dict or value.get('ready') is not True
                or any(type(value.get(k)) is not type(v) or value.get(k) != v for k, v in expected.items())):
            return {}
        return value
    except (MediaError, httpx.HTTPError, ValueError, TypeError):
        return {}


def capabilities(plan, retention_days):
    del plan
    info = status()
    ready = bool(info)
    cap = {'id': native.CAPABILITY, 'name': 'Maya · Bengali stock voices', 'label': 'Maya · Bengali stock voices',
           'mode': 'speech', 'model_id': native.MODEL, 'route': native.ROUTE, 'release_id': native.RELEASE,
           'price_credits': 60, 'price_scope': 'Provisional engineering credits; production pricing unqualified.',
           'readiness': 'dev_ready' if ready else 'blocked', 'available': ready, 'qualified': False,
           'auto_eligible': False, 'unavailable_code': None if ready else 'route_unavailable',
           'unavailable_reason': None if ready else 'Bengali stock voices await native-speaker review.',
           'environment_profile': 'gpu-staging', 'resource_pool_id': 'gpu-media',
           'languages': ['bn'], 'voices': list(native.VOICES), 'inputs': ['text'], 'outputs': ['audio'],
           'output_mime_types': ['audio/wav'], 'supports_reference_audio': False, 'supports_reference_images': False,
           'external': False, 'paid_only': False, 'provider': None, 'provider_details': {},
           'retention_days': retention_days, 'checkpoint_revision': native.REVISION, 'upstream_revision': native.REVISION,
           'limits': limits(), 'parameters': {
               'voice': {'type': 'string', 'enum': list(native.VOICES), 'default': 'Ahana', 'title': 'Stock voice'},
               'language': {'type': 'string', 'enum': ['bn'], 'default': 'bn', 'title': 'Language'},
               'duration_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 30, 'default': 15, 'title': 'Maximum duration (seconds)'},
               'seed': {'type': 'integer', 'minimum': 0, 'maximum': 2147483647, 'default': 42, 'title': 'Seed'}},
           'runtime_version': 'Maya3 0.1.0 pinned source; Torch 2.8.0/cu128; Transformers 5.6.2',
           'license': 'Apache-2.0 Maya model/code; CC-BY-4.0 Kyutai Mimi attribution retained.',
           'limitation': 'Two synthetic stock personas; text only, Bengali only. Maximum duration can stop before all text is spoken. No cloning, reference audio, speaker embeddings or input training. Bengali naturalness, intelligibility and pronunciation require independent human review.'}
    if ready:
        cap.update({key: info[key] for key in PIN_KEYS if key not in {'model_id', 'release_id'}})
    return [cap]


def validate_inputs(inputs, parameters):
    from .errors import fail
    if type(inputs) is not dict or set(inputs) - {'prompt', 'asset_ids'} or inputs.get('asset_ids'):
        fail(422, 'unsupported_conditioning', 'This speech model accepts text and its two stock voices only.')
    if 'asset_ids' in inputs and inputs['asset_ids'] != []:
        fail(422, 'unsupported_conditioning', 'This speech model accepts no attached assets.')
    try:
        return native.settings(inputs.get('prompt'), parameters)
    except MediaError as error:
        fail(422, error.code.lower(), str(error))


def assert_current(quote):
    native.need(os.getenv(native.ENV + '_ENABLED') == '1'
                and os.getenv(native.ENV + '_ENGINEERING_CANARY') == '1', 'RELEASE_MISMATCH')
    cfg, _ = native.configuration()
    native.need(quote.get('capability_id') == native.CAPABILITY and quote.get('route') == native.ROUTE
                and quote.get('mode') == 'speech' and quote.get('environment_profile') == 'gpu-staging'
                and quote.get('limits') == limits() and all(quote.get(key) == cfg[key] for key in PIN_KEYS),
                'RELEASE_MISMATCH')
    return cfg


def validate_admission(quote, capability):
    from .errors import fail
    try:
        assert_current(quote)
        native.need(capability.get('id') == native.CAPABILITY
                    and capability.get('limits') == limits()
                    and all(quote.get(key) == capability.get(key) for key in PIN_KEYS), 'RELEASE_MISMATCH')
    except MediaError:
        fail(409, 'release_withdrawn', 'The accepted Bengali stock-voice model changed. Request a new quote.')


def validate_publication(quote, result):
    cfg = assert_current(quote)
    params = native.settings(quote['input']['prompt'], quote['parameters'])
    rows = result.get('assets')
    native.need(type(rows) is list and len(rows) == 1, 'MANIFEST_MISMATCH')
    metadata = rows[0]
    # _publish attaches the exact native metadata as result.assets; the immutable
    # quote/runtime checks are repeated inside the final settlement guard.
    maya_client.checked_metadata(metadata, {key: cfg[key] for key in (*PIN_KEYS, 'asset_approval_digest')}, params)


def generate(job, path, *, cancelled):
    from . import config, db, jobs
    from .worker import _owns, LeaseLost
    quote = job['payload']
    assert_current(quote)
    params = validate_inputs(quote['input'], quote['parameters'])
    if cancelled():
        raise InterruptedError('Cancelled before the Bengali stock-voice intent')
    with db.transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE', (job['workspace_id'],))
        current = jobs.internal_job(conn, job['workspace_id'], job['id'], True)
        if not _owns(conn, job):
            raise LeaseLost('Bengali speech owner changed before its original dispatch')
        if current['state'] in config.TERMINAL or current['cancel_requested']:
            raise InterruptedError('Cancelled before Bengali speech dispatch')
        row = conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) '
                           'VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',
                           (job['id'], job['workspace_id'], quote['route'], quote['input_digest'], job.get('_lease_token'))).fetchone()
        native.need(row is not None, 'ATTEMPT_EXISTS')
    metadata = maya_client.generate(quote['input']['prompt'], params, path, job_id=job['id'],
                                   workspace_id=job['workspace_id'], accepted=quote, cancelled=cancelled)
    assert_current(quote)
    if cancelled():
        raise InterruptedError('Cancelled before Bengali speech publication')
    return metadata


def purge(job_id, workspace_id):
    return maya_client.purge(job_id, workspace_id)
