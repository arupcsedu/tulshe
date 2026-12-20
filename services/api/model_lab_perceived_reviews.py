"""Authenticate original human custody for the named perceived instrument.

Only pinned issuer rosters and content-addressed private original records are
accepted. This boundary checks signatures/current membership/custody, not the
truth of a perception or the competence of a person from their name. Independent
issuer approval and actual human work remain external prerequisites. No media,
providers, writes, approvals, identities or qualifications are created here.
"""
import base64

from . import model_lab_grounded_qualification as shared
from . import model_lab_endpoint_protocol as ep
from .db import digest,now
from ml.ltx_lab import perceived_camera as methods

SCHEMA=ep.PERCEIVED_CERT
CAMERA='perceived_camera_coder'
CONTENT='content_observer'
REFERENCE='independent_endpoint_reference'
MODES={CAMERA:'camera_request_hidden',CONTENT:'content_request_visible',REFERENCE:'reference_request_visible'}


def require(value,code):
    if not value:raise ValueError('PERCEIVED_REVIEW_'+code)


def _sha(value):
    return type(value)is str and ep.SHA.fullmatch(value) is not None


def _proof(authority,checksum):
    require(_sha(checksum),'CONTENT_ADDRESSED_PROOF')
    from . import model_lab_campaign_evidence as evidence
    return evidence._proof(authority,checksum)


def _scope(row,issuer):
    return {'workspace_id':row['workspace_id'],'campaign_id':row['id'],
        'head_epoch':row['head_epoch'],'dataset_digest':issuer['dataset_digest']}


def _facts(packet):
    original=packet['content_observations'];binding=original['binding']
    return {'binding_sha256':digest(binding),
        **{k:binding[k]for k in ['artifact_sha256','decode_receipt_sha256','pts_sha256']},
        'frame_hashes_sha256':digest(original['frame_hashes'])}


def _profile(conn,row,issuer,method_source_digest):
    require(type(issuer)is dict and issuer['workspace_id']==row['workspace_id']
        and issuer['campaign_id']==row['id'] and type(issuer['head_epoch'])is int
        and issuer['head_epoch']==row['head_epoch'] and _sha(method_source_digest)
        and issuer['source_digest']==method_source_digest
        and shared._timestamp(issuer['valid_from'])<=now()<shared._timestamp(issuer['expires_at']), 'CURRENT_ISSUER')
    for field in ['dataset_digest','reviewer_training_protocol_sha256','blinding_protocol_sha256']:
        require(_sha(issuer[field]),'ISSUER_PROTOCOL')
    observers=issuer['measurement_observers'];judges=issuer['reference_judges']
    require(type(observers)is dict and 3<=len(observers)<=32
        and type(judges)is dict and 3<=len(judges)<=32
        and all(methods.identity(v)for v in set(observers)|set(judges)), 'CURRENT_HUMAN_ROSTER')
    require(not set(observers)&set(judges) and issuer['issuer_id']not in set(observers)|set(judges)
        and row['operator_id']not in set(observers)|set(judges)|{issuer['issuer_id']}, 'SEPARATE_ROLES')
    try:
        keys=[base64.b64decode(k,validate=True)for k in [issuer['issuer_public_key'],*observers.values(),*judges.values()]]
    except Exception as error:raise ValueError('PERCEIVED_REVIEW_PUBLIC_KEYS')from error
    require(all(len(k)==32 for k in keys) and len(set(keys))==len(keys),'DISTINCT_PUBLIC_KEYS')
    shared._active(conn,row,issuer['issuer_id'])


