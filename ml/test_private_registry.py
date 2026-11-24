"""Private deployment boundaries; synthetic sources never qualify real serving."""
from copy import deepcopy
from datetime import datetime,timezone
import hashlib,json
from pathlib import Path
from unittest.mock import Mock
import pytest
from .lineage import LineageStore,LineageError
from .pipeline import digest,TrainingError
from .private_registry import PrivateRegistry
from .pretrained import MODEL,BASE_DIGEST
from .test_lineage import adapter,TARGET

class SourceRegistry:
 def __init__(self,root):
  self.root=root;root.mkdir();self.retired=False;self.license='CC0-1.0'
  (root/'adapter.safetensors').write_bytes(adapter())
 def path(self,_):return self.root
 def read(self,ident):
  if self.retired:raise TrainingError('RELEASE_RETIRED','Synthetic source retired')
  data=json.loads(Path(__file__).with_name('fixtures').joinpath('dataset.json').read_text())
  return {'release_id':ident,'workspace_namespace':'public-synthetic','model_id':MODEL,'base_checkpoint_digest':BASE_DIGEST,
   'adapter_sha256':hashlib.sha256((self.root/'adapter.safetensors').read_bytes()).hexdigest(),'dataset_digest':digest(data),
   'dataset_license':self.license,'rank':2,'targets':[TARGET],'checkpoint_digest':'b'*64,
   'evaluation':{'independently_recomputed':True,'before':{'loss':5},'after':{'loss':4},'samples':2}}

@pytest.fixture
def world(tmp_path,monkeypatch):
 monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED','1')
 lineage=LineageStore(tmp_path/'lineage');source=SourceRegistry(tmp_path/'public-source');build=Mock(return_value='sha256:'+'c'*64)
 registry=PrivateRegistry(tmp_path/'private',lineage=lineage,source_registry=source,image_builder=build)
 return registry,lineage,source,build

def create(world,**changes):
 values={'namespace':'workspace_one','source_release_id':'pretrained-release-'+'a'*16,'actor_id':'staff_actor','account_id':'workspace_owner','event_id':'fixture_event'};values.update(changes)
 return world[0].create_fixture(**values)

def test_scanned_source_stays_encrypted_and_training_namespace_is_not_rewritten(world):
 registry,lineage,source,build=world;m=create(world)
 assert m['training_workspace_namespace']=='public-synthetic' and m['workspace_namespace']=='workspace_one'
 assert m['training_dataset_digest']!=m['deployment_rights_dataset_digest'] and m['private_training_performed'] is False
 assert m['quality_qualified'] is False and m['production_eligible'] is False
 encrypted=(registry.path(m['release_id'])/'adapter.encrypted').read_bytes()
 assert (source.root/'adapter.safetensors').read_bytes() not in encrypted
 assert not list(registry.path(m['release_id']).glob('*.safetensors'))
 assert not (registry.path(m['release_id'])/'.signing-key.pem').exists()
 assert registry.dependencies(m['release_id'],'workspace_one')['account_ids']==['workspace_owner']
 assert build.call_count==1
 with pytest.raises(LineageError):lineage.promote_private(m['import_id'],'workspace_one',approved=True)

@pytest.mark.parametrize('legacy',[False,True])
def test_signed_private_snapshot_binds_legacy_six_or_current_seven_without_downgrade(world,legacy):
 from .private_registry import signed,code_digest
 from .serving_http import source_hashes
 from .pipeline import packed
 registry,_,_,_=world;m=create(world);folder=registry.path(m['release_id']);code=folder/'code/ml'
 if legacy:
  (code/'serving_http.py').unlink()
  m['private_runtime_code_digest']=code_digest(code)
  from .serving_http import LEGACY_PUBLIC_SOURCES
  from .pipeline import file_digest
  m['runtime_code_digest']=digest({name:file_digest(code/name) for name in LEGACY_PUBLIC_SOURCES})
  m['checkpoint_digest']=digest({key:value for key,value in m.items() if key!='checkpoint_digest'})
  (folder/'manifest.json').write_bytes(packed(signed(registry.key,m)))
 assert registry.read(m['release_id'],'workspace_one')==m
 initializer=code/'__init__.py';original=initializer.read_bytes()
 initializer.write_bytes(original+b'\nraise RuntimeError("unbound initializer")\n')
 with pytest.raises(TrainingError):registry.read(m['release_id'],'workspace_one')
 initializer.write_bytes(original)
 if legacy:(code/'serving_http.py').write_text('unbound helper')
 else:(code/'serving_http.py').unlink()
 with pytest.raises(TrainingError):registry.read(m['release_id'],'workspace_one')

