"""One immutable Bengali request; uncertain dispatch never retries inference."""
import base64
import json
from pathlib import Path
import re
import time

import httpx

from . import maya
from .validation import MediaError


def ident(value):
    maya.need(type(value) is str and re.fullmatch(r'[A-Za-z0-9_:.-]{1,160}', value), 'INVALID_INPUT')
    return value


def checked_metadata(value, pins, params):
    expected = {**pins, 'model_id': maya.MODEL, 'release_id': maya.RELEASE,
                'upstream_revision': maya.REVISION, 'capability_id': maya.CAPABILITY,
                'stock_named_voice': True, 'speaker_embedding_used': False, 'reference_audio_used': False,
                'input_training_included': False, 'synthetic': False, 'qualified': False,
                'engineering_only': True, 'human_reviewed': False, 'quality_qualified': False,
                'wheel_manifest_sha256': maya.WHEEL_SHA256,
                'generation_chains': 1, 'physical_device': 4, 'logical_cuda_device': 0,
                'language': 'bn', 'voice': params['voice'], 'seed': params['seed'],
                'duration_limit_seconds': params['duration_seconds'], 'cuda_synchronized_before_release': True}
    maya.need(type(value) is dict and all(type(value.get(k)) is type(v) and value.get(k) == v
                                        for k, v in expected.items()), 'MANIFEST_MISMATCH')
    child = value.get('child_execution', {})
    maya.need(type(value.get('physical_gpu_uuid')) is str
              and re.fullmatch(r'GPU-[a-f0-9-]{36}', value['physical_gpu_uuid'])
              and type(child) is dict and child.get('reaped') is True and child.get('forced') is False
              and child.get('cuda_synchronized_before_exit') is True
              and type(child.get('pid')) is int and child['pid'] > 0
              and type(child.get('start_ticks')) is str and re.fullmatch(r'[0-9]{1,30}', child['start_ticks']),
              'MANIFEST_MISMATCH')
    for key in ('torch_peak_allocated_bytes', 'torch_peak_reserved_bytes'):
        maya.need(type(value.get(key)) is int and 0 <= value[key] <= maya.MAX_TORCH_BYTES, 'MANIFEST_MISMATCH')
    return value


