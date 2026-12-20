"""Synthetic signed engineering proofs; no real Docker, GPU or approvals."""
from copy import deepcopy
from pathlib import Path

import pytest

from . import model_lab_engineering_calibration as calibration
from .db import digest


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    from services.model_lab.test_campaign_native import world as host_world
    from services.model_lab import campaign_native as host
    world = host_world.__wrapped__(tmp_path, monkeypatch)
    world.mutation = lambda result:result.update(deterministic_policy=world.config.get('deterministic_policy'))
    result = host.execute_engineering(world.path, world.config, native_action_id='synthetic_calibration')
    monkeypatch.setenv(host.CONFIG_ENV, str(world.path))
    # All following verification must be file-only. The execution above used
    # the host test's inert Docker/physical-device doubles, never a real daemon.
    monkeypatch.setattr(host.probe, '_deployment', lambda *_:pytest.fail('Verifier contacted deployment'))
    monkeypatch.setattr(host.spec, 'verify_base', lambda *_:pytest.fail('Verifier opened base weights'))
    return world, result


def test_engineering_signature_provenance_is_usable_before_scientific_dispatch(synthetic):
    world, result = synthetic
    verified = calibration.verify_engineering_result(result)
    assert verified['source_kind'] == 'native_engineering_qualification'
    assert verified['configuration'] == world.config
    assert verified['coverage_digest'] == digest(verified['coverage'])
    assert verified['coverage']['steps'] == 2 and verified['coverage']['physical_device'] == 0
    assert verified['measured_resources']['executor_wall_seconds'] == .000001
    assert verified['measured_resources']['pipeline_wall_seconds'] > .000001
    assert verified['measured_resources']['allocated_gpu_seconds'] > .000001
    assert verified['gpu_measurement_scope'] == 'controller_admission_reserved_device_seconds'
    assert verified['engineering_only'] is True
    assert all(verified[key] is False for key in ['scientific_training_admitted','techniques_completed','quality_qualified','release_qualified'])


@pytest.mark.parametrize('field,value', [('elapsed_seconds',99.), ('allocated_gpu_seconds',1.),
    ('gpu_measurement_scope','allocated_gpu_lease'), ('qualification_only',False),
    ('receipt_path','/tmp/untrusted.json'), ('public_key_sha256','0'*64)])
def test_editable_return_values_or_paths_never_become_resource_measurements(synthetic, field, value):
    _world, result = synthetic
    result[field] = value
    with pytest.raises(ValueError):calibration.verify_engineering_result(result)


@pytest.mark.parametrize('relative', ['inputs/config.json','inputs/records.json','inputs/input-scope.json',
    'inputs/intent.json','signed-intent.json','output/child-receipt.json','output/container-receipt.json',
    'output/training/result.json','output/training/adapter.json','campaign-custody.json',
    'create-intent.json','container.json','start-intent.json'])
def test_changed_retained_original_proof_is_rejected(synthetic, relative):
    from services.model_lab import campaign_native as host
    world, result = synthetic
    path = Path(world.p['operation_root'])/'synthetic_calibration'/relative
    value = host._json(path)
    if relative == 'inputs/records.json':value[0]['video'] = 'invented/changed.mp4'
    elif relative == 'create-intent.json':value['body']['Image'] = 'sha256:'+'0'*64
    elif relative == 'container.json':value['id'] = 'another-container'
    elif relative == 'start-intent.json':value['container_id'] = 'another-container'
    else:value['synthetic_tampering'] = True
    path.write_bytes(host.spec.packed(value))
    with pytest.raises((ValueError, KeyError)):calibration.verify_engineering_result(result)


def test_changed_adapter_bytes_are_rejected_without_deserializing_torch(synthetic):
    world, result = synthetic
    path = Path(result['training_directory'])/'adapter_model.safetensors'
    raw = bytearray(path.read_bytes()); raw[-1] ^= 1; path.write_bytes(raw)
    with pytest.raises(ValueError):calibration.verify_engineering_result(result)


def test_current_dataset_is_required_by_typed_registrar(synthetic, monkeypatch):
    from . import model_lab_campaign_evidence as evidence
    world, result = synthetic
    monkeypatch.setattr(evidence, '_proof', lambda authority, checksum:deepcopy(result))
    monkeypatch.setattr(evidence, '_imported', lambda *_:{'manifest_digest':world.config['dataset_digest']})
    verified = calibration.validate_calibration(None, {}, {'host_result_sha256':'a'*64}, {})
    assert verified['host_result_sha256'] == 'a'*64
    monkeypatch.setattr(evidence, '_imported', lambda *_:{'manifest_digest':'0'*64})
    with pytest.raises(ValueError, match='CURRENT_DATASET'):
        calibration.validate_calibration(None, {}, {'host_result_sha256':'a'*64}, {})


def test_signing_an_engineering_receipt_cannot_assert_scientific_scope(synthetic):
    from services.model_lab import campaign_native as host
    world, result = synthetic
    path = Path(result['receipt_path']); envelope = host._json(path)
    envelope['claims']['campaign_id'] = 'pretended-scientific-campaign'
    path.write_bytes(host.spec.packed(host._signed(envelope['claims'], world.key)))
    result['campaign_id'] = 'pretended-scientific-campaign'; result['receipt_sha256'] = host._sha(path)
    with pytest.raises(ValueError, match='ENGINEERING_SCOPE_ONLY'):calibration.verify_engineering_result(result)


@pytest.mark.parametrize('damage',['clock_arithmetic','kernel_scope','wrong_lease_device','lost_lease','profile_binding'])
def test_even_resigned_measurement_tampering_fails_scope_and_interval_recomputation(synthetic,damage):
    from services.model_lab import campaign_native as host
    world,result=synthetic;directory=Path(result['receipt_path']).parent
    telemetry_path=directory/'resource-telemetry.json';value=host._json(telemetry_path)
    if damage=='clock_arithmetic':value['pipeline']['duration_ns']+=1
    elif damage=='kernel_scope':value['reservation']['scope']='kernel_busy_seconds'
    elif damage=='wrong_lease_device':value['reservation']['lease_begin']['physical_device']=4
    elif damage=='lost_lease':value['reservation']['lease_end']['admission_marker']['sha256']='0'*64
    else:value['profile_sha256']='0'*64
    telemetry_path.write_bytes(host.spec.packed(value))
    receipt=host._json(Path(result['receipt_path']))['claims']
    receipt['resource_telemetry']=value;receipt['resource_telemetry_sha256']=host._sha(telemetry_path)
    Path(result['receipt_path']).write_bytes(host.spec.packed(host._signed(receipt,world.key)))
    result.update(receipt,receipt_sha256=host._sha(Path(result['receipt_path'])))
    with pytest.raises(ValueError):calibration.verify_engineering_result(result)
