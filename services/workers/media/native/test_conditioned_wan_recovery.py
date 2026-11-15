"""No-model crash cleanup must hold the exact private store's owner flock."""
import threading,types
import pytest
from .conditioned_server import ConditionedStore
from .conditioned_wan_runtime import prune_abandoned_payloads,startup_app
from .validation import MediaError

def generator(tmp_path):
 root=tmp_path/'inputs';root.mkdir()
 return types.SimpleNamespace(root=root,health=lambda:{'ready':True})

def test_startup_recovers_stale_temporary_payloads_without_receipt_or_output_loss(tmp_path):
 gen=generator(tmp_path);root=tmp_path/'attempts';store=ConditionedStore(root,gen)
 store.save({'request_id':'request_old','workspace_id':'workspace_old','state':'processing'})
 scratch=root/'conditioned-original';scratch.mkdir();(scratch/'reference.png').write_bytes(b'original private reference');(scratch/'excerpt.wav').write_bytes(b'original private audio')
 input_scratch=gen.root/'conditioned-input-original';input_scratch.mkdir();(input_scratch/'reference.png').write_bytes(b'staged original private reference')
 other=root/'unrelated';other.mkdir();(other/'keep').write_bytes(b'keep')
 outside=tmp_path/'outside';outside.mkdir();(outside/'keep').write_bytes(b'never follow symlinks')
 (root/'conditioned-link').symlink_to(outside,target_is_directory=True)
 (scratch/'external-link').symlink_to(outside,target_is_directory=True)
 completed=root/'completed.mp4';completed.write_bytes(b'preserved completion')
 store.owner.close()
 app=startup_app(gen,root,'synthetic-private-service-token-'+'x'*32)
 try:
  assert app.state.abandoned_payloads_removed==1 and not scratch.exists() and not input_scratch.exists()
  assert app.state.store.get('request_old','workspace_old')['state']=='failed'
  assert completed.read_bytes()==b'preserved completion' and (other/'keep').read_bytes()==b'keep'
  assert (outside/'keep').read_bytes()==b'never follow symlinks' and (root/'conditioned-link').is_symlink()
 finally:app.state.store.owner.close()

def test_foreign_owner_or_active_attempt_cannot_trigger_payload_cleanup(tmp_path):
 gen=generator(tmp_path);root=tmp_path/'attempts';store=ConditionedStore(root,gen)
 scratch=root/'conditioned-private';scratch.mkdir();(scratch/'keep').write_bytes(b'active data')
 foreign=(root/'.owner.lock').open('a+b')
 fake=types.SimpleNamespace(root=root,owner=foreign,cancels={})
 try:
  with pytest.raises(MediaError,match='Another private worker'):prune_abandoned_payloads(fake)
  store.cancels['request_active']=threading.Event()
  with pytest.raises(MediaError,match='active'):prune_abandoned_payloads(store)
  assert (scratch/'keep').read_bytes()==b'active data'
 finally:foreign.close();store.owner.close()
