"""Optional broken configuration cannot grant readiness or hide controller drift."""
from contextlib import nullcontext
from copy import deepcopy
import json
from types import SimpleNamespace
import pytest
from . import model_preparation as prep,model_preparation_worker as worker
from infra.gpu import two_a100 as ctl

@pytest.fixture
def source(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_MODEL_PREPARATION_OPERATOR','1')
    monkeypatch.setattr(prep,'ROOT',tmp_path)
    monkeypatch.setattr(prep,'configured_profiles',lambda:prep.BASE_PROFILES|{'video-ltx25'})
    monkeypatch.setattr(prep,'main_identity',lambda _: {'synthetic_cpu_database':True})
    monkeypatch.setattr(prep,'control_sources',lambda:'a'*64)
    monkeypatch.setattr(prep,'operator_binding',lambda:'b'*64)
    monkeypatch.setattr(worker,'transaction',lambda:nullcontext(object()))
    record={'id':'c'*64,'image':'sha256:'+'d'*64,'fingerprint':'e'*64}
    keys={'text-qwen35-9b':'text','image-flux-klein-pair-edit':'image-pair','video-ltx25':'story-ltx'}
    calls=[]
    class Docker:
        client=SimpleNamespace(close=lambda:None)
        def inspect(self,cid):calls.append(('inspect',cid));return {'synthetic_cpu_fixture':True}
    monkeypatch.setattr(ctl,'Docker',Docker)
    monkeypatch.setattr(ctl,'exclusive',lambda:nullcontext())
    monkeypatch.setattr(ctl,'applied',lambda _: {'cells':{k:deepcopy(record)for k in keys.values()}})
    monkeypatch.setattr(ctl,'attest_clone',lambda *args:calls.append(('attest',args[0])))
    def runtime(ident):
        if ident=='video-ltx25':raise ValueError('synthetic_unverified_optional_source')
        return {'capability_id':ident,'controller_key':keys[ident],'physical_device':prep.DEVICES[ident],
                'profile_id':'synthetic-cpu','pins':{'runtime_image_digest':record['image']},'route':'synthetic-cpu'}
    monkeypatch.setattr(prep,'runtime_profile',runtime)
    return tmp_path/'.data/model-preparation/inventory.json',calls,runtime


def test_default_inventory_writer_still_rejects_optional_configuration_failure(source):
    path,calls,_=source
    with pytest.raises(ValueError,match='unverified_optional'):worker.write_inventory(path)
    assert not path.exists()


def test_explicit_snapshot_records_unavailable_optional_without_admitting_it(source):
    path,calls,_=source;worker.write_inventory(path,allow_unavailable_optional=True)
    value=prep.strict(prep.private_bytes(path))
    assert value['profiles']['video-ltx25']==prep.unavailable_optional('video-ltx25')
    assert all(value['profiles'][ident]['physical_device']==0 for ident in prep.BASE_PROFILES)
    assert ('attest','story-ltx')not in calls
    # Discovery and actual controller attestation remain separate from readiness.
    assert {x[0]for x in calls}=={'inspect','attest'}


def test_required_profile_failure_cannot_be_suppressed(source,monkeypatch):
    path,_,_=source
    def broken(_):raise ValueError('synthetic_required_failure')
    monkeypatch.setattr(prep,'runtime_profile',broken)
    with pytest.raises(ValueError,match='required_failure'):worker.write_inventory(path,allow_unavailable_optional=True)
    assert not path.exists()


def test_installed_controller_drift_cannot_be_suppressed(source,monkeypatch):
    path,_,_=source
    def reject(*_):raise ValueError('synthetic_controller_drift')
    monkeypatch.setattr(ctl,'attest_clone',reject)
    with pytest.raises(ValueError,match='controller_drift'):worker.write_inventory(path,allow_unavailable_optional=True)
    assert not path.exists()


@pytest.mark.parametrize('untrusted_value',[True,0,1])
def test_unavailable_marker_is_scoped_and_cannot_claim_readiness(source,monkeypatch,untrusted_value):
    path,_,_=source;worker.write_inventory(path,allow_unavailable_optional=True)
    monkeypatch.setattr(prep,'inventory_path',lambda:path)
    value,_=prep.inventory(object());assert value['profiles']['video-ltx25']['available']is False
    value['profiles']['video-ltx25']['available']=untrusted_value;path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='unavailable_preparation_profile_changed'):prep.inventory(object())


@pytest.mark.parametrize('ident',['text-qwen35-9b','image-flux-klein-pair-edit','unknown'])
def test_unavailable_record_cannot_represent_a_required_or_unknown_profile(ident):
    with pytest.raises(ValueError,match='required_preparation_profile'):prep.unavailable_optional(ident)
