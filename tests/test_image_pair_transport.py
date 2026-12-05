"""Real local HTTP/store behavior with inert model transport; no GPUs/network."""
import base64
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
import httpx
from PIL import Image
import pytest

from services.workers.image import reference as single
from services.workers.image.registry import MODELS
from services.workers.image.validation import ImageError

HERE = Path(__file__).resolve().parents[1] / 'services/workers/image'


def module(name):
    canonical = 'services.workers.image.' + name
    path = HERE / (name + '.py')
    previous = sys.modules.get(canonical)
    if previous is not None and Path(previous.__file__).resolve() == path.resolve():
        return previous
    spec = importlib.util.spec_from_file_location(canonical, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = result
    setattr(sys.modules['services.workers.image'], name, result)
    spec.loader.exec_module(result)
    return result


pair = module('pair_reference')
server = module('pair_server')
client = module('pair_client')
TOKEN = 'pair-fixture-service-token-' + 'x' * 40
WORKSPACE = 'workspace_pair'


@pytest.fixture
def environment(tmp_path, monkeypatch):
    refs, local = [], []
    for index, color in enumerate(((10, 30, 90), (200, 170, 20))):
        path = tmp_path / ('original-' + str(index) + '.png')
        Image.new('RGB', (64, 64), color).save(path)
        path.chmod(0o600)
        raw = path.read_bytes()
        ref = {'asset_id': 'asset_' + str(index), 'workspace_id': WORKSPACE, 'project_id': 'project_pair',
               'sha256': hashlib.sha256(raw).hexdigest(), 'mime_type': 'image/png', 'size_bytes': len(raw),
               'width': 64, 'height': 64, 'expires_at': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
        refs.append(ref)
        local.append(single.TransportReference(ref['asset_id'], WORKSPACE, path, ref['mime_type'], ref['sha256']))
    model = MODELS[pair.BASE_CAPABILITY]
    health = {'ready': True, 'capability_id': pair.BASE_CAPABILITY, 'model_id': model['model_id'],
              'release_id': model['release_id'], 'upstream_revision': model['revision'],
              'checkpoint_digest': model['checkpoint_digest'], 'runtime_image_digest': 'sha256:' + 'c' * 64,
              'runtime_versions': {'fixture': 'inert'}}
    calls = []
    def pipeline(**kwargs):
        calls.append(kwargs)
        kwargs['callback_on_step_end'](None, 0, None, {})
        return SimpleNamespace(images=[Image.new('RGB', (kwargs['width'], kwargs['height']), (60, 120, 180))])
    generator = SimpleNamespace(health=lambda: deepcopy(health), pipeline=pipeline, reference_edit_supported=True,
                                lock=threading.Lock(), torch=None, device='cuda:0', versions={'fixture': 'inert'})
    @contextmanager
    def no_gpu(*_args, **_kwargs):
        yield
    monkeypatch.setattr(pair, 'gpu_serial', no_gpu)
    monkeypatch.setattr(pair, 'verify_pipeline', lambda *_: None)
    token = tmp_path / 'token'
    token.write_text(TOKEN)
    token.chmod(0o600)
    profile = pair.profile(health)
    config = {'schema_version': '1.0.0', 'enabled': True, 'base_url': 'http://127.0.0.1:' + str(pair.PORT),
              'token_file': str(token), **{k: profile[k] for k in ('capability_id', 'model_id', 'release_id',
              'upstream_revision', 'checkpoint_digest', 'runtime_image_digest', 'conditioning_adapter_digest')},
              'resource_pool_id': 'gpu-image', 'max_execution_seconds': pair.EXECUTION_SECONDS}
    cfg = tmp_path / 'runtime.json'
    cfg.write_text(json.dumps(config))
    cfg.chmod(0o600)
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_RUNTIME_FILE', str(cfg))
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '1')
    app = server.create_app(generator, str(tmp_path / 'store'), TOKEN)
    with TestClient(app) as http:
        yield SimpleNamespace(http=http, app=app, local=tuple(local), refs={'references': refs},
                              calls=calls, generator=generator, config=config, config_path=cfg, root=tmp_path)


def headers(workspace=WORKSPACE):
    return {'Authorization': 'Bearer ' + TOKEN, 'X-Workspace-ID': workspace}


def body(env, ident='pair_original'):
    info = env.http.get('/healthz', headers=headers()).json()
    return {'schema_version': '1.0.0', 'request_id': ident, 'job_id': ident, 'workspace_id': WORKSPACE,
            'capability_id': pair.CAPABILITY, **{key: info[key] for key in server.PINS},
            'prompt': 'Combine the first shape with the second color.',
            'parameters': {'width': 256, 'height': 256, 'num_inference_steps': 4, 'seed': 42},
            'conditioning_refs': env.refs,
            'references_base64': [base64.b64encode(local.path.read_bytes()).decode() for local in env.local]}


def terminal(env, ident):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = env.http.get('/v1/images/' + ident, headers=headers())
        value = response.json()
        if value.get('state') in {'completed', 'failed', 'cancelled'}:
            return response, value
        time.sleep(.01)
    raise AssertionError('Inert fixture did not terminate')


def test_actual_http_pair_completed_and_duplicate_submit_is_read_only(environment):
    env = environment
    value = body(env)
    assert env.http.post('/v1/images/generate', json=value, headers=headers()).status_code == 202
    response, done = terminal(env, value['request_id'])
    assert response.status_code == 200 and done['state'] == 'completed'
    assert len(env.calls) == 1 and len(env.calls[0]['image']) == 2
    duplicate = env.http.post('/v1/images/generate', json=value, headers=headers())
    assert duplicate.status_code == 202 and duplicate.json()['state'] == 'completed' and len(env.calls) == 1
    manifest = done['manifest']
    assert manifest['source_assets'][0]['asset_id'] == env.refs['references'][0]['asset_id']
    assert manifest['reference_count'] == 2 and manifest['generation_chains'] == 1
    folder = env.app.state.store.folder(value['request_id'])
    stored = json.loads((folder / 'state.json').read_text())
    assert not any(key in stored for key in ('prompt', 'references_base64', 'conditioning_refs'))
    assert not list(folder.glob('pair-reference-*'))


def test_changed_original_body_never_dispatches_again(environment):
    env = environment
    value = body(env)
    assert env.http.post('/v1/images/generate', json=value, headers=headers()).status_code == 202
    terminal(env, value['request_id'])
    changed = deepcopy(value)
    changed['prompt'] = 'A changed original prompt'
    assert env.http.post('/v1/images/generate', json=changed, headers=headers()).status_code == 409
    assert len(env.calls) == 1


def test_scoped_foreign_reads_cancel_and_purge_are_denied(environment):
    env = environment
    value = body(env)
    env.http.post('/v1/images/generate', json=value, headers=headers())
    terminal(env, value['request_id'])
    for method, suffix in [('GET', ''), ('POST', '/cancel'), ('DELETE', '')]:
        assert env.http.request(method, '/v1/images/' + value['request_id'] + suffix,
                                headers=headers('another_workspace')).status_code == 404
    assert env.http.post('/v1/images/generate', json=value, headers=headers('another_workspace')).status_code == 404
    assert len(env.calls) == 1


def test_auth_and_duplicate_json_refused_before_model(environment):
    env = environment
    value = body(env)
    assert env.http.get('/healthz').status_code == 401
    raw = json.dumps(value)[:-1] + ',"request_id":"other"}'
    response = env.http.post('/v1/images/generate', content=raw, headers=headers())
    assert response.status_code == 422 and response.json()['error']['code'] == 'INVALID_INPUT'
    assert env.calls == []


def test_unknown_purge_tombstone_prevents_late_generation(environment):
    env = environment
    value = body(env, 'pair_never_started')
    assert env.http.delete('/v1/images/' + value['request_id'], headers=headers()).json()['deleted'] is True
    assert env.http.post('/v1/images/generate', json=value, headers=headers()).status_code == 409
    assert env.calls == []


def test_unknown_read_and_cancel_do_not_mutate_native_store(environment):
    env = environment
    ident = 'pair_unknown_get'
    folder = env.app.state.store.folder(ident)
    assert env.http.get('/v1/images/' + ident, headers=headers()).status_code == 404
    assert env.http.post('/v1/images/' + ident + '/cancel', headers=headers()).status_code == 404
    assert not folder.exists() and env.calls == []
    # A preceding unknown read must not obstruct the original admitted POST.
    value = body(env, ident)
    assert env.http.post('/v1/images/generate', json=value, headers=headers()).status_code == 202
    assert terminal(env, ident)[1]['state'] == 'completed' and len(env.calls) == 1


@pytest.mark.parametrize('field', ['mask', 'fallback', 'references'])
def test_unsupported_protocol_options_refused_before_native_admission(environment, field):
    env = environment
    value = body(env)
    value[field] = 'unsupported'
    assert env.http.post('/v1/images/generate', json=value, headers=headers()).status_code == 422
    assert not env.app.state.store.folder(value['request_id']).exists() and env.calls == []


def test_expired_retained_manifest_removes_native_payload_without_reinference(environment, monkeypatch):
    env = environment
    value = body(env)
    env.http.post('/v1/images/generate', json=value, headers=headers())
    terminal(env, value['request_id'])
    def expired(_):
        raise ImageError('REFERENCE_EXPIRED', 'inert retained expiry')
    monkeypatch.setattr(pair, 'live_manifest', expired)
    done = env.http.get('/v1/images/' + value['request_id'], headers=headers()).json()
    assert done['state'] == 'failed' and done['artifact_purged'] is True and 'image_base64' not in done
    assert not (env.app.state.store.folder(value['request_id']) / 'image.png').exists() and len(env.calls) == 1


def test_purge_during_original_generation_cannot_repopulate_payload(environment):
    env = environment
    started, release = threading.Event(), threading.Event()
    original = env.generator.pipeline
    def wait(**kwargs):
        started.set()
        assert release.wait(3)
        return original(**kwargs)
    env.generator.pipeline = wait
    value = body(env)
    env.http.post('/v1/images/generate', json=value, headers=headers())
    assert started.wait(2)
    assert env.http.delete('/v1/images/' + value['request_id'], headers=headers()).json()['pending'] is True
    release.set()
    _, done = terminal(env, value['request_id'])
    assert done['state'] == 'cancelled' and done['artifact_purged'] is True and 'image_base64' not in done
    assert len(env.calls) == 1 and not (env.app.state.store.folder(value['request_id']) / 'image.png').exists()


def transport(env, *, lose_ack=False, change_manifest=False):
    observations = []
    def handle(request):
        observations.append((request.method, request.url.path))
        response = env.http.request(request.method, request.url.path, headers=dict(request.headers), content=request.content)
        if lose_ack and request.method == 'POST' and request.url.path == '/v1/images/generate':
            raise httpx.ReadError('inert lost original acknowledgement')
        value = response.json()
        if change_manifest and value.get('state') == 'completed':
            value['manifest']['source_assets'].reverse()
        return httpx.Response(response.status_code, json=value)
    return httpx.MockTransport(handle), observations


def generate(env, fixture_transport, destination='client-output.png', **kwargs):
    return client.generate_pair_image('Combine the first shape with the second color.',
                                      {'width': 256, 'height': 256, 'num_inference_steps': 4, 'seed': 42},
                                      env.root / destination, job_id='pair_client_job', workspace_id=WORKSPACE,
                                      references=env.local, conditioning_refs=env.refs,
                                      **{key: env.config[key] for key in client.PINS}, _transport=fixture_transport, **kwargs)


def test_client_recovers_lost_ack_by_get_original_only(environment):
    env = environment
    fake, observed = transport(env, lose_ack=True)
    result = generate(env, fake)
    assert result['reference_count'] == 2 and len(env.calls) == 1
    assert sum(method == 'POST' and path == '/v1/images/generate' for method, path in observed) == 1
    assert any(method == 'GET' and path == '/v1/images/pair_client_job' for method, path in observed)
    assert (env.root / 'client-output.png').is_file()


def test_client_rejects_changed_reference_order_in_result(environment):
    env = environment
    fake, observed = transport(env, change_manifest=True)
    with pytest.raises(ImageError) as caught:
        generate(env, fake)
    assert caught.value.code == 'MANIFEST_MISMATCH' and len(env.calls) == 1
    assert not (env.root / 'client-output.png').exists()
    assert sum(method == 'POST' and path == '/v1/images/generate' for method, path in observed) == 1


def test_generation_disabled_cleanup_still_works_with_old_source_digest(environment, monkeypatch):
    env = environment
    fake, observed = transport(env)
    generate(env, fake)
    config = deepcopy(env.config)
    config.update(enabled=False, conditioning_adapter_digest='f' * 64)
    env.config_path.write_text(json.dumps(config))
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '0')
    assert client.status(_transport=fake) == {}
    assert client.purge_pair_image('pair_client_job', WORKSPACE, _transport=fake) is True
    assert len(env.calls) == 1
    with pytest.raises(ImageError):
        generate(env, fake, destination='disabled.png')
    assert sum(method == 'POST' and path == '/v1/images/generate' for method, path in observed) == 1


