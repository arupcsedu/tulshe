"""Original synthetic identities/signatures and inert SQL only; no real keys."""
import base64
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import pytest

from . import model_lab_grounded_qualification as q
from .db import digest, now
from ml.ltx_lab.spec import packed


def synthetic_signer():
    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode()
    def sign(claims):
        return {'algorithm':'Ed25519','claims':deepcopy(claims),'signature':base64.b64encode(key.sign(packed(claims))).decode()}
    return public, sign


def test_real_library_signature_authentication_does_not_accept_changed_claims_or_key():
    public, sign = synthetic_signer(); envelope=sign({'synthetic_record':'no human approval'})
    assert q._signature(envelope,public)==envelope['claims']
    envelope['claims']['synthetic_record']='modified'
    with pytest.raises(ValueError,match='QUALIFICATION_SIGNATURE'): q._signature(envelope,public)
    public2,_=synthetic_signer()
    with pytest.raises(ValueError): q._signature(sign({'case':'fixture'}),public2)
    with pytest.raises(ValueError): q._signature({'independent':True},public)


def test_missing_issuer_fails_before_any_canonical_execution_or_positive_claim(monkeypatch):
    monkeypatch.delenv(q.ENV,raising=False); monkeypatch.delenv(q.ENV+'_SHA256',raising=False)
    with pytest.raises(ValueError,match='APPROVED_EXTERNAL_ISSUER_UNAVAILABLE'):
        q.qualify(None,{'id':'synthetic','workspace_id':'synthetic','head_epoch':1},{'qualified':True}, {})


@pytest.fixture
def human():
    public,sign=synthetic_signer(); row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1,'operator_id':'synthetic-operator'}
    issuer={'issuer_id':'synthetic-issuer','measurement_observers':{'synthetic-observer':public},'reference_judges':{'synthetic-judge':public}}
    after=now()-timedelta(minutes=2)
    claims={'schema_version':q.SCHEMA+'-human-record','human_id':'synthetic-observer','role':'measurement_observer',
        'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':1,'record_sha256':'a'*64,
        'issued_at':(now()-timedelta(minutes=1)).isoformat()}
    class SyntheticSQL:
        active=True
        def execute(self,query,values):
            assert 'JOIN memberships' in query and values==('synthetic-observer','synthetic-workspace')
            return SimpleNamespace(fetchone=lambda: {'synthetic_current_member':1} if self.active else None)
    return SimpleNamespace(row=row,issuer=issuer,after=after,claims=claims,sign=sign,conn=SyntheticSQL())


def test_current_distinct_signed_observer_is_authenticated_at_real_library_boundary(human):
    x=human
    assert q._human_record(x.conn,x.row,x.sign(x.claims),x.issuer,'measurement_observer','a'*64,x.after)=='synthetic-observer'
    x.conn.active=False
    with pytest.raises(ValueError,match='CURRENT_HUMAN_MEMBERSHIP'):
        q._human_record(x.conn,x.row,x.sign(x.claims),x.issuer,'measurement_observer','a'*64,x.after)


@pytest.mark.parametrize('damage',['record','role','head','operator','old','extra_positive_flag'])
def test_signed_human_identity_is_not_a_free_positive_or_independence_flag(human,damage):
    x=human
    if damage=='record': x.claims['record_sha256']='b'*64
    if damage=='role': x.claims['role']='independent_endpoint_reference'
    if damage=='head': x.claims['head_epoch']=2
    if damage=='operator': x.row['operator_id']='synthetic-observer'
    if damage=='old': x.claims['issued_at']=x.after.isoformat()
    if damage=='extra_positive_flag': x.claims['independent']=True
    with pytest.raises(ValueError): q._human_record(x.conn,x.row,x.sign(x.claims),x.issuer,'measurement_observer','a'*64,x.after)


def source():
    return {'official_split':'validation','dataset_digest':'a'*64,'manifest_digest':'b'*64,
        'group_ids':['synthetic-new-name'],'source_fingerprints':{'synthetic-new-name':'c'*64}}


