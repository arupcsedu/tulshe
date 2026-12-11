"""Private candidate controls: fake DB/controller/HTTP only, no actual services."""
import contextlib,copy,importlib.util,json,os,sys,tempfile,types,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2];TREE=ROOT
from services.api import model_preparation as prep,model_preparation_worker as worker,operations,capacity
SHA='a'*64;OTHER='b'*64;W={'id':'workspace-unit','plan':'creator'};U={'user_id':'user-unit'}
PROFILE={'profile_id':'qwen35-9b-plain-v1','capability_id':'text-qwen35-9b','controller_key':'text','physical_device':0,'route':'native-vllm-text','pins':{'model_id':'Qwen/Qwen3.5-9B','release_id':'unit-release','runtime_image_digest':'sha256:'+SHA},'cell':{'id':SHA,'image':'sha256:'+SHA,'fingerprint':SHA}}
def plain(value):return getattr(value,'obj',value)
class Cursor:
 def __init__(self,rows=()):self.rows=copy.deepcopy(list(rows));self.rowcount=len(self.rows)
 def fetchone(self):return self.rows[0]if self.rows else None
 def fetchall(self):return self.rows
class DB:
 def __init__(self):self.rows=[];self.events=[];self.protect={'profile_id':None,'protected_until':None};self.protects={0:self.protect,4:{'profile_id':None,'protected_until':None}};self.busy=False
 def execute(self,q,p=()):
  self.events.append(q)
  if q.startswith('SELECT pg_'):return Cursor([{'owned':True}])
  if q.startswith('SELECT id FROM workspaces'):return Cursor([{'id':p[0]}])
  if q.startswith('SELECT id FROM users'):return Cursor([]if getattr(self,'removed',False)else[{'id':p[0]}])
  if q.startswith('SELECT w.*,m.role FROM workspaces'):return Cursor([]if getattr(self,'removed',False)else[{**W,'role':'owner'}])
  if q.startswith('INSERT INTO audit'):return Cursor()
  if q.startswith('UPDATE model_preparations SET state=\'expired\''):
   for r in self.rows:
    if r['state']=='queued'and r['queued_until']<=prep.now():r.update(state='expired',finished_at=prep.now(),error=plain(p[0]))
   return Cursor()
  if q.startswith('SELECT * FROM model_preparations WHERE workspace_id=%s AND user_id='):return Cursor([r for r in self.rows if r['workspace_id']==p[0]and r['user_id']==p[1]and r['id']==p[2]])
  if q.startswith('SELECT * FROM model_preparations WHERE workspace_id='):
   return Cursor([r for r in self.rows if r['workspace_id']==p[0]and r['idempotency_key']==p[1]])
  if q.startswith('SELECT * FROM model_preparations WHERE id='):return Cursor([r for r in self.rows if r['id']==p[0]])
  if q.startswith("SELECT 1 FROM model_preparations WHERE workspace_id="):return Cursor([r for r in self.rows if r['workspace_id']==p[0]and r['state']in{'queued','preparing','uncertain'}][:1])
  if q.startswith('SELECT count(*) n FROM model_preparations'):
   rows=[r for r in self.rows if(r['workspace_id']==p[0]if p else r['state']in{'queued','preparing','uncertain'})];return Cursor([{'n':len(rows)}])
  if q.startswith('INSERT INTO model_preparations'):
   ident,workspace,user,key,rhash,cap,pid,device,inventory,profile=p;t=prep.now();r={'id':ident,'workspace_id':workspace,'user_id':user,'idempotency_key':key,'request_hash':rhash,'capability_id':cap,'profile_id':pid,'physical_device':device,'inventory_sha256':inventory,'profile':plain(profile),'state':'queued','created_at':t,'queued_until':t+timedelta(minutes=5),'expires_at':t+timedelta(minutes=15),'started_at':None,'activation_token':None,'activation_intent':None,'ready_until':None,'finished_at':None,'error':None};self.rows.append(copy.deepcopy(r));return Cursor([r])
  if q.startswith("SELECT * FROM model_preparations WHERE state IN"):
   return Cursor(sorted([r for r in self.rows if r['state']in{'queued','preparing','uncertain'}],key=lambda r:(0 if r['state']in{'preparing','uncertain'}else 1,r['created_at'],r['id'])))
  if q.startswith('SELECT * FROM model_preparation_device'):return Cursor([self.protect if p[0]==0 else self.protects[p[0]]])
  if q.startswith("UPDATE model_preparations SET state='preparing'"):
   for r in self.rows:
    if r['id']==p[2]and r['state']=='queued':r.update(state='preparing',started_at=prep.now(),activation_token=p[0],activation_intent=plain(p[1]),error=None);return Cursor([r])
   return Cursor()
  if q.startswith('UPDATE model_preparations SET state=%s'):
   state,problem,ready,ident,old,token=p
   for r in self.rows:
    if r['id']==ident and r['state']==old and r['activation_token']==token:r.update(state=state,error=plain(problem),ready_until=ready,finished_at=prep.now())
   return Cursor()
  if q.startswith('UPDATE model_preparation_device'):(self.protect if p[2]==0 else self.protects[p[2]]).update(profile_id=p[0],protected_until=p[1]);return Cursor()
  raise AssertionError('UNPLANNED_FAKE_SQL:'+q)
