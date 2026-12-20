"""Metadata-only enumeration of exact prospective engineering calibrations.

No dispatch, model, database, funding or qualification authority is provided.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

from ml.ltx_lab import campaign, campaign_inputs, kubric_official as official, spec
from services.model_lab import campaign_matrix
from services.workers.media.native.story_video_spec import PRICE_CREDITS

SCHEMA = 'ltx-exact-calibration-plan-v1'
ENVELOPE = {'max_steps', 'max_wall_seconds', 'max_pipeline_wall_seconds',
    'max_storage_bytes', 'max_peak_vram_bytes', 'physical_devices'}


def require(value, code):
    if not value:
        raise ValueError(code)


def inventory():
    """All repeat alternatives need coverage before the winner is known."""
    matrix = campaign.matrix()
    rows = []
    for seed in [42, 43, 44]:
        for trial in matrix['trials']:
            recipe = campaign.recipe({**trial['recipe'], 'training_seed': seed})
            rows.append({'case_id': trial['id'] + '-seed' + str(seed), 'trial_id': trial['id'],
                'training_seed': seed, 'techniques': deepcopy(trial['techniques']),
                'recipe': recipe, 'recipe_digest': spec.digest(recipe)})
    return {'matrix_definition_digest': matrix['digest'], 'requirements': rows,
        'possible_exact_native_configurations': len(rows), 'actual_selected_training_actions': 26,
        'baseline_controls': deepcopy(matrix['baseline_controls']), 'comparison_count': 30,
        'all_alternatives_are_executed_by_this_plan': False}


def schedule_counts(*, validation_groups, cameras, generation_seeds, final_groups,
                    reliability_pairs, safety_cases):
    for key, value, low, high in [('validation_groups', validation_groups, 2, 200),
        ('cameras', cameras, 1, 16), ('generation_seeds', generation_seeds, 1, 3),
        ('final_groups', final_groups, 1, 200), ('reliability_pairs', reliability_pairs, 0, 10000),
        ('safety_cases', safety_cases, 0, 10000)]:
        require(type(value) is int and low <= value <= high, 'CALIBRATION_COUNT_' + key)
    cases = validation_groups * cameras * generation_seeds
    final_cases = final_groups * cameras * generation_seeds
    def cost(media, parents, outer):
        agents = parents * 9 + outer * 16
        return {'native_video_requests': media, 'canonical_pair_parents': parents,
            'agent_call_ceiling': agents, 'quoted_credit_ceiling': media * PRICE_CREDITS + agents * 20}
    validation = cost(56 * cases, 30 * cases, 30)
    final = cost(2 * final_cases, final_cases, 1)
    reliability = cost(2 * reliability_pairs, reliability_pairs, 0)
    safety = cost(safety_cases, safety_cases, 0)
    return {'validation': {**validation, 'sample_seed_units': cases, 'matched_candidate_pairs': 26 * cases,
            'T0_baseline_only_requests': 4 * cases, 'training_actions': 26},
        'final': {**final, 'matched_pairs': final_cases}, 'operational_reliability': reliability,
        'safety_all_inputs_allowed_scenario': safety,
        'enumerated_quote_credit_total': sum(row['quoted_credit_ceiling'] for row in [validation, final, reliability, safety]),
        'pricing_basis': {'video_quote_credits': PRICE_CREDITS, 'agent_quote_ceiling': 20,
            'parent_agent_calls': 9, 'comparison_agent_ceiling': 16},
        'resource_seconds': None, 'operating_cost_usd': None, 'funded': False,
        'limits': ['Quote ceilings are application credits, not actual charges or USD operating cost.',
            'Reliability request pairs do not increase independent semantic scene count.',
            'The final16-call allowance is counted once; operational/safety standalone coordinator overhead is unspecified.',
            'Training calibration actions, evaluator runtime, storage, retained checkpoints, failed/uncertain work and human time need separate ceilings.',
            'This scenario counts every safety input as allowed and needing one candidate generation; policy blocks reduce generation, not case count.']}


def build_plan(records, dataset_digest, *, training_validation_ids, execution_envelope, counts):
    envelope = deepcopy(execution_envelope)
    require(type(envelope) is dict and set(envelope) == ENVELOPE, 'CALIBRATION_EXPLICIT_ENVELOPE_REQUIRED')
    require(envelope['physical_devices'] in ([0], [4])
        and all(type(device) is int for device in envelope['physical_devices']), 'CALIBRATION_DEVICE')
    require(type(envelope['max_peak_vram_bytes']) is int and 0 < envelope['max_peak_vram_bytes'] <= 80 * 1024**3,
        'CALIBRATION_MEMORY_CEILING')
    campaign_matrix.pipeline_cap(envelope)
    info = inventory(); requirements = []
    for item in info['requirements']:
        config = campaign.freeze_run(item['trial_id'], records, dataset_digest,
            steps=envelope['max_steps'], validation_ids=training_validation_ids,
            max_wall_seconds=envelope['max_wall_seconds'], max_output_bytes=envelope['max_storage_bytes'],
            training_seed=item['training_seed'], physical_device=envelope['physical_devices'][0])
        campaign_matrix._envelope(config, envelope, dataset_digest)
        requirements.append({**item, 'native_config': config,
            'required_envelope': {'steps': config['steps'], 'max_wall_seconds': config['max_wall_seconds'],
                'max_output_bytes': config['max_output_bytes'], 'max_pipeline_wall_seconds': envelope['max_pipeline_wall_seconds']},
            'canonical_calibration_evidence': None})
    result = {'schema_version': SCHEMA, 'dataset_digest': dataset_digest, 'records_digest': spec.digest(records),
        'record_count': len(records), 'training_record_count': sum(row['split'] == 'train' for row in records),
        'training_validation_record_count': sum(row['split'] == 'validation' for row in records),
        'training_validation_sample_ids': deepcopy(training_validation_ids),
        'execution_envelope': envelope, **{key: value for key, value in info.items() if key != 'requirements'},
        'requirements': requirements, 'count_inputs': deepcopy(counts), 'schedule': schedule_counts(**counts),
        'status': 'prospective_requirements_only', 'freeze_allowed': False, 'dispatch_allowed': False,
        'quality_qualified': False, 'release_qualified': False, 'sealed_test_media_read': False,
        'missing': ['Exact independently authenticated calibration for each required configuration/envelope/runtime/device.',
            'Qualified endpoint, measured scene variance and genuine source/statistical/human decisions.',
            'Funded frozen protocol and full resource/cost/reliability/safety evidence.']}
    return {**result, 'plan_digest': spec.digest(result)}


def from_request(request):
    require(type(request) is dict and set(request) == {'schema_version', 'training', 'training_validation_ids',
        'execution_envelope', 'counts'} and request['schema_version'] == SCHEMA + '-request', 'CALIBRATION_REQUEST')
    training = request['training']
    require(type(training) is dict and set(training) == {'root', 'import_id', 'manifest_digest'}, 'CALIBRATION_TRAINING_PIN')
    rows = campaign_inputs.metadata_records(training['root'], training['import_id'], training['manifest_digest'])
    return build_plan(rows, training['manifest_digest'], training_validation_ids=request['training_validation_ids'],
        execution_envelope=request['execution_envelope'], counts=request['counts'])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    value = from_request(official.document(official.read_private(args.request.absolute(), 1024**2)))
    path = args.output.absolute(); parent = path.parent
    require(parent.resolve() == parent and parent.is_dir() and parent.stat().st_uid == os.getuid()
        and not parent.stat().st_mode & 0o077, 'CALIBRATION_PRIVATE_OUTPUT_PARENT')
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    descriptor = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)
    print(json.dumps({'plan_digest': value['plan_digest'], 'file_sha256': hashlib.sha256(raw).hexdigest(),
        'required_configurations': len(value['requirements']), 'dispatch_allowed': False}))


if __name__ == '__main__':
    main()
