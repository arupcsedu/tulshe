"""Annotation-assisted apparent camera-effect adherence, never physical pose.

This bounded instrument compares an approved temporal request plan with blind,
independent human observations. It does not inspect pixels or authenticate human
identity, training, blinding, or the truth of an observation. Authentication and
prospective qualification belong to the canonical adapter/independent issuer.
Only continuous, upright-presented CFR clips are supported. Camera directions
describe the perceived viewpoint, not the opposite movement of image features.
No world coordinates, lens recovery, automatic detector, or physical trajectory
claim is made. The taxonomy was informed by CameraBench's distinction between
motion/reference frames and ambiguity (https://arxiv.org/html/2504.15376v2).
"""
from copy import deepcopy
import hashlib
from pathlib import Path

from . import grounded_scoring as content

SCHEMA = 'ltx-perceived-camera-observation-v1'
METHOD = 'ltx-perceived-camera-phases-v1'
ENDPOINTS = ('perceived_camera_adherence', 'prompt_adherence', 'temporal_stability')
SHA = content.SHA
identity = content.identity
packed = content.packed
digest = content.digest
finite = content.finite
EFFECTS = {'fixed_view', 'apparent_pan_left', 'apparent_pan_right',
    'apparent_tilt_up', 'apparent_tilt_down', 'apparent_roll_clockwise',
    'apparent_roll_counterclockwise', 'apparent_lateral_left', 'apparent_lateral_right',
    'apparent_vertical_up', 'apparent_vertical_down', 'apparent_approach',
    'apparent_retreat', 'uniform_scale_in', 'uniform_scale_out',
    'apparent_subject_arc_clockwise', 'apparent_subject_arc_counterclockwise'}
OPPOSITES = [('apparent_pan_left','apparent_pan_right'),
    ('apparent_tilt_up','apparent_tilt_down'),
    ('apparent_roll_clockwise','apparent_roll_counterclockwise'),
    ('apparent_lateral_left','apparent_lateral_right'),
    ('apparent_vertical_up','apparent_vertical_down'),
    ('apparent_approach','apparent_retreat'), ('uniform_scale_in','uniform_scale_out'),
    ('apparent_subject_arc_clockwise','apparent_subject_arc_counterclockwise')]
ISSUES = {'camera_object_ambiguity','rigid_foreground_ambiguity','zoom_dolly_ambiguity',
    'pan_truck_ambiguity','reference_frame_ambiguity','occluded_view',
    'insufficient_background','uncertain'}
EVIDENCE = {'stable_background','subject_only_motion','background_motion',
    'background_rotation','differential_parallax','uniform_scale',
    'subject_view_change','background_parallax','cut_boundary',
    'illumination_only','exact_freeze'}
POLICY = {'minimum_independent_coders':2, 'maximum_coders':10,
    'maximum_phases':32, 'maximum_segments':240, 'maximum_effects':4,
    'minimum_frame_rate':1, 'maximum_frame_rate':120,
    'cfr_relative_tolerance':1e-6, 'maximum_frames':240,
    'timing_scope':'canonical-CFR-PTS;last-frame-duration=1/pinned-frame-rate',
    'camera_scope':'perceived-effects-in-upright-view;continuous-shot;not-physical-pose',
    'unknown_time_dropped':False, 'intercoder_disagreement':'whole-endpoint-abstention',
    'phase_score':'PTS-weighted-exact-match-times-ordered-phase-presence',
    'human_training_and_blinding_authenticated_here':False,
    'automatic_camera_detector_available':False, 'qualified':False}


def require(value, code):
    if not value:
        raise ValueError('PERCEIVED_CAMERA_'+code)


def _sha(value):
    return type(value) is str and SHA.fullmatch(value) is not None


def _labels(values, allowed, maximum):
    return (type(values) is list and len(values)<=maximum
            and all(type(v) is str and v in allowed for v in values)
            and values==sorted(set(values)))


def source_pins():
    root = Path(__file__).resolve().parents[2]
    names = ['ml/ltx_lab/perceived_camera.py','ml/ltx_lab/perceived_camera_study.py',
             'ml/ltx_lab/grounded_scoring.py']
    return {name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names}


def _effects(row):
    effects = row['effects']
    require(_labels(effects,EFFECTS,POLICY['maximum_effects']) and effects, 'EFFECTS')
    require(not any(a in effects and b in effects for a,b in OPPOSITES), 'OPPOSING_EFFECTS')
    require('fixed_view' not in effects or effects==['fixed_view'], 'STATIC_COMBINATION')
    arcs = any(e.startswith('apparent_subject_arc_') for e in effects)
    require(row['reference_frame']==('subject_relative' if arcs else 'viewer_upright')
        and (identity(row['subject_id']) if arcs else row['subject_id'] is None), 'REFERENCE_FRAME')


