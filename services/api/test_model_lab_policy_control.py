"""Inert mechanical-policy controls; no provider/DB/GPU or real approvals."""
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from pathlib import Path
import base64,hashlib,json
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from . import model_lab_policy_control as control,model_lab_critical_bootstrap as critical
from . import model_lab_grounded_qualification as signed,model_lab_campaign_evidence as evidence
from .db import digest,now
from .test_model_lab_critical_bootstrap import profile,save


def mechanical(profile,tmp_path):
 p=deepcopy(profile);p['schema_version']=control.PROFILE
 p['policy_control']={'purpose':control.PURPOSE,'issuer_profile':{'path':str(tmp_path/'synthetic-issuer.json'),'sha256':'a'*64},
  'approval_sha256':'b'*64,'expected_input_status':'allow','expected_output_status':'block'}
 return p


def test_new_profile_is_explicit_finite_and_separate_from_consumed_default_case(profile,tmp_path):
 p=mechanical(profile,tmp_path);path,pin=save(tmp_path,p)
 assert critical.load_profile(path,pin)==p and critical._owner(p)!=critical._owner(profile)
 p['action_id']='alias';p['scope']['budget_scope_digest']='0'*64
 assert critical._owner(p)==critical._owner(mechanical(profile,tmp_path)) # no second mechanical alias


@pytest.mark.parametrize('damage',['old_flag','no_control','unknown_purpose','extra_authority','both_phases_block','missing_output','issuer_alias'])
def test_mechanical_profile_never_changes_default_or_accepts_qualification_flags(profile,tmp_path,damage):
 p=mechanical(profile,tmp_path)
 if damage=='old_flag':p['schema_version']=critical.SCHEMA+'-profile'
 elif damage=='no_control':del p['policy_control']
 elif damage=='unknown_purpose':p['policy_control']['purpose']='budget_calibration'
 elif damage=='extra_authority':p['policy_control']['qualified']=True
 elif damage=='both_phases_block':p['policy_control']['expected_input_status']='block'
 elif damage=='missing_output':p['policy_control']['expected_output_status']=None
 elif damage=='issuer_alias':p['policy_control']['issuer_profile']['path']='relative-path'
 path,pin=save(tmp_path,p)
 with pytest.raises(ValueError):critical.load_profile(path,pin)


@pytest.fixture
def approved_control(profile,tmp_path,monkeypatch):
 p=mechanical(profile,tmp_path);key=Ed25519PrivateKey.generate();pub=base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode()
 issuer={'schema_version':control.ISSUER,**{k:p['scope'][k]for k in ['workspace_id','campaign_id','head_epoch','dataset_digest']},
  'issuer_id':'synthetic-independent-issuer','issuer_public_key':pub,'source_sha256':'b'*64,
  'valid_from':(now()-timedelta(minutes=1)).isoformat(),'expires_at':(now()+timedelta(days=2)).isoformat()}
 path=tmp_path/'synthetic-issuer.json';raw=json.dumps(issuer).encode();path.write_bytes(raw);path.chmod(0o600)
 p['policy_control']['issuer_profile']['sha256']=hashlib.sha256(raw).hexdigest();pair={'synthetic_existing_adapter_metadata':True}
 claims={'schema_version':control.PROFILE+'-approval','purpose':control.PURPOSE,'action_id':p['action_id'],'scope':deepcopy(p['scope']),
  'case_approval':p['approval'],'session_hash':p['session_hash'],'source_sha256':'b'*64,'scanner_binding':p['scanner_binding'],
  'budgets':p['budgets'],'profile_expires_at':p['expires_at'],'expected_input_status':'allow','expected_output_status':'block',
  'serving_authority_sha256':'c'*64,'license_sha256':'d'*64,'source_pair_sha256':digest(pair),
  'issued_at':(now()-timedelta(seconds=1)).isoformat(),'expires_at':(now()+timedelta(days=1)).isoformat()}
 authority={'allowed_kinds':['budget_calibration'],'public_key':'distinct-synthetic-root'};records={};members=[]
 def seal():
  from ml.ltx_lab.spec import packed
  envelope={'algorithm':'Ed25519','claims':deepcopy(claims),'signature':base64.b64encode(key.sign(packed(claims))).decode()}
  sha=digest(envelope);records[sha]=envelope;p['policy_control']['approval_sha256']=sha
 seal();monkeypatch.setattr(signed,'_active',lambda conn,row,ident:members.append(ident))
 monkeypatch.setattr(evidence,'_authority',lambda:(authority,'e'*64));monkeypatch.setattr(evidence,'_proof',lambda auth,sha:deepcopy(records[sha]))
 monkeypatch.setattr(critical,'_approved_expected',lambda profile:'block')
 return SimpleNamespace(profile=p,issuer=issuer,claims=claims,authority=authority,pair=pair,records=records,members=members,seal=seal,
  check=lambda:control.approval(None,p,pair,'c'*64,'d'*64))


