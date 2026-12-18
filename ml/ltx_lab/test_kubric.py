"""Meaningful import boundaries: hostile archives, split isolation and geometry."""
import io
import json
from pathlib import Path
import tarfile

import pytest
try:
    import numpy as np
except ImportError:
    np = None

from . import kubric
from .kubric_camera import camera_observations


def archive(path, entries):
    with tarfile.open(path, 'w:gz') as output:
        for name, kind, raw in entries:
            info = tarfile.TarInfo(name); info.type = kind
            if kind == tarfile.REGTYPE:
                info.size = len(raw); output.addfile(info, io.BytesIO(raw))
            else:
                info.linkname = '/etc/passwd'; output.addfile(info)


@pytest.mark.parametrize('name,kind', [('../escape', tarfile.REGTYPE),
    ('/absolute', tarfile.REGTYPE), ('Kubric5D_tiny/link', tarfile.SYMTYPE),
    ('Kubric5D_tiny/hard', tarfile.LNKTYPE), ('Kubric5D_tiny/fifo', tarfile.FIFOTYPE),
    ('another-dataset/data', tarfile.REGTYPE)])
def test_hostile_archive_never_escapes_or_leaves_partial(tmp_path, name, kind):
    source = tmp_path / 'evil.tar.gz'; destination = tmp_path / 'new'
    archive(source, [(name, kind, b'hostile')])
    with pytest.raises(ValueError, match='UNSAFE_ARCHIVE'):
        kubric.safe_extract(source, destination)
    assert not destination.exists()
    assert not (tmp_path / 'escape').exists()


def test_duplicate_members_rejected(tmp_path):
    source = tmp_path / 'dupe.tar.gz'
    archive(source, [('Kubric5D_tiny/a', tarfile.REGTYPE, b'first'),
                     ('Kubric5D_tiny/a', tarfile.REGTYPE, b'second')])
    with pytest.raises(ValueError, match='UNSAFE_ARCHIVE'):
        kubric.safe_extract(source, tmp_path / 'new')


def test_safe_extraction_hashes_actual_bytes(tmp_path):
    source = tmp_path / 'valid.tar.gz'
    archive(source, [('Kubric5D_tiny/scn00000/metadata.json', tarfile.REGTYPE, b'{}')])
    receipt = kubric.safe_extract(source, tmp_path / 'new')
    path = tmp_path / 'new/Kubric5D_tiny/scn00000/metadata.json'
    assert path.read_bytes() == b'{}'
    assert receipt['files'][str(path.relative_to(tmp_path / 'new'))] == kubric.file_sha(path)
    assert path.stat().st_mode & 0o777 == 0o600


def test_scene_split_deterministic_and_grouped():
    scenes = [f'scn{i:05}' for i in range(100)]
    split = kubric.split_scenes(scenes)
    assert split == kubric.split_scenes(list(reversed(scenes)))
    assert {key: list(split.values()).count(key) for key in set(split.values())} == {
        'train': 70, 'validation': 15, 'test': 15}
    with pytest.raises(ValueError): kubric.split_scenes(scenes + [scenes[0]])


def camera_file(path, positions=None, **changes):
    intrinsics = np.tile(np.array([[400., 0, 288], [0, 400, 192], [0, 0, 1]]), (60, 1, 1))
    extrinsics = np.tile(np.eye(4), (60, 1, 1)); extrinsics[:, 0, 3] = 10
    if positions is not None: extrinsics[:, :3, 3] = positions
    values = {'camera': np.array(['cam00'] * 60), 'timestep': np.arange(60),
              'intrinsics': intrinsics, 'extrinsics': extrinsics}
    values.update(changes); np.savez(path, **values)


@pytest.mark.skipif(np is None, reason='Optional NumPy importer dependency is absent')
def test_camera_static_observation(tmp_path):
    path = tmp_path / 'cam.npz'; camera_file(path)
    result = camera_observations(path, 'cam00')
    assert result['motion_class'] == 'static'
    assert result['metric'] is False
    assert result['generator_trajectory_type'] is None


