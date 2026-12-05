"""Bounded pair-only client: one POST, GET-only original-attempt recovery."""
from __future__ import annotations

import base64
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

import httpx

from . import pair_reference as pair
from .validation import ImageError, settings, validate_png

ROOT = Path(__file__).resolve().parents[3]
CONFIG_FIELDS = {'schema_version', 'enabled', 'base_url', 'token_file', 'capability_id', 'model_id',
                 'release_id', 'upstream_revision', 'checkpoint_digest', 'runtime_image_digest',
                 'conditioning_adapter_digest', 'resource_pool_id', 'max_execution_seconds'}
PINS = ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'conditioning_adapter_digest')
MAX_RESPONSE = 12 * 1024**2


def private_read(path, maximum):
    path = Path(path)
    pair.require(path.is_absolute() and path.resolve() == path and not path.is_symlink(),
                 'RUNTIME_UNAVAILABLE', 'An absolute canonical private configuration file is required.')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        pair.require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and before.st_nlink == 1
                     and not stat.S_IMODE(before.st_mode) & 0o077 and 0 < before.st_size <= maximum,
                     'RUNTIME_UNAVAILABLE', 'The pair configuration and credential must be owner-private files.')
        raw = stream.read(maximum + 1)
        after = os.fstat(stream.fileno())
    pair.require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                 == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                 and len(raw) == before.st_size, 'RUNTIME_UNAVAILABLE', 'The private runtime file changed while read.')
    return raw


def configuration(*, require_enabled=True):
    try:
        path = os.getenv('TULSHE_IMAGE_PAIR_RUNTIME_FILE', str(ROOT / '.data/image-pair-v2/runtime.json'))
        value = pair.strict_json(private_read(path, 65536))
        model = pair.MODELS[pair.BASE_CAPABILITY]
        expected = {'capability_id': pair.CAPABILITY, 'model_id': model['model_id'], 'release_id': pair.RELEASE,
                    'upstream_revision': model['revision'], 'checkpoint_digest': model['checkpoint_digest'],
                    'resource_pool_id': 'gpu-image',
                    'max_execution_seconds': pair.EXECUTION_SECONDS, 'base_url': 'http://127.0.0.1:' + str(pair.PORT)}
        if require_enabled:
            expected['conditioning_adapter_digest'] = pair.source_digest()
        pair.require(type(value) is dict and set(value) == CONFIG_FIELDS and value['schema_version'] == '1.0.0'
                     and type(value['enabled']) is bool and (not require_enabled or value['enabled'] is True)
                     and type(value['max_execution_seconds']) is int
                     and all(value.get(k) == v for k, v in expected.items())
                     and re.fullmatch(r'sha256:[a-f0-9]{64}', str(value['runtime_image_digest']))
                     and re.fullmatch(r'[a-f0-9]{64}', str(value['conditioning_adapter_digest'])),
                     'RUNTIME_UNAVAILABLE', 'The exact isolated two-reference runtime is not configured.')
        token = private_read(value['token_file'], 4096).decode('ascii').strip()
        pair.require(32 <= len(token) <= 4096 and all(33 <= ord(c) <= 126 for c in token),
                     'RUNTIME_UNAVAILABLE', 'The distinct private image credential is unavailable.')
        return value, token
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise ImageError('RUNTIME_UNAVAILABLE', 'The exact isolated two-reference runtime is unavailable.') from None


def status(*, _transport=None):
    if os.getenv('TULSHE_IMAGE_PAIR_ENABLED') != '1':
        return {}
    try:
        config, token = configuration()
        with httpx.Client(timeout=.5, trust_env=False, follow_redirects=False, transport=_transport) as client:
            response = client.get(config['base_url'] + '/healthz', headers={'Authorization': 'Bearer ' + token})
        value = response.json()
        expected = {k: config[k] for k in PINS + ('capability_id', 'upstream_revision', 'resource_pool_id', 'max_execution_seconds')}
        if response.status_code == 200 and type(value) is dict and value.get('ready') is True and value.get('qualified') is False:
            if all(value.get(k) == v for k, v in expected.items()) and value.get('upstream_pipeline_sha256') == pair.PIPELINE_SHA256:
                return value
    except (ImageError, httpx.HTTPError, OSError, ValueError, TypeError):
        pass
    return {}


def ident(value):
    pair.require(type(value) is str and value not in {'.', '..'} and re.fullmatch(r'[A-Za-z0-9_:.-]{1,128}', value),
                 'INVALID_INPUT', 'A bounded trusted native job identity is required.')
    return value


