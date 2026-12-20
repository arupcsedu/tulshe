"""Pure criterion-validity arithmetic for the separately named apparent metric.

Every numerical qualification threshold is an externally supplied, frozen
protocol input. Hash-shaped fields are not evidence of a real approval, trained
person, blind original observation, fresh source, or prospective registration.
This module cannot certify/activate a method or issue scientific results.
"""
from collections import defaultdict
import math

from . import perceived_camera as methods

SCHEMA = 'ltx-perceived-camera-study-v1'
ENDPOINTS = methods.ENDPOINTS
CONTROL_TARGETS = {
    **{name:('perceived_camera_adherence','abstained') for name in [
        'camera_object_ambiguity','rigid_foreground_ambiguity','reference_frame_ambiguity','zoom_dolly_ambiguity',
        'pan_truck_ambiguity','view_occlusion','coder_disagreement','unknown_view']},
    **{name:('perceived_camera_adherence','scored') for name in [
        'subject_only_motion','signed_direction_reversal','phase_order_reversal',
        'exact_freeze','legitimate_static','unprompted_cut','illumination_only']},
    **{name:('prompt_adherence','scored') for name in [
        'wrong_object','wrong_attribute_binding','wrong_action_binding','reversed_event_order']},
    **{name:('temporal_stability','scored') for name in [
        'identity_change','geometry_morph','discontinuous_motion']}}
CONTROLS=set(CONTROL_TARGETS)


def require(value, code):
    if not value:
        raise ValueError('PERCEIVED_STUDY_'+code)


def wilson(successes,count):
    require(type(successes) is int and type(count) is int and 0<=successes<=count,'COUNT')
    if not count:return None
    z=1.959963984540054; fraction=successes/count
    center=fraction+z*z/(2*count)
    half=z*math.sqrt(fraction*(1-fraction)/count+z*z/(4*count*count))
    denominator=1+z*z/count
    return [(center-half)/denominator,(center+half)/denominator]


def _sha(value):
    return type(value) is str and methods.SHA.fullmatch(value) is not None


def validate_protocol(protocol):
    fields={'schema_version','protocol_id','approval_record_sha256',
        'minimum_calibration_groups','minimum_assessment_groups',
        'minimum_reference_judges','maximum_reference_judges',
        'maximum_reference_spread','maximum_case_error','maximum_MAE',
        'minimum_coverage_Wilson_lower95','minimum_success_Wilson_lower95',
        'minimum_independent_groups_per_control','maximum_cases','control_prescriptions'}
    require(type(protocol) is dict and set(protocol)==fields
        and protocol['schema_version']==SCHEMA+'-protocol'
        and methods.identity(protocol['protocol_id'])
        and _sha(protocol['approval_record_sha256']), 'PROTOCOL')
    for name,lo,hi in [('minimum_calibration_groups',1,2000),
        ('minimum_assessment_groups',1,2000),('minimum_reference_judges',3,10),
        ('maximum_reference_judges',3,10),('minimum_independent_groups_per_control',3,2000),
        ('maximum_cases',1,2000)]:
        require(type(protocol[name]) is int and lo<=protocol[name]<=hi,'PROTOCOL_COUNT')
    require(protocol['minimum_reference_judges']<=protocol['maximum_reference_judges'],
        'PROTOCOL_JUDGES')
    for name in ['maximum_reference_spread','maximum_case_error','maximum_MAE',
        'minimum_coverage_Wilson_lower95','minimum_success_Wilson_lower95']:
        require(methods.finite(protocol[name]) and 0<=protocol[name]<=1,'PROTOCOL_RATE')
    specs=protocol['control_prescriptions']
    require(type(specs) is dict and set(specs)==CONTROLS,'CONTROL_PRESCRIPTIONS')
    for name,spec in specs.items():
        require(type(spec) is dict and set(spec)=={'endpoint','status','range'}
            and (spec['endpoint'],spec['status'])==CONTROL_TARGETS[name], 'CONTROL_TARGET')
        bounds=spec['range']
        require(bounds is None if spec['status']=='abstained' else
            type(bounds) is list and len(bounds)==2 and all(methods.finite(v) for v in bounds)
            and 0<=bounds[0]<=bounds[1]<=1, 'CONTROL_RANGE')
    return protocol


