"""Independent assertions over real downloads, complete decodes and frozen originals."""
from __future__ import annotations

from pathlib import Path

from .support import CAP, FRAMES, RATE, file_hash, released, wav_oracle, write_json


def verify_outputs(folder, scratch, canonical, browser):
    released()
    from PIL import Image, ImageChops
    from services.asset_processing.client import probe, run_ffmpeg
    folder, scratch = Path(folder), Path(scratch)
    originals = __import__('json').loads((folder / 'original-manifest.json').read_text())
    for row in [*originals['stills'], originals['master']]:
        assert file_hash(row['path']) == row['sha256']
    timeline = browser['timeline']['timeline']
    revision = browser['timeline']['revision']
    assert len(timeline['clips']) == 16 and len(timeline['captions']) == 100
    assert sum(row['duration_ms'] for row in timeline['clips']) == 180000
    assert (timeline['width'], timeline['height']) == (1920, 1080)
    exports = {}
    jobs = {row['id']: row for row in canonical['jobs']}
    for fmt in ['mp4', 'wav']:
        item = browser['exports'][fmt]
        job = jobs[item['job_id']]
        assert job['state'] == 'completed' and job['charged_credits'] == 5
        assert job['released_credits'] == 0 and job['route'] == 'editor-export'
        assert job['payload']['input']['timeline'] == timeline
        assert job['payload']['input']['timeline_revision'] == revision
        asset = job['result']['assets'][0]
        path = scratch / 'downloads' / ('editor.' + fmt)
        assert path.stat().st_size == asset['size_bytes'] <= CAP
        assert file_hash(path) == asset['sha256'] == item['download_sha256']
        manifest = asset if 'source_assets' in asset else asset.get('metadata', {}).get('manifest', {})
        # Actual worker result manifests are also retained by canonical assets.
        if not manifest:
            manifest = next(row['metadata']['manifest'] for row in canonical['assets'] if row['id'] == asset['asset_id'])
        expected_lineage = [{'asset_id': clip['asset_id'],
            'sha256': next(row['sha256'] for row in browser['sources'] if row['asset_id'] == clip['asset_id']),
            'offset_ms': 0, 'duration_ms': 11250, 'order': index}
            for index, clip in enumerate(timeline['clips'])]
        assert manifest['source_assets'] == expected_lineage
        assert manifest['master'] == {'asset_id': timeline['master_asset_id'],
            'sha256': originals['master']['sha256'], 'offset_ms': 0, 'duration_ms': 180000}
        assert manifest['captions'] == timeline['captions'] and manifest['timeline_revision'] == revision
        assert manifest['caption_mode'] == ('burned_in' if fmt == 'mp4' else None)
        assert manifest['originals_immutable'] is True
        actual = probe(path, count_frames=True)  # complete strict decode, existing 45s ceiling
        streams = actual['streams']
        audio = [row for row in streams if row['codec_type'] == 'audio']
        assert len(audio) == 1 and int(audio[0]['sample_rate']) == RATE and audio[0]['channels'] == 2
        assert abs(float(actual['format']['duration']) - 180) <= .1
        exports[fmt] = {'sha256': file_hash(path), 'bytes': path.stat().st_size,
                        'full_strict_decode': True, 'probe': actual, 'lineage_exact': True,
                        'caption_mode': manifest['caption_mode']}
        if fmt == 'wav':
            assert len(streams) == 1 and audio[0]['codec_name'] == 'pcm_s16le'
            exports[fmt]['pcm'] = wav_oracle(originals['master']['path'], path)
        else:
            video = [row for row in streams if row['codec_type'] == 'video']
            assert len(streams) == 2 and len(video) == 1 and audio[0]['codec_name'] == 'aac'
            assert (video[0]['width'], video[0]['height']) == (1920, 1080)
            assert video[0]['r_frame_rate'] == '24/1' and int(video[0]['nb_read_frames']) == 4320
    mp4 = scratch / 'downloads/editor.mp4'
    corners = scratch / 'clip-corners.png'
    selected = '+'.join(f'eq(n\\,{index * 270 + 135})' for index in range(16))
    run_ffmpeg(['-i', str(mp4), '-vf', f'select={selected},crop=64:64:16:16,tile=4x4',
                '-frames:v', '1', '-threads', '2', str(corners)], timeout=180)
    with Image.open(corners) as image:
        assert image.size == (256, 256)
        for index, clip in enumerate(timeline['clips']):
            source = next(row for row in browser['sources'] if row['asset_id'] == clip['asset_id'])
            expected = next(row for row in originals['stills'] if row['filename'] == source['filename'])['color']
            actual = image.convert('RGB').getpixel(((index % 4) * 64 + 32, (index // 4) * 64 + 32))
            assert max(abs(a - b) for a, b in zip(actual, expected)) <= 12
    # Three on/off pairs stay within the same clip and differ only in captions.
    captions = scratch / 'caption-samples.png'
    frame_numbers = [14, 36, 2174, 2196, 4291, 4313]
    selected = '+'.join(f'eq(n\\,{frame})' for frame in frame_numbers)
    run_ffmpeg(['-i', str(mp4), '-vf',
        f'select={selected},crop=960:200:480:880,tile=2x3', '-frames:v', '1', '-threads', '2', str(captions)], timeout=180)
    contrast = []
    with Image.open(captions) as image:
        assert image.size == (1920, 600)
        for row in range(3):
            on = image.crop((0, row * 200, 960, (row + 1) * 200)).convert('RGB')
            off = image.crop((960, row * 200, 1920, (row + 1) * 200)).convert('RGB')
            difference = ImageChops.difference(on, off)
            pixels = sum(max(pixel) > 24 for pixel in difference.getdata())
            assert pixels > 100, 'Expected visible beginning/middle/end caption contrast'
            contrast.append(pixels)
    result = {'passed': True, 'exports': exports, 'all_16_clip_corners_verified': True,
        'caption_on_off_changed_pixels': contrast, 'caption_sample_count': 3,
        'captions_bound_in_metadata': 100, 'all_original_checksums_unchanged': True,
        'mp4_audio_note': 'AAC fully decoded; lossy audio is not claimed PCM-identical',
        'limits': 'One deterministic workload; no complexity, throughput or latency SLA qualification'}
    write_json(folder / 'independent-media.json', result)
    return result
