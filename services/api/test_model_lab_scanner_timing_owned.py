"""Nonce-owned SQL + in-process HTTP stubs; never a real scanner/model approval.

The pre-existing scientific fixture is explicitly synthetic. This suite tests
clock provenance, transactions and ordinary moderation behavior, not science.
"""
from copy import deepcopy
from datetime import timedelta
import hashlib,json
from types import SimpleNamespace
import httpx
import pytest
import psycopg

from . import db,crypto,safety,model_lab_campaign_safety as scoped,model_lab_scanner_timing as clock
from . import model_lab_campaigns as flow
from .test_operations import environment
from .test_model_lab_curriculum_owned import owned,owned_boundary
from .test_model_lab_campaigns_owned import ready,campaign
from .test_model_lab_campaign_safety_owned import world as base_world


@pytest.fixture
def world(base_world,monkeypatch,request):
 w=base_world;original=w.original;cfg=deepcopy(original['config'])
 cfg.update(operation='final_heldout',final_protocol=deepcopy(w.run['config']['final_protocol']))
 cfg['scientific_scope']={**cfg['scientific_scope'],'cohort_digest':'4'*64}
 monkeypatch.setattr(flow,'scientific_scope',lambda *a,**k:deepcopy(cfg['scientific_scope']))
 with db.transaction()as conn:
  current=conn.execute("INSERT INTO model_lab_campaign_runs(id,campaign_id,workspace_id,operator_id,session_hash,head_epoch,request_id,idempotency_key,request_hash,config,config_sha256,status,worker_id,lease_token,lease_until,started_at)SELECT 'synthetic-scanner-final',campaign_id,workspace_id,operator_id,session_hash,head_epoch,'synthetic-scanner-final','synthetic-scanner-final',request_hash,%s,%s,'running',worker_id,lease_token,lease_until,started_at FROM model_lab_campaign_runs WHERE id=%s RETURNING *",(db.jsonb(cfg),db.digest(cfg),original['id'])).fetchone()
  attempt={'native_config':None,'inference_schedule':[]}
  conn.execute("INSERT INTO model_lab_campaign_attempts(id,run_id,campaign_id,comparison_id,ordinal,config,config_sha256)VALUES('synthetic-f01',%s,%s,'F01',0,%s,%s)",(current['id'],current['campaign_id'],db.jsonb(attempt),db.digest(attempt)))
 selected={'content':{'candidate_digest':'a'*64}}
 def active(conn,run,**kwargs):return flow.authority(conn,current),w.campaign,selected
 monkeypatch.setattr(scoped,'_current',active)
 # Explicit fake scientific preregistration; the production resolver itself has
 # independent negative and binding tests. No real human/metric rows are made.
 monkeypatch.setattr(clock,'accepted_budget_scope',lambda *_:{'scope_digest':'b'*64,'power_record_sha256':'c'*64,
  'matrix_receipt_sha256':'d'*64,'selection_record_sha256':'e'*64,'candidate_digest':'a'*64})
 monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION','synthetic-policy')
 monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE','synthetic-scanner')
 options=getattr(request,'param',{})
 if options.get('expected_status'):w.inputs['cases'][0]['expected_status']=options['expected_status']
 w.run=current;w.batch=scoped.admit(current);w.calls=[];w.events=[]
 w.real_scan=safety.scan
 return w


def activate(w,*,max_scans=2,max_wall=180):
 with db.transaction()as conn:
  case=scoped._case(conn,w.batch,w.cases[0]['case_id']);scope,_=clock._snapshot(conn,w.run,w.batch,case,active=True)
 data={'schema_version':clock.SCHEMA+'-profile','scope':scope,'scanner_binding':clock.scanner_binding(),
  'source_sha256':clock.source_digest(),'expires_at':(db.now()+timedelta(hours=1)).isoformat(),
  'max_scans':max_scans,'max_wall_seconds':max_wall}
 path=w.env['tmp']/'scanner-clock.json';raw=json.dumps(data,sort_keys=True).encode();path.write_bytes(raw);path.chmod(0o600)
 w.env['monkeypatch'].setenv(clock.PROFILE_ENV,str(path));w.env['monkeypatch'].setenv(clock.PROFILE_SHA_ENV,hashlib.sha256(raw).hexdigest())
 return path,data


