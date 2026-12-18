"""Conservative camera observations from Kubric's published cam2world arrays.

These labels describe numerical motion, not a recovered original generator
trajectory name. World-space distances are not meters; metadata says metric=false.
"""
import math
from pathlib import Path
import zipfile


def camera_observations(path, camera_id, *, frame_count=60):
    import numpy as np
    if type(frame_count) is not int or frame_count not in {17, 49, 60}:
        raise ValueError('KUBRIC_CAMERA_WINDOW')
    with zipfile.ZipFile(path) as zipped:
        if (len(zipped.infolist()) != 4 or
                sum(x.file_size for x in zipped.infolist()) > 2 * 1024 * 1024):
            raise ValueError('KUBRIC_CAMERA_ARCHIVE_BOUNDS')
    with np.load(Path(path), allow_pickle=False) as arrays:
        if set(arrays.files) != {'intrinsics', 'extrinsics', 'camera', 'timestep'}:
            raise ValueError('KUBRIC_CAMERA_KEYS')
        k, e, ids, ticks = (arrays[x] for x in ('intrinsics', 'extrinsics', 'camera', 'timestep'))
    if (k.shape != (60, 3, 3) or e.shape != (60, 4, 4)
            or ids.shape != (60,) or ticks.shape != (60,)
            or not np.array_equal(ticks, np.arange(60)) or not np.all(ids == camera_id)
            or not np.isfinite(k).all() or not np.isfinite(e).all()
            or not np.all(k[:, (0, 1), (0, 1)] > 0)
            or not np.allclose(k[:, 2], [0, 0, 1], atol=1e-6)
            or not np.allclose(e[:, 3], [0, 0, 0, 1], atol=1e-6)):
        raise ValueError('KUBRIC_CAMERA_SCHEMA')
    rotation = e[:, :3, :3]
    if (not np.allclose(rotation @ rotation.transpose(0, 2, 1), np.eye(3), atol=1e-3)
            or not np.allclose(np.linalg.det(rotation), 1, atol=1e-3)):
        raise ValueError('KUBRIC_CAMERA_ROTATION')
    k, e, rotation = k[:frame_count], e[:frame_count], rotation[:frame_count]
    p = e[:, :3, 3]; radius = np.linalg.norm(p, axis=1)
    if np.any(radius <= 1e-8):
        raise ValueError('KUBRIC_CAMERA_ORIGIN')
    path_length = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
    displacement = float(np.linalg.norm(p[-1] - p[0]))
    radial_delta = float(radius[-1] - radius[0])
    azimuth = np.unwrap(np.arctan2(p[:, 1], p[:, 0]))
    azimuth_delta = math.degrees(float(azimuth[-1] - azimuth[0]))
    elevation_delta = float(p[-1, 2] - p[0, 2])
    relative = rotation[0].T @ rotation[-1]
    orientation_delta = math.degrees(math.acos(float(np.clip((np.trace(relative) - 1) / 2, -1, 1))))
    focal_ratio = float(k[-1, 0, 0] / k[0, 0, 0])
    radius_scale = float(np.median(radius)); relative_path = path_length / radius_scale
    if relative_path < .001 and orientation_delta < .1 and abs(focal_ratio - 1) < .001:
        kind = 'static'; words = ['The camera remains stationary with a fixed view.']
    else:
        words = []
        if abs(azimuth_delta) >= 2:
            words.append('The camera moves ' + ('counterclockwise' if azimuth_delta > 0 else 'clockwise')
                         + ' around the scene when viewed from above.')
        if abs(radial_delta) / radius_scale >= .02:
            words.append('The camera moves ' + ('farther from' if radial_delta > 0 else 'closer to') + ' the scene origin.')
        if abs(elevation_delta) / radius_scale >= .02:
            words.append('The camera ' + ('rises' if elevation_delta > 0 else 'descends') + ' in world coordinates.')
        if abs(focal_ratio - 1) >= .02:
            words.append('The focal length ' + ('increases' if focal_ratio > 1 else 'decreases') + ' during the shot.')
        if not words:
            words = ['The camera changes position or orientation along a subtle path.']
        is_radial = abs(radial_delta) / radius_scale >= .02
        is_angular = abs(azimuth_delta) >= 2
        is_vertical = abs(elevation_delta) / radius_scale >= .02
        kind = ('orbit' if is_angular and not is_radial and not is_vertical else
                'radial' if is_radial and not is_angular and not is_vertical else
                'elevate' if is_vertical and not is_angular and not is_radial else 'mixed')
    return {'convention': 'cam2world', 'metric': False,
            'frame_start': 0, 'frame_count': frame_count,
            'method_id': 'kubric-pose-observations-v1', 'motion_class': kind,
            'generator_trajectory_type': None, 'caption': ' '.join(words),
            'path_length_world_units': path_length, 'displacement_world_units': displacement,
            'radial_delta_world_units': radial_delta, 'azimuth_delta_degrees': azimuth_delta,
            'elevation_delta_world_units': elevation_delta, 'orientation_delta_degrees': orientation_delta,
            'focal_length_ratio': focal_ratio,
            'limitations': ['Geometry labels require visual/caption review.',
                           'No numeric trajectory conditioning is supplied.',
                           'Generator motion type and object identities are not published.']}
