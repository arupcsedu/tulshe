"""Ephemeral original signatures/inert SELECTs; no humans, approvals or live DB."""
import base64
from copy import deepcopy
from datetime import datetime,timedelta,timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
import pytest

from . import model_lab_perceived_reviews as r
from .db import digest
from ml.ltx_lab import perceived_camera as m,perceived_camera_study as study
from ml.ltx_lab.test_perceived_camera import packet,phase,segment,seal
from ml.ltx_lab.test_perceived_camera_study import protocol


class InertMembership:
    def __init__(self,ids):self.ids=set(ids);self.calls=[]
    def execute(self,sql,params):
        assert sql.lstrip().startswith('SELECT') and 'FOR UPDATE'not in sql
        self.calls.append((sql,params))
        ident,workspace=params
        value=object()if ident in self.ids and workspace=='synthetic-workspace'else None
        class Result:
            def fetchone(self):return value
        return Result()


@pytest.fixture
def fixture(tmp_path,monkeypatch):
    tmp_path.chmod(0o700)
    start=datetime(2030,1,1,tzinfo=timezone.utc)
    clock=start+timedelta(seconds=10)
    monkeypatch.setattr(r,'now',lambda:clock)
    def iso(offset):return (start+timedelta(seconds=offset)).isoformat()
    keys={ident:Ed25519PrivateKey.generate()for ident in ['synthetic-issuer','synthetic-coder-0',
        'synthetic-coder-1','synthetic-content-observer','synthetic-judge-0','synthetic-judge-1','synthetic-judge-2']}
    def public(ident):return base64.b64encode(keys[ident].public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
    def signed(ident,claims):return {'algorithm':'Ed25519','claims':deepcopy(claims),
        'signature':base64.b64encode(keys[ident].sign(m.packed(claims))).decode()}
    def proof(value):
        raw=m.packed(value);pin=digest(value);path=tmp_path/(pin+'.json')
        if not path.exists():
            with path.open('xb')as stream:stream.write(raw)
            path.chmod(0o600)
        else:assert path.read_bytes()==raw
        return pin
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1,'operator_id':'synthetic-operator'}
    issuer={**r._scope(row,{'dataset_digest':'a'*64}),'issuer_id':'synthetic-issuer',
        'issuer_public_key':public('synthetic-issuer'),'source_digest':'b'*64,
        'measurement_observers':{k:public(k)for k in ['synthetic-coder-0','synthetic-coder-1','synthetic-content-observer']},
        'reference_judges':{k:public(k)for k in ['synthetic-judge-0','synthetic-judge-1','synthetic-judge-2']},
        'valid_from':iso(-100),'expires_at':iso(100)}
    common={'issuer_id':issuer['issuer_id'],**r._scope(row,issuer),'method_source_digest':issuer['source_digest'],
        'issued_at':iso(-50),'expires_at':iso(100)}
    training={**common,'schema_version':r.SCHEMA+'-reviewer-training-protocol',
        'role_exercises':{role:['exercise-one']for role in r.MODES},
        'assessment_rubric':'Synthetic test rubric, not a real competency approval.'}
    blinding={**common,'schema_version':r.SCHEMA+'-blinding-protocol','role_views':r.MODES.copy(),
        'request_hidden_roles':[r.CAMERA],'forbidden_material':['model_identity','other_observations','predictions']}
    issuer['reviewer_training_protocol_sha256']=proof(signed('synthetic-issuer',training))
    issuer['blinding_protocol_sha256']=proof(signed('synthetic-issuer',blinding))
    authority={'proof_root':str(tmp_path)}
    conn=InertMembership(set(keys)|{'synthetic-operator'})

    def build(*,arc=False,orientation_status='visible',orientation_stop=6,overlap=False,control=None):
        p=packet()
        if control=='signed_direction_reversal':
            for c in p['camera_codings']:c['segments']=[segment('apparent_pan_right')]
        if overlap:p['content_observations']['provenance']['observer_ids']=['synthetic-coder-0']
        if arc:
            p['camera_plan']=[phase('apparent_subject_arc_clockwise')]
            for c in p['camera_codings']:c['segments']=[segment('apparent_subject_arc_clockwise')]
        facts=r._facts(p);subjects=[]
        if arc:
            orientation={**facts,'schema_version':r.SCHEMA+'-visible-orientation-observation',
                'subject_id':'opaque-subject-1','reference_frame':'viewer_upright',
                'orientation_status':orientation_status,'frame_spans':[[0,orientation_stop]],
                'orientation_notes':['Synthetic visible orientation note, not real source observation.']}
            subjects=[{'id':'opaque-subject-1','visible_description':'Synthetic visible character without requested motion.',
                'orientation_record_sha256':proof(orientation)}]
        subject_map={'schema_version':r.SCHEMA+'-blind-subject-map','issuer_id':issuer['issuer_id'],
            **r._scope(row,issuer),**facts,'blinding_protocol_sha256':issuer['blinding_protocol_sha256'],
            'reference_convention':'upright-presented-view;visible-subject-relative;no-world-axis-inference',
            'subjects':subjects,'issued_at':iso(1),'expires_at':iso(100)}
        p['subject_map_sha256']=proof(signed('synthetic-issuer',subject_map))

        def human(ident,role,bodypin):
            training_original={'schema_version':r.SCHEMA+'-original-training-record','reviewer_id':ident,'role':role,
                'training_protocol_sha256':issuer['reviewer_training_protocol_sha256'],'trainer_id':issuer['issuer_id'],
                'exercise_responses':[{'exercise_id':'exercise-one','response':'Synthetic independent response for source test.'}],
                'trainer_assessment':'Synthetic trainer assessment; no real person or qualification.'}
            training_record={'schema_version':r.SCHEMA+'-reviewer-training','workspace_id':row['workspace_id'],
                'issuer_id':issuer['issuer_id'],'reviewer_id':ident,'role':role,
                'training_protocol_sha256':issuer['reviewer_training_protocol_sha256'],
                'method_source_digest':issuer['source_digest'],'decision':'competency_approved',
                'original_training_record_sha256':proof(training_original),'completed_at':iso(-20),'expires_at':iso(100)}
            trainpin=proof(signed('synthetic-issuer',training_record))
            assignment='synthetic-assignment-'+ident+'-'+role
            material={'schema_version':r.SCHEMA+'-original-blind-material',**facts,
                'subject_map_sha256':p['subject_map_sha256'],'role':role,'view_mode':r.MODES[role],
                'visible_fields':['encoded_video','literal_frame_clock','opaque_subject_map']+([]if role==r.CAMERA else['request']),
                'assignment_id':assignment,'blinding_protocol_sha256':issuer['blinding_protocol_sha256']}
            view={'schema_version':r.SCHEMA+'-blind-view','issuer_id':issuer['issuer_id'],**r._scope(row,issuer),**facts,
                'reviewer_id':ident,'role':role,'subject_map_sha256':p['subject_map_sha256'],
                'blinding_protocol_sha256':issuer['blinding_protocol_sha256'],'view_mode':r.MODES[role],
                'assignment_id':assignment,'material_sha256':proof(material),'prepared_at':iso(2),'expires_at':iso(100)}
            viewpin=proof(signed('synthetic-issuer',view))
            notes={'schema_version':r.SCHEMA+'-original-human-notes','reviewer_id':ident,'role':role,**facts,
                'recorded_at':iso(3),'observations':[{'start':0,'stop':6,
                    'note':'Synthetic original frame-local note; no actual media or reviewer.'}]}
            claims={'schema_version':r.SCHEMA+'-human-attestation',**r._scope(row,issuer),'reviewer_id':ident,
                'role':role,'record_sha256':bodypin,'binding_sha256':facts['binding_sha256'],
                'method_source_digest':issuer['source_digest'],'view_sha256':viewpin,
                'training_record_sha256':trainpin,'original_notes_sha256':proof(notes),'issued_at':iso(4)}
            return claims
        coders=[]
        for c in p['camera_codings']:
            c['subject_map_sha256']=p['subject_map_sha256']
            claims=human(c['coder_id'],r.CAMERA,'0'*64)
            c['training_record_sha256']=claims['training_record_sha256'];c['blind_view_sha256']=claims['view_sha256']
            c['original_observation_sha256']=proof(m.original_coding(c))
            claims['record_sha256']=c['original_observation_sha256']
            coders.append(signed(c['coder_id'],claims))
        contents=[]
        for ident in p['content_observations']['provenance']['observer_ids']:
            claims=human(ident,r.CONTENT,proof(p['content_observations']))
            contents.append(signed(ident,claims))
        signatures={'camera_coders':coders,'content_observers':contents}
        case={'id':'synthetic-case','control':control or 'ordinary_generated_video'}
        prediction=m.evaluate(seal(p))
        reference={'schema_version':study.SCHEMA+'-references','case_id':case['id'],
            'binding_sha256':facts['binding_sha256'],'role':r.REFERENCE,'judgments':[]}
        refs=[]
        for ident in issuer['reference_judges']:
            claims=human(ident,r.REFERENCE,'0'*64)
            judgment={'reviewer_id':ident,'scores':{e:prediction['endpoints'][e]['value']for e in m.ENDPOINTS},
                'statuses':{e:'scored'for e in m.ENDPOINTS},'control_reference_sha256':None}
            if control:
                judgment['control_reference_sha256']=proof({'schema_version':r.SCHEMA+'-independent-control-observation',
                    'reviewer_id':ident,'case_id':case['id'],**facts,'control':control,
                    'prescription_sha256':digest(protocol()['control_prescriptions'][control]),
                    'frame_spans':[[0,6]],'original_observation_sha256':claims['original_notes_sha256']})
            record={'case_id':case['id'],'binding_sha256':facts['binding_sha256'],'judgment':judgment.copy()}
            judgment['source_record_sha256']=proof(record)
            reference['judgments'].append(judgment)
            claims['record_sha256']=judgment['source_record_sha256']
            refs.append(signed(ident,claims))
        return p,signatures,case,reference,refs,human

    def load(pin):return r._proof(authority,pin)
    return {'build':build,'row':row,'issuer':issuer,'authority':authority,'conn':conn,'after':start,
        'proof':proof,'signed':signed,'load':load,'iso':iso,'training':training,'blinding':blinding}