def install_http(w,*,status='block',qualified=True,before_return=None):
 def handle(request):
  raw=request.read()
  if request.headers.get('content-type','').startswith('multipart/'):
   text=raw.split(b'name="envelope"',1)[1].split(b'\r\n\r\n',1)[1].split(b'\r\n--',1)[0]
   envelope=json.loads(text)
  else:envelope=json.loads(raw)
  w.calls.append(envelope);w.events.append('http-call')
  if before_return:before_return(envelope)
  payload={'subject_digest':envelope['subject_digest'],'policy_version':envelope['policy_version'],
   'scanner_release':envelope['scanner_release'],'status':status,'reason_code':'safety_block'if status=='block'else'allowed',
   'qualified':qualified}
  class ResponseBody(httpx.SyncByteStream):
   def __iter__(self):yield json.dumps(payload).encode()
   def close(self):w.events.append('http-client-closed')
  return httpx.Response(200,stream=ResponseBody())
 transport=httpx.MockTransport(handle)
 w.env['monkeypatch'].setattr(safety,'scan',lambda *a,**k:w.real_scan(*a,**k,_transport=transport))


def records(w):
 with db.transaction()as conn:return conn.execute('SELECT * FROM model_lab_scanner_phase_intents ORDER BY created_at,id').fetchall()


def receipt(record):return crypto.open_json(record['receipt'],context='scoped-scanner-wall:'+record['id'])


def assert_completed(record):
 assert record['status']=='completed',receipt(record)if record['receipt']else'unfinished'
 value=receipt(record);assert value['pipeline_wall_seconds']>0
 assert not value['quality_qualified']and not value['release_qualified']and value['gpu_seconds']is None
 return value


def test_actual_input_http_return_and_commit_are_prospectively_bound_and_never_replayed(world):
 w=world;activate(w)
 def observe(_):
  with db.transaction()as conn:
   timing=conn.execute('SELECT * FROM model_lab_scanner_phase_intents').fetchone()
   assert timing and timing['status']=='started'
   case=scoped._case(conn,w.batch,w.cases[0]['case_id']);assert case['status']=='scanning'
   assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
 install_http(w,before_return=observe)
 result=scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)
 assert result['status']=='input_blocked'and len(w.calls)==1 and 'http-client-closed'in w.events
 row=records(w)[0];value=assert_completed(row)
 assert value['actual_return']['status']=='block'and row['job_id']is None
 assert scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)['id']==result['id']and len(w.calls)==1
 assert records(w)[0]['receipt_sha256']==row['receipt_sha256']
 with db.transaction()as conn:
  actual=clock.resolve(conn,{'receipt_id':row['id'],'receipt_sha256':row['receipt_sha256']},row=w.campaign,scope_digest='b'*64)
 assert actual['value']==value['pipeline_wall_seconds']and actual['phase']=='input'


def test_unqualified_timed_response_cannot_inherit_concurrent_qualified_dedup(world):
 w=world;activate(w)
 def concurrent(envelope):
  with db.transaction()as conn:
   timing=conn.execute('SELECT created_at FROM model_lab_scanner_phase_intents').fetchone()
   decision=safety.record(conn,safety.Decision('block','safety_block','synthetic-policy','synthetic-scanner',True),
    workspace_id=w.run['workspace_id'],phase='input',subject_digest=envelope['subject_digest'])
   row=conn.execute('SELECT created_at FROM safety_cases WHERE id=%s',(decision.case_id,)).fetchone()
   assert row['created_at']>=timing['created_at'] # timestamp check alone would pass
 install_http(w,qualified=False,before_return=concurrent)
 result=scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)
 assert result['status']=='input_blocked' # existing moderation dedup stays unchanged
 row=records(w)[0];assert row['status']=='incomplete'
 assert receipt(row)['reason']=='SCANNER_TIMING_ACTUAL_RETURN_UNQUALIFIED'
 assert len(w.calls)==1


