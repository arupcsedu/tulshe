"""Rebuildable original geometric-character clips, with identity and scene holdouts.

This renderer uses no model, network, person, copyrighted reference or user data.
Its analytic trajectories describe this fixture only, not a general visual judge.
"""
from copy import deepcopy
from pathlib import Path
import io
import math
import random

from . import spec

DATASET_ID = 'ltx-original-shapes-v1'
CHARACTERS = {
    'copper-cube': {'rgb': [208, 112, 48], 'mark': 'circle'},
    'indigo-cube': {'rgb': [104, 88, 204], 'mark': 'triangle'},
    'jade-cube': {'rgb': [48, 172, 132], 'mark': 'diamond'},
    'amber-cube': {'rgb': [224, 176, 40], 'mark': 'cross'},
}
_SCENES = [
    ('train-0', 'train', 1101, 'copper-cube', 'dolly-left'),
    ('train-1', 'train', 1102, 'indigo-cube', 'dolly-right'),
    ('train-2', 'train', 1103, 'copper-cube', 'dolly-right'),
    ('train-3', 'train', 1104, 'indigo-cube', 'dolly-left'),
    ('heldout-0', 'evaluation', 9101, 'jade-cube', 'locked'),
    ('heldout-1', 'evaluation', 9102, 'amber-cube', 'dolly-left'),
]


def dataset_manifest():
    scenes = []
    for ident, split, seed, character, camera in _SCENES:
        color = character.split('-')[0]
        camera_text = {'locked': 'The camera remains locked.', 'dolly-left': 'The camera dollies slowly left.',
                       'dolly-right': 'The camera dollies slowly right.'}[camera]
        prompt = (f'An original flat geometric animation of a {color} cube robot with two black square eyes, '
                  f'a white {CHARACTERS[character]["mark"]} chest emblem and short rectangular legs. '
                  f'The robot stands on a dark tiled floor against a plain blue background. {camera_text} '
                  'The same robot remains clearly visible throughout one continuous shot. No text or people.')
        scenes.append({'sample_id': ident, 'split': split, 'scene_seed': seed, 'character_id': character,
                       'camera': camera, 'prompt': prompt, 'prompt_digest': spec.digest(prompt),
                       'reference_frame': 0})
    value = {'schema_version': 'ltx-original-shapes-v1', 'id': DATASET_ID,
             'width': spec.WIDTH, 'height': spec.HEIGHT, 'frame_count': spec.FRAMES, 'frame_rate': spec.FPS,
             'rights': {'license': 'CC0-1.0', 'origin': 'original-procedural-geometry',
                        'contains_people': False, 'external_assets': False,
                        'purpose': 'noncommercial-engineering', 'user_purpose_attested': True},
             'split_policy': 'disjoint-scene-seeds-and-character-identities',
             'characters': deepcopy(CHARACTERS), 'scenes': scenes}
    return {**value, 'digest': spec.digest(value)}


def render_frames(scene, *, width=spec.WIDTH, height=spec.HEIGHT, count=spec.FRAMES):
    """Return RGB PIL frames and analytic fixture coordinates; no video decoder."""
    from PIL import Image, ImageDraw
    known = {x['sample_id']: x for x in dataset_manifest()['scenes']}
    spec.require(scene.get('sample_id') in known and scene == known[scene['sample_id']], 'LAB_SCENE_PIN')
    spec.require((width, height, count) == (spec.WIDTH, spec.HEIGHT, spec.FRAMES), 'LAB_BUCKET')
    rng = random.Random(scene['scene_seed'])
    background = (28 + rng.randrange(12), 42 + rng.randrange(12), 66 + rng.randrange(12))
    character = CHARACTERS[scene['character_id']]
    frames, coordinates = [], []
    for index in range(count):
        phase = index / (count - 1)
        displacement = 0 if scene['camera'] == 'locked' else (phase - .5) * width * .18 * (
            1 if scene['camera'] == 'dolly-left' else -1)
        center_x, center_y = width * .5 + displacement, height * .47
        image = Image.new('RGB', (width, height), background)
        draw = ImageDraw.Draw(image)
        horizon = int(height * .65)
        draw.rectangle((0, horizon, width, height), fill=(31, 34, 39))
        for column in range(-2, 12):
            x = column * width / 8 + displacement * .42
            draw.line((x, horizon, width * .5 + (x - width * .5) * 2.1, height), fill=(69, 72, 78), width=2)
        for y in [horizon + 8, horizon + 22, horizon + 45, horizon + 79, height - 4]:
            draw.line((0, y, width, y), fill=(69, 72, 78), width=2)
        x, y, size = int(center_x), int(center_y), 42
        draw.rectangle((x - size, y - size, x + size, y + size), fill=tuple(character['rgb']), outline=(8, 10, 14), width=3)
        for offset in [-16, 16]:
            draw.rectangle((x + offset - 5, y - 21, x + offset + 5, y - 11), fill=(5, 7, 10))
        draw.rectangle((x - 34, y + size, x - 15, y + size + 35), fill=tuple(character['rgb']))
        draw.rectangle((x + 15, y + size, x + 34, y + size + 35), fill=tuple(character['rgb']))
        emblem = character['mark']
        if emblem == 'circle': draw.ellipse((x - 9, y + 5, x + 9, y + 23), fill='white')
        elif emblem == 'triangle': draw.polygon([(x, y + 4), (x - 11, y + 23), (x + 11, y + 23)], fill='white')
        elif emblem == 'diamond': draw.polygon([(x, y + 3), (x - 11, y + 14), (x, y + 25), (x + 11, y + 14)], fill='white')
        else:
            draw.line((x - 10, y + 14, x + 10, y + 14), fill='white', width=6)
            draw.line((x, y + 4, x, y + 24), fill='white', width=6)
        frames.append(image)
        coordinates.append({'frame': index, 'center_x': center_x, 'center_y': center_y,
                            'camera_displacement_pixels': displacement})
    return frames, coordinates


def materialize(root):
    root = Path(root)
    spec.require(not root.exists() and not root.is_symlink(), 'LAB_DATASET_DESTINATION')
    root.mkdir(parents=True, mode=0o700)
    value = dataset_manifest(); rows = []
    for scene in value['scenes']:
        frames, positions = render_frames(scene)
        folder = root / scene['sample_id']; folder.mkdir(mode=0o700)
        frame_rows = []
        for index, image in enumerate(frames):
            out = io.BytesIO(); image.save(out, format='PNG')
            raw = out.getvalue(); path = folder / f'{index:03d}.png'; path.write_bytes(raw); path.chmod(0o600)
            frame_rows.append({'path': str(path.relative_to(root)), 'sha256': spec.file_sha(path), 'size_bytes': len(raw)})
        rows.append({**scene, 'frames': frame_rows, 'ground_truth': positions})
    result = {**value, 'materialized_scenes': rows}
    (root / 'manifest.json').write_bytes(spec.packed(result)); (root / 'manifest.json').chmod(0o600)
    return result
