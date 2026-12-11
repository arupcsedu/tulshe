"""Read-only evidence helpers; import performs no I/O or resource action.

Extracted from the frozen acceptance helper. Historical campaign capture,
verification and resource commands are deliberately absent from this module.
"""
from __future__ import annotations
import ast,hashlib,json,os,re,stat,subprocess
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
ROOT=None
AREA=None
WORKSPACE='workspace_alpha'
COUNTS=('jobs','quotes','journals','postings','fiat_events')

def configure(root,evidence_root):
 global ROOT,AREA
 root=Path(root);evidence_root=Path(evidence_root)
 need(root.is_absolute()and root.resolve()==root and (root/'.git').exists(),'EXPLICIT_PROJECT_ROOT')
 need(evidence_root.is_absolute()and evidence_root.resolve()==evidence_root
      and evidence_root.is_relative_to(root/'.data'),'SCOPED_PRIVATE_EVIDENCE_ROOT')
 info=evidence_root.stat();need(info.st_uid==os.getuid()and stat.S_IMODE(info.st_mode)==0o700,'PRIVATE_EVIDENCE_DIRECTORY')
 ROOT=root;AREA=evidence_root

PIN_FIELDS=('model_id','release_id','checkpoint_digest','runtime_image_digest','tokenizer_digest','template_digest',
    'upstream_revision','cache_profile_digest','deployment_cell_id','text_profile_sha256','output_profile')


MUTABLE={'credit_lots':['available','held'],'resource_pools':['virtual_time'],
         'workspace_scheduler':['virtual_finish'],'model_preparation_device':['profile_id','protected_until'],
         'sessions':['last_seen','last_seen_at']}


NEW_TABLES={'sessions','audit','jobs','quotes','job_events','outbox','job_capacity','reservations','journals',
            'postings','inference_attempts','execution_leases','runtime_purges','assets','model_preparations',
            'workspace_scheduler','push_deliveries'}


CHECKS={
 'nonterminal_jobs':"SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')",
 'reserved_jobs':"SELECT count(*) n FROM jobs WHERE charge_state='reserved'",
 'unfinished_outbox':"SELECT count(*) n FROM outbox WHERE NOT done OR lease_token IS NOT NULL OR lease_until IS NOT NULL",
 'open_execution_leases':"SELECT count(*) n FROM execution_leases WHERE closed_at IS NULL",
 'held_credits':"SELECT COALESCE(sum(held),0) n FROM credit_lots",
 'unreleased_capacity':"SELECT count(*) n FROM job_capacity WHERE released_at IS NULL",
 'quarantined_results':"SELECT count(*) n FROM quarantined_results",
 'runtime_purge_pending':"SELECT count(*) n FROM runtime_purges WHERE state<>'done'",
 'active_admin_actions':"SELECT count(*) n FROM admin_actions WHERE state IN ('queued','running')",
 'active_training':"SELECT count(*) n FROM native_training_actions WHERE execution_state IN ('preparing','running','uncertain')",
 'active_preparations':"SELECT count(*) n FROM model_preparations WHERE state IN ('queued','preparing','uncertain')",
 'unbalanced_journals':"SELECT count(*) n FROM (SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING count(p.id)<2 OR COALESCE(sum(p.credits),0)<>0) bad",
 'terminal_unsettled':"SELECT count(*) n FROM jobs WHERE state IN ('completed','partial','failed','cancelled') AND (charge_state='reserved' OR charged_credits+released_credits<>max_credits)",
 'wallet_projection_drift':"SELECT count(*) n FROM credit_lots l LEFT JOIN (SELECT p.lot_id,COALESCE(sum(p.credits) FILTER(WHERE p.account='available'),0) available,COALESCE(sum(p.credits) FILTER(WHERE p.account='held'),0) held FROM postings p WHERE p.lot_id IS NOT NULL GROUP BY p.lot_id) p ON p.lot_id=l.id WHERE l.available<>COALESCE(p.available,0) OR l.held<>COALESCE(p.held,0)"
}


class Refused(RuntimeError):pass


def need(value,code):
 if not value:raise Refused(code)


def sha(raw):return hashlib.sha256(raw).hexdigest()


def strict(raw):
 def pairs(rows):
  value={}
  for key,item in rows:need(key not in value,'DUPLICATE_JSON_KEY');value[key]=item
  return value
 return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in()).throw(Refused('NONFINITE_JSON')))


def packed(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False,default=str).encode()


def digest(value):return sha(packed(value))


def instant(value):return datetime.fromisoformat(str(value).replace('Z','+00:00'))