def original_coding(coding):
    """Exact request-free original record to be bound by authenticated capture.

    The adapter signs/binds this record to the actual artifact, decoded PTS,
    subject map and its original blind-view custody receipt, never to a plan or
    another coder's transcript. The hash alone authenticates none of those facts.
    """
    return {'schema_version':SCHEMA+'-blind-coding',
            **deepcopy({k:v for k,v in coding.items() if k!='original_observation_sha256'})}


def _partition(rows, n, maximum, code):
    require(type(rows) is list and 1<=len(rows)<=maximum, code)
    stop=0
    for row in rows:
        require(type(row) is dict and type(row.get('start')) is int
                and type(row.get('stop')) is int and row['start']==stop
                and row['start']<row['stop']<=n, code+'_COVERAGE')
        stop=row['stop']
    require(stop==n, code+'_COVERAGE')


def validate_request_plan(plan,frames,frame_rate):
    """Validate the complete prospective request without output-derived facts.

    Native admission supplies its frozen frame count/rate. This checks syntax,
    timing partitions, reference frames, signed effects and content atoms; it
    cannot authenticate an issuer or decide correspondence to a natural prompt.
    """
    require(type(frames)is int and 3<=frames<=POLICY['maximum_frames']
        and type(frame_rate)is int and POLICY['minimum_frame_rate']<=frame_rate<=POLICY['maximum_frame_rate'],
        'REQUEST_NATIVE_GEOMETRY')
    require(type(plan)is dict and set(plan)=={'schema_version','prompt_sha256','camera_plan','content_constraints'}
        and plan['schema_version']==SCHEMA+'-prompt-plan' and _sha(plan['prompt_sha256']), 'REQUEST_PLAN_SCHEMA')
    phases=plan['camera_plan'];_partition(phases,frames,POLICY['maximum_phases'],'PLAN')
    ids=[]
    for phase in phases:
        require(set(phase)=={'id','start','stop','effects','reference_frame','subject_id'}
            and identity(phase['id']),'PHASE')
        _effects(phase);ids.append(phase['id'])
    require(len(set(ids))==len(ids),'DUPLICATE_PHASE')
    content.validate_constraints(plan['content_constraints'],frames)
    return plan


def _request_document(packet):
    return {'schema_version':SCHEMA+'-prompt-plan',
        'prompt_sha256':packet['content_observations']['binding']['prompt_sha256'],
        'camera_plan':deepcopy(packet['camera_plan']),
        'content_constraints':deepcopy(packet['content_observations']['constraints'])}


def validate_packet(packet):
    require(type(packet) is dict and set(packet)=={'schema_version','content_observations',
        'frame_rate','subject_map_sha256','camera_plan','camera_codings'}
        and packet['schema_version']==SCHEMA, 'PACKET_SCHEMA')
    observed = packet['content_observations']
    content.validate_packet(observed)
    require(observed['camera'] is None, 'NO_PHYSICAL_CAMERA_ALIAS')
    rate=packet['frame_rate']; times=observed['timestamps']; n=len(times)
    require(type(rate) is int and POLICY['minimum_frame_rate']<=rate<=POLICY['maximum_frame_rate']
        and all(abs((b-a)*rate-1)<=POLICY['cfr_relative_tolerance']
                for a,b in zip(times,times[1:])), 'CFR_TIMING')
    require(_sha(packet['subject_map_sha256']), 'SUBJECT_MAP')
    validate_request_plan(_request_document(packet),n,rate)
    codings=packet['camera_codings']
    require(type(codings) is list and POLICY['minimum_independent_coders']<=len(codings)
            <=POLICY['maximum_coders'], 'INDEPENDENT_CODERS')
    ids=[]; originals=[]
    for coding in codings:
        require(type(coding) is dict and set(coding)=={'coder_id','training_record_sha256',
            'blind_view_sha256','subject_map_sha256','original_observation_sha256','segments'}
            and identity(coding['coder_id'])
            and all(_sha(coding[k]) for k in ['training_record_sha256','blind_view_sha256',
                    'subject_map_sha256','original_observation_sha256'])
            and coding['subject_map_sha256']==packet['subject_map_sha256'], 'CODER_PROVENANCE')
        require(coding['original_observation_sha256']==digest(original_coding(coding)),
                'ORIGINAL_CODING_HASH')
        ids.append(coding['coder_id']); originals.append(coding['original_observation_sha256'])
        _partition(coding['segments'],n,POLICY['maximum_segments'],'CODING')
        for segment in coding['segments']:
            require(set(segment)=={'start','stop','status','effects','reference_frame',
                'subject_id','visibility','issues','evidence'}
                and segment['status'] in {'observed','ambiguous','unknown','cut'}
                and segment['visibility'] in {'clear','occluded','unavailable'}
                and _labels(segment['issues'],ISSUES,len(ISSUES))
                and _labels(segment['evidence'],EVIDENCE,len(EVIDENCE)), 'SEGMENT')
            if segment['status']=='observed':
                require(segment['visibility']=='clear' and not segment['issues'], 'OBSERVED_UNCERTAINTY')
                _effects(segment)
                for effect in segment['effects']:
                    needed = ({'stable_background'} if effect=='fixed_view' else
                        {'background_rotation'} if effect.startswith('apparent_roll_') else
                        {'differential_parallax'} if effect.startswith(('apparent_lateral_','apparent_vertical_'))
                            or effect in {'apparent_approach','apparent_retreat'} else
                        {'uniform_scale'} if effect.startswith('uniform_scale_') else
                        {'subject_view_change','background_parallax'} if effect.startswith('apparent_subject_arc_') else
                        {'background_motion'})
                    require(needed<=set(segment['evidence']), 'EFFECT_EVIDENCE')
            else:
                require(segment['effects']==[] and segment['reference_frame'] is None
                    and segment['subject_id'] is None, 'UNCERTAIN_EFFECT_CLAIM')
                require(bool(segment['issues']) if segment['status']!='cut' else
                    segment['visibility']=='clear' and not segment['issues']
                    and 'cut_boundary' in segment['evidence'], 'UNCERTAIN_REASON')
    require(len(set(ids))==len(ids) and len(set(originals))==len(originals), 'DUPLICATE_CODER')
    return packet


