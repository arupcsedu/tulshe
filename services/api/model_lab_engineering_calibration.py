"""Authenticate retained engineering calibration without scientific admission.

Reads immutable signed host/child/config/artifact proofs only. It never reads
dataset pixels, contacts Docker, starts CUDA, or creates canonical approvals.
Executor wall time is not allocated-GPU or kernel time.
"""
from copy import deepcopy
import math
import os
from pathlib import Path

from .db import digest

SCHEMA = 'ltx-authenticated-engineering-calibration-v1'
SOURCE_KIND = 'native_engineering_qualification'
UNKNOWN_GPU_SCOPE = 'unmeasured_no_allocated_gpu_lease_telemetry'
SCOPE_FIELDS = ['run_id', 'attempt_id', 'campaign_id', 'head_epoch', 'workspace_id',
                'run_config_sha256', 'attempt_config_sha256', 'campaign_matrix_digest', 'runtime']


def require(value, code):
    if not value: raise ValueError(code)


def verify_engineering_result(result, *, profile_path=None):
    """Return measured engineering facts, never scientific completion flags."""
    from services.model_lab import campaign_native as current_host
    from ml.ltx_lab import campaign, spec
    profile_path = current_host.verification_profile(result,profile_path)
    host = current_host.verification_host(profile_path)
    loaded = host.load_profile(profile_path)
    profile, image = loaded['value'], loaded['image']
    require(type(result) is dict and type(result.get('native_action_id')) is str
        and host.ID.fullmatch(result['native_action_id']), 'CALIBRATION_ACTION')
    action = result['native_action_id']; directory = Path(profile['operation_root'])/action
    inputs, output = directory/'inputs', directory/'output'
    receipt_path = directory/'receipt.json'
    originals = {name: directory/name for name in ['receipt.json','signed-intent.json',
        'inputs/config.json','inputs/records.json','inputs/input-scope.json','inputs/intent.json',
        'create-intent.json','container.json','start-intent.json','campaign-custody.json',
        'output/child-receipt.json','output/container-receipt.json','output/training/result.json','output/training/adapter.json']}
    original_hashes = {name:host._sha(path) for name,path in originals.items()}
    require(result.get('receipt_path') == str(receipt_path)
        and result.get('receipt_sha256') == host._sha(receipt_path)
        and result.get('intent_path') == str(inputs/'intent.json')
        and result.get('training_directory') == str(output/'training')
        and result.get('public_key_sha256') == profile['public_key_sha256'], 'CALIBRATION_RETAINED_PATHS')
    receipt = host._verified_signature(host._json(receipt_path), loaded['public_key'])
    require(set(result) == set(receipt) | {'receipt_path', 'receipt_sha256', 'intent_path', 'training_directory', 'public_key_sha256'}
        and all(type(result.get(key)) is type(value) and result[key] == value for key, value in receipt.items()),
        'CALIBRATION_SIGNED_RETURN_CHANGED')
    require(receipt.get('schema_version') == host.SCHEMA+'-host' and receipt.get('state') == 'completed'
        and receipt.get('qualification_only') is True and receipt.get('quality_qualified') is False
        and receipt.get('release_qualified') is False and all(receipt.get(key) is None for key in SCOPE_FIELDS),
        'CALIBRATION_ENGINEERING_SCOPE_ONLY')
    config, records = host._json(inputs/'config.json'), host._json(inputs/'records.json')
    campaign.validate_run(config, records)
    require(host._raw(inputs/'config.json') == spec.packed(config)
        and host._raw(inputs/'records.json') == spec.packed(records), 'CALIBRATION_CANONICAL_INPUTS')
    intent = host._json(inputs/'intent.json')
    require(host._verified_signature(host._json(directory/'signed-intent.json'), loaded['public_key']) == intent
        and host._sha(inputs/'intent.json') == receipt.get('intent_sha256')
        and intent.get('qualification_only') is True and intent.get('authorization') is None
        and all(intent.get(key) is None for key in SCOPE_FIELDS), 'CALIBRATION_SIGNED_INTENT')
    expected = {'native_action_id': action, 'device': profile['device'], 'gpu_uuid': profile['gpu_uuid'],
        'image_digest': image['image_digest'], 'executor_digest': profile['executor_digest'],
        'image_executor_digest': image['executor_digest'], 'engine_digest': profile['engine_digest'],
        **{key: config[key] for key in ['dataset_digest', 'config_digest', 'matrix_digest', 'recipe_digest']}}
    require(all(type(receipt.get(key)) is type(value) and receipt[key] == value
        and type(intent.get(key)) is type(value) and intent[key] == value for key, value in expected.items())
        and config['physical_device'] == profile['device'] and config['dataset_digest'] == profile['dataset_digest'],
        'CALIBRATION_SOURCE_CONFIGURATION')
    require(all(type(config.get(key)) is int and config[key] <= profile[cap]
        for key, cap in [('steps', 'max_steps'), ('max_wall_seconds', 'max_wall_seconds'), ('max_output_bytes', 'max_output_bytes')])
        and intent.get('steps') == config['steps'] and intent.get('max_wall_seconds') == config['max_wall_seconds']
        and intent.get('max_output_bytes') == config['max_output_bytes'], 'CALIBRATION_EXECUTION_ENVELOPE')
    scope = host._json(inputs/'input-scope.json')
    require(scope.get('scope_digest') == intent.get('input_scope_digest')
        and scope.get('scope_digest') == spec.digest({key:value for key,value in scope.items() if key != 'scope_digest'})
        and scope.get('records_digest') == config['records_digest'] and scope.get('dataset_digest') == config['dataset_digest']
        and scope.get('test_media_opened') is False, 'CALIBRATION_INPUT_ISOLATION')
    prospective=intent.get('prospective_calibration')
    if prospective is not None:
        require(host is current_host,'CALIBRATION_PROSPECTIVE_HOST_VERSION')
        current_host.verify_prospective_receipt(receipt,intent,config,records,scope,loaded,directory)
        for name in ['inputs/prospective-calibration-plan.json','prospective-admission.json']:
            originals[name]=directory/name;original_hashes[name]=host._sha(originals[name])
        require(receipt['execution']['peak_vram_bytes']<=prospective['max_peak_vram_bytes'],
            'CALIBRATION_PROSPECTIVE_MEMORY_ENVELOPE')
    else:require('prospective_calibration'not in receipt,'CALIBRATION_PROSPECTIVE_INTENT_REQUIRED')
    files = {'container_receipt_sha256': output/'container-receipt.json',
        'child_receipt_sha256': output/'child-receipt.json', 'result_sha256': output/'training/result.json',
        'custody_receipt_sha256': directory/'campaign-custody.json',
        'adapter_manifest_sha256': output/'training/adapter.json'}
    require(all(host._sha(path) == receipt.get(key) for key, path in files.items()), 'CALIBRATION_PROOF_CHANGED')
    training_result = host._json(output/'training/result.json')
    training = host._verify_result(training_result, host._json(output/'child-receipt.json'),
        host._json(output/'container-receipt.json'), intent, config, output, receipt['intent_sha256'])
    require(receipt.get('execution') == {**training, 'all_finite': True}
        and receipt.get('adapter_sha256') == host._json(output/'training/adapter.json')['adapter_sha256'],
        'CALIBRATION_EXECUTION_RESULT')
    create, container = host._json(directory/'create-intent.json'), host._json(directory/'container.json')
    start, custody = host._json(directory/'start-intent.json'), host._json(directory/'campaign-custody.json')
    require(create.get('body_digest') == spec.digest(create['body']) == receipt.get('container_body_digest')
        and container.get('id') == start.get('container_id') == custody.get('container_id') == receipt.get('container_id')
        and container.get('body_digest') == start.get('body_digest') == receipt['container_body_digest']
        and create.get('intent_sha256') == custody.get('intent_sha256') == receipt['intent_sha256']
        and custody.get('native_action_id') == action and custody.get('device') == profile['device']
        and custody.get('gpu_uuid') == profile['gpu_uuid']
        and all(custody.get(key) is True for key in ['drain_confirmed', 'mutex_held_through_cuda_drain', 'prior_profile_restored'])
        and (profile['device'] == 4 or custody.get('prior_profile') is None and custody.get('prior_record') is None),
        'CALIBRATION_CUSTODY')
    body = create['body']; requests = body['HostConfig'].get('DeviceRequests')
    require(body.get('Image') == image['image_digest']
        and body['Labels'].get(host.probe.LABEL) == action
        and requests == [{'Driver':'nvidia', 'DeviceIDs':[str(profile['device'])], 'Capabilities':[['gpu']]}],
        'CALIBRATION_GPU_REQUEST')
    elapsed, size = receipt.get('elapsed_seconds'), receipt.get('output_bytes')
    require(type(elapsed) in {int,float} and math.isfinite(elapsed) and elapsed > 0
        and elapsed == training_result['timing']['executor_wall_seconds']
        and type(size) is int and size == host._bytes(output), 'CALIBRATION_MEASURED_RESOURCES')
    coverage = {'config_digest': config['config_digest'], 'recipe_digest': config['recipe_digest'],
        'records_digest': config['records_digest'], 'dataset_digest': config['dataset_digest'],
        'runtime': {'runtime_image_digest':image['image_digest'], 'executor_digest':profile['executor_digest'],
                    'engine_digest':profile['engine_digest']},
        'physical_device':profile['device'], 'gpu_uuid':profile['gpu_uuid'], 'steps':config['steps'],
        'max_wall_seconds':config['max_wall_seconds'], 'max_output_bytes':config['max_output_bytes']}
    resources=current_host.verified_resource_measurements(result,profile_path=profile_path)
    if receipt.get('host_receipt_version')==2:
        coverage.update(max_pipeline_wall_seconds=profile['max_pipeline_wall_seconds'],
            measurement_contract={'pipeline_wall_seconds':current_host.telemetry.PIPELINE_SCOPE,
                'training_gpu_seconds':resources['gpu_measurement_scope'],'kernel_busy_time_measured':False})
    if prospective is not None:coverage['prospective_calibration']=deepcopy(prospective)
    require(host.load_profile(profile_path)['raw_sha256'] == loaded['raw_sha256']
        and all(host._sha(path) == original_hashes[name] for name,path in originals.items()),
        'CALIBRATION_ORIGINALS_CHANGED_DURING_VERIFICATION')
    return {'schema_version': SCHEMA, 'source_kind': SOURCE_KIND, 'native_action_id':action,
        'dataset_digest':config['dataset_digest'], 'profile_sha256':loaded['raw_sha256'],
        'host_receipt_sha256':result['receipt_sha256'], 'intent_sha256':receipt['intent_sha256'],
        'container_id':receipt['container_id'], 'configuration':deepcopy(config), 'coverage':coverage,
        'proof_sha256':original_hashes,
        'coverage_digest':digest(coverage), 'measured_resources':{'executor_wall_seconds':float(elapsed),
            'pipeline_wall_seconds':resources['pipeline_wall_seconds'],
            'output_storage_bytes':size, 'allocated_gpu_seconds':resources['allocated_gpu_seconds']},
        'gpu_measurement_scope':resources['gpu_measurement_scope'],
        'engineering_only':True, 'scientific_training_admitted':False,
        'techniques_completed':False, 'quality_qualified':False, 'release_qualified':False}


def validate_calibration(conn, row, payload, authority):
    """Typed registrar callback; all canonical writes remain owned by caller."""
    from . import model_lab_campaign_evidence as evidence
    require(type(payload) is dict and set(payload) == {'host_result_sha256'}, 'CALIBRATION_PAYLOAD')
    result = evidence._proof(authority, payload['host_result_sha256'])
    verified = verify_engineering_result(result)
    imported = evidence._imported(conn, row)
    require(verified['dataset_digest'] == imported['manifest_digest'], 'CALIBRATION_CURRENT_DATASET')
    return {**verified, 'host_result_sha256':payload['host_result_sha256']}