def stamp(value):return instant(value).timestamp()


def file_bytes(filename,maximum=64*1024**2):
 path=Path(filename);need(path.is_absolute()and path.resolve()==path,'CANONICAL_PRIVATE_PATH')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
 with os.fdopen(fd,'rb')as stream:
  before=os.fstat(stream.fileno());need(stat.S_ISREG(before.st_mode)and before.st_uid==os.getuid()and before.st_nlink==1
      and stat.S_IMODE(before.st_mode)==0o600 and 0<before.st_size<=maximum,'PRIVATE_REGULAR_INPUT')
  raw=stream.read(maximum+1);after=os.fstat(stream.fileno());linked=path.lstat()
  names=('st_dev','st_ino','st_uid','st_nlink','st_mode','st_size','st_mtime_ns','st_ctime_ns')
  need(tuple(getattr(before,k)for k in names)==tuple(getattr(after,k)for k in names)==tuple(getattr(linked,k)for k in names)
       and len(raw)==before.st_size,'PRIVATE_INPUT_CHANGED');return raw


def document(filename,expected=None):
 raw=file_bytes(filename)
 if expected is not None:need(re.fullmatch('[a-f0-9]{64}',expected or '')and sha(raw)==expected,'EXACT_INPUT_SHA256')
 return strict(raw),sha(raw)


def write_new(path,value):
 path=Path(path);need(path.is_absolute()and path.parent.resolve()==path.parent and path.is_relative_to(AREA),'OWNED_OUTPUT_REQUIRED')
 info=path.parent.stat();need(info.st_uid==os.getuid()and stat.S_IMODE(info.st_mode)==0o700,'PRIVATE_OUTPUT_DIRECTORY')
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb')as stream:stream.write(packed(value)+b'\n');stream.flush();os.fsync(stream.fileno())
 directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
 try:os.fsync(directory)
 finally:os.close(directory)


def current_source(head):
 need(re.fullmatch('[a-f0-9]{40}',head or ''),'EXACT_SOURCE_HEAD')
 observed=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True,timeout=10).strip()
 need(observed==head and not subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=ROOT,text=True,timeout=10).strip(),'COMMITTED_CURRENT_SOURCE_REQUIRED')
 return {name:sha((ROOT/name).read_bytes())for name in('services/api/config.py','services/api/jobs.py','services/api/billing.py','services/api/worker.py',
    'services/api/execution_accounting.py','services/api/model_preparation.py','services/api/model_preparation_worker.py')}


def identity(conn):
 value=conn.execute("SELECT current_database() database,current_user owner,(SELECT system_identifier::text FROM pg_control_system()) system_identifier,current_setting('transaction_read_only') read_only").fetchone()
 need(value['database']==value['owner']=='tulshe'and value['read_only']=='on'and re.fullmatch('[0-9]{1,30}',value['system_identifier']),'MAIN_READONLY_DATABASE_IDENTITY')
 return {key:value[key]for key in('database','owner','system_identifier')}


def connect(runtime):
 import psycopg
 from psycopg.rows import dict_row
 from psycopg.conninfo import conninfo_to_dict
 need(not any(key.startswith('PG')for key in os.environ)and not os.getenv('DATABASE_URL'),'AMBIENT_LIBPQ_SELECTOR_REFUSED')
 env,_=document(runtime);need(type(env)is dict and env.get('TULSHE_GPU_PROFILE')=='two-a100'and env.get('TULSHE_DATA_ROOT',str(ROOT/'.data'))==str(ROOT/'.data'),'EXACT_MAIN_RUNTIME_REQUIRED')
 tree=ast.parse((ROOT/'services/api/config.py').read_text())
 assignment=next(node for node in tree.body if isinstance(node,ast.Assign)and any(isinstance(target,ast.Name)and target.id=='DATABASE_URL'for target in node.targets))
 default=ast.literal_eval(assignment.value.args[1]);dsn=env.get('DATABASE_URL',default);need(type(dsn)is str,'SEALED_MAIN_DATABASE_REQUIRED');parts=conninfo_to_dict(dsn)
 need(set(parts)<={'host','port','user','dbname','password','connect_timeout','sslmode','application_name'}
      and parts.get('host')=='127.0.0.1'and parts.get('port')=='55432'and parts.get('user')==parts.get('dbname')=='tulshe','EXACT_LOOPBACK_MAIN_DSN')
 connection=psycopg.connect(dsn,autocommit=True,row_factory=dict_row,connect_timeout=5,
    options='-c default_transaction_read_only=on -c statement_timeout=30000 -c lock_timeout=3000 -c timezone=UTC')
 return connection,{**env,'DATABASE_URL':dsn}


