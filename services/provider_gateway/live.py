"""Durable reviewed-vendor boundary with disabled-by-default real protocols.

Execution is disabled by default. Real HTTPS requires separate unexpired operator
qualification/authorization evidence, account policy and durable aggregate caps.
No such execution profile is enabled locally. Wallet truth stays in the API.
"""
from __future__ import annotations
import hashlib,hmac,json,os,re,sqlite3,time
from contextlib import contextmanager
from dataclasses import dataclass,field
from datetime import datetime,timezone
from pathlib import Path
from typing import Callable
import httpx
from .gateway import ProviderError,canonical
from .real_adapters import RunwayVideo,VertexLyria,object_response

@dataclass(frozen=True)
class ProviderPolicy:
 provider_id:str
 account_id:str=''
 region:str=''
 project_id:str=''
 terms_version:str=''
 retention_policy:str=''
 rate_revision:str=''
 rate_expires_at:float=0
 cost_ceiling_minor:int|None=None
 max_provider_credits:int|None=None
 output_hosts:frozenset[str]=field(default_factory=frozenset)
 terms_approved:bool=False
 processor_approved:bool=False
 region_approved:bool=False
 rates_approved:bool=False
 credential:Callable[[],str]=field(default=lambda:'',repr=False,compare=False)

@dataclass(frozen=True)
class ExecutionProfile:
 # Operator-owned external qualification evidence, never accepted in a tool call.
 enabled:bool=False
 authorization_id:str=''
 qualification_sha256:str=''
 expires_at:float=0
 max_calls:int=0
 max_spend_minor:int=0
 provider_ids:frozenset[str]=field(default_factory=frozenset)

def timestamp(value):
 try:
  parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
  if parsed.tzinfo is None or parsed.utcoffset().total_seconds()!=0:raise ValueError()
  return parsed.timestamp()
 except (ValueError,TypeError,AttributeError):raise ProviderError('INVALID_ENVELOPE','A UTC timestamp is required')

