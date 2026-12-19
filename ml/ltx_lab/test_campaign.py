"""Grouped-data, bounded-recipe, non-leaking and actual optimizer fixtures."""
from collections import Counter
from copy import deepcopy
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from . import campaign, campaign_engine, spec


def record(scene=0, camera=0, *, split='train', motion='static'):
    return {'dataset_id': campaign.DATASET_ID, 'sample_id': f'scn{scene:05d}-cam{camera:02d}',
        'group_id': f'scn{scene:05d}', 'split': split, 'video': 'raw/video.mp4',
        'caption_minimal': 'A synthetic scene.', 'caption_structured': 'A synthetic scene. Full motion.',
        'camera': {'motion_class': motion},
        'camera_windows': {str(frames): {'motion_class': motion, 'caption': f'Camera motion over {frames} frames.'}
                           for frames in [17, 49, 60]},
        'provenance': {'video_sha256': 'a' * 64}}


@pytest.fixture
def records():
    return [record(), record(1, split='validation')]


def freeze(records, **changes):
    values = {'steps': 4, 'validation_ids': [records[-1]['sample_id']],
              'max_wall_seconds': 300, 'max_output_bytes': 1024**3, **changes}
    return campaign.freeze_run('S00', records, 'd' * 64, **values)


def test_matrix_has_finite_unique_recipes_and_controls_cover_every_technique():
    value = campaign.matrix()
    assert len(value['trials']) == len({row['recipe_digest'] for row in value['trials']}) == 24
    assert len(value['baseline_controls']) == 4 and len(value['repetitions']) == 2
    assert {technique for row in value['trials'] + value['baseline_controls'] for technique in row['techniques']} == set(campaign.TECHNIQUES)
    assert value['digest'] == spec.digest({key: item for key, item in value.items() if key != 'digest'})
    assert all(row['recipe'] == campaign.recipe(row['recipe']) for row in value['trials'])
    assert not value['native_qualified'] and not value['full_state_resume_qualified']


def test_module_depth_and_combination_have_executed_comparison_designs():
    rows = {row['id']: row for row in campaign.matrix()['trials']}
    assert rows['S05']['control_ids'] == ['S04']
    assert rows['S12']['control_ids'] == ['S11']
    for ident in ['S19', 'S20', 'S21', 'S22', 'S23']:
        different = [key for key in rows[ident]['recipe'] if rows[ident]['recipe'][key] != rows['S18']['recipe'][key]]
        assert len(different) == 1


@pytest.mark.parametrize('patch', [{'rank': True}, {'rank': 32}, {'learning_rate': float('nan')},
    {'learning_rate': 0}, {'width': 1080}, {'frames': 60}, {'training_seed': True},
    {'conditioning': 'arbitrary-image'}, {'full_finetuning': True}, {'lora_dropout': -.1}])
def test_recipe_does_not_widen_or_accept_boolean_numbers(patch):
    with pytest.raises(ValueError):
        campaign.recipe(patch)


def test_freeze_and_revalidation_bind_every_record_and_config(records):
    value = freeze(records)
    assert campaign.validate_run(value, records) == value
    assert not value['native_qualified'] and not value['quality_qualified']
    changed = deepcopy(records); changed[0]['caption_minimal'] += 'changed'
    with pytest.raises(ValueError):
        campaign.validate_run(value, changed)
    changed = deepcopy(value); changed['recipe']['rank'] = 8
    changed['recipe_digest'] = spec.digest(changed['recipe'])
    changed['config_digest'] = spec.digest({k: v for k, v in changed.items() if k != 'config_digest'})
    with pytest.raises(ValueError):
        campaign.validate_run(changed, records)