def generate_pair_image(prompt, parameters, output_path, *, job_id, workspace_id, references, conditioning_refs,
                        request_id=None, model_id=None, release_id=None, checkpoint_digest=None,
                        runtime_image_digest=None, conditioning_adapter_digest=None, cancelled=lambda: False,
                        _transport=None, _clock=time.monotonic, _sleep=time.sleep):
    pair.require(os.getenv('TULSHE_IMAGE_PAIR_ENABLED') == '1',
                 'RUNTIME_UNAVAILABLE', 'The two-reference image route is not enabled.')
    config, token = configuration()
    identifier, job_id, workspace_id = ident(request_id or job_id), ident(job_id), ident(workspace_id)
    refs = deepcopy(conditioning_refs)
    pair.validate_refs(refs, workspace_id)
    raw_sources = pair.local_bytes(references, refs, workspace_id)
    values = settings(parameters, pair.MODELS[pair.BASE_CAPABILITY])
    pins = dict(model_id=model_id, release_id=release_id, checkpoint_digest=checkpoint_digest,
                runtime_image_digest=runtime_image_digest, conditioning_adapter_digest=conditioning_adapter_digest)
    pair.require(all(pins[k] == config[k] for k in PINS), 'RELEASE_MISMATCH', 'Accepted pair-reference pins changed before dispatch.')
    pair.require(type(prompt) is str and prompt.strip() and len(prompt.encode()) <= 8000,
                 'INVALID_INPUT', 'Enter a bounded image instruction.')
    if cancelled():
        raise InterruptedError('Pair edit cancelled before the original dispatch')
    deadline = _clock() + pair.EXECUTION_SECONDS
    headers = {'Authorization': 'Bearer ' + token, 'X-Workspace-ID': workspace_id}
    def request(client, method, path, body=None):
        remaining = deadline - _clock()
        pair.require(remaining > 0, 'ATTEMPT_UNKNOWN', 'The original pair attempt needs reconciliation; do not redispatch.')
        with client.stream(method, path, json=body, timeout=httpx.Timeout(min(5, remaining), connect=min(1, remaining))) as response:
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                pair.require(len(data) <= MAX_RESPONSE, 'RESPONSE_LIMIT', 'The pair worker response exceeds its bound.')
                pair.require(_clock() < deadline, 'ATTEMPT_UNKNOWN', 'The original pair response exceeded its total deadline.')
            try:
                value = pair.strict_json(data)
            except (ValueError, UnicodeError):
                raise ImageError('MALFORMED_RESPONSE', 'A bounded pair-worker JSON response is required.') from None
            pair.require(type(value) is dict, 'MALFORMED_RESPONSE', 'The pair worker response must be an object.')
            return response.status_code, value
    with httpx.Client(base_url=config['base_url'], headers=headers, trust_env=False,
                      follow_redirects=False, transport=_transport) as client:
        code, health = request(client, 'GET', '/healthz')
        expected = {**pins, 'capability_id': pair.CAPABILITY, 'upstream_revision': config['upstream_revision'],
                    'resource_pool_id': 'gpu-image', 'max_execution_seconds': pair.EXECUTION_SECONDS,
                    'upstream_pipeline_sha256': pair.PIPELINE_SHA256, 'max_reference_images': 2,
                    'max_reference_bytes': pair.MAX_REFERENCE_BYTES, 'max_total_reference_bytes': pair.MAX_TOTAL_REFERENCE_BYTES,
                    'max_total_reference_pixels': pair.MAX_TOTAL_REFERENCE_PIXELS, 'supports_masks': False}
        pair.require(code == 200 and health.get('ready') is True and health.get('qualified') is False
                     and all(type(health.get(k)) is type(v) and health[k] == v for k, v in expected.items()),
                     'RELEASE_MISMATCH', 'The exact pair worker is not ready on its admitted identity.')
        body = {'schema_version': '1.0.0', 'request_id': identifier, 'job_id': job_id, 'workspace_id': workspace_id,
                'capability_id': pair.CAPABILITY, **pins, 'prompt': prompt, 'parameters': values,
                'conditioning_refs': refs, 'references_base64': [base64.b64encode(raw).decode('ascii') for raw in raw_sources]}
        if cancelled():
            raise InterruptedError('Pair edit cancelled before the original POST')
        pair.local_bytes(references, refs, workspace_id)
        state = None
        try:
            code, state = request(client, 'POST', '/v1/images/generate', body)
            pair.require(code in {200, 202}, 'DISPATCH_REJECTED', 'The original pair dispatch was rejected.')
        except httpx.TransportError:
            pass  # Only GET of this original identity may follow an unknown POST.
        while type(state) is not dict or state.get('state') not in {'completed', 'failed', 'cancelled'}:
            try:
                pair.validate_refs(refs, workspace_id)
                if cancelled():
                    raise InterruptedError('Pair edit cancelled during original-attempt recovery')
            except (ImageError, InterruptedError):
                try:
                    request(client, 'POST', '/v1/images/' + identifier + '/cancel', {})
                except (ImageError, httpx.HTTPError):
                    pass
                raise
            pair.require(_clock() < deadline, 'ATTEMPT_UNKNOWN', 'The original pair attempt needs reconciliation; do not redispatch.')
            _sleep(.1)
            try:
                code, state = request(client, 'GET', '/v1/images/' + identifier)
                pair.require(code != 404, 'ATTEMPT_UNKNOWN', 'The original pair receipt is unavailable; do not resubmit.')
                pair.require(code == 200, 'STATUS_FAILED', 'The original pair status is unavailable.')
            except httpx.TransportError:
                continue
        if state['state'] == 'cancelled':
            raise InterruptedError('The original pair generation was cancelled')
        pair.require(state['state'] == 'completed' and state.get('request_id') == identifier
                     and state.get('job_id') == job_id and state.get('workspace_id') == workspace_id,
                     'GENERATION_FAILED', 'No matching validated pair artifact completed.')
        metadata = state.get('manifest')
        pair.require(type(metadata) is dict, 'MANIFEST_MISMATCH', 'The pair output manifest is unavailable.')
        expected = {**pins, **pair.manifest(refs, workspace_id), 'upstream_revision': config['upstream_revision'],
                    'upstream_pipeline_sha256': pair.PIPELINE_SHA256, 'generation_chains': 1,
                    'synthetic': False, 'environment_profile': 'gpu-staging', 'qualified': False,
                    'input_training_included': False, 'num_inference_steps': values['num_inference_steps'], 'seed': values['seed']}
        pair.require(all(type(metadata.get(k)) is type(v) and metadata[k] == v for k, v in expected.items()),
                     'MANIFEST_MISMATCH', 'The pair output changed its admitted sources or native identity.')
        pair.local_bytes(references, refs, workspace_id)
        try:
            raw = base64.b64decode(state['image_base64'], validate=True)
        except (KeyError, ValueError, TypeError):
            raise ImageError('MALFORMED_RESPONSE', 'The pair output image encoding is invalid.') from None
        pair.require(0 < len(raw) <= 8388608, 'RESPONSE_LIMIT', 'The pair PNG exceeds its admitted bound.')
        output = pair._output(output_path)
        quarantine = output.with_name(output.name + '.pair-client-quarantine.png')
        fd = os.open(quarantine, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        identity = os.fstat(fd)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            checked = validate_png(quarantine, expected_width=values['width'], expected_height=values['height'])
            pair.require(all(type(metadata.get(k)) is type(v) and metadata[k] == v for k, v in checked.items()),
                         'MANIFEST_MISMATCH', 'The pair PNG differs from its native manifest.')
            pair.local_bytes(references, refs, workspace_id)
            if cancelled():
                raise InterruptedError('Pair edit cancelled before local quarantine publication')
            pair.require(_clock() < deadline, 'ATTEMPT_UNKNOWN', 'The original pair result arrived after its deadline.')
            os.link(quarantine, output, follow_symlinks=False)
            return metadata
        finally:
            try:
                current = quarantine.lstat()
                if (identity.st_dev, identity.st_ino) == (current.st_dev, current.st_ino):
                    quarantine.unlink()
            except FileNotFoundError:
                pass


def purge_pair_image(request_id, workspace_id, *, _transport=None):
    # Purge remains available after generation approval is withdrawn.
    config, token = configuration(require_enabled=False)
    with httpx.Client(timeout=5, trust_env=False, follow_redirects=False, transport=_transport) as client:
        response = client.delete(config['base_url'] + '/v1/images/' + ident(request_id),
                                 headers={'Authorization': 'Bearer ' + token, 'X-Workspace-ID': ident(workspace_id)})
    pair.require(response.status_code == 200, 'PURGE_FAILED', 'The original private pair payload purge needs retry.')
    value = response.json()
    return type(value) is dict and value.get('deleted') is True and value.get('pending') is False