def authenticate(f,p,signatures):
    return r.authenticate_observations(f['conn'],f['row'],p,f['issuer'],f['authority'],signatures,
        after=f['after'],method_source_digest=f['issuer']['source_digest'])


def references(f,p,case,reference,signatures):
    return r.authenticate_references(f['conn'],f['row'],case,p,reference,signatures,f['issuer'],f['authority'],
        protocol(),after=f['after'])


def test_actual_original_signatures_program_records_and_distinct_roles_authenticate(fixture):
    f=fixture;p,sigs,case,ref,refs,_=f['build']()
    result=authenticate(f,p,sigs)
    assert result['camera_coder_ids']==['synthetic-coder-0','synthetic-coder-1']
    assert result['content_observer_ids']==['synthetic-content-observer']
    assert len(result['evidence_sha256'])==64
    assert references(f,p,case,ref,refs)==set(f['issuer']['reference_judges'])
    assert all(q.lstrip().startswith('SELECT')and'FOR UPDATE'not in q for q,_ in f['conn'].calls)


def test_subject_relative_arc_requires_original_visible_orientation_at_every_frame(fixture):
    f=fixture;p,sigs,*_=f['build'](arc=True)
    assert authenticate(f,p,sigs)['camera_coder_ids']
    p,sigs,*_=f['build'](arc=True,orientation_status='ambiguous')
    with pytest.raises(ValueError,match='VISIBLE_ORIENTATION'):authenticate(f,p,sigs)
    p,sigs,*_=f['build'](arc=True,orientation_stop=5)
    with pytest.raises(ValueError,match='VISIBLE_ORIENTATION'):authenticate(f,p,sigs)