def test_physical_device_default_preserves_frozen_gpu4_bytes(records):
    expected = [(False, 'bbd298f82f852c257728af94e14334567186e040850cd3bd6c57eeb631ba8f84',
                 '34b78d0a076de09104feaa42c50b310278787a30f9b208939b697fa194c29a38'),
                (True, '98da76cf4564a5efc0e44f03ce539a5df937f3e7286b5eecc4bd024a84b728be',
                 '930cc8c0ae23475c6625f7bb8b800898582e585a1969d27d8b71ff00f33a5c47')]
    for strict, config_digest, serialized_digest in expected:
        default = freeze(records, deterministic=strict)
        explicit = freeze(records, deterministic=strict, physical_device=4)
        assert spec.packed(default) == spec.packed(explicit)
        assert default['config_digest'] == config_digest and spec.digest(default) == serialized_digest


def test_gpu0_config_is_freshly_bound_without_changing_recipe(records):
    original = freeze(records, deterministic=True)
    moved = freeze(records, deterministic=True, physical_device=0)
    assert campaign.validate_run(moved, records) == moved
    assert {key for key in original if original[key] != moved[key]} == {'physical_device', 'config_digest'}
    assert moved['physical_device'] == 0 and not moved['native_qualified']


@pytest.mark.parametrize('device', [True, False, 0., 4., 1, 2, -1, '0', None])
def test_physical_device_is_a_closed_integer_choice_even_after_rehash(records, device):
    with pytest.raises(ValueError, match='CAMPAIGN_PHYSICAL_DEVICE'):
        freeze(records, physical_device=device)
    changed = freeze(records); changed['physical_device'] = device
    changed['config_digest'] = spec.digest({key: value for key, value in changed.items() if key != 'config_digest'})
    with pytest.raises(ValueError, match='CAMPAIGN_PHYSICAL_DEVICE'):
        campaign.validate_run(changed, records)


@pytest.mark.parametrize('configured,passed', [(0, 4), (4, 0), (0, False), (4, 4.), (4, True)])
def test_engine_rejects_wrong_host_device_before_torch_import(tmp_path, records, monkeypatch, configured, passed):
    monkeypatch.setitem(sys.modules, 'torch', None)
    with pytest.raises(ValueError, match='CAMPAIGN_PHYSICAL_DEVICE'):
        campaign_engine.run(tmp_path, tmp_path / 'output', freeze(records, physical_device=configured),
            dataset_root=tmp_path, records=records, physical_uuid='GPU-synthetic', physical_device=passed)
    assert not (tmp_path / 'output').exists()


def _fake_cuda_namespace(monkeypatch, uuid, **changes):
    # This exercises the production admission path without loading Torch/LTX,
    # opening media or creating a real CUDA context.
    options = dict(is_available=lambda: True, device_count=lambda: 1,
        get_device_capability=lambda index: (8, 0), get_device_name=lambda index: 'NVIDIA A100 80GB',
        get_device_properties=lambda index: SimpleNamespace(uuid=uuid))
    options.update(changes); cuda = SimpleNamespace(**options)
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(cuda=cuda))
    monkeypatch.setitem(sys.modules, 'safetensors', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'safetensors.torch', SimpleNamespace(load_file=None, save_file=None))
    monkeypatch.setitem(sys.modules, 'ltx_trainer', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'ltx_trainer.model_loader', SimpleNamespace(load_transformer=None, read_video_scale_factors=None))


@pytest.mark.parametrize('device', [0, 4])
def test_engine_binds_selected_host_device_to_actual_visible_uuid_before_cache(tmp_path, records, monkeypatch, device):
    uuid = 'GPU-' + ('a' if device == 0 else 'b') * 8 + '-1111-2222-3333-444444444444'
    _fake_cuda_namespace(monkeypatch, uuid)
    def forbidden(*_args, **_kwargs):
        pytest.fail('Cancelled admission must not load cache/model/media')
    monkeypatch.setattr(campaign_engine, '_cache', forbidden)
    with pytest.raises(InterruptedError):
        campaign_engine.run(tmp_path, tmp_path / 'output', freeze(records, physical_device=device),
            dataset_root=tmp_path, records=records, physical_uuid=uuid, physical_device=device,
            cancelled=lambda: True)
    assert (tmp_path / 'output').is_dir()