class LiveProviderGateway:
 def __init__(self,database_path,*,policies=None,transport=None,clock=time.time,invoice_secret=None,execution_profile=None):
  self.path=Path(database_path);self.path.parent.mkdir(parents=True,exist_ok=True);self.clock=clock;self.transport=transport;self.invoice_secret=invoice_secret
  descriptor=os.open(self.path,os.O_CREAT|os.O_RDWR,0o600);os.close(descriptor);self.path.chmod(0o600)
  self.execution_profile=execution_profile or ExecutionProfile()
  self.policies=policies or {p:ProviderPolicy(p) for p in ['runway','vertex-lyria']};self.adapters={'runway':RunwayVideo(),'vertex-lyria':VertexLyria()}
  with self._db() as db:
   db.executescript('''CREATE TABLE IF NOT EXISTS live_attempts(request_id TEXT PRIMARY KEY,workspace_id TEXT NOT NULL,body_hash TEXT NOT NULL,scope_json TEXT NOT NULL,state TEXT NOT NULL,remote_id TEXT,cancel_requested INTEGER NOT NULL DEFAULT0,provider_usage_json TEXT,delivered_duration_ms INTEGER,outputs_json TEXT NOT NULL DEFAULT'[]',amount_minor INTEGER,invoice_state TEXT NOT NULL DEFAULT'unknown',poll_at REAL NOT NULL DEFAULT0,error_code TEXT,payload_purged INTEGER NOT NULL DEFAULT0,updated_at REAL NOT NULL);
   CREATE TABLE IF NOT EXISTS supplier_invoices(invoice_id TEXT NOT NULL,line_id TEXT NOT NULL,body_hash TEXT NOT NULL,evidence_json TEXT NOT NULL,PRIMARY KEY(invoice_id,line_id));
   CREATE TABLE IF NOT EXISTS live_circuits(provider_id TEXT PRIMARY KEY,reason TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS live_receipts(request_id TEXT NOT NULL,response_hash TEXT NOT NULL,state TEXT NOT NULL,usage_json TEXT,disposition TEXT NOT NULL,received_at REAL NOT NULL,PRIMARY KEY(request_id,response_hash));'''.replace('DEFAULT0','DEFAULT 0'))
  self.path.chmod(0o600)
 @contextmanager
 def _db(self):
  db=sqlite3.connect(self.path,timeout=30,isolation_level=None);db.row_factory=sqlite3.Row;db.execute('PRAGMA journal_mode=WAL');db.execute('BEGIN IMMEDIATE')
  try:yield db;db.commit()
  except BaseException:db.rollback();raise
  finally:db.close()
 def capabilities(self):
  return {'schema_version':'1.0.0','live_enabled':self._execution_enabled(),'environment_profile':'provider-boundary-test' if isinstance(self.transport,httpx.MockTransport) else 'provider-staging' if self._execution_enabled() else 'provider-disabled','models':[{'provider_id':'runway','model_id':'gen4.5','mode':'video','inputs':['text'],'max_duration_ms':5000,'supports_audio':False,'available':False,'reason':'Paid canary, terms, account/region, rate and output-host approval remain required.'},{'provider_id':'vertex-lyria','model_id':'lyria-002','mode':'music','inputs':['text'],'max_duration_ms':32800,'sample_rate':48000,'available':False,'reason':'Paid canary, terms, verified region/project, rates and fixed-duration discrepancy resolution remain required.'}]}
 def _row(self,db,ident,workspace):
  row=db.execute('SELECT * FROM live_attempts WHERE request_id=? AND workspace_id=?',(ident,workspace)).fetchone()
  if row is None:raise ProviderError('NOT_FOUND','Scoped provider operation is unavailable')
  return row
 def _snapshot(self,row):
  scope=json.loads(row['scope_json']);usage=json.loads(row['provider_usage_json']) if row['provider_usage_json'] else None
  return {'request_id':row['request_id'],'workspace_id':row['workspace_id'],'provider_id':scope['provider_id'],'model_id':scope['model_id'],'state':row['state'],'remote_id':row['remote_id'],'reconciling':row['state'] in {'submitting','external_unknown'},'cancel_requested':bool(row['cancel_requested']),'provider_usage':usage,'delivered_duration_ms':row['delivered_duration_ms'],'outputs':json.loads(row['outputs_json']),'amount_minor':row['amount_minor'],'currency':scope['currency'],'fiat_reconciling':row['amount_minor'] is None,'invoice_state':row['invoice_state'],'max_spend_minor':scope['max_spend_minor'],'error':{'code':row['error_code']} if row['error_code'] else None,'payload_purged':bool(row['payload_purged']),'environment_profile':scope.get('execution_environment','provider-boundary-test'),'synthetic':scope.get('execution_environment','provider-boundary-test')=='provider-boundary-test','live_vendor_qualified':False}
 def status(self,request_id,workspace_id):
  with self._db() as db:return self._snapshot(self._row(db,request_id,workspace_id))
 def _identity(self,envelope):
  if not isinstance(envelope,dict):raise ProviderError('INVALID_ENVELOPE','A trusted provider envelope is required')
  for name in ['request_id','attempt_id','job_id','workspace_id','reservation_id']:
   if not isinstance(envelope.get(name),str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',envelope[name]):raise ProviderError('INVALID_ENVELOPE','Bounded scoped operation identities are required')
  if envelope.get('schema_version')!='1.0.0':raise ProviderError('SCHEMA_VERSION','Unsupported provider envelope version')
 def _validate(self,e):
  self._identity(e)
  required={'schema_version','request_id','attempt_id','job_id','workspace_id','reservation_id','provider_id','model_id','region','rate_revision','max_spend_minor','currency','max_units','unit','consent','asset_refs','input','parameters','deadline','funding_source'}
  if set(e)!=required:raise ProviderError('INVALID_ENVELOPE','Only the exact authorized provider envelope fields are allowed')
  provider=e['provider_id']
  if not isinstance(provider,str):raise ProviderError('INVALID_ENVELOPE','Provider identity must be a registry string')
  if provider not in self.adapters or provider not in self.policies:raise ProviderError('PROVIDER_DISABLED','Provider is outside the reviewed registry')
  adapter=self.adapters[provider];policy=self.policies[provider]
  if e['model_id']!=adapter.model_id:raise ProviderError('UNSUPPORTED_MODEL','No model fallback or model-router endpoint is permitted')
  if e['funding_source']!='paid' or e['currency']!='USD' or e['unit']!='milliseconds':raise ProviderError('FUNDING_REQUIRED','An eligible paid reservation and exact declared units are required')
  if type(e['max_spend_minor']) is not int or e['max_spend_minor']<=0 or type(e['max_units']) is not int or e['max_units']<=0:raise ProviderError('SPEND_CAP','Positive integer spend/delivered-unit caps are required')
  if not isinstance(e['input'],dict) or not isinstance(e['parameters'],dict) or e['asset_refs']!=[]:raise ProviderError('UNSUPPORTED_INPUT','These narrow profiles do not transfer attachments')
  if not all(value is True for value in [policy.terms_approved,policy.processor_approved,policy.region_approved,policy.rates_approved]):raise ProviderError('POLICY_UNAPPROVED','Provider terms, processor, region and rates require explicit operator approval')
  if not policy.account_id or not policy.region or e['region']!=policy.region:raise ProviderError('REGION_DENIED','The accepted provider region/account is not approved')
  if e['rate_revision']!=policy.rate_revision or not policy.rate_revision or policy.rate_expires_at<=self.clock():raise ProviderError('STALE_RATE','Provider rate snapshot has expired or changed')
  if type(policy.cost_ceiling_minor) is not int or not 0<policy.cost_ceiling_minor<=e['max_spend_minor']:raise ProviderError('SPEND_CAP','The reviewed worst-case call cost exceeds the accepted spend cap')
  if timestamp(e['deadline'])<=self.clock() or timestamp(e['deadline'])>policy.rate_expires_at:raise ProviderError('DEADLINE_EXCEEDED','Request deadline must fit the approved rate window')
  consent=e['consent']
  if isinstance(consent,dict) and set(consent)!={'accepted','provider','region','policy_version','retention_policy'}:raise ProviderError('CONSENT_REQUIRED','Only exact provider consent facts are accepted')
  if not isinstance(consent,dict) or consent.get('accepted') is not True or any(consent.get(k)!=v for k,v in [('provider',provider),('region',policy.region),('policy_version',policy.terms_version),('retention_policy',policy.retention_policy)]) or not policy.terms_version or not policy.retention_policy:raise ProviderError('CONSENT_REQUIRED','Exact current provider/destination/retention consent is required')
  path,payload=adapter.prepare(e,policy)
  self._authorize_transport(provider)
  if not isinstance(self.transport,httpx.MockTransport) and timestamp(e['deadline'])>self.execution_profile.expires_at:raise ProviderError('DEADLINE_EXCEEDED','Accepted deadline exceeds the operator execution authorization')
  credential=policy.credential()
  if not isinstance(credential,str) or len(credential)<16 or len(credential)>8192:raise ProviderError('CREDENTIALS_MISSING','A distinct scoped provider credential is required')
  return adapter,policy,path,payload
 def _execution_enabled(self):
  p=self.execution_profile
  return p.enabled is True and bool(re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',p.authorization_id)) and bool(re.fullmatch(r'[0-9a-f]{64}',p.qualification_sha256)) and p.expires_at>self.clock() and type(p.max_calls) is int and 0<p.max_calls<=1000 and type(p.max_spend_minor) is int and p.max_spend_minor>0 and bool(p.provider_ids)
 def _authorize_transport(self,provider):
  if isinstance(self.transport,httpx.MockTransport):return
  if not self._execution_enabled() or provider not in self.execution_profile.provider_ids:raise ProviderError('PAID_CANARY_DISABLED','An unexpired scoped operator execution approval and qualification record are required')
  if self.transport is not None and not isinstance(self.transport,httpx.HTTPTransport):raise ProviderError('TRANSPORT_POLICY','Only the fixed HTTPS client transport is permitted')
 def _send(self,adapter,policy,method,path,payload=None):
  self._authorize_transport(policy.provider_id)
  origin=adapter.origin_for(policy) if isinstance(adapter,VertexLyria) else adapter.origin
  headers=adapter.headers(policy.credential());headers['Content-Type']='application/json'
  with httpx.Client(base_url=origin,headers=headers,transport=self.transport,timeout=30,trust_env=False,follow_redirects=False) as client:
   with client.stream(method,path,json=payload) as response:
    captured=bytearray()
    for chunk in response.iter_bytes():
     captured.extend(chunk)
     if len(captured)>adapter.max_response_bytes:raise ProviderError('OUTPUT_CAP','Vendor response exceeded its bounded transfer cap')
    if response.status_code in {204,404}:return response.status_code,None
    try:value=json.loads(captured)
    except ValueError:raise ProviderError('MALFORMED_UPSTREAM','Vendor response was not JSON')
    if response.status_code not in {200,201,202}:raise ProviderError('UPSTREAM_REJECTED','Vendor request failed; no automatic retry is allowed')
    return response.status_code,object_response(value)
 def submit(self,envelope):
  self._identity(envelope);ident=envelope['request_id'];workspace=envelope['workspace_id'];digest=hashlib.sha256(canonical(envelope).encode()).hexdigest()
  with self._db() as db:
   old=db.execute('SELECT * FROM live_attempts WHERE request_id=?',(ident,)).fetchone()
   if old:
    if old['workspace_id']!=workspace:raise ProviderError('NOT_FOUND','Scoped provider operation is unavailable')
    if old['body_hash']!=digest:raise ProviderError('IDEMPOTENCY_CONFLICT','Recorded immutable provider input cannot change')
    return self._snapshot(old)
  adapter,policy,path,payload=self._validate(envelope)
  # Persist only operational scope and caps. Prompt/lyrics/credentials do not
  # belong in the provider journal or diagnostic logs.
  scope={key:value for key,value in envelope.items() if key not in {'input','parameters','consent','asset_refs'}};scope['account_id']=policy.account_id;scope['execution_environment']='provider-boundary-test' if isinstance(self.transport,httpx.MockTransport) else 'provider-staging';scope['execution_authorization_id']=self.execution_profile.authorization_id;scope['reviewed_cost_ceiling_minor']=policy.cost_ceiling_minor
  with self._db() as db:
   old=db.execute('SELECT * FROM live_attempts WHERE request_id=?',(ident,)).fetchone()
   if old:
    if old['workspace_id']!=workspace or old['body_hash']!=digest:raise ProviderError('IDEMPOTENCY_CONFLICT','Recorded provider input cannot change')
    return self._snapshot(old)
   if db.execute('SELECT1 FROM live_circuits WHERE provider_id=?'.replace('SELECT1','SELECT 1'),(envelope['provider_id'],)).fetchone():raise ProviderError('CIRCUIT_OPEN','Provider is suspended after a billing variance')
   if not isinstance(self.transport,httpx.MockTransport):
    used=db.execute("SELECT COUNT(*),COALESCE(SUM(json_extract(scope_json,'$.reviewed_cost_ceiling_minor')),0) FROM live_attempts WHERE json_extract(scope_json,'$.execution_authorization_id')=?",(self.execution_profile.authorization_id,)).fetchone()
    if used[0]>=self.execution_profile.max_calls or used[1]+policy.cost_ceiling_minor>self.execution_profile.max_spend_minor:raise ProviderError('EXECUTION_BUDGET','The operator call/spend authorization is exhausted')
   db.execute("INSERT INTO live_attempts(request_id,workspace_id,body_hash,scope_json,state,updated_at)VALUES(?,?,?,?,'submitting',?)",(ident,workspace,digest,canonical(scope),self.clock()))
  try:
   with self._db() as db:
    current=self._row(db,ident,workspace)
    if current['cancel_requested']:
     db.execute("UPDATE live_attempts SET state='cancelled' WHERE request_id=?",(ident,));return self._snapshot(self._row(db,ident,workspace))
   code,data=self._send(adapter,policy,'POST',path,payload)
   if code not in {200,201,202}:raise ProviderError('MALFORMED_UPSTREAM','Generation did not return an accepted vendor response')
   result=adapter.parse_submit(data,policy)
   return self._record_result(ident,workspace,result)
  except (httpx.TransportError,ProviderError):
   with self._db() as db:db.execute("UPDATE live_attempts SET state='external_unknown',error_code='ACCEPTANCE_UNKNOWN',updated_at=? WHERE request_id=? AND state NOT IN ('completed','failed','cancelled')",(self.clock(),ident))
   return self.status(ident,workspace)
 def _record_result(self,ident,workspace,result):
  result=dict(result);artifact=result.pop('artifact_bytes',None)
  with self._db() as db:
   row=self._row(db,ident,workspace);cancelled=bool(row['cancel_requested']);outputs=result.get('outputs',[])
   terminal=row['state'] in {'completed','failed','cancelled'}
   receipt={k:v for k,v in result.items() if k!='outputs'}
   db.execute('INSERT OR IGNORE INTO live_receipts VALUES(?,?,?,?,?,?)',(ident,hashlib.sha256(canonical(receipt).encode()).hexdigest(),result['state'],canonical(result.get('provider_usage')),'ignored_after_terminal' if terminal else 'observed',self.clock()))
   if terminal:return self._snapshot(row)
   if artifact is not None and not cancelled and not row['payload_purged']:
    directory=self.path.parent/'quarantine';directory.mkdir(mode=0o700,exist_ok=True);target=directory/(hashlib.sha256(ident.encode()).hexdigest()+'.wav');target.write_bytes(artifact);target.chmod(0o600)
    for output in outputs:output['quarantine_key']=target.name
   if cancelled or row['payload_purged']:outputs=[]
   state='cancelled' if cancelled and result['state']=='completed' else result['state']
   usage=result.get('provider_usage')
   if usage is None and row['provider_usage_json']:usage=json.loads(row['provider_usage_json'])
   db.execute('UPDATE live_attempts SET state=?,remote_id=?,provider_usage_json=?,delivered_duration_ms=?,outputs_json=?,error_code=NULL,updated_at=? WHERE request_id=?',(state,result.get('remote_id'),canonical(usage) if usage is not None else None,result.get('delivered_duration_ms'),canonical(outputs),self.clock(),ident))
   snapshot=self._snapshot(self._row(db,ident,workspace))
  # A cancellation can arrive while the original POST is awaiting its ACK.
  # The newly learned original task must be cancelled, never re-submitted.
  if cancelled and result.get('remote_id') and state not in {'completed','failed','cancelled'}:return self.cancel(ident,workspace)
  return snapshot
 def _current_policy(self,scope):
  policy=self.policies[scope['provider_id']]
  if any(getattr(policy,k)!=scope[k] for k in ['account_id','region']):raise ProviderError('PROVIDER_SCOPE_CHANGED','Original operation can only use its accepted supplier account and region')
  return policy
 def poll(self,request_id,workspace_id):
  with self._db() as db:
   row=self._row(db,request_id,workspace_id);scope=json.loads(row['scope_json']);adapter=self.adapters[scope['provider_id']];policy=self._current_policy(scope)
   if row['state'] in {'completed','failed','cancelled'} or isinstance(adapter,VertexLyria) or not row['remote_id']:return self._snapshot(row) # Synchronous unknown acceptance cannot be polled/replayed.
   if self.clock()-row['poll_at']<adapter.minimum_poll_seconds:return self._snapshot(row)
   db.execute('UPDATE live_attempts SET poll_at=? WHERE request_id=?',(self.clock(),request_id));remote=row['remote_id']
  try:
   code,data=self._send(adapter,policy,'GET',adapter.status_path(remote))
   if code==404:
    with self._db() as db:db.execute("UPDATE live_attempts SET state=?,error_code='VENDOR_TASK_UNAVAILABLE' WHERE request_id=? AND state NOT IN ('completed','failed','cancelled')",('cancelled' if row['cancel_requested'] else 'external_unknown',request_id))
    return self.status(request_id,workspace_id)
   result=adapter.parse_status(data,remote,policy);snapshot=self._record_result(request_id,workspace_id,result)
   usage=snapshot['provider_usage']
   if usage and policy.max_provider_credits is not None and usage['units']>policy.max_provider_credits:
    with self._db() as db:db.execute('INSERT OR REPLACE INTO live_circuits VALUES(?,?)',(policy.provider_id,'Authoritative vendor credits exceeded reviewed cap'))
   return snapshot
  except (httpx.TransportError,ProviderError) as error:
   with self._db() as db:db.execute('UPDATE live_attempts SET error_code=? WHERE request_id=?',(error.code if isinstance(error,ProviderError) else 'POLL_UNAVAILABLE',request_id))
   return self.status(request_id,workspace_id)
 def cancel(self,request_id,workspace_id):
  with self._db() as db:
   row=self._row(db,request_id,workspace_id)
   if row['state'] in {'completed','failed','cancelled'}:return self._snapshot(row)
   scope=json.loads(row['scope_json']);db.execute('UPDATE live_attempts SET cancel_requested=1 WHERE request_id=?',(request_id,));remote=row['remote_id']
  adapter=self.adapters[scope['provider_id']];policy=self._current_policy(scope)
  if isinstance(adapter,RunwayVideo) and remote:
   try:
    code,_=self._send(adapter,policy,'DELETE',adapter.status_path(remote))
    if code in {204,404}:
     with self._db() as db:db.execute("UPDATE live_attempts SET state='cancelled',outputs_json='[]' WHERE request_id=? AND state NOT IN ('completed','failed','cancelled')",(request_id,))
   except (httpx.TransportError,ProviderError):pass
  return self.status(request_id,workspace_id)
 def purge(self,request_id,workspace_id):
  self.cancel(request_id,workspace_id)
  with self._db() as db:
   self._row(db,request_id,workspace_id);db.execute("UPDATE live_attempts SET payload_purged=1,outputs_json='[]' WHERE request_id=?",(request_id,))
   (self.path.parent/'quarantine'/(hashlib.sha256(request_id.encode()).hexdigest()+'.wav')).unlink(missing_ok=True)
  return self.status(request_id,workspace_id)
 def reconcile_invoice(self,evidence,signature):
  if not self.invoice_secret:raise ProviderError('INVOICE_DISABLED','Only the trusted invoice-ingest boundary can reconcile fiat')
  raw=canonical(evidence).encode();expected=hmac.new(self.invoice_secret,raw,hashlib.sha256).hexdigest()
  if not isinstance(signature,str) or not hmac.compare_digest(signature,expected):raise ProviderError('INVOICE_AUTH','Supplier invoice proof authentication failed')
  required={'invoice_id','line_id','request_id','workspace_id','provider_id','account_id','operation_id','currency','amount_minor','source_sha256','allocation','line_type'}
  if not isinstance(evidence,dict) or set(evidence)!=required or not re.fullmatch(r'[0-9a-f]{64}',str(evidence['source_sha256'])):raise ProviderError('INVOICE_SCHEMA','Invoice proof requires immutable source and exact allocation scope')
  if any(not isinstance(evidence[k],str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',evidence[k]) for k in ['invoice_id','line_id']) or evidence['allocation'] not in {'operation','aggregate'} or evidence['line_type'] not in {'charge','credit'}:raise ProviderError('INVOICE_SCHEMA','Invoice allocation and immutable line identity are required')
  if type(evidence['amount_minor']) is not int or not 0<=evidence['amount_minor']<=10**12:raise ProviderError('INVOICE_SCHEMA','Supplier fiat must be nonnegative integer minor units')
  with self._db() as db:
   row=self._row(db,evidence['request_id'],evidence['workspace_id']);scope=json.loads(row['scope_json']);digest=hashlib.sha256(raw).hexdigest()
   if any(evidence[k]!=scope[k] for k in ['provider_id','account_id','currency']):raise ProviderError('INVOICE_SCOPE','Invoice belongs to another supplier account/currency')
   old=db.execute('SELECT body_hash FROM supplier_invoices WHERE invoice_id=? AND line_id=?',(evidence['invoice_id'],evidence['line_id'])).fetchone()
   if old and old[0]!=digest:raise ProviderError('INVOICE_CONFLICT','Invoice line identity cannot be reused with changed facts')
   db.execute('INSERT OR IGNORE INTO supplier_invoices VALUES(?,?,?,?)',(evidence['invoice_id'],evidence['line_id'],digest,canonical(evidence)))
   allocated=evidence['allocation']=='operation' and row['remote_id'] is not None and evidence['operation_id']==row['remote_id']
   if allocated:
    total=0
    for invoice in db.execute('SELECT evidence_json FROM supplier_invoices'):
     line=json.loads(invoice[0])
     if all(line[k]==evidence[k] for k in ['request_id','workspace_id','provider_id','account_id','currency','operation_id']) and line['allocation']=='operation':total+=line['amount_minor']*(1 if line['line_type']=='charge' else -1)
    over=total>scope['max_spend_minor'];db.execute('UPDATE live_attempts SET amount_minor=?,invoice_state=? WHERE request_id=?',(total,'verified_over_cap' if over else 'verified',row['request_id']))
    if over:db.execute('INSERT OR REPLACE INTO live_circuits VALUES(?,?)',(scope['provider_id'],'Authoritative fiat exceeded the accepted supplier spend cap'))
   elif row['amount_minor'] is None:db.execute("UPDATE live_attempts SET invoice_state='unallocated' WHERE request_id=?",(row['request_id'],))
   return self._snapshot(self._row(db,row['request_id'],row['workspace_id']))
 def audit(self):
  with self._db() as db:return {'attempts':db.execute('SELECT COUNT(*) FROM live_attempts').fetchone()[0],'invoice_lines':db.execute('SELECT COUNT(*) FROM supplier_invoices').fetchone()[0],'live_network_authorized':self._execution_enabled()}

 def operation_report(self,*,cursor=None,limit=500):
  from .reporting import operation_report
  return operation_report(self.path,cursor=cursor,limit=limit)
