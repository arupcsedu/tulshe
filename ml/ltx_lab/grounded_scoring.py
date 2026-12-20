"""Executable annotation-assisted methods; never a scientific certificate.

Static 3D anchors must describe the actual generated scene. Kubric source poses
or geometry do not establish that correspondence. Semantic observations require
independent frame inspection; this module contains no automatic vision detector.
All incoming annotations and frame hashes remain unauthenticated until a trusted
canonical adapter verifies their original records against retained output bytes.
"""
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import re
import sys

SCHEMA = 'ltx-grounded-observation-v1'
METHOD = 'ltx-annotation-assisted-geometry-constraints-temporal-v1'
SHA = re.compile(r'^[a-f0-9]{64}$')
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$')
COMMANDS = {'static', 'orbit_clockwise', 'orbit_counterclockwise', 'radial_in',
            'radial_out', 'elevate_up', 'elevate_down', 'focal_increase',
            'focal_decrease'}
DEFECTS = {'identity_change', 'geometry_morph', 'unprompted_cut',
           'unprompted_illumination', 'discontinuous_motion', 'texture_flicker'}
POLICY = {'minimum_anchors': 20, 'minimum_fit_anchors': 12,
          'minimum_holdout_anchors': 8, 'maximum_anchors': 128,
          'maximum_camera_frames': 240, 'maximum_frames': 240,
          'maximum_pixels': 1048576, 'maximum_reprojection_pixels': 2.,
          'maximum_projection_condition': 1e8, 'minimum_anchor_rank_ratio': .01,
          'minimum_nullspace_gap': 10., 'minimum_anchor_hull_fraction': .10,
          'maximum_skew_focal_ratio': .01, 'maximum_aspect_focal_ratio': 1.1,
          'focal_image_width_range': [.2, 8.],
          'radial_fraction': .03, 'elevation_fraction': .03, 'orbit_degrees': 3.,
          'focal_fraction': .03, 'static_orientation_degrees': .5,
          'decision_boundary_abstention_fraction': .1,
          'static_intrinsics_fraction': .01,
          'minimum_orbit_horizontal_radius_fraction': .1,
          'static_path_fraction': .005,
          'defect_severity_weights': {'minor': .25, 'major': .5, 'severe': 1.},
          'maximum_objects': 32, 'maximum_constraints': 64,
          'annotation_role': 'measurement_observer',
          'coordinate_frame': 'independent-world-z-up;right-handed;optical-x-right-y-down-z-forward',
          'generated_geometry_inherited_from_dataset': False,
          'same_clip_self_reconstruction_is_independent_world_reference': False,
          'independently_acquired_static_world_reference_required': True,
          'nonstatic_command_scope': 'net_displacement_not_path_fidelity',
          'automatic_semantic_detector_available': False,
          'qualified': False}


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(packed(value)).hexdigest()


def source_pins():
    root = Path(__file__).resolve().parents[2]
    names = ['ml/ltx_lab/grounded_scoring.py', 'ml/ltx_lab/scoring_study.py',
             'tools/ltx_grounded_scoring.py', 'tools/ltx_grounded_campaign.py', 'services/model_lab/grounded_runner.py',
             'services/model_lab/grounded-evaluation-requirements.txt',
             'services/model_lab/evaluation-requirements.txt','requirements.lock',
             'services/model_lab/evaluation_runner.py','services/api/model_lab_evaluation_inputs.py',
             'services/model_lab/evaluation_shapes.py',
             'services/api/crypto.py',
             'services/api/model_lab_metrics.py',
             'ml/ltx_lab/campaign_inputs.py','services/api/model_lab_cohorts.py',
             'services/api/model_lab_grounded_qualification.py',
             'services/api/migrations/066_grounded_metric_preregistration.sql']
    return {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names}


def require(value, reason):
    if not value:
        raise ValueError('GROUNDED_SCORING_'+reason)


def finite(value):
    return type(value) in {int, float} and math.isfinite(value)


def identity(value):
    return type(value) is str and ID.fullmatch(value) is not None