class Cases(unittest.TestCase):
 def setUp(self):
  self.db=DB();self.patches=[patch.object(prep,'resolve',return_value=(copy.deepcopy(PROFILE),SHA)),patch.object(operations,'assert_writer'),patch.object(prep,'operator_settings',return_value={}),patch.dict(os.environ,{prep.RATE_KEY:'8'})]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
 def accept(self,key='unit-original-key-0001',body=None):return prep.accept(self.db,W,U,body or {'capability_id':'text-qwen35-9b'},key)
 def consumer(self,ready=False,activation_error=None):
  db=self.db;events=[];live={'value':ready};selected=db.rows[0]['profile']if db.rows else PROFILE;device=selected['physical_device'];key=selected['controller_key']
  class CTL:
   DEFAULT_PROFILE='two-a100';CELLS={key:types.SimpleNamespace(device=device)}
   def status(self,docker):events.append('status')
   def applied(self,docker):events.append('applied');return {'cells':{key:selected['cell']}}
   def require(self,value,message):
    if not value:raise ValueError(message)
   def require_device(self,actual,profile):self_outer.assertEqual(actual,device);self_outer.assertEqual(profile,'two-a100')
   def foreign_allocations(self,*args):events.append('foreign-check');return []
   def assert_activation_faults_clear(self,actual):events.append('fault-check');self_outer.assertEqual(actual,device)
   @contextlib.contextmanager
   def admission_maintenance(self,device):events.append('authoritative-idle');yield;events.append('maintenance-released')
   def activate_owned(self,docker,key,deployment):
    self_outer.assertEqual(db.rows[0]['state'],'preparing');self_outer.assertTrue(db.rows[0]['activation_token']);events.append(('activate',key));
    if activation_error:raise activation_error
    live['value']=True
  self_outer=self;obj=object.__new__(worker.Consumer);obj.ctl=CTL();obj.docker=object();obj.binding=lambda conn:None
  @contextlib.contextmanager
  def tx():
   events.append('begin');yield db;events.append('commit-preparing'if db.rows and db.rows[0]['state']=='preparing'else 'commit')
  patches=[patch.object(worker,'transaction',tx),patch.object(worker,'current_profile',side_effect=lambda c,r:copy.deepcopy(r['profile'])),patch.object(worker,'exact_installed',side_effect=lambda *a:(selected['cell'], {'State':{'Running':live['value']}})),patch.object(prep,'live',side_effect=lambda *a:live['value']),patch.object(worker,'busy',side_effect=lambda conn,device=0,profile=None:db.busy),patch.object(worker,'runtime_purge_busy',return_value=False),patch.object(capacity,'device_unavailable',return_value=False)]
  return obj,events,live,contextlib.ExitStack(),patches
 def run_consumer(self,**kw):
  obj,events,live,stack,patches=self.consumer(**kw)
  with stack:
   for p in patches:stack.enter_context(p)
   result=obj.locked_once()
  return result,events,live
 def test_accept_has_no_quote_job_or_credit_sql(self):
  out=self.accept();self.assertEqual(out['state'],'queued');self.assertEqual(out['credits_reserved'],0);self.assertEqual(out['generation_calls'],0)
  self.assertFalse(any(any(x in q.lower()for x in('insert into quotes','insert into jobs','credit_lots','journals','postings','reservations'))for q in self.db.events))
 def test_same_key_same_body_recovers_original_even_when_flag_withdrawn(self):
  first=self.accept()
  with patch.object(prep,'resolve',side_effect=AssertionError('new eligibility must not block original recovery')):second=self.accept()
  self.assertEqual(first['id'],second['id']);self.assertEqual(len(self.db.rows),1)
 def test_same_key_different_body_refuses(self):
  self.accept()
  with self.assertRaises(Exception):self.accept(body={'capability_id':'image-flux-klein-pair-edit'})
  self.assertEqual(len(self.db.rows),1)
 def test_new_key_pending_refuses(self):
  self.accept()
  with self.assertRaises(Exception):self.accept(key='unit-second-key-0002')
 def test_missing_key_refuses_before_intent(self):
  with self.assertRaises(Exception):self.accept(key='')
  self.assertEqual(self.db.rows,[])
 def test_expired_queued_request_allows_new_explicit_key(self):
  self.accept();self.db.rows[0]['queued_until']=prep.now()-timedelta(seconds=1);out=self.accept(key='unit-second-key-0002');self.assertEqual(self.db.rows[0]['state'],'expired');self.assertEqual(out['state'],'queued')
 def test_public_get_projection_expires_without_writing(self):
  self.accept();self.db.rows[0]['queued_until']=prep.now()-timedelta(seconds=1);count=len(self.db.events);out=prep.public(self.db.rows[0]);self.assertEqual(out['state'],'expired');self.assertEqual(self.db.rows[0]['state'],'queued');self.assertEqual(len(self.db.events),count)
 def test_activation_follows_durable_intent_commit_once(self):
  self.accept();result,events,_=self.run_consumer();self.assertTrue(result);self.assertEqual(self.db.rows[0]['state'],'ready');self.assertEqual(sum(type(x)is tuple and x[0]=='activate'for x in events),1);self.assertLess(events.index('commit-preparing'),next(i for i,x in enumerate(events)if type(x)is tuple))
 def test_already_ready_never_calls_controller_activate(self):
  self.accept();_,events,_=self.run_consumer(ready=True);self.assertEqual(self.db.rows[0]['state'],'ready');self.assertFalse(any(type(x)is tuple for x in events));self.assertIsNone(self.db.rows[0]['activation_token'])
 def test_admitted_work_never_auto_evicted(self):
  self.accept();self.db.busy=True;result,events,_=self.run_consumer();self.assertFalse(result);self.assertEqual(self.db.rows[0]['state'],'queued');self.assertIsNone(self.db.rows[0]['activation_token']);self.assertFalse(any(type(x)is tuple for x in events))
 def test_unknown_activation_never_replays(self):
  self.accept()
  with self.assertRaises(RuntimeError):self.run_consumer(activation_error=RuntimeError('unit-unknown-ACK'))
  self.assertEqual(self.db.rows[0]['state'],'uncertain');_,events,_=self.run_consumer();self.assertFalse(any(type(x)is tuple for x in events));self.assertEqual(self.db.rows[0]['state'],'uncertain')
 def test_crash_before_handoff_recovery_observes_ready_without_lifecycle(self):
  self.accept();self.db.rows[0].update(state='preparing',started_at=prep.now(),activation_token='original',activation_intent={'unit':True});_,events,_=self.run_consumer(ready=True);self.assertEqual(self.db.rows[0]['state'],'ready');self.assertFalse(any(type(x)is tuple for x in events))
 def test_crash_unknown_not_ready_requires_reconciliation(self):
  self.accept();self.db.rows[0].update(state='preparing',started_at=prep.now(),activation_token='original',activation_intent={'unit':True});_,events,_=self.run_consumer();self.assertEqual(self.db.rows[0]['state'],'uncertain');self.assertFalse(any(type(x)is tuple for x in events))
 def test_30_second_grace_prevents_reverse_profile_switch(self):
  self.accept();self.db.protect={'profile_id':'flux-klein-pair-v1','protected_until':prep.now()+timedelta(seconds=30)};result,events,_=self.run_consumer();self.assertFalse(result);self.assertEqual(self.db.rows[0]['state'],'queued');self.assertFalse(any(type(x)is tuple for x in events))
 def test_binding_change_refuses_before_lifecycle(self):
  self.accept();obj,events,live,stack,patches=self.consumer();obj.binding=lambda c:(_ for _ in()).throw(ValueError('immutable_operator_binding_changed'))
  with stack:
   for p in patches:stack.enter_context(p)
   with self.assertRaises(ValueError):obj.locked_once()
  self.assertFalse(any(type(x)is tuple for x in events))
 def test_installed_cell_change_refuses_before_activation(self):
  self.accept();obj,events,live,stack,patches=self.consumer()
  with stack:
   for p in patches:stack.enter_context(p)
   stack.enter_context(patch.object(worker,'exact_installed',side_effect=ValueError('changed')));obj.locked_once()
  self.assertEqual(self.db.rows[0]['state'],'failed');self.assertFalse(any(type(x)is tuple for x in events))
 def test_scope_removed_refuses_before_activation(self):
  self.accept();obj,events,live,stack,patches=self.consumer()
  with stack:
   for p in patches:stack.enter_context(p)
   stack.enter_context(patch.object(worker,'current_profile',side_effect=ValueError('access_removed')));obj.locked_once()
  self.assertEqual(self.db.rows[0]['state'],'failed');self.assertFalse(any(type(x)is tuple for x in events))
 def test_stale_worker_cannot_publish_ready(self):
  self.accept();obj,events,live,stack,patches=self.consumer();original=obj.ctl.activate_owned
  def activation(*args):original(*args);self.db.rows[0]['activation_token']='superseded'
  obj.ctl.activate_owned=activation
  with stack:
   for p in patches:stack.enter_context(p)
   self.assertFalse(obj.locked_once())
  self.assertEqual(self.db.rows[0]['state'],'preparing')
 def test_closed_create_body_rejects_maya_and_extra_fields(self):
  for value in ({'capability_id':'speech-maya-bn'},{'capability_id':'text-qwen35-9b','profile':'wan'},{'capability_id':'video-ltx'}):
   with self.assertRaises(Exception):prep.PreparationCreate(**value)
 def test_catalog_default_off_is_identity_and_no_lifecycle(self):
  feed={'capabilities':[{'id':'text-qwen35-9b','available':False}]}
  with patch.object(prep,'enabled',return_value=False):self.assertIs(prep.decorate(None,W,feed),feed)
 def test_catalog_never_claims_cold_model_available(self):
  feed={'capabilities':[{'id':'text-qwen35-9b','available':False,'readiness':'blocked','unavailable_code':'route_unavailable'}],'routing':{'unit':'unchanged'}}
  with patch.object(prep,'enabled',return_value=True):out=prep.decorate(None,W,feed)
  self.assertFalse(out['capabilities'][0]['available']);self.assertEqual(out['capabilities'][0]['readiness'],'blocked');self.assertTrue(out['capabilities'][0]['preparation']['available'])
  from . import routing
  self.assertEqual(out['routing'],routing.preview(out['capabilities']))
 def test_paused_or_retired_catalog_is_not_preparable(self):
  for code in ('route_suspended','release_retired','fixture_profile_disabled'):
   with patch.object(prep,'enabled',return_value=True):out=prep.decorate(None,W,{'capabilities':[{'id':'text-qwen35-9b','available':False,'unavailable_code':code}]})
   self.assertNotIn('preparation',out['capabilities'][0])