def test_new_private_core_digest_comes_from_the_copied_snapshot(world):
 from .serving_http import source_hashes,PRIVATE_SOURCES
 registry,_,_,build=world;m=create(world);code=registry.path(m['release_id'])/'code/ml'
 assert set(path.name for path in code.iterdir())==set(PRIVATE_SOURCES)
 assert m['runtime_code_digest']==digest(source_hashes(code))
 assert m['private_runtime_code_digest']==digest(source_hashes(code,private=True))
 assert build.call_args.args[1]==m['private_runtime_code_digest']

def test_event_replay_is_idempotent_but_changed_namespace_or_actor_conflicts(world):
 first=create(world);second=create(world)
 assert first==second and world[3].call_count==1
 for changes in [{'namespace':'workspace_two'},{'actor_id':'another_staff'},{'account_id':'another_owner'}]:
  with pytest.raises(TrainingError) as exc:create(world,**changes)
  assert exc.value.code=='IDEMPOTENCY_CONFLICT'

def test_foreign_namespace_cannot_read_manifest_or_import_bytes(world):
 registry,lineage,_,_=world;m=create(world)
 with pytest.raises(TrainingError) as exc:registry.read(m['release_id'],'workspace_other')
 assert exc.value.code=='TENANT_DENIED'
 with pytest.raises(LineageError):lineage.read_private_import(m['import_id'],'workspace_other')

def test_source_and_owner_withdrawal_block_existing_private_release(world):
 registry,lineage,_,_=world;m=create(world)
 lineage.withdraw_account('workspace_owner',event_id='owner_erased')
 with pytest.raises(TrainingError):registry.read(m['release_id'],'workspace_one')
 assert registry.read(m['release_id'],'workspace_one',allow_retired=True)['release_id']==m['release_id']
 assert registry.refresh_policy(m['release_id'],'workspace_one') is False

def test_source_release_retirement_blocks_private_deployment_without_modifying_public_route(world):
 registry,_,source,_=world;m=create(world);source.retired=True
 with pytest.raises(TrainingError):registry.read(m['release_id'],'workspace_one')
 assert registry.refresh_policy(m['release_id'],'workspace_one') is False

def test_disabled_fixture_keeps_metadata_for_scoped_purge_and_cannot_create_or_serve(world,monkeypatch):
 registry,_,_,_=world;m=create(world)
 monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED','0')
 with pytest.raises(TrainingError):registry.read(m['release_id'],'workspace_one')
 with pytest.raises(TrainingError):create(world,event_id='another_event')
 assert registry.read(m['release_id'],'workspace_one',allow_retired=True)
 assert registry.dependencies(m['release_id'],'workspace_one')['workspace_namespace']=='workspace_one'

def test_wrong_or_corrupt_ciphertext_and_runtime_pin_are_rejected(world):
 registry,_,_,_=world;m=create(world);folder=registry.path(m['release_id'])
 path=folder/'adapter.encrypted';raw=path.read_bytes();path.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
 with pytest.raises(TrainingError):registry.read(m['release_id'],'workspace_one',allow_retired=True)

def test_unapproved_training_source_is_refused_before_image_build(world):
 registry,_,source,build=world;source.license='unreviewed'
 with pytest.raises(TrainingError) as exc:create(world)
 assert exc.value.code=='UNQUALIFIED_PRIVATE_SOURCE' and build.call_count==0

@pytest.mark.parametrize('changes',[{'namespace':'public-synthetic'},{'namespace':'../outside'},{'actor_id':''},{'account_id':False},{'source_release_id':'../../outside'}])
def test_untrusted_identifiers_fail_before_import_or_build(world,changes):
 with pytest.raises(TrainingError):create(world,**changes)
 assert world[3].call_count==0

def test_pending_intent_recovery_preserves_original_grant_retention(world,monkeypatch):
 registry,lineage,_,_=world;original=lineage.quarantine_adapter;failed=[False]
 def once(*args,**kwargs):
  if not failed[0]:failed[0]=True;raise RuntimeError('Synthetic crash after rights registration')
  return original(*args,**kwargs)
 monkeypatch.setattr(lineage,'quarantine_adapter',once)
 with pytest.raises(RuntimeError):create(world)
 before=registry.state()['events'][digest({'event_id':'fixture_event'})]['retain_until']
 result=create(world)
 after=lineage.dataset_status(result['deployment_rights_dataset_digest'],'workspace_one')['retain_until']
 assert before==after

def test_source_expiry_is_checked_even_while_fixture_flag_disabled(world,monkeypatch):
 registry,lineage,_,_=world;m=create(world)
 state=lineage._state();state['datasets'][m['dataset_digest']]['objects'][0]['retain_until']='2020-01-01T00:00:00+00:00';lineage._save(state)
 monkeypatch.setenv('TULSHE_PRIVATE_ADAPTER_FIXTURE_ENABLED','0')
 assert registry.refresh_policy(m['release_id'],'workspace_one') is False
 policy=json.loads((registry.path(m['release_id'])/'policy/policy.json').read_text())['manifest']
 assert policy['allowed'] is False

