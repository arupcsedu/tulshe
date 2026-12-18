"""Checksum-pinned, CPU-only Kubric-5D Tiny preparation.

This imports only the first curriculum dataset. Structural validation is not
human caption review, a powered release split, or native training qualification.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile

from .kubric_camera import camera_observations

DATASET_ID = 'kubric5d-tiny-v1'
SCHEMA = 'tulshe-kubric5d-import-v1'
ARCHIVE = 'Kubric5D_tiny.tar.gz'
TOP = 'Kubric5D_tiny'
ARCHIVE_SHA256 = '2c4586adb1b111d4df90ca10de7aef258866147ca4c1f862d90db9a3c8553ad6'
ARCHIVE_SIZE = 2174459703
BASE_URL = 'https://s3.us-east-1.amazonaws.com/tri-ml-public.s3.amazonaws.com/datasets/anyview/'
REPOSITORY_REVISION = '9272f3620382908d294516f24114dafb7dbeff7d'
README_URL = f'https://raw.githubusercontent.com/TRI-ML/Kubric-5D/{REPOSITORY_REVISION}/README.md'
LICENSE_URL = 'https://creativecommons.org/licenses/by/4.0/legalcode.txt'
HEX = re.compile(r'^[0-9a-f]{64}$')


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def file_sha(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def _write(path, raw):
    path = Path(path)
    with path.open('xb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    path.chmod(0o600)


def _root(root, *, create=True):
    root = Path(root)
    if not root.is_absolute() or any(p.is_symlink() for p in [root, *root.parents]):
        raise ValueError('KUBRIC_PRIVATE_ROOT')
    if create: root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not root.is_dir(): raise ValueError('KUBRIC_PRIVATE_ROOT')
    if root.stat().st_uid != os.getuid():
        raise ValueError('KUBRIC_PRIVATE_ROOT_OWNER')
    if create: root.chmod(0o700)
    elif root.stat().st_mode & 0o077: raise ValueError('KUBRIC_PRIVATE_ROOT_MODE')
    return root


def _path(root, relative, *, exists=True):
    rel = PurePosixPath(relative)
    if rel.is_absolute() or '..' in rel.parts or not rel.parts:
        raise ValueError('KUBRIC_PATH_SCOPE')
    path = root.joinpath(*rel.parts)
    if any(p.is_symlink() for p in [path, *path.parents]) or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('KUBRIC_PATH_SCOPE')
    if exists and (not path.is_file() or path.stat().st_uid != os.getuid()):
        raise ValueError('KUBRIC_FILE_SCOPE')
    return path


@contextmanager
def _lock(root):
    fd = os.open(root / '.import.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _archive(root):
    path = _path(root, 'downloads/' + ARCHIVE)
    if path.stat().st_size != ARCHIVE_SIZE or file_sha(path) != ARCHIVE_SHA256:
        raise ValueError('KUBRIC_ARCHIVE_CHECKSUM')
    return path


def download(root):
    root = _root(root)
    with _lock(root):
        downloads = root / 'downloads'; downloads.mkdir(mode=0o700, exist_ok=True)
        if downloads.is_symlink(): raise ValueError('KUBRIC_PATH_SCOPE')
        downloads.chmod(0o700)
        final = downloads / ARCHIVE; partial = downloads / (ARCHIVE + '.part')
        for path in (final, partial):
            if path.is_symlink(): raise ValueError('KUBRIC_PATH_SCOPE')
        if not final.exists():
            if partial.exists() and partial.stat().st_size > ARCHIVE_SIZE:
                raise ValueError('KUBRIC_DOWNLOAD_SIZE')
            if not partial.exists() or partial.stat().st_size < ARCHIVE_SIZE:
                subprocess.run(['curl', '--fail', '--location', '--silent', '--show-error',
                    '--proto', '=https', '--retry', '3', '--connect-timeout', '20',
                    '--max-time', '1800', '--continue-at', '-', BASE_URL + ARCHIVE,
                    '--output', str(partial)], check=True, timeout=1900)
            if partial.stat().st_size != ARCHIVE_SIZE or file_sha(partial) != ARCHIVE_SHA256:
                raise ValueError('KUBRIC_ARCHIVE_CHECKSUM')
            partial.chmod(0o600); partial.rename(final)
        _archive(root)
        return {'archive': ARCHIVE, 'sha256': ARCHIVE_SHA256, 'size_bytes': ARCHIVE_SIZE}


def safe_extract(archive, destination):
    """Reject links, device entries, duplicates, traversal and expansion bombs."""
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError('KUBRIC_EXTRACTION_TARGET_EXISTS')
    destination.mkdir(mode=0o700)
    seen = set(); total = 0; files = {}
    try:
        with tarfile.open(archive, 'r:gz') as source:
            for member in source:
                relative = PurePosixPath(member.name)
                if (relative.is_absolute() or '..' in relative.parts or not relative.parts
                        or relative.parts[0] != TOP or member.name in seen
                        or not (member.isdir() or member.isfile())
                        or getattr(member, 'sparse', None)):
                    raise ValueError('KUBRIC_UNSAFE_ARCHIVE')
                seen.add(member.name); total += member.size
                if len(seen) > 5000 or member.size > 32 * 1024 * 1024 or total > 8 * 1024**3:
                    raise ValueError('KUBRIC_ARCHIVE_EXPANSION_BOUNDS')
                path = destination.joinpath(*relative.parts)
                if member.isdir():
                    path.mkdir(parents=True, exist_ok=True, mode=0o700)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    incoming = source.extractfile(member)
                    if incoming is None: raise ValueError('KUBRIC_ARCHIVE_MEMBER')
                    checksum = hashlib.sha256()
                    with incoming, path.open('xb') as outgoing:
                        for block in iter(lambda: incoming.read(4 * 1024 * 1024), b''):
                            outgoing.write(block); checksum.update(block)
                    path.chmod(0o600)
                    files[member.name] = checksum.hexdigest()
        return {'entries': len(seen), 'expanded_bytes': total, 'files': files}
    except BaseException:
        shutil.rmtree(destination)
        raise


def split_scenes(scene_ids):
    if len(scene_ids) != 100 or len(set(scene_ids)) != 100:
        raise ValueError('KUBRIC_TINY_SCENE_COUNT')
    ordered = sorted(scene_ids, key=lambda scene: digest({'recipe': SCHEMA, 'seed': 42, 'scene': scene}))
    return {scene: 'train' if i < 70 else 'validation' if i < 85 else 'test'
            for i, scene in enumerate(ordered)}


def _command(args, *, binary=False):
    result = subprocess.run(args, capture_output=True, timeout=60)
    if result.returncode or result.stderr.strip():
        raise ValueError('KUBRIC_MEDIA_VALIDATION_FAILED')
    return result.stdout if binary else result.stdout.decode()


def _media(video, reference, ffmpeg, ffprobe):
    # ffprobe -count_frames decodes every frame; error output is a failure.
    value = json.loads(_command([ffprobe, '-v', 'error', '-threads', '1', '-count_frames',
        '-show_entries', 'stream=codec_type,width,height,nb_read_frames,avg_frame_rate',
        '-of', 'json', str(video)]))
    streams = value.get('streams', [])
    if len(streams) != 1:
        raise ValueError('KUBRIC_VIDEO_SCHEMA')
    stream = dict(streams[0]); rate = stream.pop('avg_frame_rate', '')
    try: fps = Fraction(rate)
    except (ValueError, ZeroDivisionError): raise ValueError('KUBRIC_VIDEO_FRAME_RATE')
    if (not 1 <= fps <= 120 or stream != {'codec_type': 'video', 'width': 576,
                                         'height': 384, 'nb_read_frames': '60'}):
        raise ValueError('KUBRIC_VIDEO_SCHEMA')
    _command([ffmpeg, '-v', 'error', '-xerror', '-threads', '1', '-i', str(video),
              '-frames:v', '1', '-threads', '1', str(reference)])
    reference.chmod(0o600)
    gray = _command([ffmpeg, '-v', 'error', '-xerror', '-threads', '1', '-i', str(video),
        '-vf', 'scale=9:8,format=gray', '-frames:v', '1', '-threads', '1',
        '-f', 'rawvideo', 'pipe:1'], binary=True)
    if len(gray) != 72: raise ValueError('KUBRIC_REFERENCE_DECODE')
    bits = ''.join('1' if gray[r * 9 + c] > gray[r * 9 + c + 1] else '0'
                   for r in range(8) for c in range(8))
    return f'{int(bits, 2):016x}', rate


def _source_documents(root):
    folder = root / 'source'; folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink(): raise ValueError('KUBRIC_PATH_SCOPE')
    result = {}
    for name, url in [('README.md', README_URL), ('CC-BY-4.0.txt', LICENSE_URL)]:
        path = folder / name
        if not path.exists():
            raw = _command(['curl', '--fail', '--location', '--silent', '--show-error',
                '--proto', '=https', '--max-time', '30', '--max-filesize', '1048576', url], binary=True)
            if len(raw) > 1024 * 1024: raise ValueError('KUBRIC_LICENSE_BOUNDS')
            _write(path, raw)
        path = _path(root, str(path.relative_to(root)))
        result[name] = {'path': str(path.relative_to(root)), 'sha256': file_sha(path), 'url': url}
    return result


def importer_digest():
    from . import kubric_camera
    return digest({name: file_sha(path) for name, path in
        [('kubric.py', Path(__file__)), ('kubric_camera.py', Path(kubric_camera.__file__))]})


def import_dataset(root, *, ffmpeg='ffmpeg', ffprobe='ffprobe', workers=4, progress=lambda *_: None):
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError('KUBRIC_WORKER_BOUNDS')
    root = _root(root)
    with _lock(root):
        archive = _archive(root); sources = _source_documents(root)
        source_digest = importer_digest()
        import_id = digest({'schema': SCHEMA, 'archive': ARCHIVE_SHA256,
                            'importer_digest': source_digest})
        imports = root / 'imports'; imports.mkdir(mode=0o700, exist_ok=True)
        if imports.is_symlink(): raise ValueError('KUBRIC_PATH_SCOPE')
        final = imports / import_id
        if final.exists(): return verify_import(root, import_id)
        raw = root / 'raw'
        if raw.is_symlink(): raise ValueError('KUBRIC_PATH_SCOPE')
        if not raw.exists():
            temp_raw = root / ('extract-' + import_id)
            extracted = safe_extract(archive, temp_raw)
            _write(temp_raw / '.source.json', packed({'archive_sha256': ARCHIVE_SHA256, **extracted}))
            temp_raw.rename(raw)
        raw_source = json.loads(_path(root, 'raw/.source.json').read_bytes())
        if raw_source.get('archive_sha256') != ARCHIVE_SHA256:
            raise ValueError('KUBRIC_RAW_SOURCE_CHANGED')
        for name, checksum in raw_source['files'].items():
            if file_sha(_path(root, 'raw/' + name)) != checksum:
                raise ValueError('KUBRIC_RAW_SOURCE_CHANGED')
        scenes = sorted((raw / TOP).iterdir())
        ids = [p.name for p in scenes]
        if any(not re.fullmatch(r'scn[0-9]{5}', x) for x in ids):
            raise ValueError('KUBRIC_SCENE_LAYOUT')
        assignments = split_scenes(ids)
        staging = Path(tempfile.mkdtemp(prefix='.building-', dir=imports)); staging.chmod(0o700)
        (staging / 'references').mkdir(mode=0o700)
        try:
            jobs = []
            for scene in scenes:
                metadata_path = _path(root, str((scene / 'metadata.json').relative_to(root)))
                metadata = json.loads(metadata_path.read_bytes())
                cameras = metadata.get('cameras')
                if (cameras != [f'cam{i:02}' for i in range(16)]
                        or metadata.get('resolution') != [384, 576]
                        or metadata.get('framerate') != 24 or metadata.get('num_frames') != 60
                        or metadata.get('extrinsics') != {'transform': 'cam2world', 'metric': False}
                        or metadata.get('info', {}).get('raw_id') != scene.name):
                    raise ValueError('KUBRIC_METADATA_SCHEMA')
                metadata_sha = file_sha(metadata_path)
                for camera in cameras:
                    jobs.append((scene, camera, metadata_sha))
            def one(job):
                scene, camera, metadata_sha = job
                sample = scene.name + '-' + camera
                video = _path(root, str((scene / 'rgb' / (camera + '.mp4')).relative_to(root)))
                pose = _path(root, str((scene / 'lowdim' / (camera + '.npz')).relative_to(root)))
                observation = camera_observations(pose, camera)
                reference = staging / 'references' / (sample + '.png')
                phash, container_rate = _media(video, reference, str(ffmpeg), str(ffprobe))
                simple = 'A computer-rendered scene containing multiple objects.'
                return {'dataset_id': DATASET_ID, 'sample_id': sample, 'group_id': scene.name,
                    'split': assignments[scene.name], 'video': str(video.relative_to(root)),
                    'pose': str(pose.relative_to(root)),
                    'reference': f'imports/{import_id}/references/{sample}.png',
                    'caption_minimal': simple, 'caption_structured': simple + ' ' + observation['caption'],
                    'caption': simple + ' ' + observation['caption'],
                    'caption_review_status': 'geometry_only_pending_visual_review',
                    'width': 576, 'height': 384, 'frame_rate': 24, 'num_frames': 60,
                    'container_frame_rate': container_rate,
                    'timing_policy': 'metadata-frame-index-24hz-not-container-playback',
                    'timestamps': [i / 24 for i in range(60)], 'camera': observation,
                    'camera_windows': {str(n): camera_observations(pose, camera, frame_count=n)
                                       for n in (17, 49)},
                    'provenance': {'archive_sha256': ARCHIVE_SHA256, 'video_sha256': file_sha(video),
                        'pose_sha256': file_sha(pose), 'metadata_sha256': metadata_sha,
                        'reference_sha256': file_sha(reference), 'reference_frame_index': 0,
                        'reference_dhash64': phash}}
            records = []
            with ThreadPoolExecutor(max_workers=workers) as executor:
                for index, record in enumerate(executor.map(one, jobs)):
                    records.append(record); progress(index + 1, len(jobs))
            records.sort(key=lambda row: row['sample_id'])
            if importer_digest() != source_digest:
                raise ValueError('KUBRIC_IMPORTER_CHANGED_DURING_IMPORT')
            duplicates = _duplicate_audit(records)
            if duplicates['exact_media_duplicates_across_splits']:
                raise ValueError('KUBRIC_EXACT_SPLIT_LEAKAGE')
            splits = {}
            for split in ['train', 'validation', 'test']:
                rows = [row for row in records if row['split'] == split]
                path = staging / (split + '.jsonl')
                _write(path, b''.join(packed(row) + b'\n' for row in rows))
                splits[split] = {'groups': len({row['group_id'] for row in rows}), 'records': len(rows),
                    'records_file': f'imports/{import_id}/{split}.jsonl', 'sha256': file_sha(path)}
            manifest = {'schema_version': SCHEMA, 'dataset_id': DATASET_ID, 'import_id': import_id,
                'status': 'validated', 'importer_digest': source_digest,
                'source': {'url': BASE_URL + ARCHIVE, 'sha256': ARCHIVE_SHA256,
                    'size_bytes': ARCHIVE_SIZE, 'repository_revision': REPOSITORY_REVISION,
                    'license': 'CC-BY-4.0', 'documents': sources},
                'splits': splits,
                'validation': {'all_media_decoded': True, 'all_camera_arrays_valid': True,
                    'group_disjoint': True, 'container_timing_mismatch_records': sum(
                        Fraction(row['container_frame_rate']) != 24 for row in records), **duplicates},
                'qualification': {'training_ready': False, 'release_qualified': False,
                    'split_status': 'provisional_development_split',
                    'caption_status': 'geometry_only_pending_visual_review',
                    'timing_status': 'explicit-metadata-frame-index-policy-review-required',
                    'object_asset_isolation': 'unavailable_in_published_metadata',
                    'test_sealed': True},
                'transformations': {'recipe': SCHEMA,
                    'frame_rate': 'metadata-frame-index-24hz-not-container-playback',
                    'crop': 'none', 'reference': 'first_frame_only',
                    'split_policy': 'scene-grouped-sha256-seed42-70-15-15',
                    'near_duplicate_policy': 'first-frame-dhash-hamming<=4-review-required',
                    'source_to_derivative_hashes': 'per_record_provenance'},
                'release_qualified': False}
            manifest['manifest_digest'] = digest(manifest)
            _write(staging / 'manifest.json', packed(manifest))
            staging.rename(final)
            return verify_import(root, import_id)
        except BaseException:
            shutil.rmtree(staging)
            raise


def _duplicate_audit(records):
    hashes = {}; collisions = set(); near = []
    for row in records:
        key = row['provenance']['video_sha256']
        if key in hashes and hashes[key]['split'] != row['split']:
            collisions.add(key)
        hashes[key] = row
    # First-frame perceptual similarity is only a review flag, not proof of leakage.
    for i, left in enumerate(records):
        for right in records[i + 1:]:
            if left['split'] == right['split']: continue
            distance = (int(left['provenance']['reference_dhash64'], 16)
                        ^ int(right['provenance']['reference_dhash64'], 16)).bit_count()
            if distance <= 4:
                near.append({'left': left['sample_id'], 'right': right['sample_id'], 'distance': distance})
    return {'exact_media_duplicates_across_splits': len(collisions),
            'near_duplicate_candidates': near, 'near_duplicate_review_complete': not bool(near)}


def verify_import(root, import_id):
    """Recheck immutable receipts and live bytes; never execute models or media."""
    root = _root(root, create=False)
    if not isinstance(import_id, str) or not HEX.fullmatch(import_id):
        raise ValueError('KUBRIC_IMPORT_ID')
    path = _path(root, f'imports/{import_id}/manifest.json')
    value = json.loads(path.read_bytes()); expected_digest = value.pop('manifest_digest', None)
    if (value.get('schema_version') != SCHEMA or value.get('dataset_id') != DATASET_ID
            or value.get('import_id') != import_id or digest(value) != expected_digest
            or value.get('status') != 'validated' or value.get('release_qualified') is not False
            or value.get('source', {}).get('sha256') != ARCHIVE_SHA256
            or value.get('source', {}).get('url') != BASE_URL + ARCHIVE
            or value.get('importer_digest') != importer_digest()
            or digest({'schema': SCHEMA, 'archive': ARCHIVE_SHA256,
                       'importer_digest': value.get('importer_digest')}) != import_id):
        raise ValueError('KUBRIC_MANIFEST_CHANGED')
    _archive(root)
    for document in value['source']['documents'].values():
        if file_sha(_path(root, document['path'])) != document['sha256']:
            raise ValueError('KUBRIC_SOURCE_DOCUMENT_CHANGED')
    groups = {}; records = []
    expected_counts = {'train': (70, 1120), 'validation': (15, 240), 'test': (15, 240)}
    for split, expected in expected_counts.items():
        entry = value['splits'][split]
        if entry['records_file'] != f'imports/{import_id}/{split}.jsonl':
            raise ValueError('KUBRIC_SPLIT_PATH')
        file = _path(root, entry['records_file'])
        if file_sha(file) != entry['sha256']:
            raise ValueError('KUBRIC_RECORDS_CHANGED')
        rows = [json.loads(line) for line in file.read_bytes().splitlines()]
        ids = {row['group_id'] for row in rows}
        if (len(ids), len(rows)) != expected or (entry['groups'], entry['records']) != expected:
            raise ValueError('KUBRIC_SPLIT_COUNT')
        for row in rows:
            if row['split'] != split or row['dataset_id'] != DATASET_ID:
                raise ValueError('KUBRIC_SPLIT_IDENTITY')
            if row['group_id'] in groups and groups[row['group_id']] != split:
                raise ValueError('KUBRIC_SPLIT_LEAKAGE')
            groups[row['group_id']] = split
            for field, hash_field in [('video', 'video_sha256'), ('pose', 'pose_sha256'),
                                      ('reference', 'reference_sha256')]:
                if file_sha(_path(root, row[field])) != row['provenance'][hash_field]:
                    raise ValueError('KUBRIC_IMPORTED_FILE_CHANGED')
            metadata = f'raw/{TOP}/{row["group_id"]}/metadata.json'
            if file_sha(_path(root, metadata)) != row['provenance']['metadata_sha256']:
                raise ValueError('KUBRIC_IMPORTED_METADATA_CHANGED')
        records.extend(rows)
    if len({row['sample_id'] for row in records}) != 1600:
        raise ValueError('KUBRIC_SAMPLE_IDENTITIES')
    observed = _duplicate_audit(records)
    if observed != {key: value['validation'][key] for key in observed}:
        raise ValueError('KUBRIC_DUPLICATE_AUDIT_CHANGED')
    if (value['validation'].get('all_media_decoded') is not True
            or value['validation'].get('all_camera_arrays_valid') is not True
            or value['validation'].get('group_disjoint') is not True):
        raise ValueError('KUBRIC_INCOMPLETE_VALIDATION')
    return {**value, 'manifest_digest': expected_digest}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['download', 'import', 'verify'])
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--ffmpeg', default='ffmpeg'); parser.add_argument('--ffprobe', default='ffprobe')
    parser.add_argument('--workers', type=int, default=4); parser.add_argument('--import-id')
    args = parser.parse_args(argv)
    if args.action == 'download': result = download(args.root)
    elif args.action == 'verify': result = verify_import(args.root, args.import_id)
    else:
        def progress(current, total):
            if current % 100 == 0 or current == total:
                print(json.dumps({'validated': current, 'total': total}), flush=True)
        result = import_dataset(args.root, ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
                                workers=args.workers, progress=progress)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == '__main__': main()