@pytest.mark.skipif(np is None, reason='Optional NumPy importer dependency is absent')
def test_camera_radial_and_orbit_are_separate(tmp_path):
    path = tmp_path / 'cam.npz'
    camera_file(path, np.column_stack([np.linspace(10, 8, 60), np.zeros(60), np.zeros(60)]))
    assert camera_observations(path, 'cam00')['motion_class'] == 'radial'
    assert 'closer' in camera_observations(path, 'cam00')['caption']
    angles = np.linspace(0, .3, 60)
    camera_file(path, np.column_stack([10 * np.cos(angles), 10 * np.sin(angles), np.zeros(60)]))
    result = camera_observations(path, 'cam00')
    assert result['motion_class'] == 'orbit'
    assert 'counterclockwise' in result['caption']


@pytest.mark.skipif(np is None, reason='Optional NumPy importer dependency is absent')
def test_nonrotation_or_nonfinite_pose_rejected(tmp_path):
    path = tmp_path / 'cam.npz'
    e = np.tile(np.eye(4), (60, 1, 1)); e[:, 0, 0] = 2
    camera_file(path, extrinsics=e)
    with pytest.raises(ValueError, match='ROTATION'): camera_observations(path, 'cam00')
    e[:, 0, 0] = np.nan; camera_file(path, extrinsics=e)
    with pytest.raises(ValueError, match='SCHEMA'): camera_observations(path, 'cam00')


@pytest.mark.skipif(np is None, reason='Optional NumPy importer dependency is absent')
def test_frame_index_and_camera_identity_must_match(tmp_path):
    path = tmp_path / 'cam.npz'
    camera_file(path, timestep=np.arange(60) + 1)
    with pytest.raises(ValueError, match='SCHEMA'): camera_observations(path, 'cam00')
    camera_file(path)
    with pytest.raises(ValueError, match='SCHEMA'): camera_observations(path, 'cam01')


@pytest.mark.skipif(np is None, reason='Optional NumPy importer dependency is absent')
def test_motion_caption_uses_the_selected_window(tmp_path):
    path = tmp_path / 'cam.npz'
    positions = np.zeros((60, 3)); positions[:, 0] = 10
    positions[17:, 0] = np.linspace(10, 20, 43)
    camera_file(path, positions)
    assert camera_observations(path, 'cam00', frame_count=17)['motion_class'] == 'static'
    assert camera_observations(path, 'cam00', frame_count=49)['motion_class'] == 'radial'
    with pytest.raises(ValueError, match='WINDOW'):
        camera_observations(path, 'cam00', frame_count=0)


def test_perceptual_candidates_are_review_flags(tmp_path):
    rows = [{'sample_id': 'one', 'split': 'train', 'provenance': {
        'video_sha256': 'a' * 64, 'reference_dhash64': '0' * 16}},
        {'sample_id': 'two', 'split': 'test', 'provenance': {
        'video_sha256': 'b' * 64, 'reference_dhash64': '0' * 16}}]
    result = kubric._duplicate_audit(rows)
    assert result['exact_media_duplicates_across_splits'] == 0
    assert result['near_duplicate_review_complete'] is False
    rows[1]['provenance']['video_sha256'] = 'a' * 64
    assert kubric._duplicate_audit(rows)['exact_media_duplicates_across_splits'] == 1


def test_verify_does_not_create_missing_root(tmp_path):
    path = tmp_path / 'missing'
    with pytest.raises(ValueError, match='PRIVATE_ROOT'):
        kubric.verify_import(path, 'a' * 64)
    assert not path.exists()


def test_import_manifest_digest_and_path_tampering_rejected(tmp_path):
    tmp_path.chmod(0o700); folder = tmp_path / 'imports' / ('a' * 64); folder.mkdir(parents=True)
    (folder / 'manifest.json').write_text(json.dumps({'manifest_digest': 'b' * 64}))
    with pytest.raises(ValueError, match='MANIFEST_CHANGED'):
        kubric.verify_import(tmp_path, 'a' * 64)
    with pytest.raises(ValueError, match='IMPORT_ID'):
        kubric.verify_import(tmp_path, '../escape')


def test_live_symlink_paths_rejected(tmp_path):
    (tmp_path / 'reference').symlink_to('/etc/passwd')
    with pytest.raises(ValueError, match='PATH_SCOPE'):
        kubric._path(tmp_path, 'reference')