@pytest.mark.parametrize('ambiguous',[False,True])
def test_typed_validation_import_filters_old_authority_history_before_counting_and_coalesces_exact_aliases(ambiguous,monkeypatch):
    from . import model_lab_campaign_evidence as evidence
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    entries={}
    for i,authority in enumerate(['e'*64,'d'*64,'d'*64]):
        content=source()
        if ambiguous and i==2:content['source_fingerprints']['synthetic-new-name']='f'*64
        entries[str(i)]={'id':str(i),'authority_sha256':authority,'content':content,'content_sha256':digest(content)}
    monkeypatch.setattr(evidence,'_authority',lambda:({},'d'*64))
    monkeypatch.setattr(evidence,'_ref',lambda conn,row,reference,**kw:entries[reference['evidence_id']])
    class TypedMetadata:
        def execute(self,sql,params):
            assert 'authority_sha256=%s' in sql and 'ORDER BY id LIMIT 257' in sql
            assert params==(row['id'],row['workspace_id'],1,'b'*64,'d'*64)
            return SimpleNamespace(fetchall=lambda:[r for r in entries.values() if r['authority_sha256']==params[4]])
    if ambiguous:
        with pytest.raises(ValueError,match='AMBIGUOUS_CURRENT_VALIDATION_IMPORT'):q.validation_import(TypedMetadata(),row,'b'*64)
    else:assert q.validation_import(TypedMetadata(),row,'b'*64)==source()
    assert len(entries)==3 and entries['0']['authority_sha256']=='e'*64


def test_source_fingerprint_reservation_survives_renamed_group_and_import_namespace():
    class SyntheticSQL:
        def execute(self,query,values):
            assert 'model_lab_metric_reserved_groups' in query
            assert values==('synthetic-workspace',['c'*64])
            return SimpleNamespace(fetchall=lambda:[{'source_fingerprint':'c'*64}])
    with pytest.raises(ValueError,match='SOURCE_RESERVED_NOT_TUNING'):
        q.require_unreserved_groups(SyntheticSQL(),{'workspace_id':'synthetic-workspace'},source(),['synthetic-new-name'])
    changed=source();changed['dataset_digest']='f'*64
    with pytest.raises(ValueError,match='SOURCE_RESERVED_NOT_TUNING'):
        q.require_unreserved_groups(SyntheticSQL(),{'workspace_id':'synthetic-workspace'},changed,['synthetic-new-name'])


def test_missing_ledger_schema_never_silently_skips_known_reservations():
    class MissingSchema:
        def execute(self,*_): raise RuntimeError('synthetic missing066')
    with pytest.raises(RuntimeError,match='missing066'):
        q.require_unreserved_groups(MissingSchema(),{'workspace_id':'synthetic-workspace'},source(),['synthetic-new-name'])


@pytest.mark.parametrize('damage',['test','missing_source','collision','wrong_dataset'])
def test_stale_or_unsupported_source_identity_fails_closed(damage):
    imported=source(); row={'workspace_id':'synthetic-workspace','_dataset_digest':'a'*64}
    if damage=='test': imported['official_split']='test'
    if damage=='missing_source': imported['source_fingerprints']={}
    if damage=='collision':
        imported['group_ids'].append('synthetic-other'); imported['group_ids'].sort()
        imported['source_fingerprints']['synthetic-other']='c'*64
    if damage=='wrong_dataset': row['_dataset_digest']='d'*64
    with pytest.raises(ValueError): q._source_groups(row,imported,['synthetic-new-name'])


def test_metadata_availability_is_readonly_and_filters_reserved_source_across_dataset_revisions():
    class SyntheticSQL:
        def execute(self,query,params):
            assert 'FOR UPDATE' not in query and params==('synthetic-workspace',['c'*64])
            return SimpleNamespace(fetchall=lambda:[{'source_fingerprint':'c'*64}])
    imported=source();imported['dataset_digest']='f'*64
    assert q.filter_unreserved_groups(SyntheticSQL(),{'workspace_id':'synthetic-workspace'},imported)=={
        'group_ids':[],'publisher_groups':1,'reserved_qualification_groups':1,'available_tuning_groups':0}


