"""One-submit native story client with exact health, source and output binding."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import story_video_spec as spec
from .conditioned import LocalAsset
from .conditioned_protocol import ID, SHA, utc
from .validation import MediaError

RESPONSE_CAP = spec.MAX_BYTES * 4 // 3 + 262144


def source_assets(refs, workspace_id):
    """Canonical source identities shared with the native receipt validator."""
    return [{'role': role, 'asset_id': refs[role]['asset_id'], 'workspace_id': workspace_id,
             'mime_type': refs[role]['mime_type'], 'sha256': refs[role]['sha256'],
             'size_bytes': refs[role]['size_bytes']}
            for role in ('reference', 'master') if role in refs]


def _sources(refs, workspace_id, parameters, master_offset_ms, reference, master):
    from .story_video_runtime import validate_refs
    validate_refs(refs, workspace_id=workspace_id, duration_seconds=parameters['duration_seconds'],
                  master_offset_ms=master_offset_ms)
    if (type(refs) is not dict or set(refs) - {'reference', 'master', 'duration_ms', 'master_offset_ms'}
            or type(master_offset_ms) is not int or not 0 <= master_offset_ms <= 120000
            or type(refs.get('duration_ms')) is not int
            or refs['duration_ms'] != parameters['duration_seconds'] * 1000
            or type(refs.get('master_offset_ms')) is not int or refs['master_offset_ms'] != master_offset_ms
            or master is None and master_offset_ms):
        raise MediaError('ASSET_SCOPE', 'Exact accepted video source references and excerpt are required')
    payloads = {}
    for role, asset in [('reference', reference), ('master', master)]:
        ref = refs.get(role)
        if ref is None and asset is None:
            continue
        if (type(ref) is not dict or not isinstance(asset, LocalAsset)
                or set(ref) - {'asset_id', 'sha256', 'mime_type', 'size_bytes', 'expires_at', 'workspace_id', 'project_id', 'width', 'height'}
                or not isinstance(ref.get('asset_id'), str) or not ID.fullmatch(ref['asset_id'])
                or not isinstance(ref.get('sha256'), str) or not SHA.fullmatch(ref['sha256'])
                or type(ref.get('size_bytes')) is not int or not 0 < ref['size_bytes'] <= spec.MAX_SOURCE_BYTES
                or ref.get('workspace_id', workspace_id) != workspace_id
                or asset.workspace_id != workspace_id or asset.asset_id != ref['asset_id']
                or asset.mime_type != ref.get('mime_type') or asset.sha256 != ref['sha256']
                or ref.get('mime_type') not in ({'image/png', 'image/jpeg'} if role == 'reference' else {'audio/wav'})):
            raise MediaError('ASSET_SCOPE', 'A local video source differs from its accepted immutable reference')
        if utc(ref.get('expires_at')) <= datetime.now(timezone.utc):
            raise MediaError('ASSET_EXPIRED', 'An accepted video source expired')
        path = Path(asset.path)
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as stream:
                before = os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode) or before.st_size != ref['size_bytes']:
                    raise ValueError()
                data = stream.read(spec.MAX_SOURCE_BYTES + 1)
                after = os.fstat(stream.fileno())
            linked = path.lstat()
            seal = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
            if (seal(before) != seal(after) or seal(after) != seal(linked) or len(data) != ref['size_bytes']
                    or hashlib.sha256(data).hexdigest() != ref['sha256']):
                raise ValueError()
        except (OSError, ValueError):
            raise MediaError('ASSET_INTEGRITY', 'An accepted local source changed before native transfer') from None
        payloads[role] = base64.b64encode(data).decode('ascii')
    return payloads


def _request(client, method, path, body=None):
    with client.stream(method, path, json=body) as response:
        captured = bytearray()
        for part in response.iter_bytes():
            captured.extend(part)
            if len(captured) > RESPONSE_CAP:
                raise MediaError('RESPONSE_LIMIT', 'Native video response exceeds its private transfer bound')
        try:
            value = json.loads(captured)
        except ValueError:
            raise MediaError('MALFORMED_RESPONSE', 'Native video receipt is not JSON') from None
        if type(value) is not dict:
            raise MediaError('MALFORMED_RESPONSE', 'Native video receipt is not an object')
        return response.status_code, value


def _receipt(value, ident, workspace_id, job_id):
    if (type(value) is not dict or value.get('request_id') != ident
            or value.get('workspace_id') != workspace_id or value.get('job_id') != job_id
            or value.get('state') not in {'queued', 'processing', 'completed', 'failed', 'cancelled'}):
        raise MediaError('MANIFEST_MISMATCH', 'Native video receipt differs from the accepted scoped attempt')


def _metadata(value, capability_id, pins, parameters, refs, workspace_id, master_offset_ms, scene_plan):
    p = spec.profile(capability_id)
    expected = {**pins, 'capability_id': capability_id, 'target': p['target'],
        'width': parameters['width'], 'height': parameters['height'], 'frame_rate': spec.FPS,
        'frame_count': spec.FPS * parameters['duration_seconds'],
        'duration_ms': parameters['duration_seconds'] * 1000, 'mime_type': 'video/mp4',
        'synthetic': False, 'conditioning_refs': refs, 'source_assets': source_assets(refs, workspace_id),
        'original_sources_unchanged': True, 'native_execution_verified': True, 'native_process_drained': True,
        'upstream_revision': p['revision'], 'native_source_revision': p['native_source_revision'],
        'physical_device': 4, 'resource_pool_id': 'gpu-media', 'qualified': False,
        'seed': parameters['seed'], 'num_inference_steps': parameters['num_inference_steps'],
        'scene_plan_sha256': spec.digest(scene_plan), 'scene_plan_method': scene_plan['method']}
    if 'resolution' in parameters:
        expected.update(spec.geometry(capability_id, parameters))
        expected['output_geometry_policy'] = 'native-64-grid-center-crop-no-rescale'
    if type(value) is not dict or any(type(value.get(key)) is not type(item) or value[key] != item
                                     for key, item in expected.items()):
        raise MediaError('MANIFEST_MISMATCH', 'Native video output provenance differs from the accepted profile or sources')
    for role in ('reference', 'master'):
        flag = value.get(role + '_source_unchanged')
        if (role in refs and flag is not True) or (role not in refs and flag is not None):
            raise MediaError('MANIFEST_MISMATCH', 'Native video did not preserve its accepted original source')
    if 'master' in refs and (type(value.get('master_offset_ms')) is not int
                             or value.get('master_offset_ms') != master_offset_ms
                             or value.get('master_audio_preserved') is not False):
        raise MediaError('MANIFEST_MISMATCH', 'Native video master excerpt or audio preservation policy changed')


def generate_story_video(prompt, parameters, output_path, *, capability_id, job_id, workspace_id,
                         request_id=None, conditioning_refs, reference=None, master=None, master_offset_ms=0,
                         model_id, release_id, checkpoint_digest, runtime_image_digest, adapter_digest,
                         cancelled=lambda: False, _transport=None):
    parameters = spec.settings(capability_id, prompt, parameters)
    ident = request_id or job_id
    if any(not isinstance(value, str) or not ID.fullmatch(value) for value in (ident, job_id, workspace_id)):
        raise MediaError('INVALID_INPUT', 'Exact native video attempt identities are required')
    path = Path(output_path)
    if path.exists() or path.is_symlink():
        raise MediaError('OUTPUT_CONFLICT', 'A fresh canonical video output path is required')
    try:
        refs = json.loads(spec.packed(conditioning_refs))
    except (ValueError, TypeError):
        raise MediaError('ASSET_SCOPE', 'Exact serializable video source references are required') from None
    assets = _sources(refs, workspace_id, parameters, master_offset_ms, reference, master)
    config, secret = spec.configuration(capability_id)
    pins = {'model_id': model_id, 'release_id': release_id, 'checkpoint_digest': checkpoint_digest,
            'runtime_image_digest': runtime_image_digest, 'adapter_digest': adapter_digest}
    if any(type(config.get(key)) is not type(value) or config[key] != value for key, value in pins.items()):
        raise MediaError('RELEASE_MISMATCH', 'Accepted native video pins changed before dispatch')
    p = spec.profile(capability_id)
    body = {'schema_version': '1.0.0', 'request_id': ident, 'workspace_id': workspace_id,
            'job_id': job_id, 'capability_id': capability_id, 'target': p['target'], **pins,
            'prompt': prompt, 'parameters': parameters, 'conditioning_refs': refs, 'assets': assets,
            'master_offset_ms': master_offset_ms, 'scene_plan': spec.scene_plan(prompt, parameters)}
    if cancelled():
        raise InterruptedError('Native video cancelled before dispatch')
    with httpx.Client(base_url=config['base_url'], headers={'Authorization': 'Bearer ' + secret,
                      'X-Workspace-ID': workspace_id}, timeout=httpx.Timeout(3, connect=1),
                      follow_redirects=False, trust_env=False, transport=_transport) as client:
        code, health = _request(client, 'GET', '/healthz')
        if code != 200 or not spec.health_matches(health, capability_id, config):
            raise MediaError('RELEASE_MISMATCH', 'Native video worker health differs from accepted exact pins or placement')
        if cancelled():
            raise InterruptedError('Native video cancelled before submission')
        state = None
        try:
            code, state = _request(client, 'POST', '/v1/conditioned/generate', body)
            if code not in {200, 202}:
                raise MediaError('DISPATCH_REJECTED', 'Native video submission was rejected')
            _receipt(state, ident, workspace_id, job_id)
        except httpx.TransportError:
            pass  # Recover the durable receipt with GET; never resubmit inference.
        deadline = time.monotonic() + spec.MAX_EXECUTION_SECONDS + 60
        while True:
            if cancelled():
                try:
                    _request(client, 'POST', '/v1/conditioned/' + ident + '/cancel')
                except (httpx.HTTPError, MediaError):
                    pass
                raise InterruptedError('Native video cancellation requested')
            if isinstance(state, dict) and state.get('state') in {'completed', 'failed', 'cancelled'}:
                break
            if time.monotonic() >= deadline:
                raise MediaError('ATTEMPT_UNKNOWN', 'Native video requires receipt reconciliation; never resubmit')
            time.sleep(.1)
            try:
                code, observed = _request(client, 'GET', '/v1/conditioned/' + ident)
                if code == 404:
                    raise MediaError('ATTEMPT_UNKNOWN', 'No durable native video receipt after submission; never resubmit')
                if code != 200:
                    raise MediaError('STATUS_FAILED', 'The native video receipt is unavailable')
                _receipt(observed, ident, workspace_id, job_id)
                state = observed
            except httpx.TransportError:
                continue
        if state['state'] == 'cancelled':
            raise InterruptedError('Native video attempt cancelled')
        if state['state'] != 'completed':
            error = state.get('error')
            reason = error.get('code') if isinstance(error, dict) else None
            if not isinstance(reason, str) or not re.fullmatch('[A-Z][A-Z0-9_]{0,79}', reason):
                reason = 'GENERATION_FAILED'
            raise MediaError(reason, 'Native video output was not completed and validated')
        metadata, encoded = state.get('metadata'), state.get('video_base64')
        _metadata(metadata, capability_id, pins, parameters, refs, workspace_id, master_offset_ms, body['scene_plan'])
        if not isinstance(encoded, str) or len(encoded) > spec.MAX_BYTES * 4 // 3 + 8:
            raise MediaError('RESPONSE_LIMIT', 'Native video output exceeds its encoded limit')
        try:
            data = base64.b64decode(encoded, validate=True)
        except ValueError:
            raise MediaError('MALFORMED_RESPONSE', 'Native video output encoding is invalid') from None
        if (not 1024 <= len(data) <= spec.MAX_BYTES or type(metadata.get('size_bytes')) is not int
                or metadata['size_bytes'] != len(data) or metadata.get('sha256') != hashlib.sha256(data).hexdigest()):
            raise MediaError('MANIFEST_MISMATCH', 'Native video output differs from its receipt byte size or hash')
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() or path.is_symlink():
            raise MediaError('OUTPUT_CONFLICT', 'A fresh canonical video output path is required')
        descriptor, name = tempfile.mkstemp(prefix='.story-quarantine-', suffix='.mp4', dir=path.parent)
        quarantine = Path(name)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(data)
            from .story_video_runtime import validate_output
            checked = validate_output(quarantine, capability_id, parameters, has_master=master is not None)
            if any(metadata.get(key) != checked.get(key) for key in
                   ('width', 'height', 'duration_ms', 'frame_count', 'sha256', 'size_bytes', 'mime_type', 'frame_rate')):
                raise MediaError('MANIFEST_MISMATCH', 'Isolated full video decode differs from the accepted output receipt')
            _sources(refs, workspace_id, parameters, master_offset_ms, reference, master)
            if cancelled():
                raise InterruptedError('Native video cancelled before canonical publication')
            os.link(quarantine, path, follow_symlinks=False)
            metadata['decode_sandbox'] = checked['decode_sandbox']
        finally:
            quarantine.unlink(missing_ok=True)
        return metadata


def purge_story_video(request_id, workspace_id, *, capability_id, _transport=None):
    if any(not isinstance(value, str) or not ID.fullmatch(value) for value in (request_id, workspace_id)):
        raise MediaError('INVALID_INPUT', 'Exact scoped native video purge identities are required')
    config, secret = spec.configuration(capability_id)
    with httpx.Client(base_url=config['base_url'], headers={'Authorization': 'Bearer ' + secret,
                      'X-Workspace-ID': workspace_id}, timeout=3, follow_redirects=False,
                      trust_env=False, transport=_transport) as client:
        code, value = _request(client, 'DELETE', '/v1/conditioned/' + request_id)
    if code != 200:
        raise MediaError('PURGE_FAILED', 'Private video deletion requires retry without inference')
    return value.get('request_id') == request_id and value.get('deleted') is True and value.get('pending') is False