def test_qualification_is_one_durable_attempt_and_replay_does_not_reinfer(world,monkeypatch):
 registry,_,_,_=world;m=create(world);calls=[]
 def launch(namespace,release):
  calls.append(('launch',namespace,release))
  with registry.locked():
   state=registry.state();state['warm'][release]={'workspace_namespace':namespace};registry.save(state)
 def proof(registry,manifest,*,request_id):
  calls.append(('infer',request_id));return {'release_id':manifest['release_id'],'workspace_namespace':manifest['workspace_namespace'],'actual_cpu_output':True,'foreign_namespace_denied':True,'purge_acknowledged':True}
 monkeypatch.setattr('ml.launch_private.launch',launch);monkeypatch.setattr('ml.private_client.verify_fixture',proof)
 first=registry.qualify_fixture(m['release_id'],'workspace_one',event_id='staff_action')
 assert registry.qualify_fixture(m['release_id'],'workspace_one',event_id='staff_action')==first
 assert [value[0] for value in calls]==['launch','infer'] and registry.resolve('workspace_one')==m

def test_uncertain_qualification_cannot_automatically_launch_or_infer_again(world,monkeypatch):
 registry,_,_,_=world;m=create(world);launch=Mock(side_effect=TimeoutError('Synthetic lost acknowledgement'))
 monkeypatch.setattr('ml.launch_private.launch',launch)
 with pytest.raises(TimeoutError):registry.qualify_fixture(m['release_id'],'workspace_one',event_id='lost_action')
 with pytest.raises(TrainingError) as exc:registry.qualify_fixture(m['release_id'],'workspace_one',event_id='lost_action')
 assert exc.value.code=='PRIVATE_QUALIFICATION_UNCERTAIN' and launch.call_count==1
 assert registry.resolve('workspace_one') is None

def test_qualified_event_remains_fenced_by_owner_withdrawal(world,monkeypatch):
 registry,lineage,_,_=world;m=create(world)
 def launch(namespace,release):
  state=registry.state();state['warm'][release]={'workspace_namespace':namespace};registry.save(state)
 monkeypatch.setattr('ml.launch_private.launch',launch)
 monkeypatch.setattr('ml.private_client.verify_fixture',lambda registry,manifest,**kwargs:{'release_id':manifest['release_id'],'workspace_namespace':manifest['workspace_namespace'],'actual_cpu_output':True,'foreign_namespace_denied':True,'purge_acknowledged':True})
 registry.qualify_fixture(m['release_id'],'workspace_one',event_id='qualified_action')
 lineage.withdraw_account('workspace_owner',event_id='erased_after_qualification')
 with pytest.raises(TrainingError):registry.qualify_fixture(m['release_id'],'workspace_one',event_id='qualified_action')

def test_capability_discovery_renews_expired_policy_before_health_but_never_after_withdrawal(world,monkeypatch):
 import httpx
 from .private_registry import signed,verify,capabilities
 from .pipeline import packed
 registry,lineage,_,_=world;m=create(world);release=m['release_id'];path=registry.path(release)/'policy/policy.json'
 state=registry.state();state['verified'][release]={'synthetic_unit_fixture':True};state['current']['workspace_one']=release
 state['warm'][release]={'port':18210,'container_id':'b'*64,'base_url':'http://10.0.0.2:18210','workspace_namespace':'workspace_one'};registry.save(state)
 policy=verify(registry.key.public_key(),json.loads(path.read_text()));policy['expires_at']='2000-01-01T00:00:00+00:00';path.write_bytes(packed(signed(registry.key,policy)))
 requests=[]
 def health(request):
  requests.append(request)
  value=verify(registry.key.public_key(),json.loads(path.read_text()))
  current=value['allowed'] and datetime.fromisoformat(value['expires_at'])>datetime.now(timezone.utc)
  return httpx.Response(200 if current else 503,json={'ready':bool(current),**{key:m[key] for key in ['release_id','workspace_namespace','checkpoint_digest','adapter_sha256','private_runtime_code_digest']}})
 real_client=httpx.Client
 monkeypatch.setattr(httpx,'Client',lambda **kwargs:real_client(**kwargs,transport=httpx.MockTransport(health)))
 monkeypatch.setattr('ml.private_registry.configured',lambda:registry)
 with pytest.raises(TrainingError):registry.warm(release,'workspace_one',18210,'b'*64)
 found=capabilities(7,'workspace_one');assert len(found)==1 and found[0]['workspace_namespace']=='workspace_one'
 before=len(requests);lineage.withdraw_account('workspace_owner',event_id='withdrew_before_catalog')
 assert capabilities(7,'workspace_one')==[] and len(requests)==before
 assert json.loads(path.read_text())['manifest']['allowed'] is False