@pytest.mark.parametrize('alias',[True,False])
def test_prior_parent_training_label_needs_actual_membership_and_cannot_hide_validation(alias,monkeypatch):
    imported={'dataset_digest':'a'*64,'manifest_digest':'b'*64,'official_split':'validation',
        'group_ids':['scn09600'],'source_fingerprints':{'scn09600':'c'*64}}
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','dataset_id':'kubric5d-tiny-v1'}
    cfg={'dataset':{'digest':'a'*64},'production':{'evaluation_sample':{
        'sample_id':('scn09600' if alias else 'scn00001')+'-cam00','source_manifest_digest':'a'*64}}}
    calls=[]
    def training(_conn,_row,namespace):
        calls.append(namespace)
        assert not alias,'Known validation alias must fail before metadata lookup'
        return {'scn00001':'d'*64}
    monkeypatch.setattr(q,'_training_source_groups',training)
    class SyntheticSQL:
        def execute(self,sql,params):
            assert 'FOR UPDATE' not in sql
            if 'FROM model_lab_experiments' in sql:
                return SimpleNamespace(fetchall=lambda:[{'id':'old-parent','config':cfg,'config_sha256':digest(cfg)}])
            return SimpleNamespace(fetchall=lambda:[])
    if alias:
        with pytest.raises(ValueError,match='TRAINING_NAMESPACE_CANNOT_ALIAS_OFFICIAL_VALIDATION_GROUP'):
            q._prior_source_inventory(SyntheticSQL(),row,imported)
        assert not calls
    else:
        inventory=q._prior_source_inventory(SyntheticSQL(),row,imported)
        assert inventory['source_fingerprints']==['d'*64] and calls==['a'*64]


@pytest.mark.parametrize('source_class',['same_clip_sfm','copied_kubric_coordinates','self_consistent_signed_annotation'])
def test_even_signed_monocular_or_inherited_geometry_is_not_independent_static_world(source_class,monkeypatch):
    from ml.ltx_lab.test_grounded_scoring import with_camera
    from ml.ltx_lab import grounded_scoring as g
    from . import model_lab_campaign_evidence as evidence
    packet=with_camera();public,sign=synthetic_signer();issuer={'issuer_public_key':public,'geometry_protocol_sha256':'d'*64}
    claims={'schema_version':q.SCHEMA+'-static-world-correspondence','geometry_protocol_sha256':'d'*64,
        'generated_artifact_sha256':packet['binding']['artifact_sha256'],'world_points_sha256':digest(packet['camera']['world_points']),
        'coordinate_frame':g.POLICY['coordinate_frame'],'original_independent_acquisition_sha256':'e'*64,
        'source_class':source_class,'issued_at':(now()-timedelta(seconds=10)).isoformat()}
    monkeypatch.setattr(evidence,'_proof',lambda *_:sign(claims))
    with pytest.raises(ValueError,match='INDEPENDENT_EXTERNAL_STATIC_WORLD_REFERENCE_REQUIRED'):
        q.static_world_reference(packet,issuer,{})


def test_freestanding_or_incomplete_sealed_json_is_not_an_original_execution(monkeypatch):
    from . import crypto,model_lab_evaluation_inputs as inputs
    before=now()-timedelta(minutes=2);issued=now()-timedelta(minutes=1)
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    runtime={'synthetic':'no actual runtime'}
    value={'schema_version':q.EXECUTION,'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':1,
        'input_profile':{'experiment_id':'synthetic-parent','operator_id':'synthetic-operator','action_id':'synthetic-action'},
        'canonical_inputs_sha256':'a'*64,'method_source_sha256':q.source_digest(),'runtime':runtime,'variants':{},
        'issued_at':issued.isoformat(),'purpose':'qualification','preregistration_id':'synthetic-prereg','metric_digest':None,
        'execution_id':'synthetic-execution','intent_sha256':None}
    intent={'input_sha256':'a'*64,'runtime':runtime,'method_source_digest':q.source_digest(),'purpose':'qualification',
        'preregistration_id':'synthetic-prereg','metric_digest':None,'experiment_id':'synthetic-parent','operator_id':'synthetic-operator','action_id':'synthetic-action'}
    value['intent_sha256']=digest(intent); envelope={'synthetic_untrusted_seal':'explicit crypto test seam'}
    original={'head_epoch':1,'status':'completed','intent':intent,'intent_sha256':digest(intent),'receipt':envelope,
        'receipt_sha256':digest(envelope),'created_at':before,'finished_at':now(),'operator_id':'synthetic-operator'}
    monkeypatch.setattr(crypto,'open_json',lambda *a,**kw:deepcopy(value))
    monkeypatch.setattr(inputs,'capture',lambda *_:{'content_sha256':'a'*64,'content':{'synthetic':'no real input'}})
    class SyntheticSQL:
        def execute(self,*_):return SimpleNamespace(fetchone=lambda:deepcopy(original))
    assert q.authenticate_execution(SyntheticSQL(),row,envelope,{'runtime':runtime})[0]==value
    original['status']='started'
    with pytest.raises(ValueError,match='IMMUTABLE_COMMITTED_EXECUTION_RECEIPT_REQUIRED'):
        q.authenticate_execution(SyntheticSQL(),row,envelope,{'runtime':runtime})
    original['status']='completed';original['receipt_sha256']='0'*64
    with pytest.raises(ValueError,match='IMMUTABLE_COMMITTED_EXECUTION_RECEIPT_REQUIRED'):
        q.authenticate_execution(SyntheticSQL(),row,envelope,{'runtime':runtime})
    original['receipt_sha256']=digest(envelope);intent['experiment_id']='different-parent'
    original['intent_sha256']=digest(intent);value['intent_sha256']=digest(intent)
    with pytest.raises(ValueError,match='ORIGINAL_EXECUTION_INTENT_BINDING'):
        q.authenticate_execution(SyntheticSQL(),row,envelope,{'runtime':runtime})


