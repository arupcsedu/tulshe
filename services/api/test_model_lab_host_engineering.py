"""Synthetic signed host proofs and inert SQL doubles; no live DB/GPU/keys."""
from copy import deepcopy
import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from . import model_lab_engineering as engineering, model_lab_curriculum as core
from . import model_lab_campaign_evidence as evidence
from .test_model_lab_engineering_calibration import synthetic


@pytest.fixture
def registry(synthetic,monkeypatch,tmp_path):
    world,result=synthetic
    row={'id':'campaign_fixture','workspace_id':'workspace_fixture','head_epoch':1,
        'config_sha256':'a'*64,'dataset_id':'kubric5d-tiny-v1','is_current':True}
    imported={'kind':'dataset_import','source':'importer','slot':'import','content':{
        'status':'verified','manifest_digest':world.config['dataset_digest']}}
    imported['content_sha256']=engineering.digest(imported['content'])
    records=[imported];writes=[];audits=[]
    class Connection:
        allowed=True
        def execute(self,sql,params=()):
            if sql.startswith('SELECT 1 FROM users'):
                assert params==('operator','workspace_fixture')
                return SimpleNamespace(fetchone=lambda:{'ok':1}if self.allowed else None)
            assert sql.startswith('INSERT INTO model_lab_curriculum_receipts')
            _ident,campaign,slot,content,checksum=params
            assert campaign==row['id']
            records.append({'kind':'resource_profile','slot':slot,'source':'native_controller',
                'content':deepcopy(content),'content_sha256':checksum})
            writes.append(deepcopy(content));return None
    conn=Connection()
    monkeypatch.setattr(core,'_find',lambda *_:row)
    def current(*_args,**_kwargs):
        if not row['is_current']:raise ValueError('SYNTHETIC_SUPERSEDED_HEAD')
    monkeypatch.setattr(core,'require_current',current)
    monkeypatch.setattr(core,'_receipts',lambda *_:deepcopy(records))
    monkeypatch.setattr(engineering,'jsonb',lambda value:value)
    monkeypatch.setattr(engineering,'audit',lambda *args:audits.append(args))
    monkeypatch.setattr(evidence,'_training_import_id',lambda imported,root:world.p['import_id'])
    result_path=tmp_path/'host-result.json'
    from services.model_lab import campaign_native as host
    result_path.write_bytes(host.spec.packed(result));result_path.chmod(0o600)
    kwargs={'workspace_id':row['workspace_id'],'operator_id':'operator',
        'expected_result_sha256':host._sha(result_path),'expected_profile_sha256':host._sha(world.path),
        'expected_head_epoch':1,'expected_campaign_config_sha256':row['config_sha256']}
    def register(**changes):
        return engineering.register_host_result_from_files(conn,row['id'],result_path,world.path,**{**kwargs,**changes})
    return SimpleNamespace(world=world,result=result,result_path=result_path,row=row,records=records,
        writes=writes,audits=audits,conn=conn,kwargs=kwargs,register=register)


def test_actual_synthetic_signature_verifier_projects_only_exact_engineering_resources(registry):
    r=registry;reply=r.register();content=r.writes[0]
    assert content['source_kind']=='signed_host_engineering_result'
    assert content['head_epoch']==1 and content['campaign_config_sha256']==r.row['config_sha256']
    assert content['proof_sha256']==r.result['receipt_sha256']
    assert content['new_updates']==2 and content['measurements']['input_records']==4
    assert content['measurements']['pipeline_wall_seconds']>content['measurements']['elapsed_seconds']
    assert content['measurements']['reserved_gpu_seconds']>0
    assert content['measurements']['reserved_gpu_scope']=='controller_admission_reserved_device_seconds'
    assert content['coverage']['steps']==2 and content['coverage']['records_digest']==r.world.config['records_digest']
    assert all(content[key]is False for key in ['production_qualified','matrix_completed','budget_qualified',
        'quality_qualified','release_qualified','scientific_training_admitted'])
    assert len(r.audits)==1 and reply['budget_qualified']is False
    assert 'receipt_path'not in str(content) and 'training_directory'not in str(content)