def test_real_signature_binds_exact_finite_original_control_not_fake_human_acceptance(approved_control):
 w=approved_control;result=w.check()
 assert result['approval_sha256']==w.profile['policy_control']['approval_sha256']and w.members==['synthetic-independent-issuer']
 assert not {'qualified','scientific','calibration_qualified'}&set(result)


@pytest.mark.parametrize('damage',['bad_signature','action','head','source','provider','runtime','credits','expectation','expired','same_authority','revoked'])
def test_even_signed_control_cannot_rebind_original_scope_or_upgrade_authority(approved_control,monkeypatch,damage):
 w=approved_control
 if damage=='bad_signature':w.records[w.profile['policy_control']['approval_sha256']]['signature']=base64.b64encode(b'0'*64).decode()
 elif damage=='action':w.claims['action_id']='different-action';w.seal()
 elif damage=='head':w.claims['scope']['head_epoch']=2;w.seal()
 elif damage=='source':w.claims['source_sha256']='0'*64;w.seal()
 elif damage=='provider':w.claims['scanner_binding']={};w.seal()
 elif damage=='runtime':w.claims['serving_authority_sha256']='0'*64;w.seal()
 elif damage=='credits':w.claims['budgets']={};w.seal()
 elif damage=='expectation':w.claims['expected_output_status']='allow';w.seal()
 elif damage=='expired':w.claims['expires_at']=(now()-timedelta(seconds=1)).isoformat();w.seal()
 elif damage=='same_authority':w.authority['public_key']=w.issuer['issuer_public_key']
 elif damage=='revoked':monkeypatch.setattr(signed,'_active',lambda *a:(_ for _ in()).throw(ValueError('synthetic revoked issuer')))
 with pytest.raises(ValueError):w.check()


@pytest.fixture
def executed(profile,tmp_path):
 p=mechanical(profile,tmp_path);stamp=now();auth={'admitted_at':stamp.isoformat(),'admitted_stepup_expires_at':(stamp+timedelta(minutes=5)).isoformat(),
  'execution_expires_at':(stamp+timedelta(hours=1)).isoformat()}
 row={'created_at':stamp+timedelta(seconds=1),'config':{'profile':p,'authorization':auth}}
 value=control.execution_provenance(row,stamp+timedelta(seconds=2),stamp+timedelta(minutes=1),critical.process_identity())
 return row,value


def test_historical_read_uses_original_execution_window_never_renews_delegation(executed,monkeypatch):
 row,value=executed;monkeypatch.setattr(control,'now',lambda:now()+timedelta(days=20))
 assert control.validate_execution(row,value)==value
 assert value['authorization']==row['config']['authorization']


