"""Real, offline pair pipeline: authenticated CPU preload then fenced CUDA load.

The legacy adapter is unchanged. Its explicit pipeline injection receives the
actual reviewed Diffusers CPU pipeline, never a proxy, stub or monkeypatch.
"""
from __future__ import annotations
import hashlib
import importlib.metadata
import json
import time
from pathlib import Path

from .adapter import NativeImageGenerator
from .pair_custody import DeviceCustody
from . import pair_reference as pair
from .registry import MODELS
from .validation import ImageError


def authenticated_snapshot(model_path):
    path = Path(model_path)
    pair.require(path.is_absolute() and path.resolve() == path and path.is_dir() and not path.is_symlink(),
                 'MODEL_PIN_MISMATCH', 'The exact local pair snapshot is required.')
    manifest = path / 'tulshe-snapshot.json'
    pair.require(manifest.is_file() and not manifest.is_symlink() and 0 < manifest.stat().st_size <= 2 * 1024**2,
                 'MODEL_PIN_MISMATCH', 'The approved local snapshot manifest is unavailable.')
    value = pair.strict_json(manifest.read_bytes()); model = MODELS[pair.BASE_CAPABILITY]
    pair.require(type(value) is dict and value.get('model_id') == model['model_id']
                 and value.get('upstream_revision') == model['revision'] and value.get('gated') is False
                 and type(value.get('files')) is list and 1 <= len(value['files']) <= 256,
                 'MODEL_PIN_MISMATCH', 'The exact public pair checkpoint is required.')
    calculated = hashlib.sha256(json.dumps(value['files'], sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    pair.require(calculated == value.get('checkpoint_digest') == model['checkpoint_digest'],
                 'CHECKPOINT_CORRUPT', 'The approved checkpoint manifest changed.')
    seen = set()
    for row in value['files']:
        pair.require(type(row) is dict and type(row.get('file')) is str and row['file'] not in seen,
                     'CHECKPOINT_CORRUPT', 'The checkpoint inventory is ambiguous.')
        seen.add(row['file']); item = path / row['file']
        pair.require(item.resolve() == item and item.is_relative_to(path) and item.is_file() and not item.is_symlink(),
                     'CHECKPOINT_CORRUPT', 'The checkpoint path changed.')
        with item.open('rb') as incoming:
            actual = hashlib.file_digest(incoming, 'sha256').hexdigest()
        pair.require(actual == row.get('sha256'), 'CHECKPOINT_CORRUPT', 'The checkpoint file changed.')
    return path, value


def tensor_placement(pipeline, torch_module, expected):
    """Check every named parameter/buffer in every actual Torch component.

    A CUDA context can exist while all model tensors are on CPU. Placement is
    established by the actual tensors, never the process initialization flag or
    the pipeline's first-component device property alone.
    """
    pair.require(expected in {'cpu', 'cuda:0'}, 'PAIR_TENSOR_DEVICE', 'Use the exact CPU or logical CUDA-0 placement.')
    components = pipeline.components
    pair.require(type(components) is dict and 0 < len(components) <= 32,
                 'PAIR_TENSOR_INVENTORY', 'The real pipeline component inventory is unavailable.')
    modules = parameters = buffers = 0
    for name, module in components.items():
        pair.require(type(name) is str and 0 < len(name) <= 160,
                     'PAIR_TENSOR_INVENTORY', 'The real pipeline component identity changed.')
        if not isinstance(module, torch_module.nn.Module):
            continue
        modules += 1
        for kind, values in (
            ('parameter', module.named_parameters(recurse=True, remove_duplicate=False)),
            ('buffer', module.named_buffers(recurse=True, remove_duplicate=False)),
        ):
            for label, tensor in values:
                pair.require(type(label) is str and len(label) <= 1024
                             and isinstance(tensor, torch_module.Tensor) and parameters + buffers < 65536,
                             'PAIR_TENSOR_INVENTORY', 'The actual model tensor inventory changed.')
                actual = tensor.device
                pair.require((expected == 'cpu' and actual.type == 'cpu')
                             or (expected == 'cuda:0' and actual.type == 'cuda' and actual.index == 0),
                             'PAIR_TENSOR_DEVICE', 'A model parameter or buffer is on an unsupported device.')
                if kind == 'parameter':
                    parameters += 1
                else:
                    buffers += 1
    pair.require(modules > 0 and parameters + buffers > 0,
                 'PAIR_TENSOR_INVENTORY', 'A positive real model tensor inventory is required.')
    return {'device': expected, 'module_components': modules, 'parameter_tensors': parameters, 'buffer_tensors': buffers}


def load_pair_generator(model_path, *, runtime_image_digest, custody, device='cuda:0'):
    started = time.monotonic()
    pair.require(isinstance(custody, DeviceCustody) and device == 'cuda:0' and custody.ready(),
                 'GPU_DEVICE_FENCED', 'The exact physical pair worker is unavailable.')
    # Importing Torch or a genuine CPU-only preload is not a CUDA custody receipt.
    # The reviewed pipeline is explicitly placed on CPU; the only CUDA transfer
    # below is guarded by the durable pair custody boundary.
    path, snapshot = authenticated_snapshot(model_path)
    # Even an unexpected CUDA action in imports/preload has an existing durable
    # fence. Successful preload exits via real synchronization before the legacy
    # adapter's own device_fenced check is allowed to inspect that CPU pipeline.
    with custody.serial(cancelled=lambda: False, synchronize=lambda: torch.cuda.synchronize(device),
                        phase='model-preload', attempt_id='pair-model-preload'):
        import torch
        import diffusers
        torch.set_num_threads(1)
        torch.set_num_interop_threads(1)
        pair.require(importlib.metadata.version('diffusers') == '0.37.0',
                     'RUNTIME_PIN_MISMATCH', 'The pair recipe requires the reviewed Diffusers version.')
        pair.verify_pipeline(diffusers.Flux2KleinPipeline)
        with torch.device('cpu'):
            pipeline = diffusers.Flux2KleinPipeline.from_pretrained(path, torch_dtype=torch.bfloat16,
                                                                  local_files_only=True, use_safetensors=True,
                                                                  device_map=None)
        pair.verify_pipeline(pipeline)
        pair.require(str(pipeline.device) == 'cpu', 'PAIR_PRELOAD_DEVICE', 'The real pair pipeline must preload onto CPU.')
        cpu_inventory = tensor_placement(pipeline, torch, 'cpu')
    generator = NativeImageGenerator(path, capability_id=pair.BASE_CAPABILITY,
                                     runtime_image_digest=runtime_image_digest, device=device,
                                     pipeline=pipeline, torch_module=torch)
    pair.require(generator.snapshot == snapshot and generator.reference_edit_supported is True,
                 'MODEL_PIN_MISMATCH', 'The actual CPU pipeline does not match the approved pair profile.')
    generator.pair_custody = custody
    with custody.serial(cancelled=lambda: False,
                        synchronize=lambda: torch.cuda.synchronize(device),
                        phase='model-load', attempt_id='pair-model-load'):
        pipeline.to(device)
        pair.require(str(pipeline.device) == device, 'PAIR_LOAD_DEVICE',
                     'The approved CPU pipeline did not transfer to the exact CUDA device.')
        cuda_inventory = tensor_placement(pipeline, torch, device)
        pipeline.set_progress_bar_config(disable=True)
    pair.require(custody.ready(), 'GPU_DEVICE_FENCED', 'The physical pair load did not confirm its CUDA drain.')
    generator.pair_tensor_placement = {'preload': cpu_inventory, 'cuda': cuda_inventory}
    generator.load_seconds = time.monotonic() - started
    return generator
