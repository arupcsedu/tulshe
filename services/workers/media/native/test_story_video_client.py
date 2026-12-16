"""CPU transport controls; no models, credentials, main services or GPU calls."""
from copy import deepcopy
from pathlib import Path
import base64
import hashlib
import json

import httpx
import pytest

from . import story_video_client as client, story_video_runtime as runtime, story_video_spec as spec
from .conditioned import LocalAsset
from .validation import MediaError

CAPABILITY = 'video-ltx25'
TOKEN = 'synthetic-private-service-identity-' + 'x' * 40


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setattr(spec, 'source_digest', lambda: 'a' * 64)
    p = spec.profile(CAPABILITY)
    health = spec.health_fields(CAPABILITY, 'sha256:' + '1' * 64)
    cfg = {**health, 'base_url': 'http://127.0.0.1:18120'}
    monkeypatch.setattr(spec, 'configuration', lambda capability_id: (cfg, TOKEN))
    monkeypatch.setattr(client.time, 'sleep', lambda seconds: None)
    parameters = spec.settings(CAPABILITY, 'Synthetic source scene', {'duration_seconds': 1})
    refs = {'duration_ms': 1000, 'master_offset_ms': 0}
    data = b'CPU synthetic output control' * 64
    checked = {'width': 768, 'height': 512, 'frame_rate': 24, 'frame_count': 24, 'duration_ms': 1000,
        'mime_type': 'video/mp4', 'sha256': hashlib.sha256(data).hexdigest(), 'size_bytes': len(data),
        'decode_sandbox': {'full_decode': True, 'image_id': 'sha256:' + '2' * 64}}
    monkeypatch.setattr(runtime, 'validate_output', lambda path, *args, **kwargs: deepcopy(checked))
    pins = {key: health[key] for key in ('model_id', 'release_id', 'checkpoint_digest', 'runtime_image_digest', 'adapter_digest')}
    plan = spec.scene_plan('Synthetic source scene', parameters)
    metadata = {**checked, **pins, 'capability_id': CAPABILITY, 'target': p['target'],
        'synthetic': False, 'qualified': False, 'upstream_revision': p['revision'],
        'native_source_revision': p['native_source_revision'], 'physical_device': 4, 'resource_pool_id': 'gpu-media',
        'conditioning_refs': deepcopy(refs), 'source_assets': [], 'original_sources_unchanged': True,
        'native_execution_verified': True, 'native_process_drained': True, 'seed': 42, 'num_inference_steps': 30,
        'scene_plan_sha256': spec.digest(plan), 'scene_plan_method': plan['method']}
    receipt = {'request_id': 'request_story', 'workspace_id': 'workspace_story', 'job_id': 'job_story',
        'state': 'completed', 'metadata': metadata, 'video_base64': base64.b64encode(data).decode()}
    arguments = {'capability_id': CAPABILITY, 'request_id': receipt['request_id'], 'job_id': receipt['job_id'],
        'workspace_id': receipt['workspace_id'], 'conditioning_refs': refs, **pins}
    return {'health': health, 'cfg': cfg, 'metadata': metadata, 'checked': checked, 'receipt': receipt,
        'parameters': parameters, 'arguments': arguments, 'data': data, 'output': tmp_path / 'output.mp4'}


def run(case, handler, **extra):
    return client.generate_story_video('Synthetic source scene', {'duration_seconds': 1}, case['output'],
        **{**case['arguments'], **extra}, _transport=httpx.MockTransport(handler))