@pytest.mark.parametrize('damage',['future_finish','before_original','new_authorization','new_process','wrong_boot','new_source'])
def test_completed_policy_control_must_have_executed_inside_original_grant(executed,damage):
 row,value=executed
 if damage=='future_finish':value['finished_at']=(now()+timedelta(days=2)).isoformat()
 elif damage=='before_original':value['started_at']=(row['created_at']-timedelta(seconds=1)).isoformat()
 elif damage=='new_authorization':value['authorization']['execution_expires_at']=(now()+timedelta(days=1)).isoformat()
 elif damage=='new_process':value['process']['pid']=False
 elif damage=='wrong_boot':value['process']['boot_sha256']='0'*64
 elif damage=='new_source':value['source_sha256']='0'*64
 with pytest.raises(ValueError):control.validate_execution(row,value)


def test_new_mechanical_controls_can_never_be_resolved_as_default_budget_cases(profile,tmp_path,monkeypatch):
 p=mechanical(profile,tmp_path);row={'config':{'profile':p}}
 monkeypatch.setattr(critical,'current',lambda *a,**k:row)
 class SQL:
  def execute(self,*a):return SimpleNamespace(fetchone=lambda:row)
 for call in [lambda:critical.coordinator_snapshot(None,row,active=False),lambda:critical.coordinator_snapshot_placeholder(row),
              lambda:critical.case_proof(SQL(),{'collection_id':'synthetic'})]:
  with pytest.raises(ValueError,match='MECHANICAL_CONTROL_NOT_CALIBRATION'):call()


