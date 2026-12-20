"""Preregistered scoring-method assessment, separate from issuer qualification.

Prediction annotations and independent reference judgments have different roles
and disjoint authors. JSON identity claims cannot authenticate real humans or
independence. This computation never issues a certificate or activates a method.
"""
from collections import defaultdict
import math

from . import grounded_scoring as methods

SCHEMA = 'ltx-grounded-scoring-study-v1'
ENDPOINTS = ('primary', 'prompt_adherence', 'temporal_stability')
CONTROLS = {'camera_object_confound', 'unknown_intrinsics', 'planar_geometry',
            'subject_anchor_conflict', 'wrong_object', 'wrong_attribute_binding',
            'wrong_action_binding', 'reversed_event_order', 'exact_freeze',
            'legitimate_static', 'illumination_change', 'unprompted_cut',
            'identity_change', 'geometry_morph', 'discontinuous_motion'}
CONTROL_SPECS = {name:{'endpoint':endpoint,'status':status,'range':interval} for name,endpoint,status,interval in [
    ('camera_object_confound','primary','scored',[0.,0.]),
    ('unknown_intrinsics','primary','scored',[1.,1.]),
    ('planar_geometry','primary','abstained',None),('subject_anchor_conflict','primary','abstained',None),
    ('wrong_object','prompt_adherence','scored',[0.,0.]),
    ('wrong_attribute_binding','prompt_adherence','scored',[0.,0.]),
    ('wrong_action_binding','prompt_adherence','scored',[0.,0.]),
    ('reversed_event_order','prompt_adherence','scored',[0.,.8]),
    ('exact_freeze','temporal_stability','scored',[0.,0.]),
    ('legitimate_static','temporal_stability','scored',[1.,1.]),
    ('illumination_change','temporal_stability','scored',[1.,1.]),
    ('unprompted_cut','temporal_stability','scored',[0.,.8]),
    ('identity_change','temporal_stability','scored',[0.,.8]),
    ('geometry_morph','temporal_stability','scored',[0.,.8]),
    ('discontinuous_motion','temporal_stability','scored',[0.,.8])]}
POLICY = {'minimum_calibration_groups': 30, 'minimum_assessment_groups': 50,
          'minimum_reference_judges': 3, 'maximum_reference_spread': .25,
          'maximum_case_error': .15, 'maximum_MAE': .10,
          'minimum_coverage_Wilson_lower95': .80,
          'minimum_success_Wilson_lower95': .80,
          'maximum_cases': 2000, 'maximum_reference_judges': 10,
          'minimum_independent_groups_per_control':3,'control_prescriptions':CONTROL_SPECS,
          'frozen_before_assessment_required': True,
          'genuine_record_authentication_implemented': False}


def require(value, code):
    if not value: raise ValueError('SCORING_STUDY_'+code)


def wilson(successes, count):
    require(type(successes) is int and type(count) is int and 0 <= successes <= count, 'COUNT')
    if not count: return None
    z = 1.959963984540054; fraction = successes/count
    center = fraction+z*z/(2*count)
    half = z*math.sqrt(fraction*(1-fraction)/count+z*z/(4*count*count))
    denominator = 1+z*z/count
    return [(center-half)/denominator, (center+half)/denominator]


def layout_feasibility(calibration_groups,assessment_groups,cases):
    """Upper bound BEFORE source reservation; abstentions are never dropped."""
    control_groups={name:{c['group_id'] for c in cases if c['split']=='assessment' and c['control']==name} for name in CONTROLS}
    bounds={}
    for endpoint in ENDPOINTS:
        cannot_cover={c['group_id'] for c in cases if c['split']=='assessment'
            and c['control'] in CONTROL_SPECS and CONTROL_SPECS[c['control']]['endpoint']==endpoint
            and CONTROL_SPECS[c['control']]['status']=='abstained'}
        total=len(assessment_groups); upper=wilson(total-len(cannot_cover),total)
        bounds[endpoint]={'maximum_covered_groups':total-len(cannot_cover),'independent_groups':total,
            'maximum_coverage_Wilson95':upper,'feasible':bool(upper and upper[0]>=POLICY['minimum_coverage_Wilson_lower95'])}
    return {'endpoints':bounds,'control_groups':{k:len(v) for k,v in control_groups.items()},
        'feasible':len(calibration_groups)>=POLICY['minimum_calibration_groups']
            and len(assessment_groups)>=POLICY['minimum_assessment_groups']
            and all(len(v)>=POLICY['minimum_independent_groups_per_control'] for v in control_groups.values())
            and all(v['feasible'] for v in bounds.values())}