def planned_prompt(packet):
    """Request-side plan document, hashable before generating any output.

    The separately authenticated subject map binds observations to actual RGB;
    its output-derived hash cannot belong to a prospective native case slot.
    Planned opaque subject IDs remain in the phase plan.
    """
    validate_packet(packet)
    return _request_document(packet)


def _expanded(rows,n):
    result=[None]*n
    for row in rows:
        result[row['start']:row['stop']]=[row]*(row['stop']-row['start'])
    return result


def _signature(row):
    return (row['status'],tuple(row['effects']),row['reference_frame'],row['subject_id'])


def camera_score(packet):
    validate_packet(packet)
    observed=packet['content_observations']; n=len(observed['timestamps'])
    rows=[_expanded(c['segments'],n) for c in packet['camera_codings']]
    provenance={'coder_ids':[c['coder_id'] for c in packet['camera_codings']],
        'original_observation_sha256':[c['original_observation_sha256'] for c in packet['camera_codings']],
        'total_frames':n,'unknown_time_dropped':False,'physical_camera_pose_estimated':False}
    unclear=[i for i in range(n) if any(r[i]['status'] in {'ambiguous','unknown'} for r in rows)]
    disagreements=[i for i in range(n) if len({_signature(r[i]) for r in rows})!=1]
    if unclear or disagreements:
        return content.unavailable('uncertain_or_disagreeing_camera_observations',
            **provenance,uncertain_frames=unclear,disagreement_frames=disagreements,
            retained_codings=deepcopy(packet['camera_codings']))
    if any(s['status']=='cut' for s in rows[0]):
        return {'value':0.,'status':'computed_annotation_assisted','reason':None,
            'qualified':False,'raw':{**provenance,'continuous_shot_violation':True}}
    plan=_expanded(packet['camera_plan'],n)
    matches=[(r['effects'],r['reference_frame'],r['subject_id'])==
             (p['effects'],p['reference_frame'],p['subject_id']) for r,p in zip(rows[0],plan)]
    times=observed['timestamps']; weights=[b-a for a,b in zip(times,times[1:])]+[1/packet['frame_rate']]
    phase_matches=[any(matches[p['start']:p['stop']]) for p in packet['camera_plan']]
    time_match=sum(w for w,m in zip(weights,matches) if m)/sum(weights)
    phase_coverage=sum(phase_matches)/len(phase_matches)
    frozen=len(set(observed['frame_hashes']))==1
    moving=any(p['effects']!=['fixed_view'] for p in packet['camera_plan'])
    value=0. if frozen and moving else time_match*phase_coverage
    return {'value':value,'status':'computed_annotation_assisted','reason':None,
        'qualified':False,'raw':{**provenance,'matched_duration_fraction':time_match,
            'ordered_phase_presence_fraction':phase_coverage,
            'phase_matches':dict(zip([p['id'] for p in packet['camera_plan']],phase_matches)),
            'exact_whole_clip_freeze':frozen,'moving_camera_plan':moving,
            'total_duration_seconds':sum(weights),'last_frame_duration_seconds':1/packet['frame_rate'],
            'automatic_camera_detector_used':False}}


def evaluate(packet):
    validate_packet(packet)
    observed=packet['content_observations']
    return {'schema_version':SCHEMA+'-result','method_id':METHOD,
        'source_sha256':source_pins(),'policy_sha256':digest(POLICY),
        'packet_sha256':digest(packet),'binding':deepcopy(observed['binding']),
        'observer_ids':sorted(set(observed['provenance']['observer_ids'])|
                              {c['coder_id'] for c in packet['camera_codings']}),
        'endpoints':{'perceived_camera_adherence':camera_score(packet),
            'prompt_adherence':content.prompt_score(observed),
            'temporal_stability':content.temporal_score(observed)},
        'quality_qualified':False,'release_qualified':False,
        'production_registry_activated':False,'human_identity_authenticated':False,
        'physical_camera_compliance_established':False}