def test_lost_ack_recovers_only_by_status_and_publishes_after_full_validation(case):
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path))
        assert request.headers['authorization'] == 'Bearer ' + TOKEN
        assert request.headers['x-workspace-id'] == 'workspace_story'
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        if request.method == 'POST':
            body = json.loads(request.content)
            assert len(body) == 17 and body['assets'] == {}
            assert body['parameters'] == case['parameters']
            assert body['scene_plan'] == spec.scene_plan(body['prompt'], body['parameters'])
            raise httpx.ReadTimeout('Synthetic lost acknowledgement')
        return httpx.Response(200, json=case['receipt'])
    result = run(case, handler)
    assert case['output'].read_bytes() == case['data']
    assert result['decode_sandbox']['full_decode'] is True
    assert calls == [('GET', '/healthz'), ('POST', '/v1/conditioned/generate'),
                     ('GET', '/v1/conditioned/request_story')]
    assert not list(case['output'].parent.glob('.story-quarantine-*'))


@pytest.mark.parametrize('field,value', [
    ('physical_device', 0), ('resource_pool_id', 'gpu-image'), ('adapter_digest', '0' * 64),
    ('max_execution_seconds', 600), ('ready', False), ('width', 1024), ('synthetic', True),
])
def test_fresh_health_drift_prevents_any_inference_submission(case, field, value):
    calls = []
    def handler(request):
        calls.append(request.method)
        return httpx.Response(200, json={**case['health'], field: value})
    with pytest.raises(MediaError) as error:
        run(case, handler)
    assert error.value.code == 'RELEASE_MISMATCH' and calls == ['GET']


@pytest.mark.parametrize('field,value', [
    ('native_execution_verified', False), ('native_process_drained', False), ('original_sources_unchanged', False),
    ('source_assets', [{'role': 'master'}]), ('conditioning_refs', {}), ('target', 'other'),
    ('synthetic', True), ('frame_count', 25), ('duration_ms', 1001), ('frame_rate', True),
    ('physical_device', 0), ('resource_pool_id', 'gpu-image'), ('sha256', '0' * 64),
    ('scene_plan_sha256', '0' * 64),
])
def test_receipt_or_source_provenance_drift_never_publishes(case, field, value):
    def handler(request):
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        return httpx.Response(202, json={**case['receipt'], 'metadata': {**case['metadata'], field: value}})
    with pytest.raises(MediaError):
        run(case, handler)
    assert not case['output'].exists() and not list(case['output'].parent.glob('.story-quarantine-*'))


def test_ambiguous_post_followed_by_missing_receipt_is_never_resubmitted(case):
    posts = []
    def handler(request):
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        if request.method == 'POST':
            posts.append(request)
            raise httpx.ConnectError('Synthetic ambiguous transport boundary')
        return httpx.Response(404, json={'error': {'code': 'NOT_FOUND'}})
    with pytest.raises(MediaError) as error:
        run(case, handler)
    assert error.value.code == 'ATTEMPT_UNKNOWN' and len(posts) == 1


def test_pending_receipt_deadline_requires_reconciliation_without_replay(case, monkeypatch):
    clock = {'value': 0}
    posts = []
    def monotonic():
        clock['value'] += spec.MAX_EXECUTION_SECONDS + 61
        return clock['value']
    monkeypatch.setattr(client.time, 'monotonic', monotonic)
    def handler(request):
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        posts.append(request)
        return httpx.Response(202, json={**case['receipt'], 'state': 'processing'})
    with pytest.raises(MediaError) as error:
        run(case, handler)
    assert error.value.code == 'ATTEMPT_UNKNOWN' and len(posts) == 1


def test_receipt_identity_cannot_cross_attempt_or_workspace(case):
    def handler(request):
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        return httpx.Response(202, json={**case['receipt'], 'workspace_id': 'other_workspace'})
    with pytest.raises(MediaError) as error:
        run(case, handler)
    assert error.value.code == 'MANIFEST_MISMATCH' and not case['output'].exists()


def test_inflight_cancel_requests_one_stop_and_never_another_generate(case):
    calls = []
    state = {'cancel': False}
    def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        if request.url.path.endswith('/generate'):
            state['cancel'] = True
            return httpx.Response(202, json={**case['receipt'], 'state': 'processing'})
        return httpx.Response(200, json={'request_id': 'request_story', 'cancel_requested': True})
    with pytest.raises(InterruptedError):
        run(case, handler, cancelled=lambda: state['cancel'])
    assert calls == [('GET', '/healthz'), ('POST', '/v1/conditioned/generate'),
                     ('POST', '/v1/conditioned/request_story/cancel')]