def _approved_protocols(row,issuer,authority):
    """The real program/rubric and blind-view rules must exist, not just hashes."""
    result={}
    for kind,field in [('reviewer-training','reviewer_training_protocol_sha256'),('blinding','blinding_protocol_sha256')]:
        claims=shared._signature(_proof(authority,issuer[field]),issuer['issuer_public_key'])
        expected={'schema_version':SCHEMA+'-'+kind+'-protocol','issuer_id':issuer['issuer_id'],
            **_scope(row,issuer),'method_source_digest':issuer['source_digest']}
        extras=({'role_exercises','assessment_rubric'}if kind=='reviewer-training'else
            {'role_views','request_hidden_roles','forbidden_material'})
        require(set(claims)==set(expected)|extras|{'issued_at','expires_at'}
            and all(claims[k]==v for k,v in expected.items())
            and shared._timestamp(claims['issued_at'])<=now()<shared._timestamp(claims['expires_at']),
            'ORIGINAL_APPROVED_'+kind.upper().replace('-','_')+'_PROTOCOL')
        if kind=='reviewer-training':
            exercises=claims['role_exercises']
            require(type(exercises)is dict and set(exercises)==set(MODES)
                and all(type(v)is list and 1<=len(v)<=64 and all(methods.identity(e)for e in v)
                    and len(set(v))==len(v)for v in exercises.values())
                and type(claims['assessment_rubric'])is str and 8<=len(claims['assessment_rubric'])<=8000,
                'APPROVED_TRAINING_RUBRIC')
        else:
            require(claims['role_views']==MODES and claims['request_hidden_roles']==[CAMERA]
                and claims['forbidden_material']==['model_identity','other_observations','predictions'],
                'APPROVED_BLINDING_RULES')
        result[kind]=claims
    return result


def _spans(value,n):
    return (type(value)is list and 1<=len(value)<=32 and all(type(s)is list and len(s)==2
        and all(type(v)is int for v in s) and 0<=s[0]<s[1]<=n for s in value))


def _notes(authority,pin,packet,reviewer,role,*,after,before):
    record=_proof(authority,pin)
    expected={'schema_version':SCHEMA+'-original-human-notes','reviewer_id':reviewer,'role':role,
        **_facts(packet)}
    require(type(record)is dict and set(record)==set(expected)|{'recorded_at','observations'}
        and all(record[k]==v for k,v in expected.items())
        and after<shared._timestamp(record['recorded_at'])<=before, 'ORIGINAL_HUMAN_NOTES')
    rows=record['observations'];n=packet['content_observations']['geometry']['frames']
    require(type(rows)is list and 1<=len(rows)<=240 and all(type(o)is dict and set(o)=={'start','stop','note'}
        and type(o['start'])is int and type(o['stop'])is int and 0<=o['start']<o['stop']<=n
        and type(o['note'])is str and 8<=len(o['note'])<=2000 for o in rows),'ORIGINAL_FRAME_LOCAL_NOTES')
    return record


def _training(conn,row,issuer,authority,pin,reviewer,role,view_at):
    claims=shared._signature(_proof(authority,pin),issuer['issuer_public_key'])
    expected={'schema_version':SCHEMA+'-reviewer-training','workspace_id':row['workspace_id'],
        'issuer_id':issuer['issuer_id'],'reviewer_id':reviewer,'role':role,
        'training_protocol_sha256':issuer['reviewer_training_protocol_sha256'],
        'method_source_digest':issuer['source_digest'],'decision':'competency_approved'}
    require(set(claims)==set(expected)|{'original_training_record_sha256','completed_at','expires_at'}
        and all(claims[k]==v for k,v in expected.items())
        and shared._timestamp(claims['completed_at'])<=view_at<shared._timestamp(claims['expires_at'])
        and now()<shared._timestamp(claims['expires_at']),'CURRENT_APPROVED_TRAINING')
    original=_proof(authority,claims['original_training_record_sha256'])
    expected={'schema_version':SCHEMA+'-original-training-record','reviewer_id':reviewer,'role':role,
        'training_protocol_sha256':issuer['reviewer_training_protocol_sha256'],'trainer_id':issuer['issuer_id']}
    require(type(original)is dict and set(original)==set(expected)|{'exercise_responses','trainer_assessment'}
        and all(original[k]==v for k,v in expected.items())
        and type(original['trainer_assessment'])is str and 8<=len(original['trainer_assessment'])<=4000,
        'ORIGINAL_TRAINING_ASSESSMENT')
    exercises=original['exercise_responses']
    require(type(exercises)is list and 1<=len(exercises)<=64 and all(type(e)is dict
        and set(e)=={'exercise_id','response'} and methods.identity(e['exercise_id'])
        and type(e['response'])is str and 8<=len(e['response'])<=4000 for e in exercises)
        and len({e['exercise_id']for e in exercises})==len(exercises), 'ORIGINAL_TRAINING_EXERCISES')
    protocol=_approved_protocols(row,issuer,authority)['reviewer-training']
    require(shared._timestamp(protocol['issued_at'])<=shared._timestamp(claims['completed_at'])
        and {e['exercise_id']for e in exercises}==set(protocol['role_exercises'][role]),
        'ALL_APPROVED_TRAINING_EXERCISES')