def _control_features(name,packet,prediction):
    """Check prescribed observable inputs/outcomes, never trust a control tag."""
    spec=CONTROL_SPECS[name]; endpoint=prediction['endpoints'][spec['endpoint']]
    if spec['status']=='abstained':
        if endpoint['status']!='abstained' or endpoint['value'] is not None:return False
    elif endpoint['value'] is None or not spec['range'][0]<=endpoint['value']<=spec['range'][1]:return False
    camera=packet['camera']; atoms=prediction['endpoints']['prompt_adherence'].get('raw',{}).get('constraints',[])
    if name=='camera_object_confound':
        return bool(camera and set(camera['requested_commands']) & {'orbit_clockwise','orbit_counterclockwise'}
            and endpoint['raw'].get('path_fraction',1)<methods.POLICY['static_path_fraction']
            and len({methods.digest(f['objects']) for f in packet['frames']})>1)
    if name=='unknown_intrinsics':return bool(camera and 'static' not in camera['requested_commands']
        and endpoint['raw'].get('camera_frames') and all(f['raw']['unknown_intrinsics_estimated_from_independent_3D_anchors'] for f in endpoint['raw']['camera_frames']))
    if name=='planar_geometry':
        import numpy as np
        if not camera:return False
        world=np.asarray(camera['world_points'],float)
        singular=np.linalg.svd(world-world.mean(axis=0),compute_uv=False)
        return bool(singular[-1]<=singular[0]*methods.POLICY['minimum_anchor_rank_ratio'])
    if name=='subject_anchor_conflict':return camera is None
    if name=='wrong_object':return any(a['kind'] in {'exists','count'} and a['satisfied_fraction']==0 for a in atoms) and all(f['objects'] for f in packet['frames'])
    if name in {'wrong_attribute_binding','wrong_action_binding'}:
        kind='attribute' if name=='wrong_attribute_binding' else 'action'; field='attributes' if kind=='attribute' else 'actions'
        return any(c['kind']==kind and any(any(not methods.selected(o,c['subject']) and c['value'] in o[field] for o in f['objects'])
            for f in packet['frames'][c['start']:c['stop']]) for c in packet['constraints'])
    if name=='reversed_event_order':return any(a['kind']=='before' and a['satisfied_fraction']==0 for a in atoms)
    if name=='exact_freeze':return packet['requires_motion'] and len(set(packet['frame_hashes']))==1
    if name=='legitimate_static':return not packet['requires_motion'] and not packet['defects']
    if name=='illumination_change':return len(set(packet['frame_hashes']))>1 and not packet['defects']
    return any(d['kind']==name and d['severity']=='severe' for d in packet['defects'])


def _plan(plan):
    require(type(plan) is dict and set(plan) == {'schema_version', 'operator_id',
        'dataset_sha256', 'evaluation_manifest_sha256', 'method_source_sha256',
        'method_policy_sha256', 'study_policy_sha256', 'calibration_groups',
        'assessment_groups', 'cases'}, 'PLAN_FIELDS')
    require(plan['schema_version'] == SCHEMA+'-plan' and methods.identity(plan['operator_id'])
        and all(type(plan[k]) is str and methods.SHA.fullmatch(plan[k]) for k in
            ['dataset_sha256','evaluation_manifest_sha256'])
        and plan['method_source_sha256'] == methods.source_pins()
        and plan['method_policy_sha256'] == methods.digest(methods.POLICY)
        and plan['study_policy_sha256'] == methods.digest(POLICY), 'PLAN_PINS')
    for key in ['calibration_groups','assessment_groups']:
        groups = plan[key]
        require(methods._strings(groups, 2000) and groups == sorted(groups), 'INDEPENDENT_GROUPS')
    require(not set(plan['calibration_groups']) & set(plan['assessment_groups']), 'GROUP_LEAKAGE')
    cases = plan['cases']
    require(type(cases) is list and 1 <= len(cases) <= POLICY['maximum_cases'], 'FINITE_CASES')
    seen = set(); artifacts = set()
    for case in cases:
        require(type(case) is dict and set(case) == {'id','group_id','split','binding_sha256',
            'artifact_sha256','observation_packet_sha256','reference_packet_sha256','control'}
            and methods.identity(case['id']) and case['id'] not in seen
            and case['split'] in {'calibration','assessment'}
            and case['group_id'] in plan[case['split']+'_groups']
            and case['control'] in CONTROLS | {'ordinary_generated_video'}
            and all(type(case[k]) is str and methods.SHA.fullmatch(case[k]) for k in
                ['binding_sha256','artifact_sha256','observation_packet_sha256','reference_packet_sha256'])
            and case['artifact_sha256'] not in artifacts, 'FROZEN_CASE')
        seen.add(case['id']); artifacts.add(case['artifact_sha256'])
    require({c['group_id'] for c in cases if c['split']=='calibration'} == set(plan['calibration_groups'])
        and {c['group_id'] for c in cases if c['split']=='assessment'} == set(plan['assessment_groups']), 'EMPTY_GROUP')
    return plan