@pytest.mark.parametrize('device', [0, 4])
def test_engine_rejects_visible_uuid_from_another_physical_gpu(tmp_path, records, monkeypatch, device):
    _fake_cuda_namespace(monkeypatch, 'GPU-aaaaaaaa-1111-2222-3333-444444444444')
    with pytest.raises(ValueError, match='CAMPAIGN_GPU_UUID'):
        campaign_engine.run(tmp_path, tmp_path / 'output', freeze(records, physical_device=device),
            dataset_root=tmp_path, records=records,
            physical_uuid='GPU-bbbbbbbb-1111-2222-3333-444444444444', physical_device=device)
    assert not (tmp_path / 'output').exists()


@pytest.mark.parametrize('field,value', [('is_available', False), ('device_count', 2),
    ('get_device_capability', (9, 0)), ('get_device_name', 'RTX')])
def test_gpu0_still_requires_exactly_one_visible_a100(tmp_path, records, monkeypatch, field, value):
    uuid = 'GPU-aaaaaaaa-1111-2222-3333-444444444444'
    _fake_cuda_namespace(monkeypatch, uuid, **{field: lambda *_: value})
    with pytest.raises(ValueError, match='CAMPAIGN_GPU_NAMESPACE'):
        campaign_engine.run(tmp_path, tmp_path / 'output', freeze(records, physical_device=0),
            dataset_root=tmp_path, records=records, physical_uuid=uuid, physical_device=0)
    assert not (tmp_path / 'output').exists()


def test_legacy_engine_call_without_device_remains_gpu4(tmp_path, records, monkeypatch):
    uuid = 'GPU-bbbbbbbb-1111-2222-3333-444444444444'
    _fake_cuda_namespace(monkeypatch, uuid)
    with pytest.raises(InterruptedError):
        campaign_engine.run(tmp_path, tmp_path / 'output', freeze(records), dataset_root=tmp_path,
            records=records, physical_uuid=uuid, cancelled=lambda: True)
    with pytest.raises(ValueError, match='CAMPAIGN_PHYSICAL_DEVICE'):
        campaign_engine.run(tmp_path, tmp_path / 'wrong', freeze(records, physical_device=0),
            dataset_root=tmp_path, records=records, physical_uuid=uuid)


@pytest.mark.parametrize('kind', ['test', 'same-scene', 'duplicate-id', 'wrong-dataset', 'missing-window'])
def test_no_test_ingestion_or_sibling_view_leakage(records, kind):
    if kind == 'test': records.append(record(2, split='test'))
    if kind == 'same-scene': records[-1] = record(0, 1, split='validation')
    if kind == 'duplicate-id': records.append(deepcopy(records[0]))
    if kind == 'wrong-dataset': records[0]['dataset_id'] = 'multiface'
    if kind == 'missing-window': del records[0]['camera_windows']['17']
    with pytest.raises(ValueError):
        freeze(records)


@pytest.mark.parametrize('patch', [{'steps': True}, {'steps': 0}, {'steps': 2001},
    {'max_wall_seconds': 7201}, {'max_output_bytes': 257 * 1024**3}, {'validation_ids': []}])
def test_budgets_and_required_validation_are_not_optional(records, patch):
    with pytest.raises(ValueError):
        freeze(records, **patch)


def test_captions_use_exact_window_not_whole_clip(records):
    row = records[0]
    assert campaign.caption_text(row, campaign.recipe()) == 'A synthetic scene. Camera motion over 17 frames.'
    assert '49 frames' in campaign.caption_text(row, campaign.recipe({'frames': 49}))
    assert campaign.caption_text(row, campaign.recipe({'caption_style': 'minimal'})) == 'A synthetic scene.'


def test_balancing_and_curriculum_are_deterministic_and_do_not_sample_validation():
    rows = [record(0, camera) for camera in range(16)] + [record(1, motion='orbit'), record(2, split='validation')]
    balanced = campaign.training_order(rows, campaign.recipe({'sampling': 'balanced'}), 1000)
    assert balanced == campaign.training_order(rows, campaign.recipe({'sampling': 'balanced'}), 1000)
    frequencies = Counter('orbit' if ident.startswith('scn00001') else 'static' for ident in balanced)
    assert 400 < frequencies['orbit'] < 600
    natural = campaign.training_order(rows, campaign.recipe(), 1000)
    assert sum(ident.startswith('scn00001') for ident in natural) < 120
    easy = campaign.training_order(rows, campaign.recipe({'sampling': 'balanced', 'curriculum': True}), 100)
    assert all(ident.startswith('scn00000') for ident in easy[:50])
    assert not any(ident.startswith('scn00002') for ident in balanced + natural + easy)