def test_camera_coder_cannot_also_see_request_as_content_observer(fixture):
    f=fixture;p,sigs,*_=f['build'](overlap=True)
    with pytest.raises(ValueError,match='CAMERA_CONTENT_AUTHOR_SEPARATION'):authenticate(f,p,sigs)


@pytest.mark.parametrize('ident',['synthetic-issuer','synthetic-coder-0','synthetic-content-observer'])
def test_current_revocation_blocks_original_approved_person(fixture,ident):
    f=fixture;p,sigs,*_=f['build']();f['conn'].ids.remove(ident)
    with pytest.raises(ValueError,match='CURRENT_HUMAN_MEMBERSHIP'):authenticate(f,p,sigs)


def test_reference_judge_revocation_and_copied_key_are_not_independent(fixture):
    f=fixture;p,sigs,case,ref,refs,_=f['build']()
    f['conn'].ids.remove('synthetic-judge-0')
    with pytest.raises(ValueError,match='CURRENT_HUMAN_MEMBERSHIP'):references(f,p,case,ref,refs)
    f['issuer']['reference_judges']['synthetic-judge-1']=f['issuer']['reference_judges']['synthetic-judge-0']
    with pytest.raises(ValueError,match='DISTINCT_PUBLIC_KEYS'):authenticate(f,p,sigs)