def _strings(values, maximum=32):
    return (type(values) is list and len(values) <= maximum
            and all(identity(v) for v in values) and len(set(values)) == len(values))


def selector(value):
    return type(value) is str and ':' in value and value.split(':',1)[0] in {'id','class'} and identity(value.split(':',1)[1])


def selected(obj, value):
    kind, label = value.split(':',1)
    return obj['id' if kind == 'id' else 'kind'] == label


def validate_constraints(constraints, n):
    """Validate request-side atoms without observations, media or placeholder hashes."""
    require(type(n) is int and 3 <= n <= POLICY['maximum_frames'], 'CONSTRAINT_FRAME_DOMAIN')
    require(type(constraints) is list and 1 <= len(constraints) <= POLICY['maximum_constraints'], 'CONSTRAINTS')
    require(len({c.get('id') for c in constraints if type(c) is dict}) == len(constraints), 'CONSTRAINT_IDENTITY')
    for c in constraints:
        require(type(c) is dict and set(c) == {'id', 'kind', 'subject', 'target', 'value', 'start', 'stop'}
                and identity(c['id']) and c['kind'] in {'exists', 'count', 'attribute', 'action', 'left_of', 'above', 'before'}
                and identity(c['subject']) and (c['target'] is None or identity(c['target']))
                and type(c['start']) is int and type(c['stop']) is int
                and 0 <= c['start'] < c['stop'] <= n, 'CONSTRAINT_SCHEMA')
        if c['kind'] == 'count':
            require(type(c['value']) is int and 0 <= c['value'] <= POLICY['maximum_objects'] and c['target'] is None, 'COUNT')
        elif c['kind'] in {'attribute', 'action'}:
            require(identity(c['value']) and c['target'] is None, 'PREDICATE')
        elif c['kind'] in {'left_of', 'above', 'before'}:
            require(c['target'] is not None and c['value'] is None and c['subject'] != c['target'], 'RELATION')
        else:
            require(c['target'] is None and c['value'] is None, 'EXISTENCE')
        require(c['kind'] == 'before' or selector(c['subject']), 'TYPED_SUBJECT_SELECTOR')
        if c['kind'] in {'left_of','above'}: require(selector(c['target']), 'TYPED_TARGET_SELECTOR')
    by_id = {c['id']:c for c in constraints}
    for c in constraints:
        if c['kind'] == 'before':
            require(c['subject'] in by_id and c['target'] in by_id
                    and all(by_id[k]['kind'] == 'action' for k in [c['subject'],c['target']]), 'ORDER_ACTION_BINDING')
    return constraints