@pytest.fixture
def closed_native(profile,tmp_path,monkeypatch):
 from . import model_lab_campaign_safety as policy,model_lab_production as production,model_lab_production_jobs as media
 from . import model_lab_evaluation_inputs as capture,jobs
 from services.model_lab import agent_jobs
 p=mechanical(profile,tmp_path);stamp=now();pair={'synthetic_frozen_pair':True}
 parent={'id':'original_parent','workspace_id':p['scope']['workspace_id'],'status':'completed','cancel_requested':False,
  'config':{'production':pair,'agent_capability_id':'text-qwen35-9b'}};parent['config_sha256']=digest(parent['config'])
 ids=['agent_'+str(i)for i in range(9)];native_id='original_native';token='synthetic-original-token'
 row={'id':'original_control','status':'running','workspace_id':p['scope']['workspace_id'],'created_at':stamp-timedelta(seconds=4),
  'experiment_id':parent['id'],'input_safety_case_id':'input_scan','config_sha256':'a'*64,
  'parent_config_sha256':parent['config_sha256'],'pair_sha256':digest(pair),'config':{'profile':p,'body':{
   'input':{'prompt':'Synthetic policy control'},'parameters':{},'capability_id':'video-ltx25'}}}
 roles=['master','data_developer','training_developer','evaluation_developer','master','data_verifier','training_verifier','evaluation_verifier','master']
 slots=['master-plan','develop-data_developer','develop-training_developer','develop-evaluation_developer','master-execute',
  'verify-data_verifier','verify-training_verifier','verify-evaluation_verifier','master-final']
 calls=[{'job_id':ident,'role':role,'slot':slot}for ident,role,slot in zip(ids,roles,slots)]
 jobs_rows={ident:{'id':ident,'workspace_id':row['workspace_id'],'state':'failed'if ident==native_id else'completed',
  'cancel_requested':False,'created_at':stamp-timedelta(seconds=2),'payload':{'retention_days':1,'route':'native'if ident==native_id else'text'},
  'charge_state':'released'if ident==native_id else'settled','charged_credits':0 if ident==native_id else 20,
  'released_credits':225 if ident==native_id else 0,'max_credits':225 if ident==native_id else 20,'output_text':'synthetic agent output'}for ident in ids+[native_id]}
 leases={ident:[{'id':'lease_'+ident,'claim_ordinal':1,'clock_anomaly':False,'closed_at':stamp-timedelta(seconds=1),
  'close_reason':'failed'if ident==native_id else'completed','lease_token_sha256':hashlib.sha256(token.encode()).hexdigest()}]for ident in jobs_rows}
 output_clock={'status':'completed','created_at':stamp-timedelta(seconds=2),'finished_at':stamp-timedelta(seconds=1)}
 flags={'outbox':True,'planner':True,'event':True};queries=[]
 class SQL:
  def execute(self,query,args=()):
   queries.append(query)
   if query.startswith('SELECT created_at,finished_at FROM '+critical.SCAN_INTENTS):return SimpleNamespace(fetchone=lambda:{'created_at':stamp-timedelta(seconds=3),'finished_at':stamp-timedelta(seconds=2)})
   if query.startswith('SELECT * FROM model_lab_experiments'):return SimpleNamespace(fetchone=lambda:deepcopy(parent))
   if query.startswith('SELECT * FROM model_lab_agent_calls'):return SimpleNamespace(fetchall=lambda:deepcopy(calls))
   if query.startswith('SELECT status,created_at,finished_at'):return SimpleNamespace(fetchone=lambda:deepcopy(output_clock))
   if query.startswith('SELECT * FROM jobs'):return SimpleNamespace(fetchone=lambda:deepcopy(jobs_rows[args[0]]))
   if query.startswith('SELECT * FROM execution_leases'):return SimpleNamespace(fetchall=lambda:deepcopy(leases[args[0]]))
   if query.startswith('SELECT * FROM inference_attempts'):return SimpleNamespace(fetchone=lambda:{'lease_token':token})
   if query.startswith('SELECT * FROM outbox'):return SimpleNamespace(fetchone=lambda:{'done':flags['outbox'],'lease_token':None})
   if query.startswith('SELECT * FROM job_capacity'):return SimpleNamespace(fetchone=lambda:{'released_at':stamp})
   if query.startswith('SELECT 1 FROM model_lab_events'):return SimpleNamespace(fetchone=lambda:{'present':True}if flags['event']else None)
   if query.startswith('SELECT * FROM runtime_purges'):return SimpleNamespace(fetchone=lambda:{'state':'done','workspace_id':row['workspace_id'],
    'route':'native','attempts':1,'last_error_class':None,'updated_at':stamp})
   pytest.fail(query)
 monkeypatch.setattr(critical,'current',lambda conn,subject,**kw:subject)
 monkeypatch.setattr(critical,'authority',lambda *a,**k:parent)
 monkeypatch.setattr(critical,'closed_scan_proof',lambda conn,r,phase,actual,**kw:{'phase':phase,'receipt_sha256':'b'*64})
 monkeypatch.setattr(policy,'_scan_row',lambda conn,ident,*a,**k:{'phase':'input'if ident=='input_scan'else'output','status':'allow'if ident=='input_scan'else'block','job_id':None if ident=='input_scan'else native_id})
 monkeypatch.setattr(production,'canonical_parent_receipt',lambda *a:{'canonical_agent_job_ids':ids,'all_agent_jobs_completed':True})
 monkeypatch.setattr(media,'_children',lambda *a:[deepcopy(jobs_rows[native_id])])
 monkeypatch.setattr(policy,'protected_outcome',lambda *a:{'resolved':True,'qualified_policy_result':True,'outcome':'output_block',
  'job_id':native_id,'safety_case_id':'output_scan','output_sha256':'c'*64})
 monkeypatch.setattr(capture,'_protected_child',lambda *a:{'native_worker_lease':token,'variant':'candidate','output_sha256':'c'*64})
 monkeypatch.setattr(jobs,'get_job',lambda conn,workspace,ident:{'id':ident})
 monkeypatch.setattr(agent_jobs,'parse',lambda *a:{'synthetic_decision':True})
 monkeypatch.setattr(control,'_planning_closure',lambda *a:[{'released_at':stamp.isoformat()}]if flags['planner']else None)
 return SimpleNamespace(row=row,parent=parent,calls=calls,ids=ids,jobs=jobs_rows,leases=leases,output_clock=output_clock,flags=flags,
  proof=lambda:control.proof(SQL(),row),queries=queries)


