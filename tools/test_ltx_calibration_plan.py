"""Explicit synthetic metadata; no GPU, database or real corpus reads."""
from copy import deepcopy
import json

import pytest

from tools import ltx_calibration_plan as planner


def records():
    return [{'dataset_id': planner.campaign.DATASET_ID, 'sample_id': f'scn{i:05d}-cam00',
        'group_id': f'scn{i:05d}', 'split': split, 'caption_minimal': 'Synthetic cube.',
        'caption_structured': 'Original synthetic cube in a studio.', 'camera': {'motion_class': 'static'},
        'camera_windows': {str(n): {'motion_class': 'static', 'caption': 'Static original synthetic camera.'} for n in [17, 49]}}
        for i, split in [(0, 'train'), (1, 'validation')]]


def envelope():
    return {'max_steps': 2, 'max_wall_seconds': 300, 'max_pipeline_wall_seconds': 600,
        'max_storage_bytes': 1024**3, 'max_peak_vram_bytes': 80 * 1024**3, 'physical_devices': [0]}


def counts():
    return dict(validation_groups=200, cameras=1, generation_seeds=1, final_groups=200,
        reliability_pairs=368, safety_cases=300)


def build(**changes):
    return planner.build_plan(records(), 'a' * 64, training_validation_ids=['scn00001-cam00'],
        execution_envelope=changes.get('envelope', envelope()), counts=counts())


def test_all_seventy_two_alternatives_are_required_but_only_twenty_six_trainings_selected():
    value = build()
    assert value['possible_exact_native_configurations'] == len(value['requirements']) == 72
    assert len({row['native_config']['config_digest'] for row in value['requirements']}) == 72
    for seed in [42, 43, 44]:
        assert {row['trial_id'] for row in value['requirements'] if row['training_seed'] == seed} == {f'S{i:02d}' for i in range(24)}
    assert value['actual_selected_training_actions'] == 26 and value['comparison_count'] == 30
    assert len(value['baseline_controls']) == 4
    assert not value['all_alternatives_are_executed_by_this_plan']
    assert all(row['native_config']['physical_device'] == 0 for row in value['requirements'])
    assert all(row['native_config']['records_digest'] == value['records_digest'] for row in value['requirements'])
    assert all(row['canonical_calibration_evidence'] is None for row in value['requirements'])
    assert value['dispatch_allowed'] is value['freeze_allowed'] is value['quality_qualified'] is False


def test_real_schedule_counts_include_four_baseline_only_controls_and_all_agent_quotes():
    value = planner.schedule_counts(**counts())
    validation = value['validation']
    assert validation['sample_seed_units'] == 200 and validation['matched_candidate_pairs'] == 5200
    assert validation['T0_baseline_only_requests'] == 800
    assert validation['native_video_requests'] == 11200
    assert validation['canonical_pair_parents'] == 6000
    assert validation['agent_call_ceiling'] == 54480
    assert validation['quoted_credit_ceiling'] == 3609600
    assert value['final']['quoted_credit_ceiling'] == 126320
    assert value['operational_reliability']['quoted_credit_ceiling'] == 231840
    assert value['safety_all_inputs_allowed_scenario']['quoted_credit_ceiling'] == 121500
    assert value['enumerated_quote_credit_total'] == 4089260
    assert value['resource_seconds'] is value['operating_cost_usd'] is None and value['funded'] is False


@pytest.mark.parametrize('field,value', [('physical_devices', [0, 4]), ('physical_devices', [True]),
    ('max_steps', True), ('max_wall_seconds', 59), ('max_pipeline_wall_seconds', 299),
    ('max_storage_bytes', 1), ('max_peak_vram_bytes', 81 * 1024**3)])
def test_explicit_native_bounds_are_never_widened(field, value):
    changed = envelope(); changed[field] = value
    with pytest.raises(ValueError): build(envelope=changed)


def test_missing_envelope_fields_and_caller_qualification_flags_rejected():
    changed = envelope(); changed.pop('max_steps')
    with pytest.raises(ValueError): build(envelope=changed)
    changed = envelope(); changed['qualified'] = True
    with pytest.raises(ValueError): build(envelope=changed)


def test_full_record_identity_changes_every_exact_config():
    original = build(); changed = records(); changed[0]['caption_structured'] += ' New caption.'
    other = planner.build_plan(changed, 'a' * 64, training_validation_ids=['scn00001-cam00'],
        execution_envelope=envelope(), counts=counts())
    assert original['records_digest'] != other['records_digest']
    assert not {row['native_config']['config_digest'] for row in original['requirements']} & {
        row['native_config']['config_digest'] for row in other['requirements']}


def test_cli_uses_metadata_loader_only_and_refuses_overwrite(tmp_path, monkeypatch):
    calls = []
    def loader(*args): calls.append(args); return records()
    monkeypatch.setattr(planner.campaign_inputs, 'metadata_records', loader)
    request = {'schema_version': planner.SCHEMA + '-request',
        'training': {'root': '/synthetic/private/metadata-only', 'import_id': 'b' * 64, 'manifest_digest': 'a' * 64},
        'training_validation_ids': ['scn00001-cam00'], 'execution_envelope': envelope(), 'counts': counts()}
    source = tmp_path / 'request.json'; source.write_text(json.dumps(request)); source.chmod(0o600)
    output = tmp_path / 'plan.json'
    planner.main(['--request', str(source), '--output', str(output)])
    assert len(calls) == 1 and output.stat().st_mode & 0o777 == 0o600
    before = output.read_bytes()
    with pytest.raises(FileExistsError): planner.main(['--request', str(source), '--output', str(output)])
    assert output.read_bytes() == before


@pytest.mark.parametrize('field,value', [('generation_seeds', True), ('validation_groups', 201), ('safety_cases', -1)])
def test_schedule_count_bounds(field, value):
    values = counts(); values[field] = value
    with pytest.raises(ValueError): planner.schedule_counts(**values)
