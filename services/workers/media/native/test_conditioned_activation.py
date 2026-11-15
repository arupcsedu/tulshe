import copy,json,stat
from pathlib import Path
import pytest
from . import conditioned_activation as activation
from .conditioned_registry import capabilities,expected_adapter_digest,profile_for
from .conditioned import TARGETS

TARGET='kandinsky6-master-audio'
def audio_health():
 profile=profile_for(TARGET)
 return {'ready':True,'target':TARGET,'model_id':TARGETS[TARGET]['model_id'],'upstream_revision':TARGETS[TARGET]['revision'],'release_id':profile['release_id'],'checkpoint_digest':profile['checkpoint_digest'],'adapter_digest':expected_adapter_digest(TARGET),'runtime_image_digest':'sha256:'+'1'*64,'resource_pool_id':'gpu-image','max_execution_seconds':600}

def test_priced_audio_is_exact_manual_paid_staging_without_changing_image_protocol():
 from .conditioned_protocol import PROFILES,adapter_digest
 rows=capabilities('creator',30,health={TARGET:audio_health()});audio=next(row for row in rows if row['id']=='video-kandinsky6-audio')
 assert audio['available'] and audio['price_credits']==180 and audio['resource_pool_id']=='gpu-image'
 assert audio['qualified'] is False and audio['auto_eligible'] is False and audio['conditioning']['model_conditions_on_audio'] is True
 assert PROFILES[TARGET]['price_credits']==0 and PROFILES[TARGET]['checkpoint_digest'] is None
 assert adapter_digest()=='366a2a94a91029b309793e1fc5432e6b9984c7ef82887a606fdacbd620a0d08c'
 assert next(row for row in capabilities('free',7,health={TARGET:audio_health()}) if row['id']==audio['id'])['available'] is False

@pytest.mark.parametrize('change',[{'checkpoint_digest':'f'*64},{'resource_pool_id':'gpu-media'},{'ready':False},{'max_execution_seconds':3000},{'max_execution_seconds':True}])
def test_changed_loaded_pin_or_device_cannot_advertise_audio(change):
 info={**audio_health(),**change};audio=next(row for row in capabilities('team',180,health={TARGET:info}) if row['id']=='video-kandinsky6-audio')
 assert audio['available'] is False

def files(tmp_path):
 current=tmp_path/'runtime.json';candidate=tmp_path/'audio.json';image={'release_id':'original-image-release','token_file':'/private/image.token','enabled':True}
 current.write_text(json.dumps({'schema_version':'1.0.0','targets':{'kandinsky6-image':image}}));candidate.write_text(json.dumps({'schema_version':'1.0.0','targets':{TARGET:{**audio_health(),'enabled':True,'token_file':'/private/audio.token'}}}))
 return current,candidate,image

def test_atomic_merge_preserves_image_raw_backup_and_is_idempotent(tmp_path,monkeypatch):
 current,candidate,image=files(tmp_path);old=current.read_bytes();monkeypatch.setattr(activation,'_live_configuration',lambda path,target:json.loads(Path(path).read_text())['targets'][target])
 result=activation.merge_runtime(current,candidate);actual=json.loads(current.read_text())
 assert result['changed'] and result['image_target_preserved'] and actual['targets']['kandinsky6-image']==image
 assert Path(result['backup']).read_bytes()==old and stat.S_IMODE(current.stat().st_mode)==0o600
 assert activation.merge_runtime(current,candidate)['changed'] is False and len(list((tmp_path/'backups').iterdir()))==1

def test_unhealthy_candidate_does_not_modify_private_runtime(tmp_path,monkeypatch):
 current,candidate,_=files(tmp_path);old=current.read_bytes()
 def unavailable(*args):raise RuntimeError('synthetic not-ready')
 monkeypatch.setattr(activation,'_live_configuration',unavailable)
 with pytest.raises(RuntimeError):activation.merge_runtime(current,candidate)
 assert current.read_bytes()==old and not (tmp_path/'backups').exists()

def wan_health():
 target='wan22-performer';profile=profile_for(target)
 return {'ready':True,'target':target,'model_id':TARGETS[target]['model_id'],'upstream_revision':TARGETS[target]['revision'],'release_id':profile['release_id'],'checkpoint_digest':profile['checkpoint_digest'],'adapter_digest':expected_adapter_digest(target),'runtime_image_digest':'sha256:'+'2'*64,'resource_pool_id':'gpu-image','max_execution_seconds':3000}

def test_wan_price_is_explicit_provisional_and_needs_exact_loaded_health():
 info=wan_health();target='wan22-performer'
 row=next(c for c in capabilities('team',180,health={target:info}) if c['id']=='video-wan22-performer')
 assert row['available'] and row['price_credits']==225 and row['qualified'] is False and row['auto_eligible'] is False
 assert row['limits']['reference_exact_width']==1024 and row['limits']['reference_exact_height']==704
 assert row['limits']['max_execution_seconds']==3000 and '50 minutes' in row['limitation']
 assert not next(c for c in capabilities('team',180,health={}) if c['id']==row['id'])['available']

def test_wan_merge_preserves_both_prior_image_and_audio(tmp_path,monkeypatch):
 current,candidate,image=files(tmp_path);before=json.loads(current.read_text());before['targets'][TARGET]={'already':'active-audio','token_file':'/private/existing-audio.token'};current.write_text(json.dumps(before));old=current.read_bytes();candidate.write_text(json.dumps({'schema_version':'1.0.0','targets':{'wan22-performer':wan_health()}}))
 monkeypatch.setattr(activation,'_live_configuration',lambda path,target:json.loads(Path(path).read_text())['targets'][target]);result=activation.merge_runtime(current,candidate,target='wan22-performer');actual=json.loads(current.read_text())
 assert set(result['preserved_targets'])=={'kandinsky6-image',TARGET} and actual['targets'][TARGET]==before['targets'][TARGET] and actual['targets']['kandinsky6-image']==image
 assert Path(result['backup']).read_bytes()==old

def test_unapproved_or_unhealthy_wan_merge_fails_without_mutation(tmp_path,monkeypatch):
 current,candidate,_=files(tmp_path);old=current.read_bytes()
 with pytest.raises(ValueError):activation.merge_runtime(current,candidate,target='arbitrary-model')
 candidate.write_text(json.dumps({'schema_version':'1.0.0','targets':{'wan22-performer':wan_health()}}))
 def unavailable(*args):raise RuntimeError('synthetic pending Wan load')
 monkeypatch.setattr(activation,'_live_configuration',unavailable)
 with pytest.raises(RuntimeError):activation.merge_runtime(current,candidate,target='wan22-performer')
 assert current.read_bytes()==old and not (tmp_path/'backups').exists()