def _view(row,issuer,authority,pin,packet,reviewer,role,after):
    claims=shared._signature(_proof(authority,pin),issuer['issuer_public_key'])
    expected={'schema_version':SCHEMA+'-blind-view','issuer_id':issuer['issuer_id'],
        **_scope(row,issuer),**_facts(packet),'reviewer_id':reviewer,'role':role,
        'subject_map_sha256':packet['subject_map_sha256'],
        'blinding_protocol_sha256':issuer['blinding_protocol_sha256'],'view_mode':MODES[role]}
    require(set(claims)==set(expected)|{'assignment_id','material_sha256','prepared_at','expires_at'}
        and all(claims[k]==v for k,v in expected.items()) and methods.identity(claims['assignment_id'])
        and after<shared._timestamp(claims['prepared_at'])<=now()<shared._timestamp(claims['expires_at']),
        'ORIGINAL_BLIND_VIEW')
    material=_proof(authority,claims['material_sha256'])
    fields=['encoded_video','literal_frame_clock','opaque_subject_map']+([]if role==CAMERA else['request'])
    expected={'schema_version':SCHEMA+'-original-blind-material',**_facts(packet),
        'subject_map_sha256':packet['subject_map_sha256'],'role':role,'view_mode':MODES[role],
        'visible_fields':fields,'assignment_id':claims['assignment_id'],
        'blinding_protocol_sha256':issuer['blinding_protocol_sha256']}
    require(type(material)is dict and material==expected,'ORIGINAL_BLIND_MATERIAL')
    subject_map=shared._signature(_proof(authority,packet['subject_map_sha256']),issuer['issuer_public_key'])
    require(shared._timestamp(subject_map['issued_at'])<=shared._timestamp(claims['prepared_at']),
        'SUBJECT_MAP_BEFORE_BLIND_VIEW')
    return shared._timestamp(claims['prepared_at'])


def _subject_map(row,issuer,authority,packet,after):
    claims=shared._signature(_proof(authority,packet['subject_map_sha256']),issuer['issuer_public_key'])
    expected={'schema_version':SCHEMA+'-blind-subject-map','issuer_id':issuer['issuer_id'],
        **_scope(row,issuer),**_facts(packet),'blinding_protocol_sha256':issuer['blinding_protocol_sha256'],
        'reference_convention':'upright-presented-view;visible-subject-relative;no-world-axis-inference'}
    require(set(claims)==set(expected)|{'subjects','issued_at','expires_at'}
        and all(claims[k]==v for k,v in expected.items())
        and after<shared._timestamp(claims['issued_at'])<=now()<shared._timestamp(claims['expires_at']),
        'ORIGINAL_BLIND_SUBJECT_MAP')
    subjects=claims['subjects']; require(type(subjects)is list and len(subjects)<=32,'BLIND_SUBJECTS')
    ids=set();orientation={}
    for subject in subjects:
        require(type(subject)is dict and set(subject)=={'id','visible_description','orientation_record_sha256'}
            and methods.identity(subject['id']) and subject['id']not in ids
            and type(subject['visible_description'])is str and 8<=len(subject['visible_description'])<=2000,
            'OPAQUE_SUBJECT_IDENTITY')
        ids.add(subject['id'])
        if subject['orientation_record_sha256'] is None:continue
        original=_proof(authority,subject['orientation_record_sha256'])
        expected={'schema_version':SCHEMA+'-visible-orientation-observation',**_facts(packet),
            'subject_id':subject['id'],'reference_frame':'viewer_upright'}
        require(type(original)is dict and set(original)==set(expected)|{'orientation_status','frame_spans','orientation_notes'}
            and all(original[k]==v for k,v in expected.items())
            and original['orientation_status']in{'visible','ambiguous'}
            and _spans(original['frame_spans'],packet['content_observations']['geometry']['frames'])
            and type(original['orientation_notes'])is list and 1<=len(original['orientation_notes'])<=32
            and all(type(v)is str and 8<=len(v)<=2000 for v in original['orientation_notes']),
            'ORIGINAL_VISIBLE_ORIENTATION')
        orientation[subject['id']]=original
    for coder in packet['camera_codings']:
        for s in coder['segments']:
            if s['status']!='observed' or s['reference_frame']!='subject_relative':continue
            o=orientation.get(s['subject_id'])
            require(o and o['orientation_status']=='visible'
                and all(any(a<=i<b for a,b in o['frame_spans'])for i in range(s['start'],s['stop'])),
                'SUBJECT_ARC_REQUIRES_VISIBLE_ORIENTATION')