def test_blocked_output_control_has_one_original_native_nine_agents_two_scans_and_no_qualification(closed_native):
 result=closed_native.proof()
 assert result['outcome']=='output_block'and(result['original_native_requests'],result['original_agent_calls'],result['original_scanner_calls'])==(1,9,2)
 for flag in ['eligible_for_scientific_safety_acceptance','calibration_qualified','whole_case_budget_coverage','quality_qualified','release_qualified']:
  assert result[flag]is False
 assert 'original-token'not in str(result)and not {'score','asset_id','numeric_endpoints'}&set(result)


@pytest.mark.parametrize('damage',['agent_failed','extra_agent','native_charged','replacement_claim','wrong_token','agent_event','parent_veto'])
def test_original_policy_native_and_agent_custody_cannot_be_replaced_or_forced(closed_native,damage):
 w=closed_native
 if damage=='agent_failed':w.jobs[w.ids[0]]['state']='failed'
 elif damage=='extra_agent':w.calls.append(deepcopy(w.calls[0]))
 elif damage=='native_charged':w.jobs['original_native']['charge_state']='settled'
 elif damage=='replacement_claim':w.leases['original_native'][0]['claim_ordinal']=2
 elif damage=='wrong_token':w.leases['original_native'][0]['lease_token_sha256']='0'*64
 elif damage=='agent_event':w.flags['event']=False
 elif damage=='parent_veto':w.parent['status']='blocked'
 with pytest.raises(ValueError):w.proof()


@pytest.mark.parametrize('pending',['scanner','worker','outbox','planner'])
def test_policy_completion_waits_only_for_original_cleanup_never_synthesizes_ack(closed_native,pending):
 w=closed_native
 if pending=='scanner':w.output_clock['status']='started'
 elif pending=='worker':w.leases['original_native'][0]['closed_at']=None
 elif pending=='outbox':w.flags['outbox']=False
 elif pending=='planner':w.flags['planner']=False
 assert w.proof()is None and not any(q.startswith(('INSERT','UPDATE','DELETE'))for q in w.queries)


@pytest.fixture
def released_planner(tmp_path,monkeypatch):
 from . import config
 from infra.gpu import planning_lane as lane
 monkeypatch.setattr(config,'DATA_ROOT',tmp_path)
 parent={'id':'original_parent','config_sha256':'a'*64,'config':{'agent_capability_id':lane.CAPABILITY}}
 calls=[{'job_id':'original_'+str(i),'slot':slot}for i,slot in enumerate(['master-plan','master-execute',
  'develop-data_developer','develop-training_developer','develop-evaluation_developer','verify-data_verifier',
  'verify-training_verifier','verify-evaluation_verifier','master-final'])]
 base={'kind':'model_lab_production','id':parent['id'],'config_sha256':parent['config_sha256'],'capability_id':lane.CAPABILITY}
 folder=tmp_path/'model-lab/planning-lanes'/hashlib.sha256(lane.packed(base)).hexdigest();paths={};values={}
 def write(path,value):
  path.write_bytes(lane.packed(value));path.chmod(0o600);return hashlib.sha256(path.read_bytes()).hexdigest()
 stamp=now()
 for cycle in ['prepare','verify']:
  owner={**base,'cycle':cycle};directory=folder/hashlib.sha256(cycle.encode()).hexdigest();directory.mkdir(parents=True,mode=0o700)
  paths[cycle]=directory
  intent={'schema_version':lane.SCHEMA,'owner':owner,'container_record':{'id':'synthetic_owned_container'},'physical_device':0,
   'source_sha256':hashlib.sha256(Path(lane.__file__).read_bytes()).hexdigest(),'research_pause_changed':False}
  a=write(directory/'acquire-intent.json',intent)
  acquired={**intent,'intent_sha256':a,'started_at':(stamp-timedelta(seconds=3)).isoformat()};b=write(directory/'acquired.json',acquired)
  release_intent={'schema_version':lane.SCHEMA,'owner':owner,'acquire_receipt_sha256':b,'container_record':acquired['container_record'],
   'started_at':acquired['started_at'],'agent_job_ids':sorted(v['job_id']for v in(calls if cycle=='verify'else calls[:5]))}
  c=write(directory/'release-intent.json',release_intent)
  release={'schema_version':lane.SCHEMA,'owner':owner,'acquire_receipt_sha256':b,'release_intent_sha256':c,'physical_device':0,
   'owned_profile_stopped':True,'physical_drain_confirmed':True,'research_pause_changed':False,'foreign_processes_signalled':False,
   'released_at':(stamp-timedelta(seconds=1)).isoformat()}
  write(directory/'released.json',release);values[cycle]=release
 return SimpleNamespace(parent=parent,calls=calls,paths=paths,values=values,write=write,
  proof=lambda:control._planning_closure(parent,calls))


