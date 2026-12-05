"""Pure pair-catalog/admission-budget contracts; no SQL, network or models."""
from contextlib import contextmanager

from fastapi import HTTPException
import pytest

from services.workers import gpu_policy
from services.workers.image import pair_reference as pair, pair_catalog, reference as single
from . import capacity, image_pair, runtime_cleanup


def health():
    model = pair.MODELS[pair.BASE_CAPABILITY]
    return {'ready': True, 'qualified': False, 'environment_profile': 'gpu-staging', 'capability_id': pair.CAPABILITY,
            'model_id': model['model_id'], 'release_id': pair.RELEASE,
            'upstream_revision': model['revision'], 'checkpoint_digest': model['checkpoint_digest'],
            'runtime_image_digest': 'sha256:' + 'c' * 64, 'conditioning_adapter_digest': pair.source_digest(),
            'target': pair.TARGET, 'max_reference_images': 2, 'max_reference_bytes': pair.MAX_REFERENCE_BYTES,
            'max_total_reference_bytes': pair.MAX_TOTAL_REFERENCE_BYTES,
            'max_total_reference_pixels': pair.MAX_TOTAL_REFERENCE_PIXELS,
            'reference_dimension_multiple': 32, 'reference_mime_types': ['image/png', 'image/jpeg'],
            'supports_masks': False, 'resource_pool_id': 'gpu-image', 'max_execution_seconds': 180,
            'upstream_pipeline_sha256': pair.PIPELINE_SHA256, 'input_training_included': False}


def test_catalog_uses_one_distinct_explicit_pair_profile_without_mutating_native_pins():
    before = single.source_digest()
    cap = pair_catalog.capability(30, health=health())
    assert cap['available'] is True and cap['qualified'] is False and cap['auto_eligible'] is False
    assert cap['inputs'] == ['text', 'image'] and cap['outputs'] == ['image']
    assert cap['limits'] == image_pair.LIMITS == pair_catalog.LIMITS and cap['limits']['max_images'] == 1
    assert 'conditioning' not in cap and cap['supports_reference_images'] is True
    image_pair._profile(cap)
    assert single.source_digest() == before
    assert pair.source_digest() == 'fbf756cbb79a05b6a09d6d42ab7ad8fbf1305bc107848847d06cea8d424d1119'
    assert pair.CAPABILITY not in pair.MODELS


@pytest.mark.parametrize('field', ['ready', 'qualified', 'environment_profile', 'capability_id', 'model_id', 'release_id',
    'upstream_revision', 'checkpoint_digest', 'runtime_image_digest', 'conditioning_adapter_digest',
    'target', 'max_reference_images', 'max_reference_bytes', 'max_total_reference_bytes',
    'max_total_reference_pixels', 'reference_dimension_multiple', 'reference_mime_types',
    'supports_masks', 'resource_pool_id', 'max_execution_seconds', 'upstream_pipeline_sha256',
    'input_training_included'])
def test_catalog_refuses_any_changed_native_identity_or_source_bound(field):
    value = health(); value[field] = 'changed'
    cap = pair_catalog.capability(30, health=value)
    assert cap['available'] is False and cap['readiness'] == 'blocked' and cap['runtime_image_digest'] is None


def test_missing_disabled_runtime_is_visible_unavailable_and_limits_are_not_shared(monkeypatch):
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '0')
    cap = pair_catalog.capability(7)
    assert cap['available'] is False and cap['retention_days'] == 7
    cap['limits']['reference_mime_types'].append('image/svg+xml')
    assert pair_catalog.LIMITS['reference_mime_types'] == ['image/png', 'image/jpeg']


@pytest.mark.parametrize('profile', ['two-a100', 'legacy-four-a100'])
def test_pair_placement_is_always_physical_zero_with_exact_pool_and_180_seconds(monkeypatch, profile):
    monkeypatch.setenv('TULSHE_GPU_PROFILE', profile)
    cap = pair_catalog.capability(30, health=health())
    q = {**cap, 'capability_id': cap['id'], 'parameters': {}}
    assert gpu_policy.physical_device(q) == 0
    policy = capacity.requirements(q)
    assert policy['pool_id'] == 'gpu-image' and policy['task_queue'] == 'image'
    assert policy['estimated_gpu_millis'] == policy['work_units'] == 180000


@pytest.mark.parametrize('value', [None, True, 120, 179, 181, 180.0, '180'])
def test_changed_pair_execution_budget_cannot_reserve_capacity(value):
    cap = pair_catalog.capability(30, health=health())
    q = {**cap, 'capability_id': cap['id'], 'parameters': {}, 'limits': {**cap['limits'], 'max_execution_seconds': value}}
    with pytest.raises(HTTPException) as error:
        capacity.requirements(q)
    assert error.value.detail['code'] == 'capacity_unavailable'


def test_cleanup_routes_to_original_pair_purge_after_generation_is_disabled(monkeypatch):
    calls, writes = [], []
    class SQL:
        def execute(self, query, parameters):
            writes.append((query, parameters)); self.query = query; return self
        def fetchall(self):
            return [{'job_id': 'original-job', 'workspace_id': 'workspace',
                     'route': pair_catalog.ROUTE, 'payload': {'capability_id': pair.CAPABILITY}}]
    @contextmanager
    def transaction():
        yield SQL()
    monkeypatch.setattr(runtime_cleanup, 'transaction', transaction)
    monkeypatch.setenv('TULSHE_IMAGE_PAIR_ENABLED', '0')
    monkeypatch.setattr(pair_catalog.pair_client, 'purge_pair_image',
                        lambda ident, workspace: calls.append((ident, workspace)) or True)
    assert runtime_cleanup.cleanup() == 1
    assert calls == [('original-job', 'workspace')]
    assert any("state='done'" in query for query, _ in writes)
    assert pair_catalog.ROUTE in runtime_cleanup.ROUTES
