"""Explicit CPU clock/profile/proof controls; no live provider, DB or media."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace
import pytest

from . import crypto,model_lab_scanner_timing as clock,model_lab_power_registration as power
from .db import digest,now
from .test_model_lab_phase_key_inventory import fixture as key_fixture,Connection as KeyConnection


@pytest.fixture
def profile(monkeypatch):
 binding={'policy_version':'synthetic-policy','scanner_release':'synthetic-release','endpoint_sha256':'f'*64}
 monkeypatch.setattr(clock,'source_digest',lambda:'c'*64);monkeypatch.setattr(clock,'scanner_binding',lambda:deepcopy(binding))
 return {'schema_version':clock.SCHEMA+'-profile','scope':{'workspace_id':'synthetic-workspace','operator_id':'synthetic-operator',
  'campaign_id':'synthetic-campaign','head_epoch':1,'run_id':'synthetic-final-run','run_config_sha256':'a'*64,
  'case_id':'synthetic-case','case_config_sha256':'b'*64,'candidate_digest':'d'*64,'budget_scope_digest':'e'*64},
  'scanner_binding':deepcopy(binding),'source_sha256':'c'*64,'expires_at':(now()+timedelta(hours=1)).isoformat(),
  'max_scans':2,'max_wall_seconds':180}


@pytest.mark.parametrize('field,value,error',[('max_scans',3,'FINITE_CAP'),('max_scans',True,'FINITE_CAP'),
 ('max_wall_seconds',float('nan'),'FINITE_CAP'),('max_wall_seconds',601,'FINITE_CAP'),
 ('source_sha256','a'*64,'SOURCE_OR_PROVIDER'),('expires_at','2020-01-01T00:00:00Z','EXPIRY')])
def test_finite_source_pinned_profile(field,value,error,profile):
 profile[field]=value
 with pytest.raises(ValueError,match=error):clock.validate_profile(profile)


def test_profile_expiry_historical_facts_do_not_reauthorize_scans(profile):
 profile['expires_at']='2020-01-01T00:00:00Z'
 assert clock.validate_profile(profile,active=False)==profile
 with pytest.raises(ValueError,match='EXPIRY'):clock.validate_profile(profile)


def test_profile_requires_exact_one_case_and_provider(profile):
 profile['scope']['extra_case_id']='not-authorized'
 with pytest.raises(ValueError,match='SCOPE'):clock.validate_profile(profile)
 profile['scope'].pop('extra_case_id');profile['scanner_binding']['endpoint_sha256']='0'*64
 with pytest.raises(ValueError,match='PROVIDER'):clock.validate_profile(profile)


def test_private_raw_file_hash_permissions_and_revocation(tmp_path,profile,monkeypatch):
 path=tmp_path/'scanner.json';raw=json.dumps(profile).encode();path.write_bytes(raw);path.chmod(0o600)
 pin=hashlib.sha256(raw).hexdigest();assert clock._file(path,pin)==profile
 path.write_bytes(raw+b' ')
 with pytest.raises(ValueError,match='PIN'):clock._file(path,pin)
 path.write_bytes(raw);path.chmod(0o644)
 with pytest.raises(ValueError,match='PRIVATE_PROOF_FILE'):clock._file(path,pin)
 path.chmod(0o600);path.unlink()
 with pytest.raises(FileNotFoundError):clock._file(path,pin)


def manifest():
 return {'asset_id':'synthetic-asset','job_id':'synthetic-job','workspace_id':'workspace','canonical_job_id':'synthetic-job',
  'sha256':'a'*64,'size_bytes':20,'adapter_sha256':'b'*64,'native_receipt_sha256':'c'*64,
  'native_process_drained':True,'prior_profile_restored':True,'expires_at':'2030-01-01T00:00:00Z'}


def test_stable_output_identity_allows_delivery_expiry_refinement_but_not_byte_or_native_change():
 value=manifest();original=clock.manifest_binding(value)
 value['expires_at']='2026-01-01T00:00:00Z';assert clock.manifest_binding(value)==original
 value['sha256']='f'*64;assert clock.manifest_binding(value)!=original
 value=manifest();value['adapter_sha256']='f'*64;assert clock.manifest_binding(value)!=original
 value=manifest();value['native_process_drained']=False;assert clock.manifest_binding(value)!=original


def clock_case(profile,monkeypatch):
 intent={'process':clock.process_identity(),'source_sha256':'c'*64,'start_ns':1_000_000_000,
  'scope':profile['scope'],'run_lease_sha256':digest('lease'),'run_worker_id':'worker','profile_sha256':'a'*64}
 ticket=clock.Ticket('clock',intent,profile,{'lease_token':'lease','worker_id':'worker'},None)
 from contextlib import contextmanager
 class Conn:
  def execute(self,*_):return SimpleNamespace(fetchone=lambda:{'status':'started','intent':intent})
 @contextmanager
 def tx():yield Conn()
 monkeypatch.setattr(clock,'transaction',tx);monkeypatch.setattr(clock.scoped,'_current',lambda *_:(ticket.run,None,None))
 monkeypatch.setattr(clock,'_collection',lambda *a,**k:None)
 monkeypatch.setattr(clock,'_proof',lambda *a,**k:{'qualified_decision':'block','safety_case_id':'synthetic'})
 monkeypatch.setattr(clock.time,'monotonic_ns',lambda:3_000_000_000)
 result=[];monkeypatch.setattr(clock,'_finish_record',lambda ticket,receipt:result.append(receipt))
 from .safety import Decision
 clock.observe_return(ticket,Decision('block','safety_block','synthetic-policy','synthetic-release',True))
 return ticket,result


def test_policy_block_is_not_an_unknown_scan_or_quality_approval(profile,monkeypatch):
 ticket,result=clock_case(profile,monkeypatch)
 actual=clock.finish(ticket)
 assert actual['pipeline_wall_seconds']==2 and actual['proof']['qualified_decision']=='block'
 assert actual['quality_qualified']is False and actual['gpu_seconds']is None
 assert actual['model_generation_included']is False and actual['native_runtime_purge_included']is False


@pytest.mark.parametrize('damage',['process','source','backwards','overcap','cleanup'])
def test_unknown_clock_or_cleanup_never_produces_a_measured_interval(profile,monkeypatch,damage):
 ticket,stored=clock_case(profile,monkeypatch);intent=ticket.intent
 if damage=='process':intent['process']={'pid':-1}
 elif damage=='source':intent['source_sha256']='0'*64
 elif damage=='backwards':monkeypatch.setattr(clock.time,'monotonic_ns',lambda:0)
 elif damage=='overcap':profile['max_wall_seconds']=1
 if damage=='cleanup':
  job={'_scoped_scanner_clock':ticket};assert clock.finish_output(job,cleanup_failed=True)is None
  assert '_scoped_scanner_clock'not in job
 else:assert clock.finish(ticket)is None
 assert stored[-1]['status']=='incomplete'and stored[-1]['pipeline_wall_seconds']is None


@pytest.mark.parametrize('phase',['media','agent','safety','evaluator','comparison_coordinator','case_coordinator'])
def test_scalar_method_and_coverage_flags_never_replace_prospective_phase_producer(phase):
 with pytest.raises(ValueError,match='PROSPECTIVE_PHASE_PRODUCER_REQUIRED:'+phase):power._reject_legacy_phase_wall(phase)


def test_encrypted_receipt_is_bound_to_original_id_and_digest(tmp_path,monkeypatch):
 key=tmp_path/'synthetic-keys';crypto.create_keyring(key);monkeypatch.setenv('TULSHE_CRYPTO_KEYRING_FILE',str(key))
 monkeypatch.setenv('TULSHE_CRYPTO_BACKEND','local')
 body={'status':'completed','pipeline_wall_seconds':1.}
 sealed=crypto.seal_json(body,context='scoped-scanner-wall:original')
 assert crypto.open_json(sealed,context='scoped-scanner-wall:original')==body
 with pytest.raises(crypto.EncryptionError):crypto.open_json(sealed,context='scoped-scanner-wall:replacement')


def test_raw_return_is_once_only_and_cannot_be_a_cached_canonical_decision(profile):
 from .safety import Decision
 ticket=clock.Ticket('synthetic',{},profile,{},None)
 raw=Decision('block','safety_block','synthetic-policy','synthetic-release',True)
 clock.observe_return(ticket,raw);assert ticket.actual_return['qualified']is True
 clock.observe_return(ticket,raw);assert ticket.actual_return is None
 cached=clock.Ticket('synthetic',{},profile,{},None)
 clock.observe_return(cached,Decision('block','safety_block','synthetic-policy','synthetic-release',True,'old-case'))
 assert cached.actual_return is None


@pytest.mark.parametrize('damage',[None,'authority','head','record_hash','request_scope','matrix','seed','heldout','reviews'])
def test_accepted_scope_is_recomputed_from_current_matrix_power_request_and_selection(monkeypatch,damage):
 from . import model_lab_campaigns as flow,model_lab_campaign_evidence as evidence
 content={'scope_digest':'d'*64,'request_sha256':'a'*64}
 record={'head_epoch':1,'content':content,'authority_sha256':'f'*64}
 pin=digest(content);matrix={'content_sha256':'b'*64,'content':{'matrix_digest':'c'*64,'scientific_dependencies':{'power_design':pin}}}
 row={'id':'campaign','workspace_id':'workspace','head_epoch':1}
 scope={'matrix_receipt_sha256':'b'*64}
 run={'config':{'scientific_scope':scope,'matrix_digest':'c'*64,'selection_reference':{'evidence_id':'selection','digest':'e'*64}}}
 selected={'content_sha256':'e'*64,'content':{'training_seed':42,'heldout_used_for_selection':False,'candidate_digest':'a'*64}}
 class Conn:
  def execute(self,sql,args):
   assert "kind='power_design'"in sql and args==('campaign','workspace',pin)
   return SimpleNamespace(fetchone=lambda:record)
 monkeypatch.setattr(flow,'scientific_scope',lambda *a,**k:scope)
 monkeypatch.setattr(flow,'_matrix',lambda *_:matrix)
 monkeypatch.setattr(evidence,'_authority',lambda:({},'f'*64))
 monkeypatch.setattr(evidence,'_ref',lambda *a,**k:selected)
 requested=[]
 monkeypatch.setattr(power,'_bound_request',lambda auth,sha:requested.append(sha)or{'synthetic_request':True})
 monkeypatch.setattr(power,'_scope',lambda _:'d'*64)
 if damage=='authority':record['authority_sha256']='0'*64
 elif damage=='head':record['head_epoch']=2
 elif damage=='record_hash':record['content']['scope_digest']='0'*64
 elif damage=='request_scope':monkeypatch.setattr(power,'_scope',lambda _:'0'*64)
 elif damage=='matrix':matrix['content_sha256']='0'*64
 elif damage=='seed':selected['content']['training_seed']=43
 elif damage=='heldout':selected['content']['heldout_used_for_selection']=True
 elif damage=='reviews':monkeypatch.setattr(flow,'scientific_scope',lambda *a,**k:{'unrelated':True})
 if damage:
  with pytest.raises(ValueError,match='SCANNER_TIMING_'):clock.accepted_budget_scope(Conn(),row,run)
 else:
  result=clock.accepted_budget_scope(Conn(),row,run)
  assert result['scope_digest']=='d'*64 and result['candidate_digest']=='a'*64 and requested==['a'*64]


def test_new_scanner_envelopes_remain_in_encryption_key_reference_inventory(key_fixture):
 from infra import key_lifecycle
 root,filename,ring,database=key_fixture
 profile=crypto.seal_json({'scope':'synthetic'},context='scoped-scanner-profile:synthetic',keyring=ring)
 ring.rotate()
 receipt=crypto.seal_json({'wall':1.},context='scoped-scanner-wall:synthetic',keyring=ring)
 database(KeyConnection({'model_lab_scanner_phase_collections':[profile],
  'model_lab_scanner_phase_intents':[None,receipt]}))
 actual=key_lifecycle.inventory(keyrings=[filename])
 assert actual['key_reference_counts']=={profile['key_id']:1,receipt['key_id']:1}
 assert actual['unknown_key_reference_ids']==[]and actual['invalid_encrypted_headers']==0