def test_replay_is_identical_and_preserves_all_existing_28_resource_records(registry):
    r=registry
    old=[{'kind':'resource_profile','source':'native_controller','slot':'old-'+str(i),
        'content':{'native_action_id':'old-'+str(i),'updates':3 if i<10 else 2},'content_sha256':str(i)}for i in range(28)]
    r.records.extend(deepcopy(old));before=deepcopy(r.records)
    first=r.register();second=r.register()
    assert first==second and len(r.writes)==1 and len(r.audits)==1
    assert r.records[:29]==before and len(r.records)==30
    assert sum(value['content']['updates']for value in r.records[1:29])==66


def test_full_gradient_history_matches_actual_host_resume_contract(registry,monkeypatch):
    """Actual host result validator, then a labelled post-verifier API double.

    This is a unit contract check, not an authenticated resumed host action.
    Fresh signed proof authentication is covered separately above.
    """
    from pathlib import Path
    from services.model_lab import campaign_native as host
    from . import model_lab_engineering_calibration as calibration
    r=registry;verified=calibration.verify_engineering_result(r.result,profile_path=r.world.path)
    output=Path(r.result['training_directory']).parent
    training=host._json(output/'training/result.json');intent=host._json(Path(r.result['intent_path']))
    intent['resume_checkpoint']={'step':1,'manifest_sha256':'0'*64}
    training['resumed_from']=deepcopy(intent['resume_checkpoint']);training['training']['new_updates']=1
    (output/'training/result.json').write_bytes(host.spec.packed(training))
    child=host._json(output/'child-receipt.json');child['result_sha256']=host._sha(output/'training/result.json')
    actual=host._verify_result(training,child,host._json(output/'container-receipt.json'),
        intent,r.world.config,output,r.result['intent_sha256'])
    assert actual['updates']==len(actual['grad_norms'])==2 and actual['new_updates']==1
    r.result['execution']={**actual,'all_finite':True}
    r.result_path.write_bytes(host.spec.packed(r.result))
    # Only this post-verifier return is doubled; no false signature claim is
    # made for the deliberately modified unit-contract fixture.
    monkeypatch.setattr(calibration,'verify_engineering_result',lambda *_args,**_kwargs:deepcopy(verified))
    response=r.register(expected_result_sha256=host._sha(r.result_path))
    assert response['new_updates']==1 and r.writes[0]['updates']==2


@pytest.mark.parametrize('damage',['slot','proof','action'])
def test_same_action_or_proof_in_a_different_slot_never_creates_another_operation(registry,damage):
    r=registry;r.register();saved=r.records[-1]
    if damage=='slot':saved['slot']='another-slot'
    elif damage=='proof':saved['content_sha256']='0'*64
    else:saved['content']['native_action_id']='another-action';saved['slot']='another-slot'
    with pytest.raises(ValueError,match='IMMUTABLE_CONFLICT'):r.register()
    assert len(r.writes)==1


def test_nonstaff_operator_is_refused_before_any_proof_access(registry,monkeypatch):
    r=registry;r.conn.allowed=False
    monkeypatch.setattr(core,'_private_record',lambda *_:pytest.fail('Read proof before staff authorization'))
    with pytest.raises(HTTPException)as error:r.register()
    assert error.value.status_code==403 and not r.writes


@pytest.mark.parametrize('change',[{'expected_head_epoch':2},{'expected_head_epoch':True},
    {'expected_campaign_config_sha256':'0'*64}])
def test_current_exact_campaign_snapshot_is_required_before_file_reads(registry,monkeypatch,change):
    monkeypatch.setattr(core,'_private_record',lambda *_:pytest.fail('Read proof before exact head check'))
    with pytest.raises(ValueError,match='CAMPAIGN_SNAPSHOT'):registry.register(**change)
    assert not registry.writes


