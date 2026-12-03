"""Pure signed-registry/SQL-boundary fixtures; no DB, model or GPU access."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import pytest
from . import native_private as private,db,jobs,native_training
from ml.native import registry as registry_module,client
from ml.native.profiles import NativeError

@pytest.fixture
def factory(monkeypatch):
 def create(profile_id='qwen35-9b-lora'):
  workspace='alpha';owner='owner_a';expiry=(db.now()+timedelta(days=1)).isoformat()
  common={'workspace_namespace':workspace,'owner_id':owner,'profile_id':profile_id,'dataset_id':'native-dataset-fixture','dataset_digest':'a'*64}
  dataset={**common,'id':common['dataset_id'],'action_id':'dataset_action','retain_until':expiry,'state':'ready'}
  training={}
  for ident,total,parent,action in [('full',4,None,'full_action'),('half',2,None,'half_action'),('resumed',4,'half','resume_action')]:
   training[ident]={**common,'id':ident,'action_id':action,'state':'completed','total_steps':total,'resume_run_id':parent,
    'adapter_sha256':'b'*64,'checkpoint_digest':'c'*64,'tensor_sha256':'d'*64,'retain_until':expiry}
  evaluation={'independently_recomputed':True,'before':{'loss':2},'after':{'loss':1.9}}
  training['resumed']['evaluation']=evaluation
  receipt={'actual_inference':True,'adapter_sha256':'b'*64,'result_digest':'e'*64,'runtime_image_digest':'sha256:'+'f'*64,'executor_digest':'0'*64}
  release={**common,'id':'native-release-fixture','run_id':'resumed','action_id':'resume_action','adapter_sha256':'b'*64,'checkpoint_digest':'c'*64,
   'retain_until':expiry,'resume_qualification':{'passed':True,'run_id':'resumed','reference_run_id':'full'},'evaluation_action_id':'eval_action','evaluation':evaluation,
   'registration_action_id':'register_action','deployment_action_id':'deploy_action','deployment_receipt':receipt,'state':'ready','serve_enabled':True,'retired':False,'created_at':db.now().isoformat()}
  records={'dataset_action':deepcopy(dataset),'full_action':deepcopy(training['full']),'half_action':deepcopy(training['half']),
   'resume_action':deepcopy(training['resumed']),'eval_action':deepcopy(training['resumed']),'register_action':deepcopy(release),'deploy_action':deepcopy(release)}
  state=SimpleNamespace(dataset=dataset,runs=training,release=release,records=records,pending=False,owner=owner,stage=deepcopy(receipt))
  class Registry:
   def dataset(self,ws,ident):assert ws==workspace and ident==dataset['id'];return deepcopy(dataset)
   def run(self,ws,ident):assert ws==workspace;return deepcopy(training[ident])
   def release(self,ws,ident):
    if ws!=workspace or ident!=release['id']:raise NativeError('REGISTRY_NOT_FOUND')
    return deepcopy(release)
   def status(self,ws):return {'releases':[deepcopy(release)]if ws==workspace else[]}
  registry=Registry()
  class Connection:
   def execute(self,sql,args):
    if sql.startswith('SELECT 1 FROM admin_actions'):return SimpleNamespace(fetchone=lambda:{'pending':1}if state.pending else None)
    if sql.startswith('SELECT workspace_id,owner_id'):return SimpleNamespace(fetchone=lambda:{'workspace_id':workspace,'owner_id':state.owner})
    raise AssertionError('Unexpected SQL in pure private guard fixture')
  conn=Connection()
  monkeypatch.setattr(registry_module,'configured',lambda:registry);monkeypatch.setattr(client,'stage',lambda _ident:deepcopy(state.stage));monkeypatch.setattr(client,'enabled',lambda:True)
  def source(_conn,ws,action,kinds=None):
   if ws!=workspace or action not in records:raise NativeError('NATIVE_SOURCE_ACTION_INCOMPLETE')
   return deepcopy(records[action])
  monkeypatch.setattr(native_training,'completed_source',source)
  monkeypatch.setattr(native_training,'dataset_authority',lambda *_args:deepcopy(dataset))
  cap=private.capabilities(30,workspace)[0];q={**deepcopy(cap),'workspace_id':workspace,'capability_id':cap['id'],'parameters':{key:spec['default']for key,spec in cap['parameters'].items()}}
  state.conn=conn;state.cap=cap;state.quote=q;state.registry=registry;return state
 return create

@pytest.mark.parametrize('profile_id',list(private.CAPABILITIES.values()))
def test_each_profile_exposes_one_explicit_owned_capability_with_complete_frozen_sources(factory,profile_id):
 state=factory(profile_id);assert private.assert_current(state.conn,state.quote)['id']==state.release['id']
 assert state.cap['auto_eligible']is False and state.cap['qualified']is False and state.cap['supports_reference_images']is False
 assert state.quote['native_private_pins']['training_action_ids']==['full_action','half_action','resume_action']
 assert private.capabilities(30,'beta')==[]

@pytest.mark.parametrize('action',['dataset_action','full_action','half_action','resume_action','eval_action','register_action','deploy_action'])
def test_file_registry_readiness_without_exact_completed_sql_source_is_not_serving_approval(factory,action):
 state=factory();del state.records[action]
 assert private.withdrawn(state.conn,state.quote)is True
 with pytest.raises(NativeError):private.assert_current(state.conn,state.quote)

@pytest.mark.parametrize('change',['owner','pending_withdrawal','runtime','executor','adapter','dataset','checkpoint','deployment_receipt','evaluation','namespace'])
def test_private_admission_and_publication_fail_closed_on_source_or_component_change(factory,change):
 state=factory()
 if change=='owner':state.owner='other_owner'
 elif change=='pending_withdrawal':state.pending=True
 elif change in{'runtime','executor'}:state.stage['runtime_image_digest'if change=='runtime'else'executor_digest']='sha256:'+'1'*64 if change=='runtime'else'1'*64
 elif change=='adapter':state.release['adapter_sha256']='1'*64
 elif change=='dataset':state.dataset['dataset_digest']='1'*64
 elif change=='checkpoint':state.release['checkpoint_digest']='1'*64
 elif change=='deployment_receipt':state.records['deploy_action']['serve_enabled']=False
 elif change=='evaluation':state.records['eval_action']['evaluation']={'independently_recomputed':False}
 else:state.quote['workspace_namespace']='beta'
 assert private.withdrawn(state.conn,state.quote)is True

def test_foreign_namespace_or_frozen_pin_substitution_cannot_borrow_an_owned_release(factory):
 state=factory()
 for patch in [{'workspace_id':'beta'},{'native_private_pins':{**state.quote['native_private_pins'],'owner_id':'other'}},{'release_id':'foreign-release'}]:
  with pytest.raises(private.ERRORS):private.assert_current(state.conn,{**state.quote,**patch})

@pytest.mark.parametrize('extra',[{'asset_ids':['file']},{'reference_asset_id':'image'},{'master_asset_id':'audio'},{'lyrics':''},{'style':''},{'performer_consent':{}}])
def test_private_models_accept_plain_prompt_and_declared_preset_only(factory,extra):
 state=factory();body={'input':{'prompt':'Name the original marker.','asset_ids':[],**extra},'parameters':state.quote['parameters']}
 with pytest.raises(NativeError):private.validate_quote(state.conn,'alpha',body,state.cap)

def test_exact_parameters_no_partial_stream_and_result_usage_are_checked(factory):
 state=factory();body={'input':{'prompt':'Name the original marker.'},'parameters':{'max_output_tokens':12}}
 assert private.validate_quote(state.conn,'alpha',body,state.cap)==state.cap
 for bad in [True,13,'12']:
  with pytest.raises(NativeError):private.validate_quote(state.conn,'alpha',{**body,'parameters':{'max_output_tokens':bad}},state.cap)
 result={'text':'original controlled answer','usage':{'input_tokens':4,'output_tokens':12,'total_tokens':16},'provenance':private._provenance(state.quote)}
 assert private.validate_result(state.conn,state.quote,result)
 with pytest.raises(NativeError):private.validate_result(state.conn,state.quote,{**result,'usage':{'input_tokens':4,'output_tokens':13,'total_tokens':17}})
 for status in ['processing','validating','partial','failed','cancelled']:assert jobs.text_events_allowed({'payload':state.quote,'state':status})is False
 assert jobs.text_events_allowed({'payload':state.quote,'state':'completed'})is True

def test_publication_digest_preserves_native_result_while_permitting_safety_receipt_attachment(factory):
 state=factory();result={'text':'original response','provenance':private._provenance(state.quote)};fingerprint=private.result_digest(result)
 result['provenance']['safety']={'status':'allow'};assert private.result_digest(result)==fingerprint
 result['text']='changed after scanner';assert private.result_digest(result)!=fingerprint

def test_private_visibility_gate_preserves_required_safety_case_for_operator_recovery(factory):
 state=factory();quote={**state.quote,'price_version':'fixture-v1'}
 error={'code':'safety_review_required','message':'Held for a decision.','details':{'case_id':'original-safety-case'}}
 row={'id':'native-held-job','payload':quote,'state':'validating','created_at':db.now(),'event_cursor':1,'result':{'text':'must remain hidden'},'output_text':'must remain hidden','error':error}
 public=jobs.public_job(row)
 assert public['result']is None and public['output_text']==''
 assert public['error']==error

def test_private_output_copy_checks_original_training_namespace_and_expiry(factory):
 state=factory();manifest={**private._provenance(state.quote),'capability_id':state.cap['id'],'mode':'text','workspace_id':'beta'}
 private.assert_asset_current(state.conn,{'metadata':{'manifest':manifest}})
 state.pending=True
 with pytest.raises(private.ERRORS):private.assert_asset_current(state.conn,{'metadata':{'manifest':manifest}})

def test_cancelled_optimizer_boundary_ancestor_requires_authenticated_checkpoint_and_completed_sql(factory,monkeypatch):
 state=factory();state.runs['half']['state']='cancelled';state.records['half_action']['state']='cancelled'
 monkeypatch.setattr(state.registry,'checkpoint_bundle',lambda *_:{'manifest.json':'e30=','state.safetensors':'YQ=='},raising=False)
 assert private.assert_current(state.conn,state.quote)['id']==state.release['id']
 del state.records['half_action']
 with pytest.raises(NativeError):private.assert_current(state.conn,state.quote)

@pytest.mark.parametrize('change',['missing_checkpoint','failed_ancestor','cancelled_final','short_final'])
def test_cancelled_checkpoint_exception_never_weakens_final_run_qualification(factory,monkeypatch,change):
 state=factory();state.runs['half']['state']='cancelled'
 checkpoint={'manifest.json':'e30=','state.safetensors':'YQ=='}
 if change=='missing_checkpoint':checkpoint.pop('state.safetensors')
 elif change=='failed_ancestor':state.runs['half']['state']='failed'
 elif change=='cancelled_final':state.runs['full']['state']='cancelled'
 else:state.runs['resumed']['total_steps']=2
 monkeypatch.setattr(state.registry,'checkpoint_bundle',lambda *_:checkpoint,raising=False)
 with pytest.raises(NativeError):private.assert_current(state.conn,state.quote)

@pytest.mark.parametrize(('profile_id','mime'),[('flux2-klein4b-lora','image/png'),('ace15-turbo-lora','audio/wav')])
def test_media_publication_requires_one_source_bounded_asset_and_can_be_read_through_original_pins(factory,profile_id,mime):
 state=factory(profile_id);manifest={**private._provenance(state.quote),'mime_type':mime,'expires_at':state.quote['native_private_pins']['retain_until']}
 assert private.validate_result(state.conn,state.quote,{'assets':[manifest]})
 private.assert_asset_current(state.conn,{'metadata':{'manifest':manifest}})
 with pytest.raises(NativeError):private.validate_result(state.conn,state.quote,{'assets':[]})
 later={**manifest,'expires_at':(private.source_expiry(state.quote)+timedelta(seconds=1)).isoformat()}
 with pytest.raises(NativeError):private.validate_result(state.conn,state.quote,{'assets':[later]})