def assess(plan, packets, predictions, references):
    """Compute criterion agreement at independent scene-group level.

    Per-group coverage and error means prevent views/seeds from multiplying n.
    Abstentions, missing references and disagreements remain explicit failures.
    Source/certificate registrars must authenticate and preregister these exact
    records before these numbers can support an independently issued certificate.
    """
    _plan(plan)
    require(all(type(v) is list and len(v) == len(plan['cases']) for v in
            [packets,predictions,references]), 'COMPLETE_ORIGINAL_COHORT')
    rows = []; controls = defaultdict(list)
    observer_ids = {author for packet in packets for author in packet.get('provenance',{}).get('observer_ids',[])}
    for case, packet, prediction, ref in zip(plan['cases'], packets, predictions, references):
        methods.validate_packet(packet)
        require(methods.digest(packet) == case['observation_packet_sha256']
            and methods.digest(packet['binding']) == case['binding_sha256']
            and packet['binding']['artifact_sha256'] == case['artifact_sha256']
            and packet['binding']['group_id'] == case['group_id']
            and packet['binding']['dataset_sha256'] == plan['dataset_sha256'], 'ORIGINAL_OBSERVATION_SCOPE')
        require(type(prediction) is dict and prediction['method_id'] == methods.METHOD
            and prediction['source_sha256'] == plan['method_source_sha256']
            and prediction['policy_sha256'] == plan['method_policy_sha256']
            and prediction['packet_sha256'] == case['observation_packet_sha256']
            and prediction['binding'] == packet['binding']
            and prediction['observer_ids'] == packet['provenance']['observer_ids']
            and set(prediction['endpoints']) == set(ENDPOINTS)
            and prediction['quality_qualified'] is False and prediction['release_qualified'] is False
            and prediction['production_registry_activated'] is False, 'ORIGINAL_METHOD_RESULT')
        require(methods.digest(prediction) == methods.digest(methods.evaluate(packet)), 'PREDICTION_RECOMPUTATION')
        require(type(ref) is dict and set(ref) == {'schema_version','case_id','binding_sha256',
            'role','judgments'} and ref['schema_version'] == SCHEMA+'-references'
            and ref['case_id'] == case['id'] and ref['binding_sha256'] == case['binding_sha256']
            and ref['role'] == 'independent_endpoint_reference'
            and methods.digest(ref) == case['reference_packet_sha256'], 'REFERENCE_BINDING')
        judgments = ref['judgments']
        require(type(judgments) is list and POLICY['minimum_reference_judges'] <= len(judgments)
            <= POLICY['maximum_reference_judges'], 'REFERENCE_JUDGES')
        ids = []
        for judgment in judgments:
            require(type(judgment) is dict and set(judgment) == {'reviewer_id','source_record_sha256','scores','statuses','control_reference_sha256'}
                and methods.identity(judgment['reviewer_id']) and type(judgment['source_record_sha256']) is str
                and methods.SHA.fullmatch(judgment['source_record_sha256'])
                and type(judgment['scores']) is dict and set(judgment['scores']) == set(ENDPOINTS)
                and type(judgment['statuses']) is dict and set(judgment['statuses']) == set(ENDPOINTS)
                and all(judgment['statuses'][e] in {'scored','abstained','unknown'}
                    and (methods.finite(judgment['scores'][e]) and 0 <= judgment['scores'][e] <= 1
                         if judgment['statuses'][e] == 'scored' else judgment['scores'][e] is None)
                    for e in ENDPOINTS), 'REFERENCE_JUDGMENT')
            require(judgment['control_reference_sha256'] is None if case['control']=='ordinary_generated_video'
                else type(judgment['control_reference_sha256']) is str and methods.SHA.fullmatch(judgment['control_reference_sha256']), 'INDEPENDENT_CONTROL_REFERENCE_REQUIRED')
            ids.append(judgment['reviewer_id'])
        require(len(set(ids)) == len(ids) and plan['operator_id'] not in ids
            and not set(ids) & observer_ids, 'PREDICTION_REFERENCE_AUTHOR_LEAKAGE')
        require(len({j['source_record_sha256'] for j in judgments}) == len(judgments), 'COPIED_REFERENCE_RECORD')
        endpoint_rows = {}
        for endpoint in ENDPOINTS:
            supplied = [j['scores'][endpoint] for j in judgments]
            statuses = [j['statuses'][endpoint] for j in judgments]
            expected_abstention = all(s == 'abstained' for s in statuses)
            known = all(s == 'scored' for s in statuses)
            agreed = known and max(supplied)-min(supplied) <= POLICY['maximum_reference_spread']
            actual = prediction['endpoints'][endpoint].get('value')
            require(actual is None or methods.finite(actual) and 0 <= actual <= 1, 'PREDICTED_SCORE')
            # Missing/ambiguous references never let the method drop a hard case.
            usable = agreed and actual is not None
            error = abs(actual-sum(supplied)/len(supplied)) if usable else None
            endpoint_rows[endpoint] = {'reference_agreed':bool(agreed), 'predicted':actual,
                'absolute_error':error, 'covered':usable,
                'expected_abstention':expected_abstention,
                'success':bool(usable and error <= POLICY['maximum_case_error'] or expected_abstention
                    and actual is None and prediction['endpoints'][endpoint]['status'] == 'abstained')}
        control_ok=True
        if case['control'] in CONTROL_SPECS:
            spec=CONTROL_SPECS[case['control']]; e=spec['endpoint']
            control_ok=_control_features(case['control'],packet,prediction) and all(
                j['statuses'][e]==spec['status'] and (j['scores'][e] is None if spec['range'] is None
                    else spec['range'][0]<=j['scores'][e]<=spec['range'][1]) for j in judgments)
        row = {'id':case['id'],'group_id':case['group_id'],'split':case['split'],
            'control':case['control'],'prescribed_control_criteria_met':bool(control_ok),'endpoints':endpoint_rows}
        rows.append(row)
        if case['split']=='assessment': controls[case['control']].append(row)
    folds = {}
    for split in ['calibration','assessment']:
        groups = plan[split+'_groups']; endpoints = {}
        for endpoint in ENDPOINTS:
            summaries = []
            for group in groups:
                members = [r['endpoints'][endpoint] for r in rows if r['split']==split and r['group_id']==group]
                # A group succeeds only if all its fixed views/seeds/controls
                # have agreed reference scores and sufficiently accurate output.
                errors = [r['absolute_error'] for r in members if r['absolute_error'] is not None]
                summaries.append({'group_id':group,'covered':all(r['covered'] for r in members),
                    'success':all(r['success'] for r in members),
                    'MAE':sum(errors)/len(errors) if errors else None})
            coverage = sum(r['covered'] for r in summaries); successes = sum(r['success'] for r in summaries)
            errors = [r['MAE'] for r in summaries if r['MAE'] is not None]
            endpoints[endpoint] = {'independent_groups':len(groups),'covered_groups':coverage,
                'successful_groups':successes,'coverage_Wilson95':wilson(coverage,len(groups)),
                'success_Wilson95':wilson(successes,len(groups)),
                'MAE':sum(errors)/len(errors) if errors else None,
                'MAE_is_conditional_on_scored_groups':True,
                'group_results':summaries}
        folds[split] = endpoints
    missing_controls = sorted(name for name in CONTROLS if len({r['group_id'] for r in controls.get(name,[])})<POLICY['minimum_independent_groups_per_control'])
    failed_controls = {control: sorted({endpoint for row in selected for endpoint in ENDPOINTS
        if not row['endpoints'][endpoint]['success'] or not row['prescribed_control_criteria_met']}) for control,selected in controls.items() if control in CONTROLS}
    enough = (len(plan['calibration_groups']) >= POLICY['minimum_calibration_groups']
        and len(plan['assessment_groups']) >= POLICY['minimum_assessment_groups'])
    endpoint_passes = {}
    for endpoint, value in folds['assessment'].items():
        endpoint_passes[endpoint] = bool(enough and value['coverage_Wilson95']
            and value['coverage_Wilson95'][0] >= POLICY['minimum_coverage_Wilson_lower95']
            and value['success_Wilson95'][0] >= POLICY['minimum_success_Wilson_lower95']
            and value['MAE'] is not None and value['MAE'] <= POLICY['maximum_MAE'])
    numerical = all(endpoint_passes.values()) and not missing_controls and not any(failed_controls.values())
    return {'schema_version':SCHEMA+'-engineering-assessment','plan_sha256':methods.digest(plan),
        'source_sha256':methods.source_pins(),'policy_sha256':methods.digest(POLICY),
        'folds':folds,'endpoint_criteria_met':endpoint_passes,'missing_controls':missing_controls,
        'failed_controls':failed_controls,'cases':rows,'numerical_criteria_met':numerical,
        'prework_layout_feasibility':layout_feasibility(plan['calibration_groups'],plan['assessment_groups'],plan['cases']),
        'qualification':{'qualified':False,'scope':'annotation-assisted-method-engineering-only',
            'blockers':['canonical_observation_and_reference_authentication_missing',
                        'original_preregistration_timestamp_and_exposure_audit_missing',
                        'independent_qualification_issuer_review_required',
                        'automatic_semantic_detector_not_implemented',
                        'production_method_registry_remains_closed']},
        'human_identity_authenticated':False,'real_qualification_issued':False,
        'scientific_units_emitted':False,'quality_qualified':False,'release_qualified':False}
