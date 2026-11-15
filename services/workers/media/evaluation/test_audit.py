import base64,copy,json
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from .audit import AuditError,read_manifest,audit,ticket,packed,sha

@pytest.fixture
def inputs():
    manifest=read_manifest(Path(__file__).with_name('fixtures.json'));fixture=manifest['fixtures'][0]
    item={'fixture_id':fixture['id'],'fixture_text_sha256':fixture['text_sha256'],'manifest_sha256':sha(packed(manifest)),'locale':fixture['locale'],'artifact_sha256':'a'*64}
    keys=[Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()]
    reviewers={str(i):{'public_key':base64.b64encode(k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode(),'native_locales':['en-US'],'kind':'test-fixture'} for i,k in enumerate(keys)}
    values=[]
    for i,k in enumerate(keys):
        value={'ticket_sha256':sha(packed(item)),'artifact_sha256':item['artifact_sha256'],'locale':'en-US','native_speaker':True,'text_approved':True,'scores':{d:4 for d in ['intelligibility','pronunciation','lyric_order','naturalness']}}
        values.append({'reviewer_id':str(i),'observation':value,'signature':base64.b64encode(k.sign(packed(value))).decode()})
    policy={'minimum_reviewers_per_artifact':2,'minimum_artifacts_per_locale':1,'minimum_mean_scores':{d:3 for d in ['intelligibility','pronunciation','lyric_order','naturalness']},'required_locales':['en-US'],'approved':True}
    return manifest,[item],values,reviewers,policy

def test_repository_texts_are_versioned_original_licensed_and_not_training_eligible():
    manifest=read_manifest(Path(__file__).with_name('fixtures.json'))
    assert {v['locale'] for v in manifest['fixtures']}=={'bn-BD','en-US'}
    assert manifest['training_eligible'] is False and not manifest['qualification']['bengali_generation_enabled']

def test_synthetic_signed_observations_never_become_a_human_quality_pass(inputs):
    result=audit(*inputs)
    assert result['signed_observations']==2 and result['locales']['en-US']['passing_artifacts']==1
    assert result['synthetic_reviewer_present'] and not result['quality_qualified']

def test_changed_signed_observation_fails(inputs):
    inputs[2][0]['observation']['artifact_sha256']='b'*64
    with pytest.raises(AuditError,match='signature'):audit(*inputs)

def test_duplicate_reviewer_cannot_fill_independent_denominator(inputs):
    inputs[2][1]=copy.deepcopy(inputs[2][0])
    with pytest.raises(AuditError,match='Duplicate reviewer'):audit(*inputs)

def test_missing_locale_or_sample_does_not_pass(inputs):
    for reviewer in inputs[3].values():reviewer['kind']='independent-human'
    inputs[4]['required_locales']=['en-US','bn-BD']
    assert audit(*inputs)['quality_qualified'] is False
    inputs[4]['required_locales']=['en-US'];inputs[4]['minimum_artifacts_per_locale']=2
    assert audit(*inputs)['quality_qualified'] is False

def test_native_reviewer_locale_and_original_fixture_identity_are_required(inputs):
    inputs[3]['0']['native_locales']=['bn-BD']
    with pytest.raises(AuditError,match='native reviewer'):audit(*inputs)
    inputs[3]['0']['native_locales']=['en-US'];inputs[1][0]['fixture_text_sha256']='f'*64
    with pytest.raises(AuditError,match='immutable fixture'):audit(*inputs)

def test_unsupported_bengali_model_is_rejected_before_any_media_decode(tmp_path):
    manifest=read_manifest(Path(__file__).with_name('fixtures.json'))
    with pytest.raises(AuditError,match='locale'):ticket(manifest,'bn-clear',tmp_path/'missing.wav',{'languages':['en']})

def test_revoked_or_changed_fixture_text_fails_before_reviews(tmp_path):
    manifest=read_manifest(Path(__file__).with_name('fixtures.json'));manifest['fixtures'][0]['rights']['revoked']=True
    path=tmp_path/'manifest.json';path.write_text(json.dumps(manifest))
    with pytest.raises(AuditError,match='rights'):read_manifest(path)