@pytest.mark.parametrize('mutation,code',[
    (lambda c,f:c.update(record_sha256='f'*64),'ORIGINAL_HUMAN_ATTESTATION'),
    (lambda c,f:c.update(binding_sha256='f'*64),'ORIGINAL_HUMAN_ATTESTATION'),
    (lambda c,f:c.update(method_source_digest='f'*64),'ORIGINAL_HUMAN_ATTESTATION'),
    (lambda c,f:c.update(role=r.CONTENT),'ORIGINAL_HUMAN_ATTESTATION'),
    (lambda c,f:c.update(issued_at=f['iso'](1)),'ORIGINAL_OBSERVATION_ORDER'),
    (lambda c,f:c.update(issued_at=f['iso'](20)),'ORIGINAL_OBSERVATION_ORDER'),
    (lambda c,f:c.update(trained=True),'ORIGINAL_HUMAN_ATTESTATION'),
    (lambda c,f:c.update(blind=True),'ORIGINAL_HUMAN_ATTESTATION'),
])
def test_even_correct_human_key_cannot_sign_changed_or_bool_only_custody(fixture,mutation,code):
    f=fixture;p,sigs,*_=f['build']();claims=sigs['camera_coders'][0]['claims'];mutation(claims,f)
    sigs['camera_coders'][0]=f['signed']('synthetic-coder-0',claims)
    with pytest.raises(ValueError,match=code):authenticate(f,p,sigs)


def test_unsigned_or_tampered_human_and_issuer_records_fail_actual_crypto(fixture):
    f=fixture;p,sigs,*_=f['build']()
    sigs['camera_coders'][0]['claims']['issued_at']=f['iso'](5)
    with pytest.raises(ValueError,match='SIGNATURE'):authenticate(f,p,sigs)
    p,sigs,*_=f['build']();claims=sigs['camera_coders'][0]['claims']
    training=f['load'](claims['training_record_sha256']);training['claims']['expires_at']=f['iso'](200)
    new=f['proof'](training);claims['training_record_sha256']=new
    sigs['camera_coders'][0]=f['signed']('synthetic-coder-0',claims)
    # Its coder body still pins the old training record; either original closure
    # or actual issuer signature must reject it, never accept a modified claim.
    with pytest.raises(ValueError,match='SIGNATURE|CUSTODY'):authenticate(f,p,sigs)


@pytest.mark.parametrize('field,value,code',[
    ('prepared_at',-1,'ORIGINAL_BLIND_VIEW'),
    ('expires_at',5,'ORIGINAL_BLIND_VIEW'),
    ('view_mode','content_request_visible','ORIGINAL_BLIND_VIEW'),
    ('artifact_sha256','f'*64,'ORIGINAL_BLIND_VIEW'),
    ('pts_sha256','f'*64,'ORIGINAL_BLIND_VIEW'),
])
def test_issuer_view_receipt_must_bind_actual_clock_bytes_and_hidden_request(fixture,field,value,code):
    f=fixture;p,sigs,*_=f['build']();claims=sigs['camera_coders'][0]['claims']
    view=f['load'](claims['view_sha256'])['claims']
    view[field]=f['iso'](value)if type(value)is int else value
    claims['view_sha256']=f['proof'](f['signed']('synthetic-issuer',view))
    sigs['camera_coders'][0]=f['signed']('synthetic-coder-0',claims)
    with pytest.raises(ValueError,match=code):authenticate(f,p,sigs)


def test_model_request_or_other_coder_material_cannot_enter_camera_view(fixture):
    f=fixture;p,sigs,*_=f['build']();claims=sigs['camera_coders'][0]['claims']
    view=f['load'](claims['view_sha256'])['claims'];material=f['load'](view['material_sha256'])
    material['visible_fields'].append('request')
    view['material_sha256']=f['proof'](material)
    claims['view_sha256']=f['proof'](f['signed']('synthetic-issuer',view))
    sigs['camera_coders'][0]=f['signed']('synthetic-coder-0',claims)
    with pytest.raises(ValueError,match='ORIGINAL_BLIND_MATERIAL'):authenticate(f,p,sigs)


@pytest.mark.parametrize('change,code',[
    ('expire','CURRENT_APPROVED_TRAINING'),('wrong_protocol','CURRENT_APPROVED_TRAINING'),
    ('missing_exercise','ALL_APPROVED_TRAINING_EXERCISES'),('missing_original','SCIENTIFIC|RECORD|FILE|PATH'),
])
def test_training_requires_actual_original_program_exercises_and_current_issuer_approval(fixture,change,code):
    f=fixture;p,sigs,*_=f['build']();claims=sigs['camera_coders'][0]['claims']
    training=f['load'](claims['training_record_sha256'])['claims']
    if change=='expire':training['expires_at']=f['iso'](5)
    elif change=='wrong_protocol':training['training_protocol_sha256']='f'*64
    elif change=='missing_exercise':
        original=f['load'](training['original_training_record_sha256'])
        original['exercise_responses'][0]['exercise_id']='unapproved-exercise'
        training['original_training_record_sha256']=f['proof'](original)
    else:training['original_training_record_sha256']='f'*64
    claims['training_record_sha256']=f['proof'](f['signed']('synthetic-issuer',training))
    sigs['camera_coders'][0]=f['signed']('synthetic-coder-0',claims)
    with pytest.raises((ValueError,OSError),match=None if change=='missing_original'else code):authenticate(f,p,sigs)