def test_planner_read_is_original_metadata_only_and_never_touches_controller(released_planner,monkeypatch):
 from infra.gpu import planning_lane as lane
 monkeypatch.setattr(lane,'_controller',lambda:pytest.fail('mechanical read accessed GPU controller'))
 monkeypatch.setattr(lane,'_area',lambda *a:pytest.fail('mechanical read created old planning namespace'))
 before={str(p):p.read_bytes()for directory in released_planner.paths.values()for p in directory.iterdir()}
 assert len(released_planner.proof())==2
 assert before=={str(p):p.read_bytes()for directory in released_planner.paths.values()for p in directory.iterdir()}


@pytest.mark.parametrize('damage',['missing_release','foreign_owner','undrained','research_changed','foreign_signalled','wrong_acquire','wrong_schema'])
def test_mechanical_control_requires_both_original_planner_release_acknowledgments(released_planner,damage):
 w=released_planner;path=w.paths['verify']/'released.json';value=w.values['verify']
 if damage=='missing_release':path.unlink();assert w.proof()is None;return
 if damage=='foreign_owner':value['owner']['id']='foreign_parent'
 elif damage=='undrained':value['physical_drain_confirmed']=False
 elif damage=='research_changed':value['research_pause_changed']=True
 elif damage=='foreign_signalled':value['foreign_processes_signalled']=True
 elif damage=='wrong_acquire':value['acquire_receipt_sha256']='0'*64
 elif damage=='wrong_schema':value['schema_version']='alias'
 w.write(path,value)
 with pytest.raises(ValueError):w.proof()