class OperatorSettingsTests(unittest.TestCase):
 def test_fresh_flag_withdrawal_disables_existing_process_without_new_inventory(self):
  with tempfile.TemporaryDirectory()as t:
   root=Path(t);(root/'.data').mkdir();p=root/'.data/runtime-env.json';settings={'TULSHE_MODEL_PREPARATION_ENABLED':'1','TULSHE_GPU_PROFILE':'two-a100'};p.write_text(json.dumps(settings));p.chmod(0o600)
   with patch.object(prep,'ROOT',root),patch.object(prep.config,'DATA_ROOT',root/'.data'),patch.dict(os.environ,{'TULSHE_MODEL_PREPARATION_ENABLED':'1','TULSHE_GPU_PROFILE':'two-a100'}):
    self.assertTrue(prep.enabled());before=prep.operator_binding();settings['TULSHE_MODEL_PREPARATION_ENABLED']='0';p.write_text(json.dumps(settings));self.assertFalse(prep.enabled());self.assertEqual(prep.operator_binding(),before)
 def test_nonprivate_operator_environment_is_rejected(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'env.json';p.write_text('{}');p.chmod(0o644)
   with self.assertRaises(ValueError):prep.private_bytes(p)



class HandoffRaceTests(unittest.TestCase):
 setUp=Cases.setUp;tearDown=Cases.tearDown;accept=Cases.accept;consumer=Cases.consumer
 def test_job_admitted_after_eligibility_before_real_maintenance_consumes_no_intent(self):
  self.accept();obj,events,live,stack,patches=self.consumer()
  @contextlib.contextmanager
  def admitted(device):
   events.append('authoritative-idle-rejected');raise RuntimeError('Drain all admitted jobs for this physical GPU before switching cold profiles.');yield
  obj.ctl.admission_maintenance=admitted
  with stack:
   for p in patches:stack.enter_context(p)
   self.assertFalse(obj.locked_once())
  self.assertEqual(self.db.rows[0]['state'],'queued');self.assertIsNone(self.db.rows[0]['activation_token']);self.assertFalse(any(type(x)is tuple for x in events))
 def test_flag_withdrawal_inside_acquired_gate_never_calls_owned_lifecycle(self):
  self.accept();obj,events,live,stack,patches=self.consumer();calls=0
  def withdrawn(conn):
   nonlocal calls
   calls+=1
   if calls>=2:raise ValueError('preparation_flag_withdrawn')
  obj.binding=withdrawn
  with stack:
   for p in patches:stack.enter_context(p)
   self.assertFalse(obj.locked_once())
  self.assertEqual(self.db.rows[0]['state'],'queued');self.assertIsNone(self.db.rows[0]['activation_token']);self.assertFalse(any(type(x)is tuple for x in events))
 def test_faulted_running_cell_is_not_reported_ready(self):
  self.accept();obj,events,live,stack,patches=self.consumer(ready=True)
  with stack:
   for p in patches:stack.enter_context(p)
   stack.enter_context(patch.object(capacity,'device_unavailable',return_value=True));stack.enter_context(patch.object(worker,'busy',return_value=True));self.assertFalse(obj.locked_once())
  self.assertEqual(self.db.rows[0]['state'],'queued');self.assertFalse(any(type(x)is tuple for x in events))

class ControllerCompositionTests(unittest.TestCase):
 def test_existing_controller_preconditions_and_owned_checks_are_preserved(self):
  import ast
  original=ast.parse((ROOT/'infra/gpu/two_a100.py').read_text());candidate=ast.parse((TREE/'services/api/model_preparation_worker.py').read_text())
  def function(tree,name):return next(x for x in tree.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))and x.name==name)
  allowed={'status','applied','require','require_device','foreign_allocations','assert_activation_faults_clear'}
  def calls(node):
   out=[]
   class Walk(ast.NodeVisitor):
    def visit_Call(self,value):
     name=value.func.id if isinstance(value.func,ast.Name)else value.func.attr if isinstance(value.func,ast.Attribute)else ''
     if name in allowed:out.append(name)
     self.generic_visit(value)
   Walk().visit(node);return out
  original_gate=function(original,'activate');original_gate.body=original_gate.body[:next(i for i,node in enumerate(original_gate.body)if isinstance(node,ast.Assign)and any(isinstance(target,ast.Name)and target.id=='maintenance'for target in node.targets))]
  self.assertEqual(calls(function(candidate,'controller_gate')),calls(original_gate))
  owned=function(original,'activate_owned');names=[x.func.id for x in ast.walk(owned)if isinstance(x,ast.Call)and isinstance(x.func,ast.Name)]
  self.assertGreaterEqual(names.count('drained'),2);self.assertGreaterEqual(names.count('assert_activation_faults_clear'),2);self.assertIn('ready',names)