def test_learning_rate_schedule_has_warmup_decay_and_fixed_controls():
    value = campaign.recipe({'scheduler': 'warmup_cosine'})
    rates = [campaign.learning_rate(value, step, 100) for step in range(100)]
    assert rates[0] < rates[9] == rates[10] and rates[-1] == 0
    assert all(rate == .0001 for rate in [campaign.learning_rate(campaign.recipe(), step, 100) for step in range(100)])


def test_target_scope_never_includes_audio_or_unbounded_module_names():
    assert len(campaign.target_names(48, 'outer_qv')) == 16
    assert len(campaign.target_names(48, 'outer_qkvo')) == 32
    assert len(campaign.target_names(48, 'all_qkvo')) == 384
    assert all('audio' not in name for name in campaign.target_names(48, 'all_qkvo'))
    with pytest.raises(ValueError): campaign.target_names(1, 'outer_qv')


def test_video_source_rejects_symlinks_escape_and_changed_bytes(tmp_path):
    path = tmp_path / 'raw'; path.mkdir(); video = path / 'video.mp4'; video.write_bytes(b'video')
    row = record(); row['provenance']['video_sha256'] = hashlib.sha256(b'video').hexdigest()
    assert campaign_engine.source_video(tmp_path, row) == video
    video.write_bytes(b'changed')
    with pytest.raises(ValueError): campaign_engine.source_video(tmp_path, row)
    link = tmp_path / 'link'; link.symlink_to(path, target_is_directory=True); row['video'] = 'link/video.mp4'
    with pytest.raises(ValueError): campaign_engine.source_video(tmp_path, row)
    row['video'] = '../video.mp4'
    with pytest.raises(ValueError): campaign_engine.source_video(tmp_path, row)


def test_raw_frame_decoder_does_not_duplicate_container_timing(tmp_path):
    np = pytest.importorskip('numpy')
    path = tmp_path / 'ten-hz.mp4'
    result = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
        '-i', 'testsrc2=size=576x384:rate=10', '-frames:v', '60', '-c:v', 'libx264', '-threads', '2', str(path)],
        capture_output=True, check=False, timeout=30)
    assert result.returncode == 0
    value = campaign.recipe()
    frames = campaign_engine.decode_clip(path, value)
    assert frames.shape == (17, 320, 320, 3)
    assert all(not np.array_equal(frames[i], frames[i + 1]) for i in range(16))


def test_production_parity_rejects_engineering_previews_and_reference_mismatch():
    profile = campaign.production_profile()
    row = {field: 'same' for field in profile['match_fields']}
    row.update(pipeline=profile['pipeline'], output='MP4-h264-aac', num_inference_steps=30,
               precision='bfloat16', browser_verified=True, width=768, height=512,
               num_frames=49, frame_rate=24, generation_seed=42,
               components_digest=profile['components_digest'], base_checkpoint_digest=spec.base.CHECKPOINT_DIGEST,
               base_revision=spec.base.UPSTREAM_REVISION, native_source_revision=spec.base.NATIVE_SOURCE_REVISION)
    assert campaign.evaluation_parity(row, deepcopy(row))['matched']
    preview = {**row, 'pipeline': '8-step-Euler'}
    assert not campaign.evaluation_parity(row, preview)['matched']
    changed = {**row, 'reference_digest': 'other'}
    assert campaign.evaluation_parity(row, changed)['mismatched_fields'] == ['reference_digest']


