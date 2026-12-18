"""Model-lab GPU reservations fence ordinary jobs and cold switching; no GPU."""
from contextlib import contextmanager
import pytest
from infra.gpu import two_a100 as gpu
from services.api import capacity,db

class Rows:
 def __init__(self,value=None):self.value=value
 def fetchone(self):return self.value
 def fetchall(self):return self.value or[]

class Conn:
 def __init__(self,actions=(),native=False,installed=True):
  self.actions=list(actions);self.native=native;self.installed=installed;self.queries=[]
 def execute(self,sql,params=()):
  self.queries.append((sql,params))
  if "to_regclass('model_lab_native_actions')"in sql:return Rows({'name':'model_lab_native_actions'if self.installed else None})
  if 'to_regclass' in sql:return Rows({'name':None})
  active=[a for a in self.actions if a['device']==params[0]and a['execution_state']in{'preparing','running','restoring','uncertain'}]if params else[]
  if sql.startswith('SELECT action_id,execution_state FROM model_lab_native_actions'):return Rows(active)
  if sql.startswith('SELECT 1 FROM model_lab_native_actions'):return Rows({'found':1}if active else None)
  if sql.startswith('SELECT 1 FROM native_training_actions'):return Rows({'found':1}if self.native else None)
  return Rows()

def action(state='running',ident='lab-action',device=4):
 return {'action_id':ident,'execution_state':state,'device':device}

@pytest.mark.parametrize('state',['preparing','running','restoring','uncertain'])
def test_native_lab_reservation_blocks_ordinary_admission_only_on_its_device(state):
 conn=Conn([action(state)])
 assert capacity.training_busy(conn,4)
 assert not capacity.training_busy(conn,0)
 assert not capacity.training_busy(conn,None)

@pytest.mark.parametrize('state',['planned','done'])
def test_inactive_lab_actions_do_not_reserve_a_gpu(state):
 assert not capacity.training_busy(Conn([action(state)]),4)

def test_existing_native_training_and_pre_migration_behavior_are_preserved():
 assert capacity.training_busy(Conn(native=True),4)
 assert not capacity.training_busy(Conn(installed=False),4)

@pytest.mark.parametrize('state,own,allowed',[
 ('preparing',True,True),('running',True,True),('uncertain',True,False),
 ('restoring',True,True),('restoring',False,False),
 ('preparing',False,False),('running',False,False),('uncertain',False,False),
 ('done',False,True),
])
def test_controller_only_switches_for_the_exact_confirmed_current_lab_owner(monkeypatch,state,own,allowed):
 conn=Conn([action(state)])
 @contextmanager
 def tx():yield conn
 monkeypatch.setattr(db,'transaction',tx)
 if allowed:gpu.idle(4,training_action_id='lab-action'if own else None)
 else:
  with pytest.raises(RuntimeError,match='model-lab custody'):
   gpu.idle(4,training_action_id='lab-action'if own else None)
 assert conn.queries[0][0]=='SELECT pg_advisory_xact_lock(7092123)'
