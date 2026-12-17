#!/usr/bin/env python3
"""Actual CPU-broker image normalization, EXIF1–8; no app DB or inference."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('video_decode_preflight', ROOT / 'tests/verification/video_dimensions/decode_preflight.py')
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)


def create_fixture(path, orientation):
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (2401, 3199), '#152a43')
    drawing = ImageDraw.Draw(image)
    colors = ['#d74424', '#25b945', '#3455df', '#e9c82e']
    for rectangle, color in zip(((0, 0, 799, 1065), (1600, 0, 2400, 1065),
                                 (0, 2132, 799, 3198), (1600, 2132, 2400, 3198)), colors):
        drawing.rectangle(rectangle, fill=color)
    drawing.ellipse((800, 1300, 1600, 2100), fill='#d26cc2')
    exif = image.getexif()
    exif[274] = orientation
    image.save(path, quality=96, exif=exif)
    path.chmod(0o600)


def verify_pixels(source, intermediate, output):
    """Independent Pillow oracle checks all reflected/rotated corner positions.

    Only our synthetic fixture enters this host comparison. User input is never
    decoded outside the pinned CPU boundary by the application.
    """
    from PIL import Image, ImageOps, ImageChops, ImageStat
    with Image.open(source) as raw:
        expected = ImageOps.exif_transpose(raw).convert('RGB')
    with Image.open(intermediate) as raw:
        oriented = raw.convert('RGB')
    if oriented.getexif().get(274, 1) != 1:
        raise ValueError('normalized_exif_survived')
    source_ratio = expected.width / expected.height
    if abs(oriented.width / oriented.height - source_ratio) > .003:
        raise ValueError('normalization_distorted_aspect')
    expected = expected.resize(oriented.size, Image.Resampling.BICUBIC)
    mean = sum(ImageStat.Stat(ImageChops.difference(expected, oriented)).mean) / 3
    if mean > 4:
        raise ValueError('normalization_orientation_or_pixels_differ')
    with Image.open(output) as raw:
        cropped = raw.convert('RGB')
        if raw.format != 'PNG' or raw.getexif().get(274, 1) != 1:
            raise ValueError('canonical_image_format_differed')
    width, height = cropped.size
    if (not 32 <= width <= 1024 or not 32 <= height <= 1024 or width % 32 or height % 32
            or width != oriented.width // 32 * 32 or height != oriented.height // 32 * 32):
        raise ValueError('canonical_grid_dimensions_differed')
    # RGB crop may align its center one pixel either side when the margin is
    # odd. No rescaling or other transform is allowed in this second phase.
    dx, dy = oriented.width - width, oriented.height - height
    exact = any(ImageChops.difference(cropped, oriented.crop((x, y, x + width, y + height))).getbbox() is None
                for x in {dx // 2, (dx + 1) // 2} for y in {dy // 2, (dy + 1) // 2})
    if not exact:
        raise ValueError('grid_crop_pixels_changed')
    return {'oriented_width': oriented.width, 'oriented_height': oriented.height,
            'width': width, 'height': height, 'orientation_rgb_mean_absolute_error': mean,
            'grid_crop_exact_pixels': True, 'aspect_ratio_preserved_before_grid_crop': True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--broker-directory', type=Path, required=True)
    parser.add_argument('--decoder-runtime', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        folder = base.canonical(args.output, 'Output')
        if not folder.parent.is_dir():
            raise ValueError('Output parent must already exist')
        folder.mkdir(mode=0o700, exist_ok=False)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    result = {'schema_version': 'composer-reference-cpu-normalization-v1', 'passed': False,
              'started_at': base.utc(), 'orientations': [], 'native_generation_calls': 0,
              'gpu_calls': False, 'broker_restarts': 0, 'database_calls': 0}
    try:
        broker, token, socket = base.broker_boundary(args.broker_directory)
        runtime = base.canonical(args.decoder_runtime, 'Decoder runtime')
        base.regular(runtime)
        before = base.broker_identity(broker)
        socket_before = socket.lstat()
        result['broker_before'] = before
        environment = base.clean_environment(os.environ)
        environment.update(TULSHE_PROFILE='gpu-staging', TULSHE_DECODE_MODE='broker',
                           TULSHE_DECODE_RUNTIME_FILE=str(runtime),
                           TULSHE_DECODE_BROKER_SOCKET=str(socket),
                           TULSHE_DECODE_BROKER_TOKEN_FILE=str(token),
                           TULSHE_DECODE_TMPDIR=str(folder / 'scratch'))
        os.environ.clear()
        os.environ.update(environment)
        base.local_docker_only()
        sys.path.insert(0, str(ROOT))
        from services.api import reference_copy
        from services.asset_processing import client
        result['decoder_readiness'] = client.readiness()
        if result['decoder_readiness'].get('ready') is not True:
            raise ValueError('existing_broker_unready')
        deadline = time.monotonic() + 1200
        for orientation in range(1, 9):
            if time.monotonic() > deadline:
                raise TimeoutError('CPU normalization deadline expired')
            source, output = folder / f'exif-{orientation}.jpg', folder / f'exif-{orientation}.png'
            row = {'orientation': orientation, 'passed': False}
            result['orientations'].append(row)
            create_fixture(source, orientation)
            checksum = base.checksum(source)
            started = time.monotonic()
            normalized = reference_copy.normalize(source, output, width=2401, height=3199,
                                                  policy=reference_copy.IMAGE_POLICY,
                                                  asset_id=f'cpu-exif-{orientation}')
            row.update(verify_pixels(source, output.with_name(output.stem + '-normalized.png'), output))
            if base.checksum(source) != checksum:
                raise ValueError('source_mutated')
            row.update(passed=True, original_source_unchanged=True, source_sha256=checksum,
                       output_sha256=normalized['checksum'], output_size_bytes=normalized['size_bytes'],
                       full_decode=normalized['metadata'].get('full_decode') is True,
                       seconds=time.monotonic() - started)
            if not row['full_decode']:
                raise ValueError('full_cpu_decode_missing')
        after, socket_after = base.broker_identity(broker), socket.lstat()
        result['broker_after'] = after
        if before != after or (socket_before.st_dev, socket_before.st_ino) != (socket_after.st_dev, socket_after.st_ino):
            raise ValueError('broker_identity_changed')
        result['passed'] = True
    except BaseException as error:
        result.update(error_class=type(error).__name__, code=getattr(error, 'code', None))
    result['orientations_passed'] = sum(row['passed'] for row in result['orientations'])
    result['passed'] = result['passed'] and result['orientations_passed'] == 8
    result['finished_at'] = base.utc()
    path = folder / 'result.json'
    path.write_text(json.dumps(result, indent=2) + '\n')
    path.chmod(0o600)
    print(json.dumps({'passed': result['passed'], 'orientations_passed': result['orientations_passed'],
                      'result_path': str(path)}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
