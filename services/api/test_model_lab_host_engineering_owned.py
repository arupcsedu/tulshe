"""Nonce-owned SQL integration with a labelled synthetic verifier boundary.

No real host profile, signing key, model, media, provider or GPU is used. The
signed-host verifier itself has separate CPU authentication controls. These
tests leave staff/head/import resolution, receipt SQL and public projection real.
Run only through the explicit disposable owned_postgres wrapper after native
custody and all current workers have drained; collection is safe before then.
"""
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from . import db, model_lab_curriculum as core, model_lab_engineering as engineering
from . import model_lab_engineering_calibration as calibration
from .test_operations import environment
from .test_model_lab_curriculum_owned import (owned, owned_boundary, create,
    imported_fixture, import_request, profile_fixture, register_profile, listing)


def private_json(path,value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    path.write_bytes(raw);path.chmod(0o600)
    return hashlib.sha256(raw).hexdigest()


def receipts(campaign_id):
    with db.transaction()as conn:
        return conn.execute('SELECT * FROM model_lab_curriculum_receipts WHERE campaign_id=%s ORDER BY created_at,id',
            (campaign_id,)).fetchall()


@pytest.fixture
def host_registration(owned):
    from ml.ltx_lab import kubric
    env=owned;manifest,_=imported_fixture(env)
    # A metadata-only synthetic import, with a real canonical manifest digest.
    # The archive identity is public metadata, not a downloaded/opened archive.
    manifest['source']['sha256']=kubric.ARCHIVE_SHA256
    manifest['manifest_digest']=kubric.digest({key:value for key,value in manifest.items()if key!='manifest_digest'})
    root=env['tmp']/'synthetic-host-dataset';root.mkdir(mode=0o700)
    imports=root/'imports';imports.mkdir(mode=0o700)
    directory=imports/manifest['import_id'];directory.mkdir(mode=0o700)
    manifest_path=directory/'manifest.json';private_json(manifest_path,manifest)
    env['monkeypatch'].setenv('TULSHE_KUBRIC_DATA_ROOT',str(root))
    created=create(env);assert created.status_code==201,created.text
    campaign_id=created.json()['id']
    imported=import_request(env,campaign_id);assert imported.status_code==200,imported.text
    # Seed one existing old-format resource through its genuine local SQL
    # registrar, with explicitly synthetic old controller proof metadata.
    old_intent,old_receipt,old_proof=profile_fixture(env)
    old_value=json.loads(old_intent.read_bytes());old_value['dataset_digest']=manifest['manifest_digest']
    old_value['native_action_id']='synthetic-old-resource'
    old_intent_sha=private_json(old_intent,old_value)
    old_proof.update(dataset_digest=manifest['manifest_digest'],native_action_id=old_value['native_action_id'],
        intent_sha256=old_intent_sha)
    register_profile(env,campaign_id,old_intent,old_receipt,old_proof)
    before=receipts(campaign_id)
    area=env['tmp']/'synthetic-host-result';area.mkdir(mode=0o700)
    inputs=area/'inputs';inputs.mkdir(mode=0o700)
    selected=[{'sample_id':f'synthetic-{index}','split':'train'if index<2 else'validation'}for index in range(4)]
    records_sha=private_json(inputs/'records.json',selected)
    intent_path=inputs/'intent.json';private_json(intent_path,{'schema_version':'synthetic-unused-intent'})
    profile={'schema_version':'synthetic-verifier-boundary-profile-only','dataset_digest':manifest['manifest_digest'],
        'dataset_root':str(root),'import_id':manifest['import_id']}
    profile_path=area/'profile.json';profile_sha=private_json(profile_path,profile)
    result={'schema_version':'synthetic-verifier-boundary-result-only','execution':{
        'updates':2,'new_updates':2,'all_finite':True,'adapter_delta_l2':.1,'trainable_parameters':1024,
        'grad_norms':[.5,.4],'peak_vram_bytes':38497799168},'intent_path':str(intent_path),
        'config_digest':'1'*64,'image_digest':'sha256:'+'2'*64,'executor_digest':'3'*64,
        'engine_digest':'4'*64,'device':0,'gpu_uuid':'GPU-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        'native_action_id':'synthetic-host-resource','recipe_digest':'5'*64,'matrix_digest':'6'*64}
    result_path=area/'result.json';result_sha=private_json(result_path,result)
    verified={'dataset_digest':manifest['manifest_digest'],'profile_sha256':profile_sha,
        'engineering_only':True,'scientific_training_admitted':False,'techniques_completed':False,
        'quality_qualified':False,'release_qualified':False,'native_action_id':result['native_action_id'],
        'configuration':{'records_digest':db.digest(selected),'trial_id':'S02','steps':2},
        'measured_resources':{'executor_wall_seconds':23.25,'pipeline_wall_seconds':118.5,'allocated_gpu_seconds':31.5},
        'proof_sha256':{'inputs/records.json':records_sha},'coverage':{'steps':2,
            'measurement_contract':{'pipeline_wall_seconds':'host_entry_through_post_cleanup_before_telemetry_persistence'}},
        'gpu_measurement_scope':'controller_admission_reserved_device_seconds','intent_sha256':'7'*64,
        'host_receipt_sha256':'8'*64,'coverage_digest':'9'*64}
    calls=[]
    def synthetic_verifier(value,*,profile_path):
        assert str(profile_path)==str(area/'profile.json') and value==result
        calls.append(deepcopy(value));return deepcopy(verified)
    env['monkeypatch'].setattr(calibration,'verify_engineering_result',synthetic_verifier)
    with db.transaction()as conn:row=core._find(conn,campaign_id,'workspaceA')
    kwargs={'workspace_id':'workspaceA','operator_id':'operator','expected_result_sha256':result_sha,
        'expected_profile_sha256':profile_sha,'expected_head_epoch':row['head_epoch'],
        'expected_campaign_config_sha256':row['config_sha256']}
    def register(**changes):
        with db.transaction()as conn:
            return engineering.register_host_result_from_files(conn,campaign_id,result_path,profile_path,
                **{**kwargs,**changes})
    return SimpleNamespace(env=env,campaign_id=campaign_id,register=register,before=before,
        result=result,result_path=result_path,verified=verified,calls=calls,manifest_path=manifest_path)


def test_owned_host_resource_append_replay_preserves_old_rows_and_public_timing_scope(host_registration):
    r=host_registration;first=r.register();second=r.register()
    assert first==second and len(r.calls)==2
    saved=receipts(r.campaign_id)
    assert saved[:len(r.before)]==r.before and len(saved)==len(r.before)+1
    record=saved[-1]
    assert record['slot']=='host-engineering:0:synthetic-host-resource'
    assert record['source']=='native_controller'and record['kind']=='resource_profile'
    assert record['content']['source_kind']=='signed_host_engineering_result'
    assert record['content_sha256']==db.digest(record['content'])
    public=listing(r.env);assert public.status_code==200,public.text
    campaign=public.json()['stages'][0]['campaign'];profiles=campaign['resource_profiles']
    assert len(profiles)==2
    old=next(value for value in profiles if value['native_action_id']=='synthetic-old-resource')
    new=next(value for value in profiles if value['native_action_id']=='synthetic-host-resource')
    assert old['measurements'].get('pipeline_wall_seconds')is None
    assert old['measurements'].get('reserved_gpu_seconds')is None
    assert new['measurements']['pipeline_wall_seconds']==118.5
    assert new['measurements']['reserved_gpu_seconds']==31.5 and new['measurements']['input_records']==4
    assert new['physical_device']==0 and new['new_updates']==2
    assert str(r.result_path)not in public.text and 'profile_sha256'not in str(new)
    assert campaign['matrix_complete']is False and campaign['release_qualified']is False
    with db.transaction()as conn:
        assert conn.execute("SELECT count(*)n FROM audit WHERE action='model_lab.host_engineering_registered'").fetchone()['n']==1
        for table in ['jobs','model_lab_experiments','model_lab_native_actions','model_lab_scientific_records']:
            assert conn.execute('SELECT count(*)n FROM '+table).fetchone()['n']==0
    with pytest.raises(Exception),db.transaction()as conn:
        conn.execute("UPDATE model_lab_curriculum_receipts SET content='{}'WHERE id=%s",(record['id'],))
    assert receipts(r.campaign_id)==saved


@pytest.mark.parametrize('damage',['changed_measurement','reused_proof_new_action'])
def test_owned_duplicate_or_changed_host_proof_cannot_create_another_resource(host_registration,damage):
    r=host_registration;r.register();before=receipts(r.campaign_id)
    changes={}
    if damage=='changed_measurement':r.verified['measured_resources']['pipeline_wall_seconds']+=1
    else:
        r.result['native_action_id']='synthetic-another-action'
        r.verified['native_action_id']=r.result['native_action_id']
        changes['expected_result_sha256']=private_json(r.result_path,r.result)
    with pytest.raises(ValueError,match='IMMUTABLE_CONFLICT'):r.register(**changes)
    assert receipts(r.campaign_id)==before


@pytest.mark.parametrize('denial',['nonstaff','viewer','expected_head'])
def test_owned_actual_staff_membership_and_head_lookup_refuse_before_verifier(host_registration,denial):
    r=host_registration;changes={}
    if denial=='expected_head':changes['expected_head_epoch']=2
    else:
        with db.transaction()as conn:
            if denial=='nonstaff':conn.execute("UPDATE users SET is_staff=false WHERE id='operator'")
            else:conn.execute("UPDATE memberships SET role='viewer'WHERE user_id='operator'AND workspace_id='workspaceA'")
    error=ValueError if denial=='expected_head'else HTTPException
    with pytest.raises(error):r.register(**changes)
    assert not r.calls and receipts(r.campaign_id)==r.before


def test_owned_canonical_import_manifest_tamper_is_rejected_before_host_verifier(host_registration):
    r=host_registration;value=json.loads(r.manifest_path.read_bytes())
    value['source']['sha256']='0'*64;private_json(r.manifest_path,value)
    with pytest.raises(ValueError,match='MANIFEST_DIGEST'):r.register()
    assert not r.calls and receipts(r.campaign_id)==r.before