def test_accepted_source_is_scoped_hashed_and_unchanged_before_publication(case, tmp_path):
    original = b'CPU synthetic source control'
    path = tmp_path / 'reference.png'
    path.write_bytes(original)
    ref = {'asset_id': 'source_reference', 'workspace_id': 'workspace_story', 'project_id': 'project_story',
        'mime_type': 'image/png', 'size_bytes': len(original), 'sha256': hashlib.sha256(original).hexdigest(),
        'expires_at': '2099-01-01T00:00:00Z', 'width': 64, 'height': 64}
    case['arguments']['conditioning_refs']['reference'] = ref
    case['metadata'].update(conditioning_refs=deepcopy(case['arguments']['conditioning_refs']),
        source_assets=client.source_assets(case['arguments']['conditioning_refs'], 'workspace_story'),
        reference_source_unchanged=True)
    asset = LocalAsset(ref['asset_id'], ref['workspace_id'], path, ref['mime_type'], ref['sha256'])
    posts = []
    def handler(request):
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        body = json.loads(request.content)
        assert base64.b64decode(body['assets']['reference']) == original
        posts.append(request)
        path.write_bytes(b'changed after admission')
        return httpx.Response(202, json=case['receipt'])
    with pytest.raises(MediaError) as error:
        run(case, handler, reference=asset)
    assert error.value.code == 'ASSET_INTEGRITY' and len(posts) == 1
    assert not case['output'].exists() and not list(tmp_path.glob('.story-quarantine-*'))