def test_superseded_campaign_cannot_register(registry):
    registry.row['is_current']=False
    with pytest.raises(ValueError,match='SUPERSEDED'):registry.register()
    assert not registry.writes


@pytest.mark.parametrize('field',['expected_result_sha256','expected_profile_sha256'])
def test_both_external_file_pins_are_mandatory(registry,field):
    with pytest.raises(ValueError,match='FILE_PIN'):registry.register(**{field:'0'*64})
    assert not registry.writes


@pytest.mark.parametrize('file',['result','profile'])
def test_public_or_symlink_profile_and_result_are_not_operator_evidence(registry,file):
    path=registry.result_path if file=='result'else registry.world.path
    path.chmod(0o644)
    with pytest.raises(ValueError,match='PRIVATE_PROOF_FILE'):registry.register()
    assert not registry.writes


def test_import_lineage_is_not_inferred_from_a_request_flag(registry,monkeypatch):
    monkeypatch.setattr(evidence,'_training_import_id',lambda *_:'0'*64)
    with pytest.raises(ValueError,match='IMPORT_LINEAGE'):registry.register()
    assert not registry.writes


def test_changed_signed_result_cannot_be_registered_even_with_new_external_file_pin(registry):
    from services.model_lab import campaign_native as host
    r=registry;r.result['execution']['grad_norms']=[99.,99.]
    r.result_path.write_bytes(host.spec.packed(r.result))
    with pytest.raises(ValueError,match='SIGNED_RETURN_CHANGED'):
        r.register(expected_result_sha256=host._sha(r.result_path))
    assert not r.writes


def test_changed_retained_checkpoint_is_rejected_before_any_registration(registry):
    r=registry;path=__import__('pathlib').Path(r.result['training_directory'])/'adapter_model.safetensors'
    path.write_bytes(path.read_bytes()+b'changed')
    with pytest.raises(ValueError):r.register()
    assert not r.writes


def test_files_changed_after_verification_are_rejected(registry,monkeypatch):
    from . import model_lab_engineering_calibration as calibration
    original=calibration.verify_engineering_result
    def changed(*args,**kwargs):
        value=original(*args,**kwargs)
        registry.result_path.write_bytes(registry.result_path.read_bytes()+b' ')
        return value
    monkeypatch.setattr(calibration,'verify_engineering_result',changed)
    with pytest.raises(ValueError,match='FILES_CHANGED'):registry.register()
    assert not registry.writes


def test_role_revoked_during_file_verification_prevents_insert(registry,monkeypatch):
    from . import model_lab_engineering_calibration as calibration
    original=calibration.verify_engineering_result
    def revoked(*args,**kwargs):
        value=original(*args,**kwargs);registry.conn.allowed=False;return value
    monkeypatch.setattr(calibration,'verify_engineering_result',revoked)
    with pytest.raises(HTTPException)as error:registry.register()
    assert error.value.status_code==403 and not registry.writes


def test_registrar_is_bound_to_scientific_source_policy_without_changing_private_or_phase_closures():
    from . import model_lab_production as production,model_lab_phase_timing as phase
    import inspect
    name='services/api/model_lab_engineering.py'
    assert name in inspect.getsource(evidence.source_digest)
    assert name not in inspect.getsource(production.source_digest)
    assert name not in phase.SOURCE_FILES


def test_existing_curriculum_projection_exposes_timings_without_profile_paths(registry,monkeypatch):
    r=registry;r.register()
    row={**r.row,'request_id':'synthetic_request','state':'planned','created_at':'2026-12-20T00:00:00Z',
        'revision':1,'supersedes_campaign_id':None,'revision_reason':None}
    monkeypatch.setattr(core,'campaign_packet_summary',lambda *_:None)
    public=core._public(row,r.records)
    profile=public['resource_profiles'][0]
    assert profile['measurements']==r.writes[0]['measurements'] and profile['physical_device']==0
    assert 'profile_sha256'not in str(public) and str(r.world.path)not in str(public)
    assert 'gpu_uuid'not in profile and profile['new_updates']==2