def _groups(groups):
    return (type(groups) is list and len(groups)<=2000
        and all(methods.identity(v) for v in groups) and groups==sorted(set(groups)))


def validate_plan(plan,protocol):
    validate_protocol(protocol)
    require(type(plan) is dict and set(plan)=={'schema_version','operator_id',
        'dataset_sha256','evaluation_manifest_sha256','method_source_sha256',
        'method_policy_sha256','study_protocol_sha256','calibration_groups',
        'assessment_groups','cases'}, 'PLAN')
    require(plan['schema_version']==SCHEMA+'-plan' and methods.identity(plan['operator_id'])
        and _sha(plan['dataset_sha256']) and _sha(plan['evaluation_manifest_sha256'])
        and plan['method_source_sha256']==methods.source_pins()
        and plan['method_policy_sha256']==methods.digest(methods.POLICY)
        and plan['study_protocol_sha256']==methods.digest(protocol),'PLAN_PINS')
    require(_groups(plan['calibration_groups']) and _groups(plan['assessment_groups'])
        and not set(plan['calibration_groups']) & set(plan['assessment_groups']), 'GROUP_LEAKAGE')
    cases=plan['cases']; require(type(cases) is list and 1<=len(cases)<=protocol['maximum_cases'],'CASES')
    ids=set(); artifacts=set()
    for c in cases:
        require(type(c) is dict and set(c)=={'id','group_id','split','binding_sha256',
            'artifact_sha256','observation_packet_sha256','reference_packet_sha256','control'}
            and methods.identity(c['id']) and c['id'] not in ids
            and c['split'] in {'calibration','assessment'}
            and c['group_id'] in plan[c['split']+'_groups']
            and c['control'] in CONTROLS|{'ordinary_generated_video'}
            and all(_sha(c[k]) for k in ['binding_sha256','artifact_sha256',
                'observation_packet_sha256','reference_packet_sha256'])
            and c['artifact_sha256'] not in artifacts,'CASE_BINDING')
        ids.add(c['id']); artifacts.add(c['artifact_sha256'])
    for split in ['calibration','assessment']:
        require({c['group_id'] for c in cases if c['split']==split}==set(plan[split+'_groups']),
            'EMPTY_GROUP')
    return plan


def layout_feasibility(calibration_groups,assessment_groups,cases,protocol):
    """Best attainable all-group coverage, including mandatory abstentions."""
    validate_protocol(protocol)
    require(_groups(calibration_groups) and _groups(assessment_groups)
        and not set(calibration_groups)&set(assessment_groups),'LAYOUT_GROUPS')
    counts={name:len({c['group_id'] for c in cases if c['split']=='assessment'
                     and c['control']==name}) for name in CONTROLS}
    endpoints={}
    for endpoint in ENDPOINTS:
        missing={c['group_id'] for c in cases if c['split']=='assessment'
            and c['control'] in CONTROL_TARGETS
            and CONTROL_TARGETS[c['control']]==(endpoint,'abstained')}
        total=len(assessment_groups)
        require(missing<=set(assessment_groups),'LAYOUT_MEMBERSHIP')
        interval=wilson(total-len(missing),total)
        endpoints[endpoint]={'independent_groups':total,
            'maximum_covered_groups':total-len(missing),
            'maximum_coverage_Wilson95':interval,
            'feasible':bool(interval and interval[0]>=protocol['minimum_coverage_Wilson_lower95'])}
    return {'endpoints':endpoints,'control_groups':counts,
        'feasible':len(calibration_groups)>=protocol['minimum_calibration_groups']
            and len(assessment_groups)>=protocol['minimum_assessment_groups']
            and all(v>=protocol['minimum_independent_groups_per_control'] for v in counts.values())
            and all(v['feasible'] for v in endpoints.values())}


