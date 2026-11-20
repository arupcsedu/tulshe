"""Execute captured input/shape arithmetic only; no Torch, model or CUDA import.

Annotations/decorators are removed from the captured functions. Tensor creation
is replaced by a shape recorder, so these checks never imply model execution.
"""
import ast
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
capture = json.loads((HERE / 'installed-source.json').read_text())
sources = {item['file']: item for item in capture['files']}


def function(file, name, *, owner=None, **environment):
    tree = ast.parse(sources[file]['text'])
    body = tree.body
    if owner:
        body = next(n.body for n in body if isinstance(n, ast.ClassDef) and n.name == owner)
    original = next(n for n in body if isinstance(n, ast.FunctionDef) and n.name == name)
    node = deepcopy(original); node.decorator_list = []; node.returns = None
    for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
        arg.annotation = None
    env = {'math': math, **environment}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[])), file, 'exec'), env)
    return env[name]


base = 'pipelines/kandinsky6/pipeline_kandinsky6_ti2va.py'
sr = 'pipelines/kandinsky6/pipeline_kandinsky6_sr.py'
check = function(base, 'check_inputs', owner='Kandinsky6TI2VAPipeline')
prepare = function(base, 'prepare_latents', owner='Kandinsky6TI2VAPipeline',
                   randn_tensor=lambda shape, **_kw: list(shape))
self = SimpleNamespace(vae_scale_factor_spatial=8, vae_scale_factor_temporal=4,
                       transformer_patch_size=(1, 2, 2), audio_vae=object(), vocoder=object())
results = []
for name, width, height, frames, accepted in [
    ('documented-sd', 864, 480, 121, True),
    ('native720-shape-only', 1280, 720, 121, True),
    ('exact1080-rejected', 1920, 1080, 121, False),
    ('1088-and-six-seconds-shape-only', 1920, 1088, 145, True),
    ('misaligned-width-rejected', 1279, 720, 121, False),
    ('zero-frames-rejected', 1280, 720, 0, False),
]:
    try:
        check(self, 'Original synthetic scene.', None, height, width, frames, None, True, False)
    except ValueError as error:
        actual = False; message = str(error)
    else:
        actual = True; message = None
    assert actual == accepted, name
    results.append({'case': name, 'width': width, 'height': height, 'frames': frames,
                    'accepted_by_captured_validator': actual, 'reason': message})

sr_check = function(sr, 'check_inputs', owner='Kandinsky6SRPipeline')
for name, frames, scale, steps, batch, accepted in [
    ('sr121frames', 121, 2, 2, 1, True),
    ('sr120frames-rejected', 120, 2, 2, 1, False),
    ('sr-nonsupported-scale-rejected', 121, 1.5, 2, 1, False),
    ('sr-zero-steps-rejected', 121, 2, 0, 1, False),
    ('sr-zero-batch-rejected', 121, 2, 2, 0, False),
]:
    try:
        sr_check(SimpleNamespace(vae_scale_factor_temporal=4),
                 SimpleNamespace(shape=(1, 3, frames, 432, 768)), scale, steps, .7, .2, batch)
    except ValueError:
        actual = False
    else:
        actual = True
    assert actual == accepted, name
    results.append({'case': name, 'accepted_by_captured_validator': actual})

shapes = []
for width, height, frames in [(864, 480, 121), (1280, 720, 121), (768, 432, 121)]:
    shape = prepare(self, 1, 16, height, width, frames, None, None, None)
    shapes.append({'width': width, 'height': height, 'frames': frames, 'latent_shape': shape,
                   'patched_visual_tokens': shape[1] * (shape[2] // 2) * (shape[3] // 2)})

tile_positions = function(sr, '_tile_positions')
tops = tile_positions(432, 256, .2, 16); lefts = tile_positions(768, 384, .2, 16)
assert len(tops) * len(lefts) == 6
report = {'scope': 'Captured input validation and shape arithmetic only; no tensor allocation, weights or inference.',
          'validator_cases_passed': len(results), 'cases': results, 'shapes': shapes,
          'documented_hd_chain': {'source_width': 768, 'source_height': 432, 'frames': 121,
              'sr_scale': 2, 'sr_steps_per_tile': 2, 'sr_tile_height': 512, 'sr_tile_width': 768,
              'tile_grid': [[top, left] for top in tops for left in lefts], 'tiles': 6,
              'raw_sr_width': 1536, 'raw_sr_height': 864,
              'final_resize_width': 1280, 'final_resize_height': 720, 'crop': False, 'native_720_generation': False},
          'installed_image': capture['image'], 'source_sha256': {item['file']: item['sha256'] for item in capture['files']},
          'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'model_calls': 0, 'cuda_imports': 0, 'weights_downloaded': False}
(HERE / 'shape-checks.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({'validator_cases_passed': len(results), 'sr_hd_tiles': 6, 'model_calls': 0}))