def test_local_source_scope_or_omission_is_rejected_before_http(case, tmp_path):
    path = tmp_path / 'reference.png'
    path.write_bytes(b'CPU synthetic source control')
    asset = LocalAsset('source_reference', 'wrong_workspace', path, 'image/png', hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(MediaError) as error:
        run(case, lambda request: pytest.fail('No HTTP dispatch allowed'), reference=asset)
    assert error.value.code == 'ASSET_SCOPE'


def test_decode_disagreement_removes_quarantine(case, monkeypatch):
    monkeypatch.setattr(runtime, 'validate_output', lambda *args, **kwargs: {**case['checked'], 'frame_count': 25})
    def handler(request):
        return httpx.Response(200 if request.url.path == '/healthz' else 202,
                              json=case['health'] if request.url.path == '/healthz' else case['receipt'])
    with pytest.raises(MediaError, match='full video decode'):
        run(case, handler)
    assert not case['output'].exists() and not list(case['output'].parent.glob('.story-quarantine-*'))


def test_existing_output_prevents_dispatch_and_is_preserved(case):
    case['output'].write_bytes(b'existing canonical output')
    with pytest.raises(MediaError) as error:
        run(case, lambda request: pytest.fail('No HTTP dispatch allowed'))
    assert error.value.code == 'OUTPUT_CONFLICT' and case['output'].read_bytes() == b'existing canonical output'


@pytest.mark.parametrize('reason,expected', [('CUDA_OOM', 'CUDA_OOM'), ('private prompt text', 'GENERATION_FAILED'),
                                           (None, 'GENERATION_FAILED')])
def test_remote_failure_exposes_only_safe_bounded_code_and_does_not_retry(case, reason, expected):
    posts = []
    def handler(request):
        if request.url.path == '/healthz':
            return httpx.Response(200, json=case['health'])
        posts.append(request)
        return httpx.Response(202, json={**case['receipt'], 'state': 'failed',
                                       'error': {'code': reason, 'message': 'private source and prompt'}})
    with pytest.raises(MediaError) as error:
        run(case, handler)
    assert error.value.code == expected and 'private source' not in str(error.value)
    assert len(posts) == 1


@pytest.mark.parametrize('reply,expected', [
    ({'deleted': True, 'pending': False, 'request_id': 'request_story'}, True),
    ({'deleted': True, 'pending': True, 'request_id': 'request_story'}, False),
    ({'deleted': 1, 'pending': False, 'request_id': 'request_story'}, False),
    ({'deleted': True, 'request_id': 'request_story'}, False),
    ({'deleted': True, 'pending': False, 'request_id': 'other_attempt'}, False),
])
def test_purge_requires_scoped_complete_drain_acknowledgement(case, reply, expected):
    calls = []
    def handler(request):
        calls.append((request.method, request.url.path))
        assert request.headers['x-workspace-id'] == 'workspace_story'
        return httpx.Response(200, json=reply)
    result = client.purge_story_video('request_story', 'workspace_story', capability_id=CAPABILITY,
        _transport=httpx.MockTransport(handler))
    assert result is expected and calls == [('DELETE', '/v1/conditioned/request_story')]


@pytest.mark.parametrize('resolution,aspect', [(r,a)for r in('480p','720p','1080p')for a in('16:9','9:16')])
def test_selected_format_roundtrip_requires_identical_submission_receipt_and_decode(case,resolution,aspect):
    parameters=spec.settings(CAPABILITY,'Synthetic source scene',{'resolution':resolution,'aspect_ratio':aspect,'duration_seconds':1})
    geometry=spec.geometry(CAPABILITY,parameters)
    case['checked'].update(width=geometry['width'],height=geometry['height'])
    case['metadata'].update(geometry,output_geometry_policy='native-64-grid-center-crop-no-rescale')
    calls=[]
    def handler(request):
        calls.append(request.method)
        if request.url.path=='/healthz':return httpx.Response(200,json=case['health'])
        assert json.loads(request.content)['parameters']==parameters
        return httpx.Response(202,json=case['receipt'])
    result=client.generate_story_video('Synthetic source scene',parameters,case['output'],
        **case['arguments'],_transport=httpx.MockTransport(handler))
    assert calls==['GET','POST']and case['output'].read_bytes()==case['data']
    assert all(result[key]==value for key,value in geometry.items())


@pytest.mark.parametrize('capability', ['video-ltx25','video-wan22'])
@pytest.mark.parametrize('resolution,aspect', [(r,a)for r in('480p','720p','1080p')for a in('16:9','9:16')])
def test_format_receipt_rejects_changed_selectors_native_grid_and_crop_before_publication(case,capability,resolution,aspect):
    parameters=spec.settings(capability,'Synthetic source scene',{'resolution':resolution,'aspect_ratio':aspect,'duration_seconds':1})
    geometry=spec.geometry(capability,parameters);profile=spec.profile(capability)
    pins={key:case['metadata'][key]for key in('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}
    pins.update(model_id=profile['model_id'],release_id=profile['release_id'],checkpoint_digest=profile['checkpoint_digest'])
    metadata={**case['metadata'],**pins,**geometry,'capability_id':capability,'target':profile['target'],
              'num_inference_steps':parameters['num_inference_steps'],'upstream_revision':profile['revision'],
              'native_source_revision':profile['native_source_revision'],
              'output_geometry_policy':'native-64-grid-center-crop-no-rescale'}
    plan=spec.scene_plan('Synthetic source scene',parameters)
    arguments=(capability,pins,parameters,case['arguments']['conditioning_refs'],'workspace_story',0,plan)
    client._metadata(metadata,*arguments)
    for key in ('resolution','aspect_ratio','width','height','native_width','native_height','crop_x','crop_y','output_geometry_policy'):
        bad={**metadata,key:(metadata[key]+2 if type(metadata[key])is int else 'changed')}
        with pytest.raises(MediaError):client._metadata(bad,*arguments)
    for key in ('resolution','aspect_ratio','native_width','native_height','crop_x','crop_y'):
        bad={**metadata};del bad[key]
        with pytest.raises(MediaError):client._metadata(bad,*arguments)