def validate_packet(packet):
    fields = {'schema_version', 'binding', 'geometry', 'frame_hashes', 'timestamps',
              'provenance', 'camera', 'frames', 'constraints', 'requires_motion', 'defects'}
    require(type(packet) is dict and set(packet) == fields
            and packet['schema_version'] == SCHEMA, 'PACKET_SCHEMA')
    binding = packet['binding']
    ids = {'campaign_id', 'experiment_id', 'job_id', 'sample_id', 'group_id'}
    shas = {'artifact_sha256', 'prompt_sha256', 'settings_sha256', 'dataset_sha256',
            'decode_receipt_sha256', 'pts_sha256'}
    require(type(binding) is dict and set(binding) == ids | shas | {'seed', 'variant'}
            and all(identity(binding[k]) for k in ids)
            and all(type(binding[k]) is str and SHA.fullmatch(binding[k]) for k in shas)
            and type(binding['seed']) is int and 0 <= binding['seed'] < 2**31
            and binding['variant'] in {'baseline', 'candidate'}, 'ARTIFACT_BINDING')
    shape = packet['geometry']
    require(type(shape) is dict and set(shape) == {'width', 'height', 'frames'}
            and all(type(v) is int for v in shape.values())
            and 32 <= min(shape['width'], shape['height']) <= max(shape['width'], shape['height']) <= 2048
            and shape['width']*shape['height'] <= POLICY['maximum_pixels']
            and 3 <= shape['frames'] <= POLICY['maximum_frames'], 'GEOMETRY')
    n = shape['frames']
    require(type(packet['frame_hashes']) is list and len(packet['frame_hashes']) == n
            and all(type(v) is str and SHA.fullmatch(v) for v in packet['frame_hashes']), 'FRAME_HASHES')
    times = packet['timestamps']
    require(type(times) is list and len(times) == n and all(finite(t) and 0 <= t <= 600 for t in times)
            and all(a < b for a, b in zip(times, times[1:]))
            and digest(times) == binding['pts_sha256'], 'PTS_BINDING')
    provenance = packet['provenance']
    require(type(provenance) is dict and set(provenance) == {'observer_ids', 'role',
            'scene_reference_sha256', 'background_reference_sha256', 'prompt_plan_sha256',
            'observation_source_sha256'} and _strings(provenance['observer_ids'])
            and len(provenance['observer_ids']) >= 1 and provenance['role'] == POLICY['annotation_role']
            and all(type(provenance[k]) is str and SHA.fullmatch(provenance[k]) for k in
                    ['scene_reference_sha256', 'background_reference_sha256',
                     'prompt_plan_sha256', 'observation_source_sha256']), 'ANNOTATION_PROVENANCE')
    require(type(packet['frames']) is list and len(packet['frames']) == n
            and type(packet['requires_motion']) is bool, 'FRAME_COVERAGE')
    for i, frame in enumerate(packet['frames']):
        require(type(frame) is dict and set(frame) == {'index', 'observed', 'objects'}
                and type(frame['index']) is int and frame['index'] == i
                and type(frame['observed']) is bool and type(frame['objects']) is list
                and len(frame['objects']) <= POLICY['maximum_objects'], 'FRAME_OBSERVATION')
        require(frame['observed'] or not frame['objects'], 'UNOBSERVED_OBJECTS')
        object_ids = []
        for obj in frame['objects']:
            require(type(obj) is dict and set(obj) == {'id', 'kind', 'attributes', 'actions', 'box'}
                    and identity(obj['id']) and identity(obj['kind'])
                    and _strings(obj['attributes']) and _strings(obj['actions'])
                    and type(obj['box']) is list and len(obj['box']) == 4
                    and all(finite(x) and 0 <= x <= 1 for x in obj['box'])
                    and obj['box'][0] < obj['box'][2] and obj['box'][1] < obj['box'][3], 'OBJECT_OBSERVATION')
            object_ids.append(obj['id'])
        require(len(set(object_ids)) == len(object_ids), 'DUPLICATE_OBJECT')
    validate_constraints(packet['constraints'], n)
    require(type(packet['defects']) is list and len(packet['defects']) <= 128, 'DEFECTS')
    for d in packet['defects']:
        require(type(d) is dict and set(d) == {'kind', 'severity', 'start', 'stop', 'evidence_sha256'}
                and d['kind'] in DEFECTS and d['severity'] in POLICY['defect_severity_weights']
                and type(d['start']) is int and type(d['stop']) is int
                and 0 <= d['start'] < d['stop'] <= n
                and type(d['evidence_sha256']) is str and SHA.fullmatch(d['evidence_sha256']), 'TEMPORAL_DEFECT')
    return packet


def unavailable(reason, **raw):
    return {'value': None, 'status': 'abstained', 'reason': reason,
            'qualified': False, 'raw': raw}


