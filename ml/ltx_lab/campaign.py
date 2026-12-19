"""Finite external-data experiments; importing this module never loads Torch.

Recipes are research specifications, not native admission or qualification.
The closed pilot worker deliberately does not accept these recipes.
"""
from copy import deepcopy
import math
import random
import re

from . import spec

SCHEMA = 'ltx-kubric-techniques-v1'
DATASET_ID = 'kubric5d-tiny-v1'
TECHNIQUES = tuple('T' + str(i) for i in range(10))
SHA = re.compile(r'[0-9a-f]{64}')
DEFAULT_RECIPE = {
    'rank': 4, 'modules': 'outer_qv', 'learning_rate': .0001,
    'scheduler': 'constant', 'warmup_fraction': .1, 'weight_decay': 0.,
    'lora_dropout': 0., 'caption_dropout': 0., 'caption_style': 'structured',
    'sampling': 'natural', 'curriculum': False, 'width': 320, 'height': 320,
    'frames': 17, 'frame_rate': 24, 'conditioning': 'text',
    'timestep_sampling': 'uniform', 'training_seed': 42,
}
RECIPE_OPTIONS = {
    'rank': (4, 8, 16), 'modules': ('outer_qv', 'outer_qkvo', 'all_qkvo'),
    'learning_rate': (.000025, .00005, .0001),
    'scheduler': ('constant', 'warmup_cosine'), 'warmup_fraction': (.1,),
    'weight_decay': (0., .01), 'lora_dropout': (0., .1),
    'caption_dropout': (0., .1), 'caption_style': ('minimal', 'structured'),
    'sampling': ('natural', 'balanced'), 'curriculum': (False, True),
    'width': (320, 480), 'height': (320,), 'frames': (17, 49),
    'frame_rate': (24,), 'conditioning': ('text', 'first_frame'),
    'timestep_sampling': ('uniform', 'shifted_logit_normal'),
    'training_seed': (42, 43, 44),
}
DETERMINISTIC_POLICY = {
    'schema_version': 'ltx-kubric-deterministic-v1',
    'deterministic_algorithms': True, 'warn_only': False,
    'cublas_workspace_config': ':4096:8',
    'cudnn_deterministic': True, 'cudnn_benchmark': False,
    'cudnn_allow_tf32': False, 'matmul_allow_tf32': False,
    'float32_matmul_precision': 'highest',
    'allow_fp16_reduced_precision_reduction': False,
    'allow_bf16_reduced_precision_reduction': False,
    'flash_sdp': False, 'memory_efficient_sdp': False,
    'cudnn_sdp': False, 'math_sdp': True,
    'unmasked_attention': 'SDPA[MATH]', 'masked_attention': 'SDPA[MATH]',
    'optimizer_foreach': False, 'optimizer_fused': False,
}


def _require(value, code):
    if not value:
        raise ValueError(code)


def recipe(value=None):
    _require(value is None or type(value) is dict and set(value) <= set(DEFAULT_RECIPE), 'CAMPAIGN_RECIPE_FIELDS')
    result = {**DEFAULT_RECIPE, **deepcopy(value or {})}
    for key, allowed in RECIPE_OPTIONS.items():
        item = result[key]
        expected = type(DEFAULT_RECIPE[key])
        _require(type(item) is expected and item in allowed, 'CAMPAIGN_RECIPE_' + key.upper())
    _require(result['width'] % 32 == result['height'] % 32 == 0 and (result['frames'] - 1) % 8 == 0,
             'CAMPAIGN_BUCKET')
    return result


def caption_text(row, value):
    """Use observations for the exact trained temporal window."""
    if value['caption_style'] == 'minimal':
        return row['caption_minimal']
    return row['caption_minimal'].rstrip() + ' ' + row['camera_windows'][str(value['frames'])]['caption']


def motion_class(row, value):
    return row['camera_windows'][str(value['frames'])]['motion_class']


def production_profile():
    """Comparison requirements, not proof that a candidate was served."""
    return {
        'pipeline': 'ltx_pipelines.ti2vid_two_stages',
        'native_source_revision': spec.base.NATIVE_SOURCE_REVISION,
        'base_revision': spec.base.UPSTREAM_REVISION,
        'base_checkpoint_digest': spec.base.CHECKPOINT_DIGEST,
        'components_digest': spec.digest(spec.base.snapshot_manifest()),
        'frame_rate': 24, 'num_inference_steps': 30,
        'stage_2': 'pinned-distilled-refinement', 'precision': 'bfloat16',
        'candidate_application': 'additional-LoRA-in-both-stages',
        'output': 'MP4-h264-aac', 'browser_required': True,
        'match_fields': ['prompt_digest', 'reference_digest', 'generation_seed', 'width',
                         'height', 'num_frames', 'frame_rate', 'num_inference_steps',
                         'guidance_digest', 'sampler_digest', 'postprocessing_digest',
                         'components_digest', 'runtime_image_digest', 'precision',
                         'base_checkpoint_digest', 'base_revision', 'native_source_revision'],
        'qualified': False,
    }