def test_native_store_restart_marks_interrupted_original_failed_without_resubmit(environment):
    env = environment
    value = body(env)
    folder = env.app.state.store.folder(value['request_id'])
    env.app.state.store.save(folder, {'request_id': value['request_id'], 'job_id': value['job_id'], 'workspace_id': WORKSPACE,
                                     'state': 'processing', 'body_hash': 'd' * 64, 'created_at': time.time()})
    transient = folder / 'pair-reference-owned'
    transient.mkdir(mode=0o700)
    (transient / 'original.png').write_bytes(b'inert private source')
    second = server.Store(env.app.state.store.root, env.generator)
    result = second.status(value['request_id'], WORKSPACE)
    assert result['state'] == 'failed' and result['error']['code'] == 'WORKER_RESTARTED'
    assert not transient.exists() and env.calls == []


def test_owner_lock_refuses_second_application(environment):
    env = environment
    with pytest.raises(ValueError):
        server.create_app(env.generator, env.app.state.store.root, TOKEN)


def test_unknown_original_receipt_does_not_authorize_second_post(environment):
    env = environment
    calls = []
    def handle(request):
        calls.append((request.method, request.url.path))
        if request.url.path == '/healthz':
            return httpx.Response(200, json=env.http.get('/healthz', headers=headers()).json())
        if request.method == 'POST':
            raise httpx.ReadError('inert unknown acknowledgement')
        return httpx.Response(404, json={'error': {'code': 'NOT_FOUND'}})
    with pytest.raises(ImageError) as caught:
        generate(env, httpx.MockTransport(handle))
    assert caught.value.code == 'ATTEMPT_UNKNOWN'
    assert calls.count(('POST', '/v1/images/generate')) == 1 and not env.calls