class AdditionalBoundsTests(unittest.TestCase):
 setUp=Cases.setUp;tearDown=Cases.tearDown;accept=Cases.accept;consumer=Cases.consumer;run_consumer=Cases.run_consumer
 def test_global16_pending_bound_rejects_without_credit_or_new_intent(self):
  self.accept();base=self.db.rows[0];self.db.rows=[{**copy.deepcopy(base),'id':f'unit_{i}','workspace_id':f'other_{i}','idempotency_key':f'unit-old-{i}'}for i in range(16)]
  with self.assertRaises(Exception):self.accept()
  self.assertEqual(len(self.db.rows),16)
 def test_eight_per_hour_limit_rejects_without_hardware(self):
  self.accept();base=self.db.rows[0];self.db.rows=[{**copy.deepcopy(base),'id':f'unit_{i}','idempotency_key':f'unit-old-{i}','state':'ready'}for i in range(8)]
  with self.assertRaises(Exception):self.accept()
  self.assertEqual(len(self.db.rows),8)
 def test_same_profile_fifo_coalesces_through_live_health_without_second_start(self):
  self.accept();prep.accept(self.db,{'id':'workspace-two','plan':'creator'},U,{'capability_id':'text-qwen35-9b'},'unit-other-key-0002')
  _,first,_=self.run_consumer();self.assertEqual(self.db.rows[0]['state'],'ready');self.assertEqual(self.db.rows[1]['state'],'queued')
  _,second,_=self.run_consumer(ready=True);self.assertEqual(self.db.rows[1]['state'],'ready');self.assertFalse(any(type(x)is tuple for x in second))
 def test_actual_current_profile_requires_original_activation_record(self):
  self.accept();row=self.db.rows[0];row.update(state='preparing',started_at=prep.now(),activation_token='original');row['activation_intent']=worker.activation_identity(row,PROFILE,'original')
  self.assertEqual(worker.current_profile(self.db,row),PROFILE);row['activation_intent']['cell']['id']='foreign'
  with self.assertRaises(ValueError):worker.current_profile(self.db,row)
 def test_actual_current_profile_checks_membership_before_start(self):
  self.accept();self.db.removed=True
  with self.assertRaises(ValueError):worker.current_profile(self.db,self.db.rows[0])
 def test_actual_quote_gate_requires_fresh_live_health(self):
  with patch.object(prep,'enabled',return_value=True),patch.object(prep,'live',return_value=False):
   with self.assertRaises(Exception):prep.assert_live_for_quote(self.db,W,{'id':PROFILE['capability_id'],**PROFILE['pins']})
  self.assertFalse(any('INSERT INTO jobs'in q or 'credit_lots'in q for q in self.db.events))
 def test_quote_gate_default_off_preserves_existing_path(self):
  with patch.object(prep,'enabled',return_value=False),patch.object(prep,'live',side_effect=AssertionError('no new default dependency')):prep.assert_live_for_quote(self.db,W,{'id':'text-qwen35-9b'})
 def test_fresh_text_probe_is_get_only_and_rejects_wrong_model(self):
  import httpx
  from services.workers import text_registry
  requests=[]
  def response(req):requests.append((req.method,req.url.path));return httpx.Response(200,json={'data':[{'id':'foreign-model'}]})
  with patch.object(prep,'runtime_profile',return_value={k:v for k,v in PROFILE.items()if k!='cell'}),patch.object(text_registry,'configuration',return_value={'base_url':'http://127.0.0.1:9'}),patch.object(text_registry,'token',return_value='unit-only-token'):
   self.assertFalse(prep.live(PROFILE,transport=httpx.MockTransport(response)))
  self.assertEqual(requests,[('GET','/health'),('GET','/v1/models')])
 def test_fresh_text_probe_accepts_only_exact_configured_model(self):
  import httpx
  from services.workers import text_registry
  with patch.object(prep,'runtime_profile',return_value={k:v for k,v in PROFILE.items()if k!='cell'}),patch.object(text_registry,'configuration',return_value={'base_url':'http://127.0.0.1:9'}),patch.object(text_registry,'token',return_value='unit-only-token'):
   self.assertTrue(prep.live(PROFILE,transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'data':[{'id':PROFILE['pins']['model_id']}]}))))



