"""A completed native packet must be durable before transport key erasure."""
from contextlib import contextmanager
import threading
import pytest
from . import native_training as n

@pytest.mark.parametrize('reject',[False,True])
def test_registry_acceptance_precedes_purge_and_failed_acceptance_keeps_transport(monkeypatch,reject):
 events=[];states=[]
 class Conn:
  def execute(self,sql,params):states.append(params[0])
 @contextmanager
 def transaction():yield Conn()
 class Client:
  def __init__(self,*_):pass
  def __enter__(self):return self
  def __exit__(self,*_):pass
  def operation(self,*_,**kwargs):events.append('native-completed');return {'checkpoint':'original-scoped-packet'}
  def purge(self,*_):events.append('purged')
 def persist(packet):
  assert packet=={'checkpoint':'original-scoped-packet'};events.append('registry-validation')
  if reject:raise ValueError('Synthetic storage validation failure')
  events.append('durable-registry-commit');return {'stored':True}
 monkeypatch.setattr(n,'transaction',transaction);monkeypatch.setattr(n,'Client',Client)
 monkeypatch.setattr(n,'callback',lambda *_:lambda:None);monkeypatch.setattr(n,'begin_gpu',lambda *_:None)
 monkeypatch.setattr(n,'dataset_authority',lambda *_:None)
 args=({'id':'action-fixture'},threading.Event(),None,'workspace-a','qwen35-9b-lora','train',{'dataset':{'dataset':{'dataset_id':'dataset-a'}}})
 if reject:
  with pytest.raises(ValueError):n.native_operation(*args,persist=persist)
  assert events==['native-completed','registry-validation']
 else:
  assert n.native_operation(*args,persist=persist)=={'stored':True}
  assert events==['native-completed','registry-validation','durable-registry-commit','purged']
 assert states==['done']

@pytest.mark.parametrize('runtime',[None,'sha256:'+'a'*64,'sha256:'+'b'*64])
def test_old_runtime_checkpoint_is_rejected_before_gpu_activation(monkeypatch,runtime):
 monkeypatch.setattr(n,'stage',lambda _: {'runtime_image_digest':'sha256:'+'a'*64})
 run={'profile_id':'qwen35-9b-lora','metrics':{'runtime_image_digest':runtime}}
 if runtime=='sha256:'+'a'*64:n.assert_run_runtime(run)
 else:
  with pytest.raises(n.NativeError)as error:n.assert_run_runtime(run)
  assert error.value.code=='NATIVE_TRAINING_RUNTIME_CHANGED'