def prompt_score(packet):
    """Evaluate planned counts, actor binding, relationships and event order."""
    validate_packet(packet)
    rows = []
    for constraint in packet['constraints']:
        c = constraint; frames = packet['frames'][c['start']:c['stop']]
        if not all(f['observed'] for f in frames):
            return unavailable('incomplete_semantic_frame_observations')
        if c['kind'] == 'before':
            # These subjects are action labels; strict completed-before-started
            # excludes simultaneous/reversed/overlapping actions.
            by_id = {a['id']:a for a in packet['constraints']}
            def occurrences(ident):
                atom = by_id[ident]
                return [f['index'] for f in frames if atom['start'] <= f['index'] < atom['stop']
                    and any(selected(o,atom['subject'])
                            and atom['value'] in o['actions'] for o in f['objects'])]
            a,b = occurrences(c['subject']),occurrences(c['target'])
            scores = [float(bool(a and b and max(a) < min(b)))]
        else:
            scores = []
            for frame in frames:
                subjects = [o for o in frame['objects'] if selected(o,c['subject'])]
                if c['kind'] == 'count': good = len(subjects) == c['value']
                elif c['kind'] == 'exists': good = bool(subjects)
                elif c['kind'] == 'attribute': good = bool(subjects) and all(c['value'] in o['attributes'] for o in subjects)
                elif c['kind'] == 'action': good = bool(subjects) and all(c['value'] in o['actions'] for o in subjects)
                else:
                    targets = [o for o in frame['objects'] if selected(o,c['target'])]
                    axis = 0 if c['kind'] == 'left_of' else 1
                    center = lambda o: (o['box'][axis]+o['box'][axis+2])/2
                    pairs = [(s,t) for s in subjects for t in targets if s['id'] != t['id']]
                    good = bool(pairs) and all(center(s) < center(t) for s,t in pairs)
                scores.append(float(good))
        rows.append({'id': c['id'], 'kind': c['kind'], 'satisfied_fraction': sum(scores)/len(scores)})
    return {'value': sum(r['satisfied_fraction'] for r in rows)/len(rows),
            'status': 'computed_annotation_assisted', 'reason': None, 'qualified': False,
            'raw': {'constraints': rows, 'automatic_semantic_detector_used': False,
                    'full_frame_observation_required': True}}


def temporal_score(packet):
    """Time-weight localized defects and reject exact freeze for moving briefs.

    A low RGB difference is not a temporal quality metric. Defects here require
    independently recorded frame-localized content observations. Repeated frame
    hashes establish only exact freezing; camera/illumination changes alone are
    not evidence of content motion or a defect.
    """
    validate_packet(packet)
    if not all(f['observed'] for f in packet['frames']):
        return unavailable('incomplete_temporal_frame_observations')
    times = packet['timestamps']; intervals = [b-a for a, b in zip(times, times[1:])]
    weights = intervals+[intervals[-1]]
    severity = [0.]*len(times)
    for defect in packet['defects']:
        amount = POLICY['defect_severity_weights'][defect['severity']]
        for i in range(defect['start'], defect['stop']): severity[i] = max(severity[i], amount)
    frozen = len(set(packet['frame_hashes'])) == 1
    score = 1-sum(a*b for a,b in zip(severity, weights))/sum(weights)
    if packet['requires_motion'] and frozen: score = 0.
    return {'value': score, 'status': 'computed_annotation_assisted', 'reason': None,
            'qualified': False, 'raw': {'annotated_defect_frames': sum(s > 0 for s in severity),
                'defects': deepcopy(packet['defects']), 'exact_whole_clip_freeze': frozen,
                'requires_motion': packet['requires_motion'],
                'unannotated_defects_cannot_be_detected': True}}


def _normalized_points(points, dimension):
    import numpy as np
    center = points.mean(axis=0); scale = math.sqrt(dimension)/float(np.linalg.norm(points-center, axis=1).mean())
    transform = np.eye(dimension+1); transform[:dimension,:dimension] *= scale
    transform[:dimension,-1] = -center*scale
    return (np.c_[points, np.ones(len(points))]@transform.T)[:,:dimension], transform