class InventoryPublicationTests(unittest.TestCase):
 def test_new_inventory_atomic_private_single_link(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'inventory.json';worker.publish_inventory(p,{'unit':'only'});self.assertEqual(prep.strict(prep.private_bytes(p)),{'unit':'only'});self.assertEqual(p.stat().st_nlink,1)
 def test_unknown_inventory_is_never_overwritten(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'inventory.json';p.write_bytes(b'unknown');p.chmod(0o600)
   with self.assertRaises(ValueError):worker.publish_inventory(p,{'unit':'only'})
   self.assertEqual(p.read_bytes(),b'unknown')
 def test_symlink_inventory_parent_is_not_followed(self):
  with tempfile.TemporaryDirectory()as t:
   p=Path(t)/'link';p.symlink_to(Path(t),target_is_directory=True)
   with self.assertRaises(ValueError):worker.publish_inventory(p/'inventory.json',{'unit':'only'})
   self.assertFalse((Path(t)/'inventory.json').exists())

class MainDatabaseIdentityTests(unittest.TestCase):
 def check(self,url,root=None):
  conn=types.SimpleNamespace(execute=lambda q:Cursor([{'database':'tulshe','owner':'tulshe','system_identifier':'unit-system'}]))
  with patch.object(prep.config,'DATABASE_URL',url),patch.object(prep.config,'DATA_ROOT',(root or prep.ROOT)/'.data'),patch.dict(os.environ,{'TULSHE_GPU_PROFILE':'two-a100'},clear=True):return prep.main_identity(conn)
 def test_exact_main_operator_identity_is_returned(self):self.assertEqual(self.check('postgresql://tulshe:unit@127.0.0.1:55432/tulshe')['system_identifier'],'unit-system')
 def test_tenant_cpuqa_database_is_rejected(self):
  with self.assertRaises(ValueError):self.check('postgresql://cpu_qa:unit@127.0.0.1:54321/cpu_qa')
 def test_alternate_host_is_rejected(self):
  with self.assertRaises(ValueError):self.check('postgresql://tulshe:unit@192.0.2.1:55432/tulshe')
 def test_stage_data_root_is_rejected(self):
  with self.assertRaises(ValueError):self.check('postgresql://tulshe:unit@127.0.0.1:55432/tulshe',Path('/tmp/unit-owned-stage'))



class InstalledInventoryTests(unittest.TestCase):
 def snapshot(self,root,record):
  p=root/'.data/two-a100/applied.json';p.parent.mkdir(parents=True);p.write_text(json.dumps({'profile':'two-a100','cells':{'text':record}}));p.chmod(0o600)
 def test_current_exact_installed_cell_is_read_only(self):
  with tempfile.TemporaryDirectory()as t:
   root=Path(t);self.snapshot(root,{**PROFILE['cell'],'assigned_device':0})
   with patch.object(prep,'ROOT',root):prep.assert_installed(PROFILE)
 def test_changed_installed_identity_cannot_remain_preparable(self):
  with tempfile.TemporaryDirectory()as t:
   root=Path(t);self.snapshot(root,{**PROFILE['cell'],'assigned_device':0,'id':OTHER})
   with patch.object(prep,'ROOT',root),self.assertRaises(ValueError):prep.assert_installed(PROFILE)
 def test_boolean_or_gpu4_assignment_is_rejected(self):
  for device in (False,4):
   with tempfile.TemporaryDirectory()as t:
    root=Path(t);self.snapshot(root,{**PROFILE['cell'],'assigned_device':device})
    with patch.object(prep,'ROOT',root),self.assertRaises(ValueError):prep.assert_installed(PROFILE)



class OriginalOwnershipAndOrderingTests(unittest.TestCase):
 setUp=Cases.setUp;tearDown=Cases.tearDown;accept=Cases.accept;consumer=Cases.consumer;run_consumer=Cases.run_consumer
 def test_original_key_cannot_be_recovered_by_another_user(self):
  self.accept()
  with self.assertRaises(Exception):prep.accept(self.db,W,{'user_id':'other-user'},{'capability_id':'text-qwen35-9b'},'unit-original-key-0001')
  self.assertEqual(len(self.db.rows),1)
 def test_queue_precedes_writer_and_original_recheck_is_under_queue(self):
  with patch.object(operations,'assert_writer',side_effect=lambda c:c.events.append('UNIT_WRITER')):self.accept()
  index=next(i for i,q in enumerate(self.db.events)if q.startswith('SELECT pg_advisory_xact_lock'))
  self.assertLess(index,self.db.events.index('UNIT_WRITER'));self.assertTrue(any('idempotency_key=%s FOR UPDATE'in q for q in self.db.events[index+1:]))
 def test_consumer_locks_workspace_before_queue_before_original_row(self):
  self.accept();self.db.events=[];self.run_consumer(ready=True)
  workspace=next(i for i,q in enumerate(self.db.events)if q.startswith('SELECT id FROM workspaces'))
  queue=next(i for i,q in enumerate(self.db.events)if q.startswith('SELECT pg_advisory_xact_lock'))
  row=next(i for i,q in enumerate(self.db.events)if q.startswith('SELECT * FROM model_preparations WHERE id='))
  self.assertLess(workspace,queue);self.assertLess(queue,row)



class FinalPublicationTests(unittest.TestCase):
 setUp=Cases.setUp;tearDown=Cases.tearDown;accept=Cases.accept;consumer=Cases.consumer
 def test_eligibility_is_rechecked_after_fresh_health_before_ready(self):
  self.accept();obj,events,live,stack,patches=self.consumer(ready=True);checks=0
  def profile(conn,row):
   nonlocal checks
   checks+=1
   if checks==2:raise ValueError('withdrawn_after_health')
   return copy.deepcopy(PROFILE)
  with stack:
   for p in patches:stack.enter_context(p)
   stack.enter_context(patch.object(worker,'current_profile',side_effect=profile))
   with self.assertRaises(ValueError):obj.locked_once()
  self.assertEqual(self.db.rows[0]['state'],'queued');self.assertFalse(any(type(x)is tuple for x in events))
 def test_get_status_is_original_user_and_workspace_scoped(self):
  receipt=self.accept()
  @contextlib.contextmanager
  def tx():yield self.db
  with patch.object(prep,'transaction',tx),patch.object(prep.identity,'scoped',return_value=({'user_id':'other-user'},W)):
   with self.assertRaises(Exception):prep.get_preparation(receipt['id'],types.SimpleNamespace())
  with patch.object(prep,'transaction',tx),patch.object(prep.identity,'scoped',return_value=(U,W)):self.assertEqual(prep.get_preparation(receipt['id'],types.SimpleNamespace())['id'],receipt['id'])



class FaultDuringHealthTests(unittest.TestCase):
 setUp=Cases.setUp;tearDown=Cases.tearDown;accept=Cases.accept;consumer=Cases.consumer
 def check_fault_during_health(self,kind):
  for state in ('queued','preparing','uncertain'):
   with self.subTest(fault=kind,state=state):
    self.db=DB();self.accept();row=self.db.rows[0];row['state']=state
    if state!='queued':row.update(activation_token='original-consumed-token',started_at=prep.now())
    original_token=row['activation_token'];obj,events,live,stack,patches=self.consumer(ready=True);fault={'active':False};calls=[]
    def health(profile):calls.append('health');fault['active']=True;return True
    def clear(device):
     if kind=='foreign_poison'and fault['active']:raise ValueError('foreign_poison')
    obj.ctl.assert_activation_faults_clear=clear
    with stack:
     for patcher in patches:stack.enter_context(patcher)
     stack.enter_context(patch.object(prep,'live',side_effect=health))
     if kind=='maintenance':
      stack.enter_context(patch.object(capacity,'device_unavailable',side_effect=lambda device:fault['active']));stack.enter_context(patch.object(worker,'busy',side_effect=lambda conn,device=0,profile=None:fault['active']))
     result=obj.locked_once()
    self.assertEqual(result,state=='preparing');self.assertEqual(calls,['health']);self.assertEqual(self.db.rows[0]['state'],'queued'if state=='queued'else'uncertain');self.assertEqual(self.db.rows[0]['activation_token'],original_token);self.assertFalse(any(type(x)is tuple for x in events))
 def test_maintenance_appearing_during_live_health_cannot_promote_or_start(self):self.check_fault_during_health('maintenance')
 def test_foreign_poison_appearing_during_live_health_cannot_promote_or_start(self):self.check_fault_during_health('foreign_poison')

if __name__=='__main__':unittest.main()
