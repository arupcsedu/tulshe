"""Versioned official Kubric evaluation intake; never a training split rewrite.

Validation is importable for development. Test access is intentionally sealed:
only its publisher inventory is available without a canonical pre-read fence.
No import qualifies a metric, powers a cohort, supplies reviews or grants release.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import time
import urllib.request

from . import kubric as tiny
from .kubric_camera import camera_observations

SCHEMA = 'tulshe-kubric5d-official-evaluation-v1'
CAMPAIGN_VERSION = 'kubric5d-tiny-training-official-evaluation-v1'
INDEX_SHA = '30ae707e5383efeafe35c731a7127b272750b883c99e05ee7ffdb6b160a36c90'
README_SHA = '70a2b857b3cd472baa42f0fe92bed60ce8589c82fecd4db2e090342403e4234d'
SPLITS = {
    'validation': {'publisher_split': 'val', 'archive': 'Kubric5D_val.tar.gz',
        'top': 'Kubric5D_val', 'first': 9600, 'last': 9799, 'count': 200,
        'size': 4319865393, 'sha256': '2e9495bad9e7d18371e86d833f965bc351ae5150bf388ac3f8e47dfa83264e78'},
    'test': {'publisher_split': 'test', 'archive': 'Kubric5D_test.tar.gz',
        'top': 'Kubric5D_test', 'first': 9800, 'last': 9999, 'count': 200,
        'size': 4249800272, 'sha256': '51732f15e212e1d3cba37647c329ff9356de00aeebb93df6b989070b4c939557'},
}
CAPS = {'archive_bytes': 5*1024**3, 'expanded_bytes': 12*1024**3,
    'retained_bytes': 20*1024**3, 'member_bytes': 32*1024**2, 'entries': 10000,
    'download_seconds': 1800, 'metadata_bytes': 1024**2, 'reference_bytes': 1024**2,
    'import_seconds': 3600, 'inflight_validation_seconds': 180}
SHA = re.compile(r'^[a-f0-9]{64}$')
KNOWN_IMPORTER_SHA256 = {'b710a56badbf8dd76c2d5ceb5e8faa0dcc86298cac00a32d28bf40a026278731'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs): return None


def _open(request, **kwargs):
    return urllib.request.build_opener(NoRedirect()).open(request, **kwargs)


def require(value, code):
    if not value: raise ValueError(code)


def read_private(path, limit=32*1024**2):
    path = Path(path)
    require(path.is_absolute() and path.resolve() == path and not any(
        p.is_symlink() for p in [path, *path.parents]), 'OFFICIAL_METADATA_PATH')
    fd = os.open(path, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
            and not before.st_mode & 0o077 and before.st_nlink == 1
            and 0 < before.st_size <= limit, 'OFFICIAL_METADATA_FILE')
        raw = stream.read(limit+1); after = os.fstat(stream.fileno())
    stamp = lambda x: (x.st_dev, x.st_ino, x.st_size, x.st_mtime_ns, x.st_ctime_ns)
    require(stamp(before) == stamp(after) == stamp(path.stat(follow_symlinks=False))
        and len(raw) == before.st_size, 'OFFICIAL_METADATA_CHANGED')
    return raw


def document(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            require(key not in value, 'OFFICIAL_DUPLICATE_JSON_KEY'); value[key] = item
        return value
    def invalid(_): raise ValueError('OFFICIAL_NONFINITE_JSON')
    value = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
    require(type(value) is dict, 'OFFICIAL_DOCUMENT')
    return value


def _new(path, value): tiny._write(path, tiny.packed(value))
def _sha(raw): return hashlib.sha256(raw).hexdigest()
def _now(): return datetime.now(timezone.utc).isoformat()


def _fetch(url, maximum, *, expected_sha=None, destination=None, expected_size=None):
    """One HTTPS origin, no redirects, explicit byte/time cap; no auto retries."""
    require(url.startswith('https://'), 'OFFICIAL_HTTPS_REQUIRED')
    started = time.monotonic(); chunks = []; size = 0; checksum = hashlib.sha256()
    stream = None
    try:
        if destination is not None:
            fd = os.open(destination, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
            stream = os.fdopen(fd, 'wb')
        request = urllib.request.Request(url, headers={'User-Agent':
            'TulsheDatasetImporter/1.0 (+https://github.com/arupcsedu/tulshe)'})
        with _open(request, timeout=20) as response:
            require(response.status == 200 and response.geturl() == url, 'OFFICIAL_HTTP_OR_REDIRECT')
            length = response.headers.get('Content-Length')
            require(length is None or length.isdigit() and int(length) <= maximum, 'OFFICIAL_DOWNLOAD_SIZE')
            if expected_size is not None:
                require(length is None or int(length) == expected_size, 'OFFICIAL_DOWNLOAD_SIZE')
            headers = {k: response.headers.get(k) for k in ['ETag', 'Last-Modified', 'x-amz-version-id']}
            while True:
                require(time.monotonic()-started <= CAPS['download_seconds'], 'OFFICIAL_DOWNLOAD_TIME')
                block = response.read(min(4*1024**2, maximum-size+1))
                if not block: break
                size += len(block); require(size <= maximum, 'OFFICIAL_DOWNLOAD_SIZE')
                checksum.update(block)
                if stream is None: chunks.append(block)
                else: stream.write(block)
        require(expected_size is None or size == expected_size, 'OFFICIAL_DOWNLOAD_SIZE')
        require(expected_sha is None or checksum.hexdigest() == expected_sha, 'OFFICIAL_DOWNLOAD_SHA')
        if stream is not None: stream.flush(); os.fsync(stream.fileno())
        return {'url': url, 'sha256': checksum.hexdigest(), 'size_bytes': size,
            'retrieved_at': _now(), 'http': headers}, b''.join(chunks)
    finally:
        if stream is not None: stream.close()


def snapshot_sources(root):
    root = tiny._root(root)
    folder = root/'source'; folder.mkdir(mode=0o700, exist_ok=True)
    require(not folder.is_symlink(), 'OFFICIAL_SOURCE_PATH')
    definitions = [('index.json', tiny.BASE_URL+'Kubric5D_index.json', INDEX_SHA),
        ('README.md', tiny.README_URL, README_SHA),
        ('NOTICE', tiny.README_URL.rsplit('/', 1)[0]+'/NOTICE', None),
        ('CC-BY-4.0.txt', tiny.LICENSE_URL, None)]
    definitions += [(split+'.sha256', tiny.BASE_URL+pin['archive']+'.sha256', None)
        for split, pin in SPLITS.items()]
    records = {}; payloads = {}
    for name, url, expected in definitions:
        path = folder/name; receipt = folder/(name+'.receipt.json')
        if path.exists():
            raw = read_private(path, CAPS['metadata_bytes']); value = document(read_private(receipt))
            require(value['url'] == url and value['sha256'] == _sha(raw)
                and value['size_bytes'] == len(raw), 'OFFICIAL_SOURCE_CHANGED')
            require(expected is None or _sha(raw) == expected, 'OFFICIAL_SOURCE_PIN')
        else:
            value, raw = _fetch(url, CAPS['metadata_bytes'], expected_sha=expected)
            tiny._write(path, raw); _new(receipt, value)
        payloads[name] = raw; records[name] = {**value, 'path': 'source/'+name}
    index = document(payloads['index.json'])
    require(index.get('dataset') == 'Kubric5D', 'OFFICIAL_INDEX_DATASET')
    for split, pin in SPLITS.items():
        entries = [a for a in index['archives'] if a['name'] == pin['archive']]
        require(len(entries) == 1, 'OFFICIAL_INDEX_ARCHIVE')
        entry = entries[0]
        require(entry['split'] == pin['publisher_split'] and entry['top_dir'] == pin['top']
            and entry['url'] == tiny.BASE_URL+pin['archive'] and entry['size'] == pin['size']
            and entry['sha256'] == pin['sha256'] and entry['scenes'] == {
                'first': f"scn{pin['first']:05d}", 'last': f"scn{pin['last']:05d}", 'count': pin['count']},
            'OFFICIAL_INDEX_PIN')
        require(payloads[split+'.sha256'].decode().strip().split() == [pin['sha256'], pin['archive']],
            'OFFICIAL_SIDECAR_PIN')
    return records


def test_inventory(sources):
    """Publisher metadata only: no test archive request, media or pose access."""
    pin = SPLITS['test']
    return {'schema_version': SCHEMA+'-sealed-test-inventory', 'source': pin,
        'group_ids': [f'scn{x:05d}' for x in range(pin['first'], pin['last']+1)],
        'sources': sources, 'archive_bytes_verified': False, 'media_accessed': False,
        'source_fingerprints_verified': False, 'final_cohort_frozen': False,
        'public_benchmark_exposure': 'scn09800-scn09863 appear in AnyViewBench; independent exposure review required.'}


def training_inventory(root, import_id, expected_manifest_digest):
    """Metadata only; never call Tiny.verify_import, which opens source media."""
    require(SHA.fullmatch(str(import_id)) and SHA.fullmatch(str(expected_manifest_digest)), 'OFFICIAL_TINY_PIN')
    folder = Path(root)/'imports'/import_id
    manifest = document(read_private(folder/'manifest.json', 1024**2))
    unsigned = {k: v for k, v in manifest.items() if k != 'manifest_digest'}
    require(tiny.digest(unsigned) == manifest.get('manifest_digest') == expected_manifest_digest
        and manifest.get('dataset_id') == tiny.DATASET_ID and manifest.get('import_id') == import_id
        and manifest.get('source', {}).get('sha256') == tiny.ARCHIVE_SHA256, 'OFFICIAL_TINY_MANIFEST')
    all_groups = {}; fingerprints = set(); video_hashes = set(); perceptual = []
    for split in ['train', 'validation', 'test']:
        entry = manifest['splits'][split]
        require(entry['records_file'] == f'imports/{import_id}/{split}.jsonl', 'OFFICIAL_TINY_RECORD_PATH')
        raw = read_private(folder/(split+'.jsonl'))
        require(_sha(raw) == entry['sha256'], 'OFFICIAL_TINY_RECORD_HASH')
        records = [document(line) for line in raw.splitlines()]; groups = {}
        for row in records:
            group = row['group_id']; require(re.fullmatch(r'scn[0-9]{5}', group) and int(group[3:]) < 9600
                and row['split'] == split and row['dataset_id'] == tiny.DATASET_ID, 'OFFICIAL_TINY_GROUP')
            fingerprint = row['provenance']['metadata_sha256']; require(SHA.fullmatch(fingerprint), 'OFFICIAL_TINY_FINGERPRINT')
            require(group not in groups or groups[group] == fingerprint, 'OFFICIAL_TINY_GROUP_ALIAS')
            groups[group] = fingerprint
            provenance = row['provenance']
            require(SHA.fullmatch(str(provenance.get('video_sha256')))
                and re.fullmatch(r'[a-f0-9]{16}', str(provenance.get('reference_dhash64'))), 'OFFICIAL_TINY_MEDIA_FINGERPRINT')
            video_hashes.add(provenance['video_sha256'])
            perceptual.append({'sample_id': row['sample_id'], 'group_id': group,
                'split': split, 'dhash64': provenance['reference_dhash64']})
        require(len(groups) == entry['groups'] and len(records) == entry['records']
            and not set(groups)&set(all_groups) and not set(groups.values())&fingerprints,
            'OFFICIAL_TINY_GROUP_ISOLATION')
        all_groups.update(groups); fingerprints.update(groups.values())
    require(len(all_groups) == 100, 'OFFICIAL_TINY_100_GROUPS')
    return {'manifest_digest': expected_manifest_digest, 'import_id': import_id,
        'all_previously_designated_groups': sorted(all_groups), 'source_fingerprints': sorted(fingerprints),
        'video_sha256': sorted(video_hashes), 'perceptual_fingerprints': perceptual,
        'metadata_only': True, 'training_media_opened': False}


def _test_admission(authorize_test, sources):
    require(callable(authorize_test), 'OFFICIAL_TEST_CANONICAL_ADMISSION_REQUIRED')
    inventory_digest = tiny.digest(test_inventory(sources))
    groups = test_inventory(sources)['group_ids']
    # This is an internal canonical DB resolver, never a JSON/HTTP authority
    # flag. It must commit the actual held-out fence before returning.
    record = authorize_test(official_evaluation_manifest_digest=inventory_digest, group_ids=groups)
    require(type(record) is dict and record.get('schema_version') == 'ltx-canonical-heldout-read-admission-v1'
        and record.get('official_evaluation_manifest_digest') == inventory_digest
        and record.get('group_ids') == groups and record.get('recorded_before_read') is True
        and all(SHA.fullmatch(str(record.get(k))) for k in ['cohort_digest', 'receipt_sha256'])
        and type(record.get('campaign_id')) is str and record['campaign_id']
        and type(record.get('head_epoch')) is int and record['head_epoch'] > 0,
        'OFFICIAL_TEST_CANONICAL_ADMISSION_BINDING')
    return record


def _download_split(root, split, *, authorize_test=None):
    require(split in SPLITS, 'OFFICIAL_SPLIT_SCOPE')
    root = tiny._root(root); pin = SPLITS[split]; sources = snapshot_sources(root)
    admission = _test_admission(authorize_test, sources) if split == 'test' else None
    downloads = root/'downloads'; downloads.mkdir(mode=0o700, exist_ok=True)
    require(not downloads.is_symlink(), 'OFFICIAL_DOWNLOAD_PATH')
    target = downloads/pin['archive']
    require(not target.is_symlink(), 'OFFICIAL_DOWNLOAD_PATH')
    if target.exists():
        require(target.stat().st_size == pin['size'] and tiny.file_sha(tiny._path(root, 'downloads/'+pin['archive'])) == pin['sha256'], 'OFFICIAL_ARCHIVE_PIN')
    else:
        require(pin['size'] <= CAPS['archive_bytes'] and shutil.disk_usage(root).free >= CAPS['retained_bytes'], 'OFFICIAL_DISK_OR_ARCHIVE_CAP')
        partial = downloads/(pin['archive']+'.part')
        receipt, _ = _fetch(tiny.BASE_URL+pin['archive'], pin['size'], destination=partial,
            expected_sha=pin['sha256'], expected_size=pin['size'])
        partial.rename(target); _new(downloads/(split+'-download.json'), receipt)
    return {'archive_sha256': pin['sha256'], 'archive_size': pin['size'], 'sources': sources,
        'test_archive_requested': split == 'test', 'canonical_read_admission': admission, 'caps': CAPS}


def download_validation(root): return _download_split(root, 'validation')


def extract_validation(archive, destination, *, pin=None):
    pin = SPLITS['validation'] if pin is None else pin
    destination = Path(destination); require(not destination.exists() and not destination.is_symlink(), 'OFFICIAL_TARGET_EXISTS')
    destination.mkdir(mode=0o700); seen = set(); total = 0; files = {}
    try:
        with tarfile.open(archive, 'r:gz') as source:
            for member in source:
                rel = PurePosixPath(member.name); name = member.name.rstrip('/')
                require(rel.as_posix() == name and not rel.is_absolute() and '..' not in rel.parts
                    and rel.parts[0] == pin['top'] and name not in seen
                    and (member.isdir() or member.isfile()) and not getattr(member, 'sparse', None), 'OFFICIAL_UNSAFE_ARCHIVE')
                parts = rel.parts
                if len(parts) > 1:
                    require(re.fullmatch(r'scn[0-9]{5}', parts[1]) and pin['first'] <= int(parts[1][3:]) <= pin['last'], 'OFFICIAL_ARCHIVE_SPLIT_GROUP')
                legal = (len(parts) == 1 and member.isdir() or len(parts) == 2 and member.isdir()
                    or len(parts) == 3 and (member.isdir() and parts[2] in {'rgb', 'lowdim'} or member.isfile() and parts[2] == 'metadata.json')
                    or len(parts) == 4 and member.isfile() and ((parts[2] == 'rgb' and re.fullmatch(r'cam(?:0[0-9]|1[0-5])\.mp4', parts[3]))
                        or (parts[2] == 'lowdim' and re.fullmatch(r'cam(?:0[0-9]|1[0-5])\.npz', parts[3]))))
                require(legal, 'OFFICIAL_ARCHIVE_LAYOUT'); seen.add(name); total += member.size
                require(0 <= member.size <= CAPS['member_bytes'] and total <= CAPS['expanded_bytes']
                    and len(seen) <= CAPS['entries'], 'OFFICIAL_EXPANSION_CAP')
                path = destination.joinpath(*parts)
                if member.isdir(): path.mkdir(parents=True, mode=0o700, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                    incoming = source.extractfile(member); checksum = hashlib.sha256(); copied = 0
                    require(incoming is not None, 'OFFICIAL_ARCHIVE_MEMBER')
                    with incoming, path.open('xb') as output:
                        while block := incoming.read(4*1024**2):
                            copied += len(block); require(copied <= member.size, 'OFFICIAL_ARCHIVE_MEMBER_SIZE')
                            output.write(block); checksum.update(block)
                    require(copied == member.size, 'OFFICIAL_ARCHIVE_MEMBER_SIZE'); path.chmod(0o600)
                    files[name] = checksum.hexdigest()
        return {'entries': len(seen), 'expanded_bytes': total, 'files': files}
    except BaseException:
        shutil.rmtree(destination); raise


def import_validation(root, *, training_root, training_import_id, training_manifest_digest,
                      ffmpeg='ffmpeg', ffprobe='ffprobe', workers=4, progress=lambda *_: None):
    return _import_split(root, 'validation', training_root=training_root, training_import_id=training_import_id,
        training_manifest_digest=training_manifest_digest, ffmpeg=ffmpeg, ffprobe=ffprobe, workers=workers, progress=progress)


def import_sealed_test(root, *, authorize_test, **kwargs):
    """Internal only; canonical fence resolver is mandatory before any body read."""
    require(callable(authorize_test), 'OFFICIAL_TEST_CANONICAL_ADMISSION_REQUIRED')
    return _import_split(root, 'test', authorize_test=authorize_test, **kwargs)


def scene_metadata(raw, scene):
    metadata = document(raw)
    require(metadata.get('cameras') == [f'cam{i:02d}' for i in range(16)]
        and metadata.get('resolution') == [384, 576] and type(metadata.get('framerate')) is int
        and metadata['framerate'] in {10, 24} and metadata.get('num_frames') == 60
        and metadata.get('info', {}).get('raw_id') == scene
        and metadata.get('extrinsics') == {'transform': 'cam2world', 'metric': False}, 'OFFICIAL_METADATA_SCHEMA')
    return metadata


def _import_split(root, split, *, training_root, training_import_id, training_manifest_digest,
                  ffmpeg='ffmpeg', ffprobe='ffprobe', workers=4, progress=lambda *_: None, authorize_test=None):
    require(type(workers) is int and 1 <= workers <= 4, 'OFFICIAL_WORKERS')
    root = tiny._root(root); require(root != Path(training_root).resolve(), 'OFFICIAL_SEPARATE_ROOT_REQUIRED')
    with tiny._lock(root):
        started = time.monotonic()
        training = training_inventory(training_root, training_import_id, training_manifest_digest)
        downloaded = _download_split(root, split, authorize_test=authorize_test); pin = SPLITS[split]
        importer_sha = tiny.file_sha(__file__)
        identity = tiny.digest({'schema': SCHEMA, 'archive': pin['sha256'], 'importer_sha256': importer_sha,
            'training_manifest_digest': training_manifest_digest})
        imports = root/'imports'; imports.mkdir(mode=0o700, exist_ok=True); require(not imports.is_symlink(), 'OFFICIAL_PATH_SCOPE')
        final = imports/identity
        if final.exists(): return verify_manifest(root, identity)
        staging = root/('.building-'+identity); require(not staging.exists(), 'OFFICIAL_ORIGINAL_STAGING_EXISTS')
        staging.mkdir(mode=0o700); raw = staging/'raw'
        try:
            extracted = extract_validation(root/'downloads'/pin['archive'], raw)
            scenes = sorted((raw/pin['top']).iterdir())
            require([p.name for p in scenes] == [f'scn{x:05d}' for x in range(pin['first'], pin['last']+1)], 'OFFICIAL_COMPLETE_SCENES')
            (staging/'references').mkdir(mode=0o700); jobs = []
            for scene in scenes:
                metadata_raw = read_private(scene/'metadata.json', CAPS['metadata_bytes'])
                metadata = scene_metadata(metadata_raw, scene.name)
                require(scene.name not in training['all_previously_designated_groups']
                    and _sha(metadata_raw) not in training['source_fingerprints'], 'OFFICIAL_TINY_LEAKAGE')
                jobs.extend((scene, camera, _sha(metadata_raw), metadata['framerate']) for camera in metadata['cameras'])
            def one(job):
                scene, camera, fingerprint, metadata_rate = job; sample = scene.name+'-'+camera
                video = scene/'rgb'/(camera+'.mp4'); pose = scene/'lowdim'/(camera+'.npz')
                observation = camera_observations(pose, camera)
                reference = staging/'references'/(sample+'.png')
                phash, rate = tiny._media(video, reference, ffmpeg, ffprobe)
                require(reference.stat().st_size <= CAPS['reference_bytes'], 'OFFICIAL_REFERENCE_CAP')
                rel = lambda p: f'imports/{identity}/'+str(p.relative_to(staging))
                caption = 'A computer-rendered scene containing multiple objects. '+observation['caption']
                return {'dataset_id': tiny.DATASET_ID, 'evaluation_version': CAMPAIGN_VERSION,
                    'sample_id': sample, 'group_id': scene.name, 'split': split,
                    'source_split': 'official_'+split, 'video': rel(video), 'pose': rel(pose), 'reference': rel(reference),
                    'caption_minimal': 'A computer-rendered scene containing multiple objects.',
                    'caption_structured': caption, 'caption': caption,
                    'caption_review_status': 'geometry_only_pending_visual_review',
                    'width': 576, 'height': 384, 'num_frames': 60, 'frame_rate': metadata_rate,
                    'container_frame_rate': rate, 'publisher_readme_frame_rate': 24,
                    'timing_policy': 'preserve-publisher-per-scene-metadata-clock-and-container-clock-without-resampling',
                    'timing_review_status': 'pending_independent_review_of_readme_24hz_vs_source_metadata_and_container',
                    'timestamps': [i/metadata_rate for i in range(60)], 'camera': observation,
                    'camera_windows': {str(n): camera_observations(pose, camera, frame_count=n) for n in [17, 49]},
                    'provenance': {'archive_sha256': pin['sha256'], 'metadata_sha256': fingerprint,
                        'video_sha256': tiny.file_sha(video), 'pose_sha256': tiny.file_sha(pose),
                        'reference_sha256': tiny.file_sha(reference), 'reference_frame_index': 0, 'reference_dhash64': phash}}
            rows = []
            with ThreadPoolExecutor(max_workers=workers) as pool:
                # At most one job per worker is in flight. On a deadline/error,
                # no remaining corpus-wide batch is queued in the executor.
                for offset in range(0, len(jobs), workers):
                    require(time.monotonic()-started <= CAPS['import_seconds'], 'OFFICIAL_IMPORT_TIME_CAP')
                    for future in [pool.submit(one, job) for job in jobs[offset:offset+workers]]:
                        rows.append(future.result()); progress(len(rows), len(jobs))
            rows.sort(key=lambda x: x['sample_id']); raw_records = b''.join(tiny.packed(x)+b'\n' for x in rows)
            tiny._write(staging/(split+'.jsonl'), raw_records)
            test = test_inventory(downloaded['sources']); _new(staging/'sealed-test-inventory.json', test)
            manifest = {'schema_version': SCHEMA, 'campaign_version': CAMPAIGN_VERSION,
                'dataset_id': tiny.DATASET_ID, 'import_id': identity, 'official_split': split,
                'status': 'validated_development_evaluation' if split == 'validation' else 'validated_sealed_evaluation',
                'importer_sha256': importer_sha, 'training': training, 'source': {**pin,
                    'url': tiny.BASE_URL+pin['archive'], 'repository_revision': tiny.REPOSITORY_REVISION,
                    'license': 'CC-BY-4.0', 'documents': downloaded['sources']}, 'caps': CAPS,
                'evaluation': {'groups': 200, 'records': 3200, 'records_file': f'imports/{identity}/{split}.jsonl',
                    'sha256': _sha(raw_records), 'all_media_decoded': True, 'all_pose_arrays_validated': True,
                    'group_ids': sorted({x['group_id'] for x in rows}), 'source_fingerprints': sorted({x['provenance']['metadata_sha256'] for x in rows})},
                'raw_inventory': extracted, 'sealed_test_inventory_sha256': tiny.digest(test),
                'rights': {'publisher_data_license': 'CC-BY-4.0', 'attribution_required': True,
                    'source_rights_review_status': 'pending_independent_review', 'distribution_approved': False},
                'revocation_policy': 'Local append-only import revocations block verification and every derived admission; snapshot does not assert future removal status.',
                'canonical_read_admission': downloaded['canonical_read_admission'],
                'test_archive_downloaded': split == 'test', 'test_media_opened': split == 'test',
                'training_ready': False, 'metric_qualified': False, 'cohort_frozen': False, 'release_qualified': False}
            require(tiny.file_sha(__file__) == importer_sha, 'OFFICIAL_IMPORTER_CHANGED')
            require(sum(p.stat().st_size for p in root.rglob('*') if p.is_file()) <= CAPS['retained_bytes'], 'OFFICIAL_RETAINED_CAP')
            manifest['manifest_digest'] = tiny.digest(manifest); _new(staging/'manifest.json', manifest)
            staging.rename(final)
            return verify_manifest(root, identity)
        except BaseException:
            shutil.rmtree(staging); raise


def verify_manifest(root, import_id, *, expected_manifest_digest=None):
    """Metadata-only verifier suitable before planning; does not reopen media."""
    root = tiny._root(root, create=False); require(SHA.fullmatch(str(import_id)), 'OFFICIAL_IMPORT_ID')
    folder = root/'imports'/import_id; value = document(read_private(folder/'manifest.json', 4*1024**2))
    unsigned = {k: v for k, v in value.items() if k != 'manifest_digest'}
    require(value.get('schema_version') == SCHEMA and value.get('import_id') == import_id
        and tiny.digest(unsigned) == value.get('manifest_digest') and (expected_manifest_digest is None
            or value['manifest_digest'] == expected_manifest_digest), 'OFFICIAL_MANIFEST_PIN')
    split = value.get('official_split'); require(split in SPLITS, 'OFFICIAL_MANIFEST_SPLIT')
    pin = SPLITS[split]
    require(value['dataset_id'] == tiny.DATASET_ID and value['campaign_version'] == CAMPAIGN_VERSION
        and all(value['source'][k] == v for k, v in pin.items()) and value['release_qualified'] is False
        and value['test_media_opened'] is (split == 'test'), 'OFFICIAL_MANIFEST_SCOPE')
    require(value['importer_sha256'] in KNOWN_IMPORTER_SHA256|{tiny.file_sha(__file__)}, 'OFFICIAL_IMPORTER_VERSION')
    require(tiny.digest({'schema': SCHEMA, 'archive': pin['sha256'], 'importer_sha256': value['importer_sha256'],
        'training_manifest_digest': value['training']['manifest_digest']}) == import_id, 'OFFICIAL_IMPORT_ID_BINDING')
    revocations = root/'revocations'
    if revocations.exists():
        require(not revocations.is_symlink(), 'OFFICIAL_REVOCATION_PATH')
        for entry in revocations.iterdir():
            revoked = document(read_private(entry, 65536))
            require(revoked.get('schema_version') == SCHEMA+'-revocation', 'OFFICIAL_REVOCATION_RECORD')
            require(revoked.get('import_id') != import_id, 'OFFICIAL_IMPORT_REVOKED')
    entry = value['evaluation']; require(entry['records_file'] == f'imports/{import_id}/{split}.jsonl', 'OFFICIAL_RECORD_PATH')
    raw = read_private(folder/(split+'.jsonl')); require(_sha(raw) == entry['sha256'], 'OFFICIAL_RECORD_HASH')
    rows = [document(line) for line in raw.splitlines()]
    groups = sorted({x['group_id'] for x in rows})
    require(len(rows) == entry['records'] == 3200 and len({x['sample_id'] for x in rows}) == 3200
        and groups == entry['group_ids'] == [f'scn{x:05d}' for x in range(pin['first'], pin['last']+1)]
        and entry['groups'] == 200 and all(x['split'] == split and x['source_split'] == 'official_'+split
            and x['dataset_id'] == tiny.DATASET_ID for x in rows), 'OFFICIAL_RECORD_IDENTITIES')
    grouped = {}
    for row in rows:
        group = row['group_id']; sample = row['sample_id']; camera = sample.removeprefix(group+'-')
        require(re.fullmatch(r'cam(?:0[0-9]|1[0-5])', camera) and sample == group+'-'+camera
            and row['video'] == f'imports/{import_id}/raw/{pin["top"]}/{group}/rgb/{camera}.mp4'
            and row['pose'] == f'imports/{import_id}/raw/{pin["top"]}/{group}/lowdim/{camera}.npz'
            and row['reference'] == f'imports/{import_id}/references/{sample}.png'
            and row['provenance']['archive_sha256'] == pin['sha256'], 'OFFICIAL_RECORD_PATH_SCOPE')
        fingerprint = row['provenance']['metadata_sha256']; require(SHA.fullmatch(str(fingerprint)), 'OFFICIAL_FINGERPRINT')
        group_value = grouped.setdefault(group, {'fingerprint': fingerprint, 'samples': set()})
        require(group_value['fingerprint'] == fingerprint, 'OFFICIAL_GROUP_ALIAS')
        group_value['samples'].add(camera)
    require(all(x['samples'] == {f'cam{i:02d}' for i in range(16)} for x in grouped.values())
        and len({x['fingerprint'] for x in grouped.values()}) == 200
        and sorted(x['fingerprint'] for x in grouped.values()) == entry['source_fingerprints']
        and not set(groups)&set(value['training']['all_previously_designated_groups'])
        and not set(entry['source_fingerprints'])&set(value['training']['source_fingerprints']), 'OFFICIAL_GROUP_ISOLATION')
    test = document(read_private(folder/'sealed-test-inventory.json', 1024**2))
    require(tiny.digest(test) == value['sealed_test_inventory_sha256'] and test['media_accessed'] is False
        and test['archive_bytes_verified'] is False, 'OFFICIAL_TEST_SEAL')
    for source in value['source']['documents'].values():
        require(_sha(read_private(tiny._path(root, source['path']), CAPS['metadata_bytes'])) == source['sha256'], 'OFFICIAL_SOURCE_CHANGED')
    return value


def audit_cross_import_overlap(training_root, training_import_id, training_manifest_digest,
                              evaluation_root, evaluation_import_id, evaluation_manifest_digest):
    """Compare already-recorded RGB/metadata/dHash values, never source pixels."""
    training = training_inventory(training_root, training_import_id, training_manifest_digest)
    evaluation = verify_manifest(evaluation_root, evaluation_import_id,
        expected_manifest_digest=evaluation_manifest_digest)
    entry = evaluation['evaluation']
    raw = read_private(Path(evaluation_root)/entry['records_file'])
    rows = [document(line) for line in raw.splitlines()]
    exact = []; candidates = []; count = 0; candidate_digest = hashlib.sha256()
    prior = [(row, int(row['dhash64'], 16)) for row in training['perceptual_fingerprints']]
    for row in rows:
        if row['provenance']['video_sha256'] in training['video_sha256']: exact.append(row['sample_id'])
        current = int(row['provenance']['reference_dhash64'], 16)
        for previous, fingerprint in prior:
            distance = (current ^ fingerprint).bit_count()
            if distance <= 4:
                pair = {'tiny_sample_id': previous['sample_id'], 'tiny_split': previous['split'],
                    'official_sample_id': row['sample_id'], 'hamming_distance': distance}
                candidate_digest.update(tiny.packed(pair)+b'\n'); count += 1
                if len(candidates) < 1000: candidates.append(pair)
    body = {'schema_version': SCHEMA+'-cross-import-overlap-v1',
        'training_manifest_digest': training_manifest_digest, 'evaluation_manifest_digest': evaluation_manifest_digest,
        'official_records_sha256': entry['sha256'], 'tiny_media_reopened': False,
        'scene_id_overlap': sorted(set(entry['group_ids'])&set(training['all_previously_designated_groups'])),
        'metadata_fingerprint_overlap': sorted(set(entry['source_fingerprints'])&set(training['source_fingerprints'])),
        'exact_rgb_file_overlap_count': len(exact), 'exact_rgb_overlap_sample_ids': exact,
        'first_frame_dhash_hamming_threshold': 4, 'perceptual_candidate_pairs': count,
        'perceptual_candidate_pairs_digest': candidate_digest.hexdigest(), 'candidate_examples': candidates,
        'examples_truncated': count > len(candidates), 'perceptual_review_complete': count == 0,
        'source_object_asset_independence': 'not_verified_from_published_metadata',
        'independence_from_tiny_verified': False,
        'limits': 'Exact hash separation and first-frame similarity flags do not prove perceptual or object independence. Near matches require independent review; no training pixel, pose or reference file was opened.'}
    body['audit_digest'] = tiny.digest(body)
    return body


def revoke(root, import_id, reason_code, *, notice_url):
    require(SHA.fullmatch(str(import_id)) and re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', reason_code)
        and notice_url.startswith('https://'), 'OFFICIAL_REVOCATION_INPUT')
    root = tiny._root(root); folder = root/'revocations'; folder.mkdir(mode=0o700, exist_ok=True)
    require(not folder.is_symlink(), 'OFFICIAL_REVOCATION_PATH')
    record = {'schema_version': SCHEMA+'-revocation', 'import_id': import_id,
        'reason_code': reason_code, 'notice_url': notice_url, 'recorded_at': _now(), 'future_use_blocked': True}
    _new(folder/(tiny.digest(record)+'.json'), record)
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['sources', 'download-validation', 'import-validation', 'verify'])
    parser.add_argument('--root', type=Path, required=True); parser.add_argument('--import-id')
    parser.add_argument('--training-root', type=Path); parser.add_argument('--training-import-id')
    parser.add_argument('--training-manifest-digest'); parser.add_argument('--ffmpeg', default='ffmpeg'); parser.add_argument('--ffprobe', default='ffprobe')
    args = parser.parse_args(argv)
    if args.action == 'sources': result = {'sources': snapshot_sources(args.root), 'test_archive_requested': False}
    elif args.action == 'download-validation': result = download_validation(args.root)
    elif args.action == 'verify': result = verify_manifest(args.root, args.import_id)
    else: result = import_validation(args.root, training_root=args.training_root,
        training_import_id=args.training_import_id, training_manifest_digest=args.training_manifest_digest,
        ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
        progress=lambda i, n: print(json.dumps({'validated': i, 'total': n}), flush=True) if i%100 == 0 else None)
    if args.action in {'import-validation', 'verify'}:
        result = {k: result[k] for k in ['schema_version', 'import_id', 'manifest_digest', 'official_split', 'status', 'release_qualified']}
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__': main()