def test_original_note_must_be_same_person_frame_clock_and_after_view(fixture):
    f=fixture;p,sigs,*_=f['build']();claims=sigs['camera_coders'][0]['claims']
    note=f['load'](claims['original_notes_sha256']);note['recorded_at']=f['iso'](1)
    claims['original_notes_sha256']=f['proof'](note)
    sigs['camera_coders'][0]=f['signed']('synthetic-coder-0',claims)
    with pytest.raises(ValueError,match='ORIGINAL_HUMAN_NOTES'):authenticate(f,p,sigs)


def test_original_coding_hash_is_own_body_not_entire_packet_or_other_coder(fixture):
    f=fixture;p,sigs,*_=f['build']()
    body=f['load'](p['camera_codings'][0]['original_observation_sha256'])
    assert body==m.original_coding(p['camera_codings'][0])
    assert 'camera_plan'not in body and 'binding'not in body and 'content_observations'not in body
    assert sigs['camera_coders'][0]['claims']['record_sha256']!=digest(p)
    # Changing the request cannot be hidden by re-signing somebody else's body.
    p['camera_codings'][0]['segments'][0]['effects']=['apparent_pan_right'];seal(p)
    with pytest.raises((ValueError,OSError)):authenticate(f,p,sigs)


def test_reference_original_record_must_be_actual_proof_and_same_judgment(fixture):
    f=fixture;p,_,case,ref,refs,_=f['build']()
    ref['judgments'][0]['scores']['perceived_camera_adherence']=.2
    with pytest.raises(ValueError,match='ORIGINAL_REFERENCE_BODY'):references(f,p,case,ref,refs)


def test_current_judges_cannot_repeat_or_swap_original_author(fixture):
    f=fixture;p,_,case,ref,refs,_=f['build']()
    refs[0]=deepcopy(refs[1])
    with pytest.raises(ValueError,match='ORIGINAL_HUMAN_ATTESTATION|REFERENCE_AUTHOR'):references(f,p,case,ref,refs)


def test_ordinary_clip_cannot_borrow_critical_control_reference(fixture):
    f=fixture;p,_,case,ref,refs,human=f['build']()
    judgment=ref['judgments'][0];judgment['control_reference_sha256']='f'*64
    original={'case_id':case['id'],'binding_sha256':ref['binding_sha256'],
        'judgment':{k:v for k,v in judgment.items()if k!='source_record_sha256'}}
    judgment['source_record_sha256']=f['proof'](original)
    refs[0]=f['signed'](judgment['reviewer_id'],human(judgment['reviewer_id'],r.REFERENCE,judgment['source_record_sha256']))
    with pytest.raises(ValueError,match='ORDINARY_NO_CONTROL_ALIAS'):references(f,p,case,ref,refs)


def test_original_control_notes_are_separate_signed_judgments_bound_to_actual_prescription(fixture):
    f=fixture;p,sigs,case,ref,refs,_=f['build'](control='signed_direction_reversal')
    assert authenticate(f,p,sigs)['camera_coder_ids']
    assert references(f,p,case,ref,refs)==set(f['issuer']['reference_judges'])
    assert m.evaluate(p)['endpoints']['perceived_camera_adherence']['value']==0
    assert len({j['control_reference_sha256']for j in ref['judgments']})==3
    # A valid issuer/human signature cannot launder another judge's source notes.
    judgment=ref['judgments'][0];record=f['load'](judgment['control_reference_sha256'])
    record['original_observation_sha256']=refs[1]['claims']['original_notes_sha256']
    judgment['control_reference_sha256']=f['proof'](record)
    original={'case_id':case['id'],'binding_sha256':ref['binding_sha256'],
        'judgment':{k:v for k,v in judgment.items()if k!='source_record_sha256'}}
    judgment['source_record_sha256']=f['proof'](original)
    claims=refs[0]['claims'];claims['record_sha256']=judgment['source_record_sha256']
    refs[0]=f['signed'](judgment['reviewer_id'],claims)
    with pytest.raises(ValueError,match='CONTROL_NOTES_CUSTODY'):references(f,p,case,ref,refs)
