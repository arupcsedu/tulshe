#!/usr/bin/env python3
"""Offline, one-line finance ingest into an existing provider evidence ledger.

Default disabled. No vendor transport, customer-credit mutation or generation
Runtime configuration. Operator HMAC verification is not vendor qualification.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import time
from urllib.parse import quote

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from services.provider_gateway.gateway import ProviderError,canonical
from services.provider_gateway.live import LiveProviderGateway,ExecutionProfile

OPT_IN='TULSHE_PROVIDER_INVOICE_INGEST'
PROFILE_VERSION='provider-invoice-ingest-v1'
FIELDS={'schema_version','profile_id','approved','authority_id','approval_receipt_sha256','approved_at','expires_at',
 'database_path','database_identity','database_schema_sha256','finance_key_path','finance_key_sha256',
 'proof_path','proof_sha256','source_path','source_sha256','max_source_bytes','evidence_sha256','scope'}
EVIDENCE={'invoice_id','line_id','request_id','workspace_id','provider_id','account_id','operation_id','currency',
 'amount_minor','source_sha256','allocation','line_type'}
SCOPE=EVIDENCE-{'amount_minor','source_sha256'}|{'max_amount_minor'}
COLUMNS={
 'live_attempts':{'request_id','workspace_id','body_hash','scope_json','state','remote_id','cancel_requested',
  'provider_usage_json','delivered_duration_ms','outputs_json','amount_minor','invoice_state','poll_at','error_code','payload_purged','updated_at'},
 'supplier_invoices':{'invoice_id','line_id','body_hash','evidence_json'},'live_circuits':{'provider_id','reason'},
 'live_receipts':{'request_id','response_hash','state','usage_json','disposition','received_at'}}

class IngestError(ValueError):pass

def need(value,code):
    if not value:raise IngestError(code)

def sha(value):return hashlib.sha256(value).hexdigest()
def digest(value):return sha(canonical(value).encode())
def hashed(value):return type(value)is str and re.fullmatch('[a-f0-9]{64}',value)is not None and value!='0'*64
def ident(value):return type(value)is str and re.fullmatch('[A-Za-z0-9_.:-]{1,128}',value)is not None
def scalar(value,maximum=2048):return type(value)is str and 0<len(value)<=maximum and all(32<=ord(c)<127 for c in value)
def utc(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        need(result.tzinfo is not None and result.utcoffset().total_seconds()==0,'PROFILE_TIME')
        return result.timestamp()
    except(ValueError,AttributeError,TypeError):raise IngestError('PROFILE_TIME')from None

def strict(raw):
    def pairs(rows):
        value={}
        for key,item in rows:need(key not in value,'DUPLICATE_JSON_KEY');value[key]=item
        return value
    try:value=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(IngestError('NONFINITE_JSON')))
    except(ValueError,UnicodeError,RecursionError):raise IngestError('INVALID_JSON')from None
    need(type(value)is dict,'ONE_JSON_OBJECT_REQUIRED');return value

def path_value(value):
    need(type(value)is str and len(value)<=4096,'PRIVATE_PATH')
    path=Path(value);need(path.is_absolute()and path.resolve()==path,'PRIVATE_PATH')
    return path

def custody(path,maximum=None,*,content=True):
    path=path_value(str(path));st=path.lstat()
    need(stat.S_ISREG(st.st_mode)and st.st_nlink==1 and st.st_uid==os.getuid()and not st.st_mode&0o077,'PRIVATE_OWNER_FILE')
    need(maximum is None or 0<st.st_size<=maximum,'FILE_BOUND')
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        opened=os.fstat(descriptor);need((opened.st_dev,opened.st_ino)==(st.st_dev,st.st_ino),'FILE_CHANGED')
        result=None
        if content:
            with os.fdopen(descriptor,'rb',closefd=False)as stream:result=stream.read(maximum+1)
            need(len(result)==st.st_size and len(result)<=maximum,'FILE_CHANGED')
        final=os.fstat(descriptor)
        need((opened.st_size,opened.st_mtime_ns,opened.st_ctime_ns)==(final.st_size,final.st_mtime_ns,final.st_ctime_ns),'FILE_CHANGED')
    finally:os.close(descriptor)
    return result,(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)

def schema_digest(db):
    rows=db.execute("SELECT type,name,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
    need(len(rows)==4 and {r[1]for r in rows}==set(COLUMNS)and all(r[0]=='table'for r in rows),'PROVIDER_ONLY_SCHEMA')
    for name,expected in COLUMNS.items():
        actual={row[1]for row in db.execute('PRAGMA table_info('+name+')')}
        need(actual==expected,'PROVIDER_ONLY_SCHEMA')
    return digest([list(row)for row in rows])

def connect_existing(path):
    db=sqlite3.connect('file:'+quote(str(path),safe='/')+'?mode=rw',uri=True,timeout=5,isolation_level=None)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA trusted_schema=OFF')
    return db

class Authority:
    def __init__(self,profile_path,*,clock=time.time):
        self.clock=clock;self.profile_path=path_value(str(profile_path))
        self.profile_raw,self.profile_stat=custody(self.profile_path,65536)
        p=self.profile=strict(self.profile_raw)
        need(set(p)==FIELDS and p['schema_version']==PROFILE_VERSION and p['approved']is True,'PROFILE_SCHEMA')
        need(ident(p['profile_id'])and ident(p['authority_id'])and hashed(p['approval_receipt_sha256']),'PROFILE_AUTHORITY')
        self.start,self.expiry=utc(p['approved_at']),utc(p['expires_at'])
        need(0<self.expiry-self.start<=86400,'FINITE_APPROVAL_REQUIRED')
        need(type(p['max_source_bytes'])is int and 1<=p['max_source_bytes']<=32*1024**2,'SOURCE_BOUND')
        for field in('database_schema_sha256','finance_key_sha256','proof_sha256','source_sha256','evidence_sha256'):
            need(hashed(p[field]),'PROFILE_DIGEST')
        scope=p['scope'];need(type(scope)is dict and set(scope)==SCOPE,'PROFILE_SCOPE')
        need(all(ident(scope[k])for k in('invoice_id','line_id','request_id','workspace_id'))and
             scope['provider_id']in{'runway','vertex-lyria'}and scalar(scope['account_id'],256)and
             type(scope['currency'])is str and re.fullmatch('[A-Z]{3}',scope['currency'])and
             scope['allocation']in{'operation','aggregate'}and scope['line_type']in{'charge','credit'}and
             (scope['operation_id']is None or scalar(scope['operation_id']))and
             type(scope['max_amount_minor'])is int and 0<=scope['max_amount_minor']<=10**12,'PROFILE_SCOPE')
        identity=p['database_identity'];need(type(identity)is dict and set(identity)=={'device','inode'}and
             all(type(v)is int and v>=0 for v in identity.values()),'DATABASE_IDENTITY')
        self.database=path_value(p['database_path']);self.key_path=path_value(p['finance_key_path'])
        self.proof_path=path_value(p['proof_path']);self.source_path=path_value(p['source_path'])
        need(not self.key_path.is_relative_to(self.database.parent),'SEPARATE_FINANCE_KEY_MOUNT_REQUIRED')
        self.key,self.key_stat=custody(self.key_path,128);need(32<=len(self.key)<=128 and sha(self.key)==p['finance_key_sha256'],'FINANCE_KEY_PIN')
        self.proof_raw,self.proof_stat=custody(self.proof_path,65536);need(sha(self.proof_raw)==p['proof_sha256'],'PROOF_PIN')
        source,self.source_stat=custody(self.source_path,p['max_source_bytes']);need(sha(source)==p['source_sha256'],'SOURCE_PIN')
        proof=strict(self.proof_raw);need(set(proof)=={'schema_version','evidence','signature'}and proof['schema_version']=='provider-signed-invoice-line-v1','ONE_SIGNED_LINE_REQUIRED')
        self.evidence=proof['evidence'];self.signature=proof['signature']
        need(type(self.evidence)is dict and set(self.evidence)==EVIDENCE and digest(self.evidence)==p['evidence_sha256'],'EVIDENCE_PIN')
        need(self.evidence['source_sha256']==p['source_sha256']and
             all(self.evidence[k]==scope[k]for k in EVIDENCE-{'amount_minor','source_sha256'})and
             type(self.evidence['amount_minor'])is int and 0<=self.evidence['amount_minor']<=scope['max_amount_minor'],'EVIDENCE_SCOPE')
        need(type(self.signature)is str and re.fullmatch('[a-f0-9]{64}',self.signature)and
             hmac.compare_digest(self.signature,hmac.new(self.key,canonical(self.evidence).encode(),hashlib.sha256).hexdigest()),'INVOICE_AUTH')
        self.recheck()
    def recheck(self):
        need(self.start<=self.clock()<self.expiry,'APPROVAL_EXPIRED')
        for path,maximum,identity,expected in[(self.profile_path,65536,self.profile_stat,sha(self.profile_raw)),
          (self.key_path,128,self.key_stat,self.profile['finance_key_sha256']),
          (self.proof_path,65536,self.proof_stat,self.profile['proof_sha256']),
          (self.source_path,self.profile['max_source_bytes'],self.source_stat,self.profile['source_sha256'])]:
            raw,observed=custody(path,maximum);need(observed==identity and sha(raw)==expected,'APPROVED_INPUT_CHANGED')
        _,identity=custody(self.database,content=False)
        need({'device':identity[0],'inode':identity[1]}==self.profile['database_identity'],'DATABASE_IDENTITY_CHANGED')
        parent=self.database.parent
        need(parent.stat().st_uid==os.getuid()and not parent.stat().st_mode&0o077,'PRIVATE_DATABASE_DIRECTORY')
        for suffix in('-wal','-shm','-journal'):
            extra=Path(str(self.database)+suffix)
            if extra.exists()or extra.is_symlink():custody(extra,content=False)

class InvoiceOnlyGateway(LiveProviderGateway):
    def __init__(self,authority):
        # Never call the creating/chmodding generation constructor.
        self.authority=authority;self.path=authority.database;self.clock=authority.clock
        self.invoice_secret=authority.key;self.execution_profile=ExecutionProfile();self.before=None;self.after=None
    @contextmanager
    def _db(self):
        self.authority.recheck();db=connect_existing(self.path)
        try:
            need(db.execute('PRAGMA journal_mode').fetchone()[0]=='wal','EXISTING_WAL_REQUIRED')
            need(schema_digest(db)==self.authority.profile['database_schema_sha256'],'DATABASE_SCHEMA_CHANGED')
            db.execute('BEGIN IMMEDIATE');self.authority.recheck()
            need(schema_digest(db)==self.authority.profile['database_schema_sha256'],'DATABASE_SCHEMA_CHANGED')
            pair=(self.authority.evidence['invoice_id'],self.authority.evidence['line_id'])
            self.before=db.execute('SELECT body_hash FROM supplier_invoices WHERE invoice_id=? AND line_id=?',pair).fetchone()
            yield db
            self.authority.recheck()
            self.after=db.execute('SELECT body_hash FROM supplier_invoices WHERE invoice_id=? AND line_id=?',pair).fetchone()
            need(self.after is not None and self.after[0]==digest(self.authority.evidence),'COMMITTED_LINE_MISMATCH')
            db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()
    def _send(self,*_args,**_kwargs):raise IngestError('NETWORK_FORBIDDEN')
    def submit(self,*_args,**_kwargs):raise IngestError('GENERATION_FORBIDDEN')


def ingest(profile_path,*,enabled=False,clock=time.time):
    need(enabled is True,'EXPLICIT_INVOICE_INGEST_OPT_IN_REQUIRED')
    authority=Authority(profile_path,clock=clock)
    # Existing-only schema validation has no constructor/DDL side effects.
    db=connect_existing(authority.database)
    try:
        db.execute('PRAGMA query_only=ON')
        need(schema_digest(db)==authority.profile['database_schema_sha256'],'DATABASE_SCHEMA_CHANGED')
    finally:db.close()
    gateway=InvoiceOnlyGateway(authority)
    value=gateway.reconcile_invoice(authority.evidence,authority.signature)
    return {'schema_version':PROFILE_VERSION,'status':'ALREADY_RECORDED'if gateway.before is not None else'APPLIED',
      'invoice_lines_added':0 if gateway.before is not None else 1,'profile_sha256':sha(authority.profile_raw),
      'proof_sha256':sha(authority.proof_raw),'source_sha256':authority.profile['source_sha256'],
      'evidence_sha256':digest(authority.evidence),'database_schema_sha256':authority.profile['database_schema_sha256'],
      'invoice_state':value['invoice_state'],'allocation_applied':value['amount_minor']is not None,
      'customer_credit_mutations':0,'network_requests':0,'reviewed_internal_proof':True,
      'authentic_vendor_invoice_qualified':False,'actual_cost_qualified':False,'production_qualified':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--profile',type=Path,required=True)
    args=parser.parse_args();need(os.getenv(OPT_IN)=='1','EXPLICIT_INVOICE_INGEST_OPT_IN_REQUIRED')
    value=ingest(args.profile,enabled=True)
    print(json.dumps(value,sort_keys=True));return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except BaseException as error:
        if isinstance(error,SystemExit):raise
        label=error.code if isinstance(error,ProviderError)else str(error)if isinstance(error,IngestError)else'INGEST_FAILED'
        label=label if re.fullmatch('[A-Z0-9_]{1,100}',label)else'INGEST_FAILED'
        print(json.dumps({'status':'FAIL','error_code':label,'customer_credit_mutations':0,'network_requests':0,
                          'authentic_vendor_invoice_qualified':False,'actual_cost_qualified':False},sort_keys=True));raise SystemExit(2)