def test_execution_status_reads_exact_sealed_original_without_replay_decrypt_or_paths(monkeypatch):
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1}
    intent={'schema_version':'synthetic-original-intent','input_sha256':'a'*64}
    envelope={'synthetic_ciphertext':'not a real receipt; no private plaintext'}
    original={'id':'synthetic-execution','head_epoch':1,'intent':intent,'intent_sha256':digest(intent),
        'receipt':envelope,'receipt_sha256':digest(envelope),'status':'completed','created_at':now(),
        'finished_at':now(),'operator_id':'synthetic-operator'}
    class ReadOnlySQL:
        calls=0
        def execute(self,query,params):
            self.calls+=1
            assert query.startswith('SELECT') and 'FOR UPDATE' not in query
            assert params==('synthetic-execution',row['id'],row['workspace_id'],'synthetic-operator')
            return SimpleNamespace(fetchone=lambda:deepcopy(original))
    from . import crypto
    def no_decrypt(*_,**__):raise AssertionError('Status attempted decryption')
    monkeypatch.setattr(crypto,'open_json',no_decrypt)
    conn=ReadOnlySQL();result=q.execution_status(conn,row,'synthetic-execution','synthetic-operator')
    assert result['receipt']==envelope and result['intent_sha256']==digest(intent) and conn.calls==1
    assert result['original_status_only'] is True and result['native_operations_started']==0
    original['status']='incomplete';original['receipt']=None;original['receipt_sha256']=None
    assert q.execution_status(conn,row,'synthetic-execution','synthetic-operator')['receipt'] is None