def matrix():
    """24 explicit screening trials; repeat validation-selected recipe twice.

    S18 is a registered combination hypothesis, not a claim that its factors
    helped independently. S19..S23 isolate each factor. Final selection is on
    validation only and may reject S18 entirely.
    """
    rows = []
    def add(ident, techniques, control, changes=None, label=''):
        value = recipe(changes)
        rows.append({'id': ident, 'techniques': techniques, 'control_ids': control,
                     'label': label or ident, 'recipe': value, 'recipe_digest': spec.digest(value)})
    add('S00', ['T1', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'T8'], [], label='Structured text control')
    add('S01', ['T1'], ['S00'], {'caption_style': 'minimal'})
    add('S02', ['T2'], ['S00'], {'rank': 8})
    add('S03', ['T2'], ['S00'], {'rank': 16})
    add('S04', ['T3'], ['S00'], {'modules': 'outer_qkvo'})
    add('S05', ['T3'], ['S04'], {'modules': 'all_qkvo'})
    add('S06', ['T4'], ['S00'], {'learning_rate': .000025})
    add('S07', ['T4'], ['S00'], {'learning_rate': .00005})
    add('S08', ['T4'], ['S00'], {'scheduler': 'warmup_cosine'})
    add('S09', ['T4'], ['S00'], {'lora_dropout': .1})
    add('S10', ['T4'], ['S00'], {'weight_decay': .01})
    add('S11', ['T5'], ['S00'], {'sampling': 'balanced'})
    add('S12', ['T5'], ['S11'], {'sampling': 'balanced', 'curriculum': True})
    add('S13', ['T6'], ['S00'], {'frames': 49})
    add('S14', ['T6'], ['S00'], {'width': 480})
    add('S15', ['T7'], ['S00'], {'conditioning': 'first_frame'})
    add('S16', ['T8'], ['S00'], {'timestep_sampling': 'shifted_logit_normal'})
    add('S17', ['T4'], ['S00'], {'caption_dropout': .1})
    combined = {'rank': 8, 'modules': 'outer_qkvo', 'learning_rate': .00005,
                'scheduler': 'warmup_cosine', 'sampling': 'balanced'}
    add('S18', ['T9'], ['S00', 'S02', 'S04', 'S07', 'S08', 'S11'], combined,
        'Registered five-factor combination hypothesis')
    for ident, key in zip(['S19', 'S20', 'S21', 'S22', 'S23'], combined):
        add(ident, ['T9'], ['S18'], {**combined, key: DEFAULT_RECIPE[key]}, 'Combination without ' + key)
    controls = [{'id': 'B-' + caption + '-' + condition, 'techniques': ['T0'],
                 'caption_style': caption, 'conditioning': condition, 'trainable_parameters': 0}
                for caption in ['minimal', 'structured'] for condition in ['text', 'first_frame']]
    value = {'schema_version': SCHEMA, 'dataset_id': DATASET_ID,
             'required_techniques': list(TECHNIQUES), 'baseline_controls': controls,
             'trials': rows, 'repetitions': [
                 {'id': 'R01', 'of_trial': 'validation-selected', 'training_seed': 43},
                 {'id': 'R02', 'of_trial': 'validation-selected', 'training_seed': 44}],
             'production_evaluation': production_profile(), 'native_qualified': False,
             'selection_rule': 'validation-only; fixed primary endpoint; no best-seed selection',
             'checkpoint_rule': 'registered-validation-checkpoints-only',
             'full_state_resume_qualified': False}
    return {**value, 'digest': spec.digest(value)}