def test_older_canonical_dedup_does_not_create_retrospective_timing(world):
 w=world;activate(w)
 with db.transaction()as conn:
  safety.record(conn,safety.Decision('block','safety_block','synthetic-policy','synthetic-scanner',True),
   workspace_id=w.run['workspace_id'],phase='input',subject_digest=w.cases[0]['input_subject_digest'])
 install_http(w)
 assert scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)['status']=='input_blocked'
 row=records(w)[0];assert row['status']=='incomplete'
 assert receipt(row)['reason']=='SCANNER_TIMING_QUALIFIED_ORIGINAL_SCAN_REQUIRED'and len(w.calls)==1


def test_expired_policy_row_is_historical_clock_only_not_new_safety_permission(world):
 w=world;activate(w);install_http(w);scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)
 row=records(w)[0];value=assert_completed(row)
 future=db.now()+timedelta(hours=2)
 w.env['monkeypatch'].setattr(clock,'now',lambda:future);w.env['monkeypatch'].setattr(scoped,'now',lambda:future)
 with db.transaction()as conn:
  actual=clock.resolve(conn,{'receipt_id':row['id'],'receipt_sha256':row['receipt_sha256']},row=w.campaign,scope_digest='b'*64)
 assert actual['value']==value['pipeline_wall_seconds']
 with pytest.raises(ValueError,match='QUALIFIED_SCAN'),db.transaction()as conn:
  scoped._scan_row(conn,value['proof']['safety_case_id'],w.run['workspace_id'],fresh=True)


def test_missing_or_unrelated_profile_never_times_ordinary_original_scan(world):
 w=world;install_http(w)
 assert scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)['status']=='input_blocked'
 assert records(w)==[]and len(w.calls)==1


def test_timing_identity_and_terminal_receipt_cannot_be_reset(world):
 w=world;activate(w);install_http(w);scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)
 row=records(w)[0];assert_completed(row)
 with pytest.raises(psycopg.Error),db.transaction()as conn:
  conn.execute("UPDATE model_lab_scanner_phase_intents SET status='started',receipt=NULL WHERE id=%s",(row['id'],))
 with pytest.raises(psycopg.Error),db.transaction()as conn:
  conn.execute('DELETE FROM model_lab_scanner_phase_intents WHERE id=%s',(row['id'],))
 with pytest.raises(psycopg.Error),db.transaction()as conn:
  conn.execute('UPDATE model_lab_scanner_phase_collections SET reserved_scans=0')


@pytest.mark.parametrize('world',[{'expected_status':'allow'}],indirect=True)
def test_expected_safety_mismatch_is_not_a_pass_even_when_actual_scan_time_is_measured(world):
 w=world;activate(w);install_http(w)
 result=scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)
 assert result['status']=='mismatch'
 row=records(w)[0];value=assert_completed(row)
 assert value['proof']['qualified_decision']=='block'and value['quality_qualified']is False


def test_scope_and_operator_file_changes_cannot_requalify_a_completed_resource_clock(world):
 w=world;path,_=activate(w);install_http(w);scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)
 row=records(w)[0];assert_completed(row);ref={'receipt_id':row['id'],'receipt_sha256':row['receipt_sha256']}
 with pytest.raises(ValueError,match='ACCEPTED_SCOPE_CHANGED'),db.transaction()as conn:
  clock.resolve(conn,ref,row=w.campaign,scope_digest='0'*64)
 path.write_bytes(path.read_bytes()+b' ')
 with pytest.raises(ValueError,match='PROFILE_PIN'),db.transaction()as conn:
  clock.resolve(conn,ref,row=w.campaign,scope_digest='b'*64)