def generate(prompt, parameters, path, *, job_id, workspace_id, accepted, cancelled=lambda: False,
             _transport=None, _clock=time.monotonic, _sleep=time.sleep):
    params = maya.settings(prompt, parameters)
    deadline = _clock() + maya.EXECUTION_SECONDS
    request_id, workspace_id = ident(job_id), ident(workspace_id)
    cfg, secret = maya.configuration()
    keys = ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest',
            'tokenizer_digest', 'template_digest')
    maya.need(all(accepted.get(k) == cfg[k] for k in keys), 'RELEASE_MISMATCH')
    pins = {key: cfg[key] for key in (*keys, 'asset_approval_digest')}
    if cancelled():
        raise InterruptedError('Cancelled before Bengali runtime communication')
    dispatch_started = cancel_sent = False

    def cancel_original(client):
        nonlocal cancel_sent
        if dispatch_started and not cancel_sent:
            cancel_sent = True
            try:
                request(client, 'POST', '/v1/media/' + request_id + '/cancel', control=True)
            except (httpx.HTTPError, MediaError, ValueError):
                pass

    def request(client, method, suffix, body=None, *, control=False):
        if not control and cancelled():
            cancel_original(client)
            raise InterruptedError('Cancelled before reading the original Bengali request')
        request_deadline = _clock() + 5 if control else min(deadline, _clock() + 5)
        remaining = request_deadline - _clock()
        maya.need(remaining > 0, 'ATTEMPT_UNKNOWN')
        timeout = httpx.Timeout(remaining, connect=min(1, remaining))
        with client.stream(method, suffix, json=body, timeout=timeout) as response:
            raw = bytearray()
            for chunk in response.iter_bytes():
                maya.need(_clock() < request_deadline, 'ATTEMPT_UNKNOWN')
                if not control and cancelled():
                    cancel_original(client)
                    raise InterruptedError('Cancelled while reading the original Bengali request')
                raw.extend(chunk)
                maya.need(len(raw) <= maya.MAX_BYTES * 4 // 3 + 65536, 'RESPONSE_LIMIT')
            maya.need(_clock() < request_deadline, 'ATTEMPT_UNKNOWN')
            value = maya.strict_json(raw)
            maya.need(isinstance(value, dict), 'MALFORMED_RESPONSE')
            return response.status_code, value

    with httpx.Client(base_url=cfg['base_url'], headers={'Authorization': 'Bearer ' + secret,
                      'X-Workspace-ID': workspace_id}, timeout=httpx.Timeout(5, connect=1),
                      follow_redirects=False, trust_env=False, transport=_transport) as client:
        code, health = request(client, 'GET', '/healthz')
        maya.need(code == 200 and health.get('ready') is True and health.get('capability_id') == maya.CAPABILITY
                  and health.get('models_loaded') is False and health.get('qualified') is False
                  and health.get('wheel_manifest_sha256') == cfg['wheel_manifest_sha256']
                  and all(health.get(k) == v for k, v in pins.items()), 'RELEASE_MISMATCH')
        if cancelled():
            raise InterruptedError('Cancelled before the Bengali speech request')
        # Store only accepts its common closed identity/pin envelope. Additional
        # assets/tokenizer/template pins are independently bound in health/config.
        body = {'schema_version': '1.0.0', 'request_id': request_id, 'job_id': job_id,
                'workspace_id': workspace_id, 'capability_id': maya.CAPABILITY,
                **{key: pins[key] for key in keys[:5]}, 'prompt': prompt, 'parameters': params}
        state = None
        try:
            dispatch_started = True
            code, state = request(client, 'POST', '/v1/media/generate', body)
            maya.need(code in {200, 202}, 'DISPATCH_REJECTED')
        except httpx.TransportError:
            pass
        while not isinstance(state, dict) or state.get('state') not in {'completed', 'failed', 'cancelled'}:
            if cancelled():
                cancel_original(client)
                raise InterruptedError('Cancellation requested for the original Bengali attempt')
            maya.need(_clock() < deadline, 'ATTEMPT_UNKNOWN')
            _sleep(.2)
            try:
                code, state = request(client, 'GET', '/v1/media/' + request_id)
                maya.need(code != 404, 'ATTEMPT_UNKNOWN')
                maya.need(code == 200, 'STATUS_FAILED')
            except httpx.TransportError:
                continue
        if state['state'] == 'cancelled':
            raise InterruptedError('Original Bengali speech attempt cancelled')
        maya.need(state['state'] == 'completed', 'GENERATION_FAILED')
        maya.need(state.get('request_id') == request_id and state.get('job_id') == job_id
                  and state.get('workspace_id') == workspace_id, 'MANIFEST_MISMATCH')
        metadata = checked_metadata(state.get('metadata'), pins, params)
        encoded = state.get('audio_base64')
        maya.need(type(encoded) is str and len(encoded) <= maya.MAX_BYTES * 4 // 3 + 8, 'RESPONSE_LIMIT')
        try:
            raw = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise MediaError('MALFORMED_RESPONSE', 'The native speech response is not valid base64.') from None
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        quarantine = path.with_suffix('.quarantine.wav')
        try:
            quarantine.write_bytes(raw)
            remaining = deadline - _clock()
            maya.need(remaining > 1, 'ATTEMPT_UNKNOWN')
            checked = maya.validate_audio(quarantine, duration_seconds=params['duration_seconds'],
                                          expected=metadata, cancelled=cancelled, timeout=min(45, remaining))
            maya.need(_clock() < deadline, 'ATTEMPT_UNKNOWN')
            if cancelled():
                raise InterruptedError('Cancelled before Bengali speech publication')
            quarantine.replace(path)
            return {**metadata, **checked}
        finally:
            quarantine.unlink(missing_ok=True)


def purge(job_id, workspace_id, *, _transport=None):
    job_id, workspace_id = ident(job_id), ident(workspace_id)
    cfg, secret = maya.configuration(cleanup=True)
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False, transport=_transport) as client:
        response = client.delete(cfg['base_url'] + '/v1/media/' + job_id,
                                 headers={'Authorization': 'Bearer ' + secret, 'X-Workspace-ID': workspace_id})
    maya.need(response.status_code == 200, 'PURGE_FAILED')
    value = response.json()
    return (isinstance(value, dict) and value.get('deleted') is True and value.get('pending') is False
            and value.get('request_id') == job_id)