def freeze_run(trial_id, records, dataset_digest, *, steps, validation_ids,
               max_wall_seconds, max_output_bytes, training_seed=None, deterministic=False,
               physical_device=4):
    """Freeze a bounded run with explicit train/validation records, no test data."""
    rows = {row['id']: row for row in matrix()['trials']}
    _require(type(deterministic) is bool, 'CAMPAIGN_DETERMINISTIC_FLAG')
    _require(type(physical_device) is int and physical_device in {0, 4}, 'CAMPAIGN_PHYSICAL_DEVICE')
    _require(trial_id in rows, 'CAMPAIGN_TRIAL')
    value = deepcopy(rows[trial_id]['recipe'])
    if training_seed is not None:
        value['training_seed'] = training_seed
    value = recipe(value)
    _require(type(steps) is int and 1 <= steps <= 2000, 'CAMPAIGN_STEPS')
    _require(type(max_wall_seconds) is int and 60 <= max_wall_seconds <= 7200, 'CAMPAIGN_DEADLINE')
    _require(type(max_output_bytes) is int and 1024**2 <= max_output_bytes <= 256 * 1024**3,
             'CAMPAIGN_STORAGE')
    _require(type(dataset_digest) is str and SHA.fullmatch(dataset_digest), 'CAMPAIGN_DATASET_DIGEST')
    _require(type(records) is list and 2 <= len(records) <= 4096, 'CAMPAIGN_RECORDS')
    ids = set(); groups = {'train': set(), 'validation': set()}
    for row in records:
        _require(type(row) is dict and row.get('dataset_id') == DATASET_ID
                 and row.get('split') in groups and type(row.get('sample_id')) is str
                 and re.fullmatch(r'scn\d{5}-cam\d{2}', row['sample_id'])
                 and type(row.get('group_id')) is str
                 and re.fullmatch(r'scn\d{5}', row['group_id'])
                 and row['sample_id'].startswith(row['group_id'] + '-')
                 and row['sample_id'] not in ids, 'CAMPAIGN_RECORD_SCOPE')
        _require(all(type(row.get('caption_' + kind)) is str and 0 < len(row['caption_' + kind]) <= 4000
                     for kind in ['minimal', 'structured']), 'CAMPAIGN_CAPTION')
        _require(type(row.get('camera')) is dict and type(row['camera'].get('motion_class')) is str,
                 'CAMPAIGN_CAMERA_LABEL')
        windows = row.get('camera_windows')
        _require(type(windows) is dict and all(type(windows.get(str(frames))) is dict
            and type(windows[str(frames)].get('motion_class')) is str
            and type(windows[str(frames)].get('caption')) is str
            and 0 < len(windows[str(frames)]['caption']) <= 4000 for frames in [17, 49]),
            'CAMPAIGN_WINDOW_LABEL')
        ids.add(row['sample_id']); groups[row['split']].add(row['group_id'])
    _require(groups['train'] and groups['validation'] and not groups['train'] & groups['validation'],
             'CAMPAIGN_GROUP_LEAKAGE')
    eligible = {row['sample_id'] for row in records if row['split'] == 'validation'}
    _require(type(validation_ids) is list and validation_ids and len(validation_ids) <= 1024
             and len(set(validation_ids)) == len(validation_ids) and set(validation_ids) <= eligible,
             'CAMPAIGN_VALIDATION_COHORT')
    config = {'schema_version': 'ltx-kubric-run-v1', 'trial_id': trial_id, 'dataset_id': DATASET_ID,
              'matrix_digest': matrix()['digest'], 'dataset_digest': dataset_digest,
              'records_digest': spec.digest(records), 'recipe': value, 'recipe_digest': spec.digest(value),
              'steps': steps, 'validation_ids': validation_ids, 'validation_seeds': [42, 43],
              'max_wall_seconds': max_wall_seconds, 'max_output_bytes': max_output_bytes,
              'base_checkpoint_digest': spec.base.CHECKPOINT_DIGEST,
              'physical_device': physical_device, 'quality_qualified': False, 'native_qualified': False}
    if deterministic:
        config['deterministic_policy'] = deepcopy(DETERMINISTIC_POLICY)
    return {**config, 'config_digest': spec.digest(config)}


def validate_run(config, records):
    _require(type(config) is dict and 'config_digest' in config, 'CAMPAIGN_CONFIG')
    _require(type(config.get('physical_device')) is int and config['physical_device'] in {0, 4},
             'CAMPAIGN_PHYSICAL_DEVICE')
    unsigned = {key: value for key, value in config.items() if key != 'config_digest'}
    _require(config['config_digest'] == spec.digest(unsigned), 'CAMPAIGN_CONFIG_CHANGED')
    expected = freeze_run(config['trial_id'], records, config['dataset_digest'],
        steps=config['steps'], validation_ids=config['validation_ids'],
        max_wall_seconds=config['max_wall_seconds'], max_output_bytes=config['max_output_bytes'],
        training_seed=config['recipe']['training_seed'], deterministic='deterministic_policy' in config,
        physical_device=config['physical_device'])
    _require(config == expected, 'CAMPAIGN_RECIPE_CHANGED')
    return config