def _control_features(name,packet,prediction):
    """Require actual observations/outcomes; a control name is insufficient."""
    endpoint,status=CONTROL_TARGETS[name]; result=prediction['endpoints'][endpoint]
    if status=='abstained':
        if result['status']!='abstained' or result['value'] is not None:return False
    elif result['value'] is None:return False
    all_segments=[s for c in packet['camera_codings'] for s in c['segments']]
    observed=packet['content_observations']; plan=packet['camera_plan']
    issues={i for s in all_segments for i in s['issues']}
    issue_controls={'camera_object_ambiguity':'camera_object_ambiguity',
        'rigid_foreground_ambiguity':'rigid_foreground_ambiguity',
        'reference_frame_ambiguity':'reference_frame_ambiguity',
        'zoom_dolly_ambiguity':'zoom_dolly_ambiguity','pan_truck_ambiguity':'pan_truck_ambiguity',
        'view_occlusion':'occluded_view'}
    if name in issue_controls:return issue_controls[name] in issues
    if name=='unknown_view':return any(s['status']=='unknown' for s in all_segments)
    if name=='coder_disagreement':return bool(result.get('raw',{}).get('disagreement_frames'))
    moving=any(p['effects']!=['fixed_view'] for p in plan)
    fixed=all(s['status']=='observed' and s['effects']==['fixed_view'] for s in all_segments)
    if name=='subject_only_motion':return moving and fixed and all('subject_only_motion' in s['evidence'] for s in all_segments) and result['value']==0
    if name=='signed_direction_reversal':
        expected=methods._expanded(plan,len(observed['timestamps']))
        actual=methods._expanded(packet['camera_codings'][0]['segments'],len(expected))
        opposite=dict(methods.OPPOSITES+[(b,a) for a,b in methods.OPPOSITES])
        return bool(result['value']==0 and all(len(p['effects'])==1
            and p['effects'][0] in opposite and a['effects']==[opposite[p['effects'][0]]]
            and a['reference_frame']==p['reference_frame'] and a['subject_id']==p['subject_id']
            for p,a in zip(expected,actual)))
    if name=='phase_order_reversal':
        effects=[(p['effects'],p['reference_frame'],p['subject_id']) for p in plan]
        segs=packet['camera_codings'][0]['segments']
        actual=[(p['effects'],p['reference_frame'],p['subject_id']) for p in segs]
        return len(effects)>=2 and effects!=list(reversed(effects)) and actual==list(reversed(effects)) and result['value']<1
    if name=='exact_freeze':return moving and len(set(observed['frame_hashes']))==1 and result['value']==0
    if name=='legitimate_static':return fixed and not moving and not observed['requires_motion'] and result['value']==1
    if name=='unprompted_cut':return any(s['status']=='cut' for s in all_segments) and result['value']==0
    if name=='illumination_only':return fixed and not moving and not observed['defects'] and len(set(observed['frame_hashes']))>1 and all('illumination_only' in s['evidence'] for s in all_segments) and result['value']==1
    atoms=prediction['endpoints']['prompt_adherence'].get('raw',{}).get('constraints',[])
    if name=='wrong_object':return any(a['kind'] in {'exists','count'} and a['satisfied_fraction']==0 for a in atoms) and all(f['objects'] for f in observed['frames'])
    if name in {'wrong_attribute_binding','wrong_action_binding'}:
        kind='attribute' if name=='wrong_attribute_binding' else 'action'
        field='attributes' if kind=='attribute' else 'actions'
        return any(c['kind']==kind and any(any(not methods.content.selected(o,c['subject']) and c['value'] in o[field]
            for o in f['objects']) for f in observed['frames'][c['start']:c['stop']]) for c in observed['constraints'])
    if name=='reversed_event_order':return any(a['kind']=='before' and a['satisfied_fraction']==0 for a in atoms)
    return any(d['kind']==name and d['severity']=='severe' for d in observed['defects'])