def _tiny_backbone(torch):
    class Attention(torch.nn.Module):
        def __init__(self):
            super().__init__(); self.to_q = torch.nn.Linear(4, 4); self.to_k = torch.nn.Linear(4, 4)
            self.to_v = torch.nn.Linear(4, 4); self.to_out = torch.nn.Sequential(torch.nn.Linear(4, 4))
        def forward(self, value):
            return self.to_out(self.to_q(value) + self.to_k(value) + self.to_v(value))
    class Block(torch.nn.Module):
        def __init__(self):
            super().__init__(); self.attn1 = Attention(); self.attn2 = Attention()
        def forward(self, value): return self.attn2(self.attn1(value))
    class Backbone(torch.nn.Module):
        def __init__(self): super().__init__(); self.transformer_blocks = torch.nn.ModuleList([Block() for _ in range(4)])
        def forward(self, value):
            for block in self.transformer_blocks: value = block(value)
            return value
    return Backbone()


@pytest.mark.parametrize('scope', ['outer_qv', 'outer_qkvo', 'all_qkvo'])
def test_real_lora_updates_with_frozen_base_and_inert_zero_initialization(scope):
    torch = pytest.importorskip('torch')
    torch.manual_seed(7); model = _tiny_backbone(torch)
    base = {name: tensor.detach().clone() for name, tensor in model.named_parameters()}
    inputs = torch.randn(3, 4); original = model(inputs).detach().clone()
    modules = campaign_engine.attach_lora(model, campaign.recipe({'modules': scope}))
    assert torch.equal(original, model(inputs))
    from .engine import adapter_tensors
    params = adapter_tensors(modules)
    optimizer = torch.optim.AdamW(list(params.values()), lr=.01)
    optimizer.zero_grad(); loss = model(inputs).square().mean(); loss.backward(); optimizer.step()
    assert not torch.equal(original, model(inputs))
    for name, tensor in base.items():
        parent, leaf = name.rsplit('.', 1); module = model.get_submodule(parent)
        assert torch.equal(getattr(module, 'base', module).get_parameter(leaf), tensor)
    assert sum(tensor.numel() for tensor in params.values()) > 0


def test_full_checkpoint_resume_matches_uninterrupted_cpu_optimizer(tmp_path, records):
    torch = pytest.importorskip('torch'); pytest.importorskip('safetensors')
    from .engine import adapter_tensors
    config = campaign.freeze_run('S09', records, 'd' * 64, steps=4,
        validation_ids=[records[-1]['sample_id']], max_wall_seconds=300, max_output_bytes=1024**3)
    def build():
        torch.manual_seed(19); model = _tiny_backbone(torch)
        modules = campaign_engine.attach_lora(model, config['recipe'])
        optimizer = torch.optim.AdamW(list(adapter_tensors(modules).values()), lr=.001)
        return model, modules, optimizer
    model, modules, optimizer = build(); losses = []; norms = []
    inputs = torch.ones(2, 4)
    def step(model, optimizer):
        optimizer.zero_grad(); loss = model(inputs).square().mean(); loss.backward()
        norm = float(torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad], 1.))
        optimizer.step(); return float(loss.detach()), norm
    first = step(model, optimizer); losses.append(first[0]); norms.append(first[1])
    saved = campaign_engine.save_checkpoint(tmp_path / 'checkpoints', config, modules, optimizer,
        step=1, losses=losses, grad_norms=norms, sample_order_digest='f' * 64)
    second = step(model, optimizer); expected = {name: tensor.detach().clone() for name, tensor in adapter_tensors(modules).items()}
    restored, other_modules, other_optimizer = build()
    state = campaign_engine.restore_checkpoint(tmp_path / 'checkpoints' / saved['path'], config,
        other_modules, other_optimizer, sample_order_digest='f' * 64)
    assert state['step'] == 1
    repeated = step(restored, other_optimizer)
    assert second == repeated
    assert all(torch.equal(expected[name], tensor) for name, tensor in adapter_tensors(other_modules).items())
    # Corruption and changed recipes must fail, never silently become weights-only restarts.
    checkpoint = tmp_path / 'checkpoints' / saved['path']; (checkpoint / 'state.pt').write_bytes(b'corrupt')
    with pytest.raises(ValueError): campaign_engine.checkpoint_manifest(checkpoint, config, 'f' * 64)