def recover_camera(world, pixels, fit_indices, size):
    """Normalized DLT with independent holdout anchors; unknown K is estimated."""
    import cv2
    import numpy as np
    cv2.setNumThreads(1); cv2.ocl.setUseOpenCL(False)
    world = np.asarray(world, dtype=float); pixels = np.asarray(pixels, dtype=float)
    require(world.ndim == 2 and world.shape[1:] == (3,) and pixels.shape == (len(world),2)
            and POLICY['minimum_anchors'] <= len(world) <= POLICY['maximum_anchors']
            and np.isfinite(world).all() and np.isfinite(pixels).all(), 'ANCHORS')
    require(type(fit_indices) is list and len(set(fit_indices)) == len(fit_indices)
            and all(type(i) is int and 0 <= i < len(world) for i in fit_indices)
            and len(fit_indices) >= POLICY['minimum_fit_anchors']
            and len(world)-len(fit_indices) >= POLICY['minimum_holdout_anchors'], 'ANCHOR_SPLIT')
    require(type(size) is list and len(size) == 2 and all(type(x) is int and 32 <= x <= 2048 for x in size)
            and size[0]*size[1] <= POLICY['maximum_pixels'], 'IMAGE_SIZE')
    width,height = size
    if not ((pixels[:,0] >= 0).all() and (pixels[:,0] < width).all()
            and (pixels[:,1] >= 0).all() and (pixels[:,1] < height).all()):
        return unavailable('anchor_outside_image')
    held = [i for i in range(len(world)) if i not in fit_indices]
    singular = np.linalg.svd(world[fit_indices]-world[fit_indices].mean(axis=0), compute_uv=False)
    if singular[-1] <= singular[0]*POLICY['minimum_anchor_rank_ratio']:
        return unavailable('coplanar_or_degenerate_world_anchors')
    for indices in [fit_indices,held]:
        hull = cv2.convexHull(pixels[indices].astype(np.float32))
        if cv2.contourArea(hull)/(width*height) < POLICY['minimum_anchor_hull_fraction']:
            return unavailable('insufficient_fit_or_holdout_image_support')
    x,t = _normalized_points(world[fit_indices],3); uv,s = _normalized_points(pixels[fit_indices],2)
    x = np.c_[x,np.ones(len(x))]; rows = []
    for point,(u,v) in zip(x,uv):
        rows.extend([np.r_[point,np.zeros(4),-u*point],np.r_[np.zeros(4),point,-v*point]])
    _,singular,vt = np.linalg.svd(np.asarray(rows), full_matrices=False)
    if singular[-2]/max(singular[-1],1e-15) < POLICY['minimum_nullspace_gap']:
        return unavailable('ambiguous_projective_fit')
    p = np.linalg.inv(s)@vt[-1].reshape(3,4)@t
    if np.linalg.cond(p[:,:3]) > POLICY['maximum_projection_condition']:
        return unavailable('ill_conditioned_camera')
    if np.linalg.det(p[:,:3]) < 0: p *= -1
    k,r,center,*_ = cv2.decomposeProjectionMatrix(p)
    k /= k[2,2]; center = (center[:3]/center[3]).reshape(3)
    if (not np.isfinite(k).all() or not np.isfinite(r).all() or not np.isfinite(center).all()
            or np.linalg.det(r) < .999 or k[0,0] <= 0 or k[1,1] <= 0):
        return unavailable('invalid_camera_decomposition')
    focal = (k[0,0]+k[1,1])/2
    if (not POLICY['focal_image_width_range'][0] <= focal/width <= POLICY['focal_image_width_range'][1]
            or abs(k[0,1])/focal > POLICY['maximum_skew_focal_ratio']
            or max(k[0,0]/k[1,1],k[1,1]/k[0,0]) > POLICY['maximum_aspect_focal_ratio']
            or not .1*width <= k[0,2] <= .9*width or not .1*height <= k[1,2] <= .9*height):
        return unavailable('outside_reviewed_pinhole_intrinsics_domain')
    camera = (world-center)@r.T
    if not (camera[:,2] > 0).all(): return unavailable('anchor_behind_camera')
    projected = camera@k.T; projected = projected[:,:2]/projected[:,2:]
    residual = np.linalg.norm(projected-pixels,axis=1)
    if residual.max() > POLICY['maximum_reprojection_pixels']:
        return unavailable('fit_or_heldout_anchor_reprojection_failed', maximum_pixels=float(residual.max()))
    return {'value': None, 'status': 'recovered_annotation_assisted', 'qualified': False,
            'intrinsics': k.tolist(), 'world_to_optical_rotation': r.tolist(),
            'world_camera_center': center.tolist(), 'raw': {'fit_anchors': len(fit_indices),
                'holdout_anchors': len(held), 'maximum_reprojection_pixels': float(residual.max()),
                'holdout_maximum_pixels': float(residual[held].max()),
                'unknown_intrinsics_estimated_from_independent_3D_anchors': True}}