def learning_rate(value, update, steps):
    value = recipe(value)
    _require(type(update) is int and type(steps) is int and 0 <= update < steps <= 2000, 'CAMPAIGN_UPDATE')
    if value['scheduler'] == 'constant':
        return value['learning_rate']
    warmup = max(1, round(steps * value['warmup_fraction']))
    if update < warmup:
        factor = (update + 1) / warmup
    else:
        factor = .5 * (1 + math.cos(math.pi * (update - warmup) / max(1, steps - warmup - 1)))
    return value['learning_rate'] * factor


def training_order(records, value, steps):
    value = recipe(value)
    _require(type(steps) is int and 1 <= steps <= 2000, 'CAMPAIGN_STEPS')
    rows = sorted((row for row in records if row['split'] == 'train'), key=lambda row: row['sample_id'])
    _require(rows, 'CAMPAIGN_TRAIN_EMPTY')
    rng = random.Random(value['training_seed']); groups = {}
    for row in rows:
        groups.setdefault(motion_class(row, value), []).append(row['sample_id'])
    # Curriculum stages are based on declared camera-label complexity, never validation scores.
    complexity = {'static': 0, 'fixed': 0, 'locked': 0, 'pan': 1, 'translation': 1,
                  'radial': 1, 'elevate': 1, 'orbit': 2, 'dolly_zoom': 3, 'complex': 4, 'unknown': 4}
    classes = sorted(groups, key=lambda item: (complexity.get(item, 4), item))
    output = []
    while len(output) < steps:
        if value['curriculum']:
            count = max(1, math.ceil(len(classes) * (len(output) + 1) / steps))
            available = classes[:count]
        else:
            available = classes
        if value['sampling'] == 'balanced':
            selected = rng.choice(available); output.append(rng.choice(groups[selected]))
        else:
            population = [ident for item in available for ident in groups[item]]
            # Natural sampling is with replacement, identical across every control of this family.
            output.append(rng.choice(population))
    return output


def target_names(block_count, scope):
    _require(type(block_count) is int and 4 <= block_count <= 128, 'CAMPAIGN_TRANSFORMER_LAYOUT')
    _require(scope in RECIPE_OPTIONS['modules'], 'CAMPAIGN_MODULE_SCOPE')
    blocks = range(block_count) if scope == 'all_qkvo' else sorted({0, 1, block_count - 2, block_count - 1})
    projections = ['to_q', 'to_v'] if scope == 'outer_qv' else ['to_q', 'to_k', 'to_v', 'to_out.0']
    return [f'transformer_blocks.{index}.{attention}.{projection}' for index in blocks
            for attention in ['attn1', 'attn2'] for projection in projections]


def evaluation_parity(baseline, candidate):
    """Check trusted receipt metadata parity; this does not authenticate receipts."""
    fields = production_profile()['match_fields']
    missing = [key for key in fields if key not in baseline or key not in candidate]
    mismatched = [key for key in fields if key in baseline and key in candidate and baseline[key] != candidate[key]]
    production = all(row.get('pipeline') == production_profile()['pipeline']
                     and row.get('output') == 'MP4-h264-aac'
                     and row.get('num_inference_steps') == 30
                     and row.get('frame_rate') == 24
                     and row.get('precision') == 'bfloat16'
                     and row.get('components_digest') == production_profile()['components_digest']
                     and row.get('base_checkpoint_digest') == spec.base.CHECKPOINT_DIGEST
                     and row.get('base_revision') == spec.base.UPSTREAM_REVISION
                     and row.get('native_source_revision') == spec.base.NATIVE_SOURCE_REVISION
                     and all(type(row.get(key)) is int and 0 < row[key] <= 4096
                             for key in ['width', 'height', 'num_frames'])
                     and row['width'] % 32 == row['height'] % 32 == 0
                     and (row['num_frames'] - 1) % 8 == 0
                     and type(row.get('generation_seed')) is int and 0 <= row['generation_seed'] <= 2147483647
                     and row.get('browser_verified') is True for row in [baseline, candidate])
    return {'matched': not missing and not mismatched and production,
            'missing_fields': missing, 'mismatched_fields': mismatched,
            'production_browser_path': production}