def test_upstream_timestep_methods_are_deterministic_finite_and_distinct():
    pytest.importorskip('torch')
    uniform = [campaign_engine.sample_sigma(campaign.recipe(), step, 600, device='cpu') for step in range(32)]
    shifted = [campaign_engine.sample_sigma(campaign.recipe({'timestep_sampling': 'shifted_logit_normal'}), step, 600, device='cpu') for step in range(32)]
    assert uniform != shifted
    assert uniform == [campaign_engine.sample_sigma(campaign.recipe(), step, 600, device='cpu') for step in range(32)]
    assert all(0 <= value <= 1 for value in uniform + shifted)


def test_deterministic_opt_in_preserves_legacy_config_and_matrix(records):
    ordinary = freeze(records)
    explicit_default = freeze(records, deterministic=False)
    strict = freeze(records, deterministic=True)
    assert ordinary == explicit_default and 'deterministic_policy' not in ordinary
    assert ordinary['matrix_digest'] == '20214b5a6a67406d89ae6dd12e6544e22f77bec6d7791c42d9f1c46b502092c7'
    assert strict['deterministic_policy'] == campaign.DETERMINISTIC_POLICY
    assert strict['config_digest'] != ordinary['config_digest']
    assert strict['recipe_digest'] == ordinary['recipe_digest']
    assert campaign.validate_run(strict, records) == strict
    assert campaign.validate_run(ordinary, records) == ordinary


@pytest.mark.parametrize('flag', [1, 0, 'true', None, {}, []])
def test_deterministic_flag_requires_explicit_boolean(records, flag):
    with pytest.raises(ValueError, match='CAMPAIGN_DETERMINISTIC_FLAG'):
        freeze(records, deterministic=flag)


@pytest.mark.parametrize('key,value', [('warn_only', True), ('masked_attention', 'automatic'),
    ('deterministic_algorithms', 1), ('cublas_workspace_config', ':16:8'), ('optimizer_foreach', True)])
def test_deterministic_policy_cannot_be_relaxed_even_with_rehashed_config(records, key, value):
    changed = freeze(records, deterministic=True)
    changed['deterministic_policy'][key] = value
    changed['config_digest'] = spec.digest({k: v for k, v in changed.items() if k != 'config_digest'})
    with pytest.raises(ValueError):
        campaign.validate_run(changed, records)


@contextmanager
def _preserve_torch_policies(torch):
    """Tests must not leak strict global flags into unrelated tensor suites."""
    algorithms = torch.are_deterministic_algorithms_enabled()
    warn_only = torch.is_deterministic_algorithms_warn_only_enabled()
    cudnn = {key: getattr(torch.backends.cudnn, key) for key in ['deterministic', 'benchmark', 'allow_tf32']}
    matmul = {key: getattr(torch.backends.cuda.matmul, key) for key in [
        'allow_tf32', 'allow_fp16_reduced_precision_reduction', 'allow_bf16_reduced_precision_reduction']}
    precision = torch.get_float32_matmul_precision()
    sdp = {key: getattr(torch.backends.cuda, key + '_sdp_enabled')() for key in ['flash', 'mem_efficient', 'cudnn', 'math']}
    try:
        yield
    finally:
        torch.use_deterministic_algorithms(algorithms, warn_only=warn_only)
        for key, value in cudnn.items(): setattr(torch.backends.cudnn, key, value)
        torch.set_float32_matmul_precision(precision)
        for key, value in matmul.items(): setattr(torch.backends.cuda.matmul, key, value)
        for key, value in sdp.items(): getattr(torch.backends.cuda, 'enable_' + key + '_sdp')(value)