def _reference(ref,case,protocol,excluded):
    require(type(ref) is dict and set(ref)=={'schema_version','case_id','binding_sha256','role','judgments'}
        and ref['schema_version']==SCHEMA+'-references' and ref['case_id']==case['id']
        and ref['binding_sha256']==case['binding_sha256']
        and ref['role']=='independent_endpoint_reference'
        and methods.digest(ref)==case['reference_packet_sha256'],'REFERENCE_BINDING')
    judgments=ref['judgments']
    require(type(judgments) is list and protocol['minimum_reference_judges']<=len(judgments)
        <=protocol['maximum_reference_judges'],'REFERENCE_COUNT')
    ids=[]; records=[]
    for j in judgments:
        require(type(j) is dict and set(j)=={'reviewer_id','source_record_sha256','scores','statuses','control_reference_sha256'}
            and methods.identity(j['reviewer_id']) and _sha(j['source_record_sha256'])
            and type(j['scores']) is dict and set(j['scores'])==set(ENDPOINTS)
            and type(j['statuses']) is dict and set(j['statuses'])==set(ENDPOINTS)
            and all(j['statuses'][e] in {'scored','abstained','unknown'}
                and (methods.finite(j['scores'][e]) and 0<=j['scores'][e]<=1
                     if j['statuses'][e]=='scored' else j['scores'][e] is None) for e in ENDPOINTS),
            'REFERENCE_JUDGMENT')
        require(j['control_reference_sha256'] is None if case['control']=='ordinary_generated_video'
            else _sha(j['control_reference_sha256']),'ORIGINAL_CONTROL_REFERENCE')
        ids.append(j['reviewer_id']);records.append(j['source_record_sha256'])
    require(len(set(ids))==len(ids) and not set(ids)&excluded,'AUTHOR_LEAKAGE')
    require(len(set(records))==len(records),'COPIED_REFERENCE_RECORD')
    if case['control']!='ordinary_generated_video':
        require(len({j['control_reference_sha256'] for j in judgments})==len(judgments),
            'COPIED_CONTROL_REFERENCE')
    return judgments