def camera_score(packet):
    import numpy as np
    validate_packet(packet); c = packet['camera']
    if c is None: return unavailable('independent_same_scene_static_3D_correspondences_unavailable')
    fields = {'world_points', 'pixel_points', 'fit_indices', 'frame_indices', 'subject_anchor',
              'requested_commands', 'same_scene_reference_sha256', 'static_anchor_reference_sha256'}
    require(type(c) is dict and set(c) == fields and _strings(c['requested_commands'])
            and 1 <= len(c['requested_commands']) <= 4 and set(c['requested_commands']) <= COMMANDS
            and all(type(c[k]) is str and SHA.fullmatch(c[k]) for k in
                    ['same_scene_reference_sha256','static_anchor_reference_sha256']), 'CAMERA_SCHEMA')
    commands=set(c['requested_commands'])
    require(('static' not in commands or len(commands)==1)
        and not any(pair <= commands for pair in [{'orbit_clockwise','orbit_counterclockwise'},
            {'radial_in','radial_out'},{'elevate_up','elevate_down'},{'focal_increase','focal_decrease'}]), 'CONTRADICTORY_CAMERA_COMMANDS')
    require(c['same_scene_reference_sha256'] == packet['provenance']['scene_reference_sha256']
            and c['static_anchor_reference_sha256'] == packet['provenance']['background_reference_sha256'], 'CAMERA_REFERENCE_BINDING')
    frames = c['frame_indices']
    require(type(frames) is list and 3 <= len(frames) <= POLICY['maximum_camera_frames']
            and all(type(i) is int for i in frames) and frames == sorted(set(frames))
            and frames == list(range(packet['geometry']['frames']))
            and type(c['pixel_points']) is list and len(c['pixel_points']) == len(frames), 'CAMERA_FRAME_COVERAGE')
    target = np.asarray(c['subject_anchor'],float)
    require(target.shape == (3,) and np.isfinite(target).all(), 'SUBJECT_ANCHOR')
    results = [recover_camera(c['world_points'], p, c['fit_indices'],
               [packet['geometry']['width'],packet['geometry']['height']]) for p in c['pixel_points']]
    failed = [i for i,r in enumerate(results) if r['status'] != 'recovered_annotation_assisted']
    if failed: return unavailable('unrecoverable_camera_frames', failed_indices=failed, frames=results)
    centers = np.asarray([r['world_camera_center'] for r in results])-target
    radius = np.linalg.norm(centers,axis=1)
    if (radius <= 1e-6).any(): return unavailable('camera_at_subject_anchor')
    if commands & {'orbit_clockwise','orbit_counterclockwise'} and (
            np.linalg.norm(centers[:,:2],axis=1)/radius < POLICY['minimum_orbit_horizontal_radius_fraction']).any():
        return unavailable('near_axis_orbit_azimuth_not_observable')
    scale = float(np.median(radius)); azimuth = np.unwrap(np.arctan2(centers[:,1],centers[:,0]))
    angular = math.degrees(float(azimuth[-1]-azimuth[0])); radial = float((radius[-1]-radius[0])/scale)
    vertical = float((centers[-1,2]-centers[0,2])/scale)
    length = float(np.linalg.norm(np.diff(centers,axis=0),axis=1).sum()/scale)
    focal = float(results[-1]['intrinsics'][0][0]/results[0]['intrinsics'][0][0]-1)
    ks = np.asarray([r['intrinsics'] for r in results]); k0 = ks[0]
    # Lens zoom, aspect/skew and principal-point return paths are not static.
    intrinsics_change = max(float(np.max(np.abs(ks[:,0,0]/k0[0,0]-1))),
        float(np.max(np.abs(ks[:,1,1]/k0[1,1]-1))),
        float(np.max(np.abs(ks[:,0,1]-k0[0,1]))/packet['geometry']['width']),
        float(np.max(np.abs(ks[:,0,2]-k0[0,2]))/packet['geometry']['width']),
        float(np.max(np.abs(ks[:,1,2]-k0[1,2]))/packet['geometry']['height']))
    r0 = np.asarray(results[0]['world_to_optical_rotation'])
    orientation = max(math.degrees(math.acos(float(np.clip((np.trace(np.asarray(r['world_to_optical_rotation'])@r0.T)-1)/2,-1,1)))) for r in results)
    predicates = {'orbit_counterclockwise':angular >= POLICY['orbit_degrees'],
        'orbit_clockwise':angular <= -POLICY['orbit_degrees'],
        'radial_in':radial <= -POLICY['radial_fraction'],'radial_out':radial >= POLICY['radial_fraction'],
        'elevate_up':vertical >= POLICY['elevation_fraction'],'elevate_down':vertical <= -POLICY['elevation_fraction'],
        'focal_increase':focal >= POLICY['focal_fraction'],'focal_decrease':focal <= -POLICY['focal_fraction'],
        'static':length < POLICY['static_path_fraction'] and orientation < POLICY['static_orientation_degrees']
            and intrinsics_change < POLICY['static_intrinsics_fraction']}
    signed = {'orbit_counterclockwise':(angular,POLICY['orbit_degrees']),
        'orbit_clockwise':(-angular,POLICY['orbit_degrees']),
        'radial_in':(-radial,POLICY['radial_fraction']),'radial_out':(radial,POLICY['radial_fraction']),
        'elevate_up':(vertical,POLICY['elevation_fraction']),'elevate_down':(-vertical,POLICY['elevation_fraction']),
        'focal_increase':(focal,POLICY['focal_fraction']),'focal_decrease':(-focal,POLICY['focal_fraction'])}
    boundaries = [signed[name] for name in c['requested_commands'] if name != 'static']
    if 'static' in c['requested_commands']:
        boundaries += [(length,POLICY['static_path_fraction']),
            (orientation,POLICY['static_orientation_degrees']),(intrinsics_change,POLICY['static_intrinsics_fraction'])]
    if any(abs(value-threshold) <= threshold*POLICY['decision_boundary_abstention_fraction'] for value,threshold in boundaries):
        return unavailable('near_unqualified_parameter_decision_boundary',
            boundary_fraction=POLICY['decision_boundary_abstention_fraction'])
    # Endpoint returns must not classify an out-and-back trajectory as static.
    requested = {name: bool(predicates[name]) for name in c['requested_commands']}
    return {'value': float(all(requested.values())), 'status':'computed_annotation_assisted',
            'qualified':False, 'reason':None, 'raw':{'commands':requested,'azimuth_delta_degrees':angular,
            'radial_fraction':radial,'elevation_fraction':vertical,'path_fraction':length,
            'focal_fraction':focal,'maximum_orientation_degrees':orientation,
            'maximum_intrinsics_fraction':intrinsics_change,'nonstatic_scope':POLICY['nonstatic_command_scope'],
            'coordinate_frame':POLICY['coordinate_frame'],'camera_frames':results}}


def evaluate(packet):
    validate_packet(packet)
    import numpy as np
    import cv2
    require(np.__version__ == '2.2.6' and cv2.__version__ == '4.12.0'
            and sys.version_info[:2] == (3,12), 'NUMERICAL_RUNTIME')
    return {'schema_version':'ltx-grounded-scoring-engineering-result-v1', 'method_id':METHOD,
            'source_sha256':source_pins(), 'policy_sha256':digest(POLICY), 'packet_sha256':digest(packet),
            'binding':deepcopy(packet['binding']), 'observer_ids':deepcopy(packet['provenance']['observer_ids']),
            'runtime':{'python':'3.12','numpy':np.__version__,'opencv':cv2.__version__},
            'endpoints':{'primary':camera_score(packet),'prompt_adherence':prompt_score(packet),
                         'temporal_stability':temporal_score(packet)},
            'canonical_input_authentication_performed':False,
            'automatic_semantic_detector_available':False, 'production_registry_activated':False,
            'scientific_units_emitted':False,'quality_qualified':False,'release_qualified':False}
