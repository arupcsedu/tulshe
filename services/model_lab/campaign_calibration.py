"""Pinned prospective engineering input contract; no native or database calls."""
from copy import deepcopy
import hashlib
from pathlib import Path

from ml.ltx_lab import campaign_inputs, kubric_official as official, spec
from tools import ltx_calibration_plan as planner

SCHEMA = 'ltx-prospective-full-input-calibration-v1'


def require(value, code):
    if not value:
        raise ValueError(code)


def validate_plan(plan, records, profile, profile_sha256, *, plan_sha256, case_id):
    """Recompute every alternative; source records must already be authenticated."""
    require(type(case_id) is str and type(plan) is dict and plan.get('schema_version') == planner.SCHEMA,
        'CALIBRATION_PROSPECTIVE_PLAN')
    expected = planner.build_plan(records, profile['dataset_digest'],
        training_validation_ids=plan['training_validation_sample_ids'],
        execution_envelope=plan['execution_envelope'], counts=plan['count_inputs'])
    require(plan == expected, 'CALIBRATION_PROSPECTIVE_PLAN_RECOMPUTATION')
    matches = [item for item in expected['requirements'] if item['case_id'] == case_id]
    require(len(matches) == 1, 'CALIBRATION_PROSPECTIVE_CASE')
    config = matches[0]['native_config']; envelope = expected['execution_envelope']
    require(config['physical_device'] == profile['device']
        and envelope['max_pipeline_wall_seconds'] == profile['max_pipeline_wall_seconds']
        and all(config[key] <= profile[limit] for key, limit in [('steps', 'max_steps'),
            ('max_wall_seconds', 'max_wall_seconds'), ('max_output_bytes', 'max_output_bytes')]),
        'CALIBRATION_PROSPECTIVE_PROFILE_ENVELOPE')
    binding = {'schema_version': SCHEMA, 'case_id': case_id, 'plan_sha256': plan_sha256,
        'plan_digest': plan['plan_digest'], 'profile_sha256': profile_sha256,
        'config_digest': config['config_digest'], 'dataset_digest': config['dataset_digest'],
        'records_digest': config['records_digest'], 'record_count': len(records),
        'input_mode': 'full_train_validation_only', 'single_operation_only': True,
        'max_peak_vram_bytes': envelope['max_peak_vram_bytes'], 'scientific_training_admitted': False}
    return {'binding': binding, 'config': deepcopy(config), 'plan': deepcopy(plan)}


def load_plan(profile, profile_sha256, plan_path, *, expected_plan_sha256, case_id):
    require(type(expected_plan_sha256) is str and official.SHA.fullmatch(expected_plan_sha256),
        'CALIBRATION_PROSPECTIVE_EXTERNAL_PIN')
    raw = official.read_private(Path(plan_path), 16 * 1024**2)
    require(hashlib.sha256(raw).hexdigest() == expected_plan_sha256, 'CALIBRATION_PROSPECTIVE_PLAN_CHANGED')
    plan = official.document(raw)
    require(raw == spec.packed(plan), 'CALIBRATION_PROSPECTIVE_CANONICAL_PLAN')
    rows = campaign_inputs.metadata_records(profile['dataset_root'], profile['import_id'], profile['dataset_digest'])
    return validate_plan(plan, rows, profile, profile_sha256,
        plan_sha256=expected_plan_sha256, case_id=case_id)


def verify_retained(plan_raw, records, profile, profile_sha256, binding):
    require(type(binding) is dict and binding.get('schema_version') == SCHEMA,
        'CALIBRATION_PROSPECTIVE_RETAINED_BINDING')
    require(hashlib.sha256(plan_raw).hexdigest() == binding['plan_sha256'], 'CALIBRATION_PROSPECTIVE_RETAINED_PLAN')
    plan = official.document(plan_raw)
    require(plan_raw == spec.packed(plan), 'CALIBRATION_PROSPECTIVE_CANONICAL_PLAN')
    actual = validate_plan(plan, records, profile, profile_sha256,
        plan_sha256=binding['plan_sha256'], case_id=binding['case_id'])
    require(actual['binding'] == binding, 'CALIBRATION_PROSPECTIVE_RETAINED_BINDING')
    return actual