def assess(plan,packets,predictions,references,protocol):
    validate_plan(plan,protocol)
    require(all(type(v) is list and len(v)==len(plan['cases']) for v in [packets,predictions,references]),
        'COMPLETE_ORIGINAL_COHORT')
    excluded={plan['operator_id']}
    for p in packets:
        methods.validate_packet(p)
        excluded.update(p['content_observations']['provenance']['observer_ids'])
        excluded.update(c['coder_id'] for c in p['camera_codings'])
    rows=[]; controls=defaultdict(list); original_reference_records=set()
    for case,packet,prediction,ref in zip(plan['cases'],packets,predictions,references):
        binding=packet['content_observations']['binding']
        require(methods.digest(packet)==case['observation_packet_sha256']
            and methods.digest(binding)==case['binding_sha256']
            and binding['artifact_sha256']==case['artifact_sha256']
            and binding['group_id']==case['group_id'] and binding['dataset_sha256']==plan['dataset_sha256'],
            'ORIGINAL_OBSERVATION_SCOPE')
        require(methods.digest(prediction)==methods.digest(methods.evaluate(packet)), 'PREDICTION_RECOMPUTATION')
        judges=_reference(ref,case,protocol,excluded)
        current_records={j['source_record_sha256'] for j in judges}
        require(not original_reference_records&current_records,'REFERENCE_RECORD_REPLAY')
        original_reference_records.update(current_records)
        endpoints={}
        for e in ENDPOINTS:
            statuses=[j['statuses'][e] for j in judges]; scores=[j['scores'][e] for j in judges]
            agreed=all(s=='scored' for s in statuses) and max(scores)-min(scores)<=protocol['maximum_reference_spread']
            abstain=all(s=='abstained' for s in statuses)
            actual=prediction['endpoints'][e]['value']; covered=agreed and actual is not None
            error=abs(actual-sum(scores)/len(scores)) if covered else None
            endpoints[e]={'predicted':actual,'reference_agreed':bool(agreed),'covered':bool(covered),
                'absolute_error':error,'expected_abstention':abstain,
                'success':bool(covered and error<=protocol['maximum_case_error'] or abstain
                    and actual is None and prediction['endpoints'][e]['status']=='abstained')}
        control_ok=True
        if case['control'] in CONTROLS:
            spec=protocol['control_prescriptions'][case['control']]; e=spec['endpoint']; bounds=spec['range']
            actual=prediction['endpoints'][e]['value']
            control_ok=_control_features(case['control'],packet,prediction) and all(
                j['statuses'][e]==spec['status'] and (j['scores'][e] is None if bounds is None else
                    bounds[0]<=j['scores'][e]<=bounds[1]) for j in judges)
            control_ok=control_ok and (actual is None if bounds is None else actual is not None and bounds[0]<=actual<=bounds[1])
        row={'id':case['id'],'group_id':case['group_id'],'split':case['split'],'control':case['control'],
            'prescribed_control_criteria_met':bool(control_ok),'endpoints':endpoints}
        rows.append(row)
        if case['split']=='assessment':controls[case['control']].append(row)
    folds={}
    for split in ['calibration','assessment']:
        endpoints={}; groups=plan[split+'_groups']
        for e in ENDPOINTS:
            summaries=[]
            for group in groups:
                members=[r['endpoints'][e] for r in rows if r['split']==split and r['group_id']==group]
                errors=[r['absolute_error'] for r in members if r['absolute_error'] is not None]
                summaries.append({'group_id':group,'covered':all(r['covered'] for r in members),
                    'success':all(r['success'] for r in members),'MAE':sum(errors)/len(errors) if errors else None})
            count=len(groups); coverage=sum(r['covered'] for r in summaries); successes=sum(r['success'] for r in summaries)
            errors=[r['MAE'] for r in summaries if r['MAE'] is not None]
            endpoints[e]={'independent_groups':count,'covered_groups':coverage,'successful_groups':successes,
                'coverage_Wilson95':wilson(coverage,count),'success_Wilson95':wilson(successes,count),
                'MAE':sum(errors)/len(errors) if errors else None,'MAE_is_conditional_on_scored_groups':True,
                'group_results':summaries}
        folds[split]=endpoints
    missing=sorted(c for c in CONTROLS if len({r['group_id'] for r in controls[c]})<protocol['minimum_independent_groups_per_control'])
    failed={c:sorted({e for r in controls[c] for e in ENDPOINTS
                     if not r['endpoints'][e]['success'] or not r['prescribed_control_criteria_met']})
            for c in CONTROLS if controls[c]}
    enough=len(plan['calibration_groups'])>=protocol['minimum_calibration_groups'] and len(plan['assessment_groups'])>=protocol['minimum_assessment_groups']
    passes={e:bool(enough and r['coverage_Wilson95'] and r['coverage_Wilson95'][0]>=protocol['minimum_coverage_Wilson_lower95']
        and r['success_Wilson95'][0]>=protocol['minimum_success_Wilson_lower95'] and r['MAE'] is not None
        and r['MAE']<=protocol['maximum_MAE']) for e,r in folds['assessment'].items()}
    return {'schema_version':SCHEMA+'-engineering-assessment','plan_sha256':methods.digest(plan),
        'source_sha256':methods.source_pins(),'policy_sha256':methods.digest(methods.POLICY),
        'protocol_sha256':methods.digest(protocol),'folds':folds,'cases':rows,
        'endpoint_criteria_met':passes,'missing_controls':missing,'failed_controls':failed,
        'numerical_criteria_met':all(passes.values()) and not missing and not any(failed.values()),
        'prework_layout_feasibility':layout_feasibility(plan['calibration_groups'],plan['assessment_groups'],plan['cases'],protocol),
        'qualification':{'qualified':False,'scope':'perceived-camera-annotation-assisted-engineering-only',
            'blockers':['external_protocol_approval_and_original_human_authentication_required',
                'prospective_registration_and_fresh_native_source_audit_required',
                'independent_qualification_issuer_review_required','production_method_registry_remains_closed']},
        'human_identity_authenticated':False,'real_qualification_issued':False,
        'scientific_units_emitted':False,'quality_qualified':False,'release_qualified':False}