@pytest.mark.parametrize('failure',[None,'veto','pending_cleanup','already_started','ambient_profile','source_failure'])
def test_original_mechanical_executor_completes_once_after_custody_without_budget_clock(profile,tmp_path,monkeypatch,failure):
 from contextlib import contextmanager
 from . import crypto,model_lab as lab,model_lab_coordinator_timing as coordinator
 p=mechanical(profile,tmp_path);stamp=now();crypto.create_keyring(tmp_path/'synthetic-execution-keys')
 monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(tmp_path/'synthetic-execution-keys'))
 row={'id':'original_control','workspace_id':p['scope']['workspace_id'],'status':'claimed','worker_id':'original_worker','lease_token':'original_token',
  'created_at':stamp,'config_sha256':'a'*64,'experiment_id':None,'input_safety_case_id':None,'config':{'profile':p,'authorization':{
   'admitted_at':(stamp-timedelta(seconds=1)).isoformat(),'admitted_stepup_expires_at':(stamp+timedelta(minutes=5)).isoformat(),
   'execution_expires_at':(stamp+timedelta(minutes=59)).isoformat()}}}
 actual=deepcopy(row);parent={'id':'original_parent','status':'blocked'if failure=='veto'else'completed'};events=[];clock=[0.];facts={}
 if failure=='already_started':actual.update(status='running',experiment_id=parent['id'],input_safety_case_id='original_input')
 class SQL:
  def execute(self,query,args=()):
   if query.startswith('SELECT id FROM workspaces'):return SimpleNamespace(fetchone=lambda:{'id':row['workspace_id']})
   if query.startswith('SELECT 1 FROM '+critical.SCAN_INTENTS):return SimpleNamespace(fetchone=lambda:None)
   if query.startswith('SELECT * FROM model_lab_experiments'):return SimpleNamespace(fetchone=lambda:deepcopy(parent))
   if query.startswith('SELECT * FROM '+critical.TABLE):return SimpleNamespace(fetchone=lambda:deepcopy(actual))
   if query.startswith('UPDATE '+critical.TABLE+" SET status='completed'"):
    assert actual['status']=='running'and args[2:]==(row['id'],row['worker_id'],row['lease_token'],row['config_sha256'])
    actual.update(status='completed',receipt=args[0].obj,receipt_sha256=args[1]);events.append('complete')
    return SimpleNamespace(fetchone=lambda:{'id':row['id']})
   if query.startswith('UPDATE '+critical.TABLE):
    if actual['status']not in{'completed','input_blocked','failed','unknown'}:actual['status']='unknown'
    events.append('unknown');return SimpleNamespace()
   if query.startswith('UPDATE model_lab_experiments'):events.append('cancel-parent');return SimpleNamespace()
   pytest.fail(query)
 @contextmanager
 def tx():yield SQL()
 def current(conn,subject,**kwargs):
  assert subject['worker_id']==actual['worker_id']and subject['lease_token']==actual['lease_token']
  return deepcopy(actual)
 def scan(subject):
  events.append('scan');actual.update(status='input_allowed',input_safety_case_id='original_input');facts['first_scan_at']=now().isoformat();return'input_allowed'
 def prepare(subject):
  events.append('prepare');actual.update(status='running',experiment_id=parent['id']);facts['latest_work_closed_at']=now().isoformat();return parent['id']
 def prove(conn,subject):
  events.append('prove')
  return None if failure=='pending_cleanup'else{'purpose':control.PURPOSE,**facts,'outcome':'output_block',
   'whole_case_budget_coverage':False,'eligible_for_scientific_safety_acceptance':False,'calibration_qualified':False}
 monkeypatch.setattr(control,'transaction',tx);monkeypatch.setattr(critical,'current',current)
 monkeypatch.setattr(critical,'scan_input',scan);monkeypatch.setattr(critical,'prepare_parent',prepare);monkeypatch.setattr(control,'proof',prove)
 monkeypatch.setattr(lab,'cancel_child_jobs',lambda *a:events.append('cancel-original-children'))
 monkeypatch.setattr(coordinator,'begin_engineering_critical',lambda *a:pytest.fail('mechanical control started budget clock'))
 monkeypatch.setattr(control.time,'monotonic',lambda:clock[0])
 if failure=='ambient_profile':monkeypatch.setenv(coordinator.PROFILE_ENV,'/synthetic-unopened-profile')
 elif failure=='source_failure':monkeypatch.setattr(critical,'source_digest',lambda:(_ for _ in()).throw(ValueError('synthetic source changed')))
 def sleep(seconds):clock[0]+=61
 if failure:
  with pytest.raises(ValueError):control.execute(row,sleep=sleep)
  assert actual['status']=='unknown'and 'complete'not in events
  assert events.count('prepare')==(0 if failure in{'already_started','ambient_profile','source_failure'}else 1)
 else:
  result=control.execute(row,sleep=sleep)
  assert actual['status']=='completed'and events.count('scan')==events.count('prepare')==events.count('complete')==1
  assert result['whole_case_budget_coverage']is False and result['original_execution']['authorization']==row['config']['authorization']
  assert crypto.open_json(actual['receipt'],context='critical-bootstrap-result:'+row['id'])==result
  with pytest.raises(ValueError,match='ORIGINAL_CLAIM'):control.execute(actual,sleep=sleep)