def _human(conn,row,packet,issuer,authority,envelope,role,record_sha256,*,after,method_source_digest):
    require(type(envelope)is dict and type(envelope.get('claims'))is dict,'HUMAN_SIGNATURE')
    ident=envelope['claims'].get('reviewer_id')
    roster=issuer['reference_judges']if role==REFERENCE else issuer['measurement_observers']
    require(ident in roster,'APPROVED_HUMAN_KEY')
    claims=shared._signature(envelope,roster[ident])
    expected={'schema_version':SCHEMA+'-human-attestation',**_scope(row,issuer),
        'reviewer_id':ident,'role':role,'record_sha256':record_sha256,
        'binding_sha256':_facts(packet)['binding_sha256'],'method_source_digest':method_source_digest}
    require(set(claims)==set(expected)|{'view_sha256','training_record_sha256','original_notes_sha256','issued_at'}
        and all(claims[k]==v for k,v in expected.items()),'ORIGINAL_HUMAN_ATTESTATION')
    shared._active(conn,row,ident)
    view_at=_view(row,issuer,authority,claims['view_sha256'],packet,ident,role,after)
    issued=shared._timestamp(claims['issued_at'])
    require(view_at<issued<=now(),'ORIGINAL_OBSERVATION_ORDER')
    _training(conn,row,issuer,authority,claims['training_record_sha256'],ident,role,view_at)
    _notes(authority,claims['original_notes_sha256'],packet,ident,role,after=view_at,before=issued)
    return ident,claims


def authenticate_observations(conn,row,packet,issuer,authority,signatures,*,after,method_source_digest):
    methods.validate_packet(packet);_profile(conn,row,issuer,method_source_digest)
    require(packet['content_observations']['binding']['dataset_sha256']==issuer['dataset_digest'], 'DATASET_SCOPE')
    require(type(signatures)is dict and set(signatures)=={'camera_coders','content_observers'}
        and all(type(signatures[k])is list for k in signatures),'SEPARATE_ORIGINAL_SIGNATURES')
    require(after<=now(),'ENROLLMENT_CLOCK')
    _subject_map(row,issuer,authority,packet,after)
    coders=packet['camera_codings'];observers=packet['content_observations']['provenance']['observer_ids']
    require(len(signatures['camera_coders'])==len(coders)
        and len(signatures['content_observers'])==len(observers), 'EXACT_ORIGINAL_AUTHORS')
    cameras=[];contents=[]
    for coding,envelope in zip(coders,signatures['camera_coders']):
        body=methods.original_coding(coding)
        require(_proof(authority,coding['original_observation_sha256'])==body,'ORIGINAL_BLIND_CODING_BODY')
        ident,claims=_human(conn,row,packet,issuer,authority,envelope,CAMERA,
            coding['original_observation_sha256'],after=after,method_source_digest=method_source_digest)
        require(ident==coding['coder_id'] and claims['view_sha256']==coding['blind_view_sha256']
            and claims['training_record_sha256']==coding['training_record_sha256'],'ORIGINAL_CODER_CUSTODY')
        cameras.append(ident)
    body=packet['content_observations'];pin=digest(body)
    require(_proof(authority,pin)==body,'ORIGINAL_CONTENT_OBSERVATIONS')
    for envelope in signatures['content_observers']:
        ident,_=_human(conn,row,packet,issuer,authority,envelope,CONTENT,pin,
            after=after,method_source_digest=method_source_digest)
        contents.append(ident)
    require(len(set(cameras))==len(cameras) and len(set(contents))==len(contents)
        and set(contents)==set(observers) and not set(cameras)&set(contents), 'CAMERA_CONTENT_AUTHOR_SEPARATION')
    return {'camera_coder_ids':sorted(cameras),'content_observer_ids':sorted(contents),
        'evidence_sha256':digest({'signatures':signatures,'packet_sha256':digest(packet),
            'method_source_digest':method_source_digest})}