def test_strict_torch_policy_is_observed_and_requires_preconfigured_cublas(monkeypatch):
    torch = pytest.importorskip('torch')
    monkeypatch.delenv('CUBLAS_WORKSPACE_CONFIG', raising=False)
    with pytest.raises(ValueError, match='CAMPAIGN_CUBLAS_ENVIRONMENT'):
        campaign_engine.configure_determinism(deepcopy(campaign.DETERMINISTIC_POLICY))
    monkeypatch.setenv('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
    with _preserve_torch_policies(torch):
        observed = campaign_engine.configure_determinism(deepcopy(campaign.DETERMINISTIC_POLICY))
        assert observed['deterministic_algorithms'] is True and observed['warn_only'] is False
        assert observed['math_sdp'] is True and observed['flash_sdp'] is False
        assert observed['cudnn_sdp'] is False and observed['memory_efficient_sdp'] is False
        assert torch.get_float32_matmul_precision() == 'highest'


def test_actual_upstream_module_op_pins_both_attention_paths_on_cpu(monkeypatch):
    torch = pytest.importorskip('torch')
    pytest.importorskip('ltx_core')
    from ltx_core.model.transformer.attention import Attention
    monkeypatch.setenv('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
    with _preserve_torch_policies(torch):
        campaign_engine.configure_determinism(deepcopy(campaign.DETERMINISTIC_POLICY))
        model = torch.nn.ModuleList([Attention(query_dim=8, heads=2, dim_head=4) for _ in range(2)])
        receipt = campaign_engine.pin_deterministic_attention(model)
        assert receipt == {'module_count': 2, 'unmasked_labels': ['SDPA[MATH]'],
            'masked_labels': ['SDPA[MATH]'], 'upstream_operation': 'set_attention_backend'}
        for module in model:
            for mask in [None, torch.ones(1, 3, 3, dtype=torch.bool)]:
                inputs = torch.randn(1, 3, 8, requires_grad=True)
                output = module(inputs, mask=mask)
                assert output.shape == inputs.shape
                output.square().mean().backward()
                assert bool(torch.isfinite(inputs.grad).all())
        assert not torch.cuda.is_initialized()


def test_deterministic_backend_pinning_fails_for_unknown_architecture():
    torch = pytest.importorskip('torch')
    pytest.importorskip('ltx_core')
    with pytest.raises(ValueError, match='CAMPAIGN_ATTENTION_LAYOUT'):
        campaign_engine.pin_deterministic_attention(torch.nn.Linear(4, 4))


def test_final_full_checkpoint_is_hashed_but_cannot_resume_at_completed_target(tmp_path, records):
    torch = pytest.importorskip('torch'); pytest.importorskip('safetensors')
    from .engine import adapter_tensors
    config = freeze(records, deterministic=True)
    torch.manual_seed(19); model = _tiny_backbone(torch)
    modules = campaign_engine.attach_lora(model, config['recipe'])
    optimizer = torch.optim.AdamW(list(adapter_tensors(modules).values()), lr=.001, foreach=False, fused=False)
    losses = []; norms = []
    for _ in range(config['steps']):
        optimizer.zero_grad(); loss = model(torch.ones(2, 4)).square().mean(); loss.backward()
        norms.append(float(torch.nn.utils.clip_grad_norm_(list(adapter_tensors(modules).values()), 1.)))
        optimizer.step(); losses.append(float(loss.detach()))
    identity = campaign_engine.save_checkpoint(tmp_path / 'checkpoints', config, modules, optimizer,
        step=config['steps'], losses=losses, grad_norms=norms, sample_order_digest='f' * 64)
    directory = tmp_path / 'checkpoints' / identity['path']
    assert identity['step'] == config['steps']
    assert spec.file_sha(directory / 'manifest.json') == identity['manifest_sha256']
    for name, row in identity['files'].items():
        assert spec.file_sha(directory / name) == row['sha256']
        assert (directory / name).stat().st_size == row['size_bytes']
    state = torch.load(directory / 'state.pt', map_location='cpu', weights_only=True)
    assert state['step'] == config['steps'] and state['losses'] == losses and state['grad_norms'] == norms
    assert state['optimizer']['state'] and torch.equal(state['cpu_rng'], torch.get_rng_state())
    # A completed state is evidence, never a request to repeat or restart training.
    with pytest.raises(ValueError, match='CAMPAIGN_CHECKPOINT_BINDING'):
        campaign_engine.restore_checkpoint(directory, config, modules, optimizer, sample_order_digest='f' * 64)