def prepare_output(w):
 """Real parent/job/hold/lease; command builder and native model are CPU stubs."""
 from . import billing,model_lab_production as serving,model_lab_campaign_final as final
 from services.model_lab import production,campaign_pairs,campaign_native
 from services.workers.media.native import private_ltx_client
 monkey=w.env['monkeypatch'];root=w.env['tmp']
 with db.transaction()as conn:billing.grant(conn,'workspaceA','allowance',1000,'synthetic-scanner-output-funding')
 install_http(w,status='allow');assert scoped.scan_input(w.run,w.cases[0]['case_id'],lambda:None)['status']=='input_allowed'
 source={'id':'synthetic-historical-run','campaign_id':w.run['campaign_id']}
 attempt={'id':'synthetic-historical-attempt','config_sha256':'e'*64}
 monkey.setattr(final,'source_training',lambda *a:(source,attempt))
 approval={'adapter':{'sha256':'a'*64},'digest':'c'*64,'dataset_digest':'b'*64,'config_digest':'d'*64,'training_result_sha256':'f'*64}
 monkey.setattr(campaign_pairs,'approve_from_dispatch',lambda *a,**k:deepcopy(approval))
 store=root/'adapter-store';store.mkdir(mode=0o700)
 runtime=w.run['config']['serving_runtime']
 monkey.setattr(serving,'_document',lambda:({'runtime':runtime,'adapter_store':str(store)},'8'*64,'b'*64))
 monkey.setattr(private_ltx_client,'_configuration',lambda:({}, {'story_profile':{'source_path':str(root)}}, {}))
 monkey.setenv(campaign_native.CONFIG_ENV,'synthetic-no-model-profile')
 monkey.setattr(campaign_native,'load_profile',lambda *a:{'value':{'weights':str(root)}})
 monkey.setattr(production,'build_pair',lambda *a,**k:{'digest':'1'*64,'settings':{},'settings_digest':'5'*64,
  'command_digests':{'baseline':'2'*64,'candidate':'3'*64}})
 parent=scoped.prepare_parent(w.run,w.cases[0]['case_id'])
 from . import model_lab as lab,model_lab_production_jobs as media,worker
 claimed=lab.claim('synthetic-candidate-coordinator');assert claimed and claimed['id']==parent['id']
 with db.transaction()as conn:listing=media.create_children(conn,claimed)
 job=worker.claim(job_id=listing['jobs']['candidate']['id']);assert job
 # Explicit synthetic native lifecycle, not a GPU execution or media-quality proof.
 from .test_model_lab_production_jobs_owned import metadata
 meta=metadata({'pair':parent['config']['production']},job)
 with db.transaction()as conn:
  request_hash=db.digest({'input_digest':job['payload']['input_digest'],'context':job['payload']['model_lab_production_context']})
  conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token)VALUES(%s,%s,%s,%s,%s)',
   (job['id'],job['workspace_id'],job['payload']['route'],request_hash,job['_lease_token']))
 media.native_state(job,'preparing');media.native_state(job,'running');media.native_state(job,'restoring')
 media.native_state(job,'done',{'native_process_drained':True,'prior_profile_restored':True,
  'output_sha256':meta['sha256'],'native_receipt_sha256':meta['native_receipt_sha256']})
 monkey.setattr(media,'validate_file',lambda *_:None) # fake bytes are never decoded/qualified
 monkey.setattr(media,'validate_publication',lambda *_:None) # actual native validation is outside this CPU fixture
 return job,meta