@pytest.fixture
def synthetic_qualification(monkeypatch):
    """Software-only positive route, with explicit fake native/ledger seams.

    These are not real humans or generated outputs and are never inserted into
    a scientific table. Real-library signatures and computations remain intact.
    """
    from ml.ltx_lab import grounded_scoring as g, scoring_study as study
    from ml.ltx_lab.test_scoring_study import synthetic_study
    from . import model_lab_campaign_evidence as evidence
    bundle=synthetic_study(30,80,controls=True)
    public,issue=synthetic_signer(); observer_key,observe=synthetic_signer()
    judges={};signers={}
    for i in range(3):judges[f'synthetic-judge-{i}'],signers[f'synthetic-judge-{i}']=synthetic_signer()
    row={'id':'synthetic-campaign','workspace_id':'synthetic-workspace','head_epoch':1,'operator_id':'synthetic-operator'}
    issuer={'issuer_id':'synthetic-issuer','issuer_public_key':public,'dataset_digest':'a'*64,
        'measurement_observers':{'synthetic-observer':observer_key},'reference_judges':judges,
        'runtime':{'synthetic':'native authority deliberately stubbed'},'geometry_protocol_sha256':'6'*64,'supported_evaluation_manifests':['d'*64],
        'supported_settings':['a'*64]}
    issuer_sha='e'*64; before=now()-timedelta(minutes=10); after=now()-timedelta(minutes=5)
    protocol={k:deepcopy(bundle['plan'][k]) for k in ['operator_id','dataset_sha256','evaluation_manifest_sha256',
        'method_source_sha256','method_policy_sha256','study_policy_sha256','calibration_groups','assessment_groups']}
    protocol.update(schema_version=q.PREREG,expires_at=(now()+timedelta(hours=1)).isoformat(),cases=[])
    snapshots={};signed_observers=[];signed_judges=[];execution_receipts=[];proofs={};enrollments={}
    def human_signature(ident,role,record,signer):
        return signer({'schema_version':q.SCHEMA+'-human-record','human_id':ident,'role':role,
            'campaign_id':row['id'],'workspace_id':row['workspace_id'],'head_epoch':1,
            'record_sha256':record,'issued_at':after.isoformat()})
    for index,(case,packet,reference,prediction) in enumerate(zip(bundle['plan']['cases'],bundle['observations'],bundle['references'],bundle['predictions'])):
        for judgment in reference['judgments']:
            if case['control']!='ordinary_generated_video':
                original_notes={'schema_version':q.SCHEMA+'-original-control-observation','reviewer_id':judgment['reviewer_id'],
                    'artifact_sha256':packet['binding']['artifact_sha256'],'observations':['Original SYNTHETIC software '+case['control']+' annotation, never genuine evidence.']}
                proofs[digest(original_notes)]=original_notes
                control_record={'schema_version':q.SCHEMA+'-independent-control-observation','reviewer_id':judgment['reviewer_id'],
                    'case_id':case['id'],**{k:packet['binding'][k] for k in ['artifact_sha256','decode_receipt_sha256','pts_sha256']},
                    'control':case['control'],'prescription_sha256':digest(study.CONTROL_SPECS[case['control']]),
                    'frame_spans':[[0,5]],'original_observation_sha256':digest(original_notes)}
                proofs[digest(control_record)]=control_record;judgment['control_reference_sha256']=digest(control_record)
            original={k:v for k,v in judgment.items() if k!='source_record_sha256'}
            judgment['source_record_sha256']=digest({'case_id':case['id'],'binding_sha256':reference['binding_sha256'],'judgment':original})
        case['reference_packet_sha256']=digest(reference)
        frozen={k:packet['binding'][k] for k in ['sample_id','group_id','seed','variant','dataset_sha256','prompt_sha256','settings_sha256']}
        frozen.update({k:case[k] for k in ['id','group_id','split','control']})
        frozen.update(prompt_plan_sha256=packet['provenance']['prompt_plan_sha256'])
        protocol['cases'].append(frozen)
        enrollments[case['id']]={'experiment_id':packet['binding']['experiment_id'],'experiment_config_sha256':'f'*64,
            'variant':packet['binding']['variant'],'created_at':before+timedelta(seconds=30)}
        signed_observers.append([human_signature('synthetic-observer','measurement_observer',digest(packet),observe)])
        signed_judges.append([human_signature(j['reviewer_id'],'independent_endpoint_reference',j['source_record_sha256'],signers[j['reviewer_id']]) for j in reference['judgments']])
        token='synthetic-execution-'+str(index); execution_receipts.append(token)
        selected={'bindings':{k:packet['binding'][k] for k in ['job_id','artifact_sha256','prompt_sha256','settings_sha256']}}
        selected['bindings']['config_sha256']='f'*64
        snapshots[token]=({'variants':{packet['binding']['variant']:{'packet_sha256':digest(packet),'result_sha256':digest(prediction)}}},
            {'parent':{'id':packet['binding']['experiment_id']},'variants':{packet['binding']['variant']:selected}})
    content={'protocol':protocol,'source_fingerprints':{g:digest(g) for g in protocol['calibration_groups']+protocol['assessment_groups']}}
    ledger={'id':'synthetic-prereg','head_epoch':1,'issuer_profile_sha256':issuer_sha,'created_at':before,
        'content':content,'content_sha256':digest(content)}
    result=study.assess(bundle['plan'],bundle['observations'],bundle['predictions'],bundle['references'])
    correspondences=digest([{'case_id':c['id'],'scene_reference_sha256':p['provenance']['scene_reference_sha256'],
        'background_reference_sha256':p['provenance']['background_reference_sha256'],'camera_geometry_sha256':digest(p['camera'])}
        for c,p in zip(bundle['plan']['cases'],bundle['observations'])])
    decision={'schema_version':q.SCHEMA+'-applicability','issuer_id':issuer['issuer_id'],'preregistration_id':ledger['id'],
        'plan_sha256':digest(bundle['plan']),'assessment_sha256':digest(result),'same_generated_scene_geometry_protocol_sha256':protocol['method_policy_sha256'],
        'same_scene_correspondence_records_sha256':correspondences,'geometry_protocol_sha256':issuer['geometry_protocol_sha256'],'method_source_digest':q.source_digest(),
        'runtime':issuer['runtime'],'dataset_digest':issuer['dataset_digest'],'supported_evaluation_manifests':issuer['supported_evaluation_manifests'],
        'supported_settings':issuer['supported_settings'],'issued_at':after.isoformat(),'expires_at':protocol['expires_at']}
    decision['supported_input_shapes']=q.SUPPORTED_INPUT_SHAPES
    bundle.update(schema_version=q.SCHEMA+'-bundle',preregistration_id=ledger['id'],observer_signatures=signed_observers,
        reference_signatures=signed_judges,execution_receipts=execution_receipts,issuer_decision=issue(decision))
    class SyntheticSQL:
        def execute(self,query,params):
            if 'model_lab_metric_preregistrations' in query:return SimpleNamespace(fetchone=lambda:deepcopy(ledger))
            if 'model_lab_metric_enrollments' in query:return SimpleNamespace(fetchone=lambda:deepcopy(enrollments[params[1]]))
            if 'JOIN memberships' in query:return SimpleNamespace(fetchone=lambda:{'synthetic_member':1})
            if 'min(j.created_at)' in query:return SimpleNamespace(fetchone=lambda:{'first':before+timedelta(minutes=1)})
            if 'SELECT created_at FROM jobs' in query:return SimpleNamespace(fetchone=lambda:{'created_at':before+timedelta(minutes=1)})
            raise AssertionError('Unexpected synthetic SQL: '+query)
    monkeypatch.setattr(q,'issuer_profile',lambda _: (deepcopy(issuer),issuer_sha))
    monkeypatch.setattr(q,'authenticate_execution',lambda conn,row,token,issuer,prereg=None:deepcopy(snapshots[token]))
    monkeypatch.setattr(evidence,'_proof',lambda authority,checksum:deepcopy(bundle if checksum=='b'*64 else proofs[checksum]))
    monkeypatch.setattr(evidence,'_imported',lambda *_:{'manifest_digest':'a'*64})
    # Real external static-world acquisition is impossible in synthetic pixels;
    # this is explicitly an additional trusted-source test seam, never evidence.
    monkeypatch.setattr(q,'static_world_reference',lambda *_:'synthetic-external-world-boundary')
    return SimpleNamespace(bundle=bundle,row=row,conn=SyntheticSQL(),ledger=ledger,
        payload={'schema_version':q.SCHEMA,'report_sha256':'b'*64},authority={'allowed_kinds':['metric_qualification'],'public_key':'synthetic-distinct-verifier'})


def test_genuine_gate_has_an_executable_positive_route_under_labelled_synthetic_authority_seams(synthetic_qualification):
    x=synthetic_qualification;result=q.qualify(x.conn,x.row,x.payload,x.authority)
    assert result['qualification']['qualified'] is True
    assert result['execution_mode']=='annotation_assisted' and result['automatic_semantic_detector_available'] is False
    assert result['method_id']==result['endpoint_methods']['primary']
    assert result['supported_input_shapes']==['canonical_private_pair']
    assert 'observations' not in result and 'public_key' not in result


def test_even_signed_matching_issuer_cannot_override_recomputed_criterion_failure(synthetic_qualification):
    x=synthetic_qualification;x.bundle['predictions'][0]['endpoints']['primary']['value']=0.
    with pytest.raises(ValueError,match='ORIGINAL_EXECUTED_PACKET'):q.qualify(x.conn,x.row,x.payload,x.authority)


def test_incomplete_observer_signature_or_shared_role_evidence_never_qualifies(synthetic_qualification):
    x=synthetic_qualification;x.bundle['observer_signatures'][0]=[]
    with pytest.raises(ValueError,match='OBSERVER_SIGNATURES'):q.qualify(x.conn,x.row,x.payload,x.authority)
