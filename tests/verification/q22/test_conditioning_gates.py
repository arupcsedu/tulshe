"""New source adapters stay unavailable; synthetic asset/consent negatives only."""
from dataclasses import replace
from pathlib import Path
import hashlib,wave
import pytest
from PIL import Image
from services.workers.media.native.conditioned import NativeConditionedAdapter,ConditionedProfile,LocalAsset,ConditioningConsent,TARGETS
from services.workers.media.native.validation import MediaError


@pytest.fixture
def conditioning(tmp_path):
    image=tmp_path/'public-reference.png';Image.new('RGB',(64,64),'green').save(image)
    audio=tmp_path/'public-master.wav'
    with wave.open(str(audio),'wb') as stream:stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(24000);stream.writeframes(b'\x00\x10'*24000*6)
    reference=LocalAsset('qa-reference','qa-workspace',image,'image/png',hashlib.sha256(image.read_bytes()).hexdigest())
    master=LocalAsset('qa-master','qa-workspace',audio,'audio/wav',hashlib.sha256(audio.read_bytes()).hexdigest())
    return tmp_path,reference,master


@pytest.mark.parametrize('target',list(TARGETS))
def test_conditioned_targets_are_blocked_before_model_factory_or_process_dispatch(conditioning,target):
    root,reference,master=conditioning;calls=[]
    def forbidden(*args,**kwargs):calls.append(True);raise AssertionError('Unavailable target dispatched')
    adapter=NativeConditionedAdapter(ConditionedProfile(target,root,root,'a'*64,'sha256:'+'b'*64),asset_root=root,runner=forbidden,kandinsky_factory=forbidden)
    spec=TARGETS[target];consent=ConditioningConsent(reference.asset_id,'synthetic-subject',True,evidence_id='synthetic-explicit-consent')
    assert adapter.readiness()['available'] is False and adapter.readiness()['qualified'] is False
    with pytest.raises(MediaError) as rejected:adapter.generate('Synthetic original scene',root/'output.mp4',workspace_id='qa-workspace',job_id='qa-job',master=master if spec['needs_audio'] else None,reference=reference if spec['needs_image'] else None,performer_consent=consent)
    assert rejected.value.code=='CONDITIONING_DISABLED' and calls==[] and not (root/'output.mp4').exists()


@pytest.mark.parametrize('change',[{'accepted':1},{'reference_asset_id':'different-reference'},{'purpose':'unrelated-purpose'}])
def test_performer_consent_cannot_be_numeric_rebound_or_repurposed(conditioning,change):
    root,reference,master=conditioning
    adapter=NativeConditionedAdapter(ConditionedProfile('wan22-performer',root,root,'a'*64,'sha256:'+'b'*64),asset_root=root)
    consent=replace(ConditioningConsent(reference.asset_id,'synthetic-subject',True,evidence_id='synthetic-consent'),**change)
    with pytest.raises(MediaError) as rejected:adapter.generate('Synthetic original scene',root/'output.mp4',workspace_id='qa-workspace',job_id='qa-job',master=master,reference=reference,performer_consent=consent)
    assert rejected.value.code=='PERFORMER_CONSENT_REQUIRED'


def test_conditioning_reference_and_original_master_scope_hash_and_timing_are_enforced(conditioning):
    root,reference,master=conditioning
    adapter=NativeConditionedAdapter(ConditionedProfile('wan22-performer',root,root,'a'*64,'sha256:'+'b'*64),asset_root=root)
    for asset in [replace(reference,workspace_id='foreign-workspace'),replace(reference,sha256='0'*64)]:
        with pytest.raises(MediaError):adapter._image(asset,'qa-workspace',root/'sanitized.png')
    original=master.path.read_bytes();excerpt=adapter._excerpt(master,'qa-workspace',root/'excerpt.wav',1000,5000)
    with wave.open(str(excerpt),'rb') as stream:assert stream.getnframes()==120000 and len(stream.readframes(120000))==240000
    assert master.path.read_bytes()==original
    with pytest.raises(MediaError):adapter._excerpt(master,'qa-workspace',root/'overflow.wav',1001,5000)