def _control(authority,case,packet,judgment,protocol):
    pin=judgment['control_reference_sha256']
    if case['control']=='ordinary_generated_video':
        require(pin is None,'ORDINARY_NO_CONTROL_ALIAS');return
    record=_proof(authority,pin)
    expected={'schema_version':SCHEMA+'-independent-control-observation',
        'reviewer_id':judgment['reviewer_id'],'case_id':case['id'],**_facts(packet),
        'control':case['control'],'prescription_sha256':digest(protocol['control_prescriptions'][case['control']])}
    require(type(record)is dict and set(record)==set(expected)|{'frame_spans','original_observation_sha256'}
        and all(record[k]==v for k,v in expected.items())
        and _spans(record['frame_spans'],packet['content_observations']['geometry']['frames']),
        'ORIGINAL_INDEPENDENT_CONTROL')
    return record['original_observation_sha256']


def authenticate_references(conn,row,case,packet,reference,signatures,issuer,authority,protocol,*,after):
    from ml.ltx_lab import perceived_camera_study as study
    methods.validate_packet(packet);study.validate_protocol(protocol)
    _profile(conn,row,issuer,issuer['source_digest'])
    require(packet['content_observations']['binding']['dataset_sha256']==issuer['dataset_digest'], 'DATASET_SCOPE')
    _subject_map(row,issuer,authority,packet,after)
    require(type(reference)is dict and set(reference)=={'schema_version','case_id','binding_sha256','role','judgments'}
        and reference['schema_version']==study.SCHEMA+'-references' and reference['case_id']==case['id']
        and reference['binding_sha256']==digest(packet['content_observations']['binding'])
        and reference['role']==REFERENCE,'REFERENCE_SCOPE')
    judgments=reference['judgments']
    require(type(judgments)is list and protocol['minimum_reference_judges']<=len(judgments)<=protocol['maximum_reference_judges']
        and type(signatures)is list and len(signatures)==len(judgments),'EXACT_REFERENCE_AUTHORS')
    ids=[]
    for judgment,envelope in zip(judgments,signatures):
        require(type(judgment)is dict and set(judgment)=={'reviewer_id','source_record_sha256','scores','statuses','control_reference_sha256'},
            'REFERENCE_ORIGINAL_FIELDS')
        require(type(judgment['scores'])is dict and set(judgment['scores'])==set(methods.ENDPOINTS)
            and type(judgment['statuses'])is dict and set(judgment['statuses'])==set(methods.ENDPOINTS)
            and all(judgment['statuses'][e]in{'scored','abstained','unknown'}
                and (methods.finite(judgment['scores'][e]) and 0<=judgment['scores'][e]<=1
                    if judgment['statuses'][e]=='scored'else judgment['scores'][e] is None)for e in methods.ENDPOINTS),
            'REFERENCE_ENDPOINT_VALUES')
        original={'case_id':case['id'],'binding_sha256':reference['binding_sha256'],
            'judgment':{k:v for k,v in judgment.items()if k!='source_record_sha256'}}
        pin=judgment['source_record_sha256']
        require(pin==digest(original) and _proof(authority,pin)==original,'ORIGINAL_REFERENCE_BODY')
        ident,claims=_human(conn,row,packet,issuer,authority,envelope,REFERENCE,pin,
            after=after,method_source_digest=issuer['source_digest'])
        require(ident==judgment['reviewer_id'],'ORIGINAL_REFERENCE_AUTHOR')
        notes=_control(authority,case,packet,judgment,protocol)
        require(notes is None or notes==claims['original_notes_sha256'],'ORIGINAL_CONTROL_NOTES_CUSTODY')
        ids.append(ident)
    require(len(set(ids))==len(ids),'DISTINCT_REFERENCE_JUDGES')
    return set(ids)