def schema(conn):return [r['version']for r in conn.execute('SELECT version FROM schema_migrations ORDER BY version')]


def counts(conn):return {name:conn.execute('SELECT count(*) n FROM '+name).fetchone()['n']for name in COUNTS}


def quiet(conn):
 values={name:conn.execute(query).fetchone()['n']for name,query in CHECKS.items()}
 need(all(value==0 for value in values.values()),'DATABASE_PENDING_OR_INCONSISTENT_STATE');return values


def lot_balances(conn):return [dict(row)for row in conn.execute('SELECT id,workspace_id,available,held FROM credit_lots ORDER BY id')]


def wallet(conn):return dict(conn.execute("SELECT COALESCE(sum(available) FILTER(WHERE NOT frozen AND(expires_at IS NULL OR expires_at>now())),0) available,COALESCE(sum(held),0) held FROM credit_lots WHERE workspace_id=%s",(WORKSPACE,)).fetchone())


def snapshot(conn):
 from psycopg import sql
 tables={};total=0
 catalog=conn.execute("SELECT c.oid,c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p') ORDER BY c.relname").fetchall()
 need(1<=len(catalog)<=100,'BOUNDED_PUBLIC_TABLE_INVENTORY')
 for table in catalog:
  name=table['relname'];need(re.fullmatch('[a-z][a-z0-9_]{0,62}',name),'SCOPED_TABLE_NAME')
  columns=conn.execute('SELECT a.attname FROM pg_index i CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY k(attnum,n) JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.attnum WHERE i.indrelid=%s AND i.indisprimary ORDER BY k.n',(table['oid'],)).fetchall()
  primary=[row['attname']for row in columns];need(primary,'PRIMARY_KEY_REQUIRED_FOR_ROW_PRESERVATION')
  query=sql.SQL('SELECT to_jsonb(t)::text body,(to_jsonb(t)-%s::text[])::text stable FROM public.{} t').format(sql.Identifier(name))
  rows={}
  with conn.cursor()as cursor:
   cursor.execute(query,(MUTABLE.get(name,[]),))
   for item in cursor:
    total+=1;need(total<=200000 and len(item['body'].encode())<=16*1024**2,'BOUNDED_ROW_INVENTORY')
    value=strict(item['body']);key=digest([value[k]for k in primary]);need(key not in rows,'DUPLICATE_PRIMARY_IDENTITY')
    rows[key]={'whole_row_sha256':sha(item['body'].encode()),'stable_row_sha256':sha(item['stable'].encode())}
  tables[name]={'primary_key':primary,'mutable_columns':MUTABLE.get(name,[]),'rows':rows,'count':len(rows)}
 return tables


def preservation(before,after):
 need(set(before)==set(after),'PUBLIC_TABLE_SET_CHANGED');new={};changed={}
 for name,table in before.items():
  current=after[name];need(table['primary_key']==current['primary_key']and table['mutable_columns']==current['mutable_columns']==MUTABLE.get(name,[]),'ROW_IDENTITY_OR_MUTABLE_POLICY_CHANGED')
  oldrows=table['rows'];newrows=current['rows'];need(set(oldrows)<=set(newrows),'ORIGINAL_ROW_REMOVED_'+name)
  altered=[]
  for key,row in oldrows.items():
   need(newrows[key]['stable_row_sha256']==row['stable_row_sha256'],'ORIGINAL_ROW_CONTENT_CHANGED_'+name)
   if newrows[key]['whole_row_sha256']!=row['whole_row_sha256']:altered.append(key)
  additions=set(newrows)-set(oldrows);need(not additions or name in NEW_TABLES,'UNEXPECTED_NEW_ROWS_'+name)
  new[name]=sorted(additions);changed[name]=altered
 return new,changed


def new_rows(conn,name,before):
 from psycopg import sql
 table=before['tables'][name];result=[]
 for item in conn.execute(sql.SQL('SELECT to_jsonb(t)::text body FROM public.{} t').format(sql.Identifier(name))):
  value=strict(item['body']);key=digest([value[k]for k in table['primary_key']])
  if key not in table['rows']:result.append(value)
 return result


def one(conn,table,key,value):
 from psycopg import sql
 rows=conn.execute(sql.SQL('SELECT * FROM public.{} WHERE {}=%s').format(sql.Identifier(table),sql.Identifier(key)),(value,)).fetchall()
 need(len(rows)==1,'EXACT_ONE_'+table.upper());return dict(rows[0])