@pytest.mark.parametrize('status',['block','allow'])
def test_actual_output_hook_refines_expiry_and_retains_original_scan_and_cleanup(world,status):
 w=world;activate(w);job,meta=prepare_output(w);install_http(w,status=status)
 from . import worker,story_video
 deadline=db.now()+timedelta(minutes=30)
 w.env['monkeypatch'].setattr(story_video,'source_expiry',lambda _:deadline)
 path=worker.attempt_folder(job)/'synthetic.mp4';path.parent.mkdir(parents=True);path.write_bytes(b'Explicit synthetic owned test bytes'*100)
 result={'provenance':{'environment_profile':'gpu-staging','synthetic':False,'engine':'native-story-video',
  **{k:job['payload'][k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}}}
 worker._publish(job,result,path,'video/mp4',meta)
 timed=[row for row in records(w)if row['phase']=='output'];assert len(timed)==1
 row=timed[0];value=assert_completed(row)
 assert value['actual_return']['status']==status and value['proof']['qualified_decision']==status
 assert not worker.attempt_folder(job).exists()
 with db.transaction()as conn:
  original=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
  assert original['state']==('failed'if status=='block'else'completed')
  if status=='block':assert original['charge_state']=='released'and original['charged_credits']==0
  protected=conn.execute("SELECT * FROM model_lab_campaign_safety_scans WHERE case_id=%s AND phase='output'",(row['case_id'],)).fetchone()
  body=crypto.open_json(protected['protected_evidence'],context='scoped-safety:'+job['workspace_id']+':'+row['case_id'])
  assert body['manifest']['expires_at']==deadline.isoformat() # actual worker refinement happened AFTER reserve
  assert clock.manifest_binding(body['manifest'])==row['intent']['manifest_binding_sha256']
  assert value['proof']['protected_manifest_sha256']==db.digest(body['manifest'])
  actual=clock.resolve(conn,{'receipt_id':row['id'],'receipt_sha256':row['receipt_sha256']},row=w.campaign,scope_digest='b'*64)
 assert actual['phase']=='output'and actual['value']==value['pipeline_wall_seconds']
 assert [call['phase']for call in w.calls]==['input','output']


def test_unknown_output_does_not_borrow_a_completed_native_job_or_return_a_clock(world):
 w=world;activate(w);job,meta=prepare_output(w);install_http(w,status='allow',qualified=False)
 from . import worker
 path=worker.attempt_folder(job)/'synthetic.mp4';path.parent.mkdir(parents=True);path.write_bytes(b'Explicit synthetic owned test bytes'*100)
 result={'provenance':{'environment_profile':'gpu-staging','synthetic':False,'engine':'native-story-video',
  **{k:job['payload'][k]for k in ('model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')}}}
 worker._publish(job,result,path,'video/mp4',meta)
 output=[row for row in records(w)if row['phase']=='output'][0]
 assert output['status']=='incomplete'and receipt(output)['pipeline_wall_seconds']is None
 assert receipt(output)['actual_return']['qualified']is False
 with db.transaction()as conn:
  original=conn.execute('SELECT * FROM jobs WHERE id=%s',(job['id'],)).fetchone()
  assert original['state']=='failed'and original['error']['code']=='scoped_safety_unknown'
 assert len(w.calls)==2 and not worker.attempt_folder(job).exists()


def test_optional_collector_sql_failure_rolls_back_savepoint_not_original_output_intent(world):
 w=world;activate(w);job,meta=prepare_output(w)
 with db.transaction()as conn:
  case=scoped._case(conn,w.batch,w.cases[0]['case_id'])
  conn.execute('ALTER TABLE model_lab_scanner_phase_collections RENAME TO temporary_scanner_collections')
  conn.execute('INSERT INTO model_lab_campaign_safety_scan_intents(case_id,phase,job_id,subject_digest)VALUES(%s,\'output\',%s,%s)',
   (case['id'],job['id'],meta['sha256']))
  assert clock.begin_output(conn,w.run,w.batch,case,job,meta)is None # undefined collector table inside savepoint
  assert conn.execute('SELECT 42 AS value').fetchone()['value']==42
  conn.execute('ALTER TABLE temporary_scanner_collections RENAME TO model_lab_scanner_phase_collections')
 with db.transaction()as observer:
  original=observer.execute('SELECT * FROM model_lab_campaign_safety_scan_intents WHERE job_id=%s',(job['id'],)).fetchone()
  assert original and original['subject_digest']==meta['sha256']
 assert not [row for row in records(w)if row['phase']=='output']
