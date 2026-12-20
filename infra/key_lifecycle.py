"""Audit key references before local rotation/retirement; never prints key bytes."""
import argparse,json,struct,os
from collections import Counter
from pathlib import Path
from services.api import config
from services.api.crypto import Keyring,MAGIC,MAX_HEADER
from services.api.db import transaction,audit

# Every retained authenticated JSON envelope is a key dependency, including
# immutable scientific/engineering metadata after ordinary job content erasure.
# Paths are fixed server identifiers; no caller-selected SQL is accepted.
ENCRYPTED_DB_FIELDS=(
    ('assets','metadata','encryption'),
    ('safety_case_events','reason_ciphertext',None),
    ('quarantined_results','result_ciphertext',None),
    ('research_stages','result_ciphertext',None),
    ('model_lab_reviews','notes_ciphertext',None),
    ('model_lab_source_reviews','assessment_ciphertext',None),
    ('model_lab_campaign_assessments','content','attestation_ciphertext'),
    ('model_lab_campaign_safety_scans','protected_evidence',None),
    ('model_lab_phase_collections','attestation',None),
    ('model_lab_phase_intents','receipt',None),
    ('model_lab_phase_worker_receipts','receipt',None),
    ('model_lab_scanner_phase_collections','attestation',None),
    ('model_lab_scanner_phase_intents','receipt',None),
    ('model_lab_coordinator_collections','attestation',None),
    ('model_lab_coordinator_intents','receipt',None),
    ('model_lab_coordinator_worker_receipts','receipt',None),
    ('model_lab_scanner_bootstrap_collections','attestation',None),
    ('model_lab_scanner_bootstrap_intents','receipt',None),
    ('model_lab_comparison_bootstraps','attestation',None),
    ('model_lab_comparison_bootstraps','receipt',None),
    ('model_lab_comparison_bootstrap_phases','receipt',None),
    ('model_lab_critical_bootstrap_collections','attestation',None),
    ('model_lab_critical_bootstrap_collections','receipt',None),
    ('model_lab_critical_bootstrap_scan_intents','receipt',None),
    ('model_lab_critical_bootstrap_scans','protected_evidence',None),
    ('model_lab_metric_executions','receipt',None),
    ('model_lab_qualification_collections','attestation',None),
    ('model_lab_qualification_collections','receipt',None),
    ('model_lab_qualification_pairs','receipt',None),
)

def inventory(*,object_root=None,backup_root=None,keyrings=None,log_root=None):
    references=Counter();invalid=0;backups=0;seen=set()
    for kind,root in [('objects',Path(object_root or config.DATA_ROOT/'objects')),('backups',Path(backup_root or config.DATA_ROOT/'backups')),('custody',config.DATA_ROOT)]:
        if not root.exists():continue
        for path in root.rglob('*.enc' if kind=='custody' else '*'):
            if not path.is_file() or path.is_symlink() or path.resolve() in seen:continue
            seen.add(path.resolve())
            with path.open('rb') as stream:
                if stream.read(8)!=MAGIC:continue
                try:
                    length=struct.unpack('>I',stream.read(4))[0]
                    if not 1<=length<=MAX_HEADER:raise ValueError()
                    value=json.loads(stream.read(length));key=value['key_id']
                    if not isinstance(key,str):raise ValueError()
                    references[key]+=1
                    if kind in {'backups','custody'}:backups+=1
                except Exception:invalid+=1
    with transaction() as conn:
        for table,column,path in ENCRYPTED_DB_FIELDS:
            if not conn.execute('SELECT to_regclass(%s) name',(table,)).fetchone()['name']:continue
            from psycopg import sql
            envelope=sql.SQL('{}->{}').format(sql.Identifier(column),sql.Literal(path)) if path else sql.Identifier(column)
            expression=sql.SQL("{}->>'key_id'").format(envelope)
            malformed=sql.SQL("{} IS NOT NULL AND (jsonb_typeof({} )<>'object' OR jsonb_typeof({}->'key_id') IS DISTINCT FROM 'string' OR {}='')").format(envelope,envelope,envelope,expression)
            rows=conn.execute(sql.SQL('SELECT {} key_id,count(*) n,count(*) FILTER(WHERE {}) invalid FROM {} GROUP BY 1').format(expression,malformed,sql.Identifier(table))).fetchall()
            for row in rows:
                invalid+=row['invalid']
                if row['key_id']:references[row['key_id']]+=row['n']
    root=Path(log_root or config.DATA_ROOT/'logs')
    spools=set(root.glob('*.enc*')) if root.exists() else set()
    configured=os.getenv('TULSHE_OTEL_ENCRYPTED_TRACE_FILE')
    if configured:
        path=Path(configured)
        spools.update(path.parent.glob(path.name+'*'))
    for spool in spools:
        if not spool.is_file() or spool.is_symlink():continue
        with spool.open('rb') as stream:
            for line in stream:
                try:
                    if len(line)>1048576:raise ValueError()
                    record=json.loads(line)
                    if record.get('version')!=1 or not isinstance(record.get('key_id'),str) or not record.get('ciphertext'):raise ValueError()
                    references[record['key_id']]+=1
                except (ValueError,TypeError,AttributeError):invalid+=1
    available=set()
    for path in keyrings or []:available.update(Keyring(path).read()[1])
    unknown=sorted(set(references)-available) if keyrings else None
    return {'key_reference_counts':dict(sorted(references.items())),'unknown_key_reference_ids':unknown,'invalid_encrypted_headers':invalid,'retained_encrypted_backups':backups,'scope':'Current objects,backup envelopes,encrypted trace spools and encrypted database records; backup inner-record archives and independent lineage/payment/signing keys require separate recovery custody.'}

def retire(path,key_id,*,object_root=None,backup_root=None):
    snapshot=inventory(object_root=object_root,backup_root=backup_root)
    if snapshot['key_reference_counts'].get(key_id,0) or snapshot['invalid_encrypted_headers'] or snapshot['retained_encrypted_backups']:raise ValueError('Key remains referenced or retained backups require an independent inner-record/key-archive recovery audit')
    with transaction() as conn:
        active=conn.execute("SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchone()['n']
        uploads=conn.execute("SELECT count(*) n FROM assets WHERE status IN ('uploading','scanning')").fetchone()['n']
        if active or uploads:raise ValueError('Drain jobs and uploads and quiesce all encrypted-record writers before key retirement')
        # A bounded ModelLab parent can be encrypting its prospective profile
        # before its first job exists. It is not quiescent merely because the
        # ordinary job queue is empty.
        for table,predicate in [('model_lab_experiments',"status IN ('queued','running','cancel_requested') OR cleanup_only OR recovery_required"),
                                ('model_lab_campaign_runs',"status IN ('queued','running','cancel_requested')"),
                                ('model_lab_coordinator_intents',"status='started'"),
                                ('model_lab_scanner_bootstrap_intents',"status='started'"),
                                ('model_lab_comparison_bootstraps',"status IN ('queued','running')"),
                                ('model_lab_comparison_bootstrap_phases',"status='started'"),
                                ('model_lab_critical_bootstrap_collections',"status IN ('pending','claimed','scanning','input_allowed','preparing','running')"),
                                ('model_lab_critical_bootstrap_scan_intents',"status='started'"),
                                ('model_lab_metric_executions',"status='started'"),
                                ('model_lab_qualification_collections',"status IN ('queued','running')"),
                                ('model_lab_qualification_pairs',"status IN ('started','queued')")]:
            if not conn.execute('SELECT to_regclass(%s) name',(table,)).fetchone()['name']:continue
            from psycopg import sql
            pending=conn.execute(sql.SQL('SELECT count(*) n FROM {} WHERE ').format(sql.Identifier(table))+sql.SQL(predicate)).fetchone()['n']
            if pending:raise ValueError('Quiesce ModelLab parents and their encrypted phase writers before key retirement')
    result=Keyring(path).retire(key_id,verified_no_references=True)
    with transaction() as conn:audit(conn,None,None,'operations.encryption_key_retired',key_id,{'verified_current_references':0})
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['inventory','rotate','retire']);parser.add_argument('--keyring',required=True);parser.add_argument('--archive-keyring',action='append',default=[]);parser.add_argument('--key-id');args=parser.parse_args()
    if args.action=='inventory':result=inventory(keyrings=[args.keyring,*args.archive_keyring])
    elif args.action=='rotate':
        result=Keyring(args.keyring).rotate()
        with transaction() as conn:audit(conn,None,None,'operations.encryption_key_rotated',result['active_key_id'],{'previous_key_id':result['previous_key_id']})
    else:
        if not args.key_id:parser.error('--key-id is required for retirement')
        result=retire(args.keyring,args.key_id)
    print(json.dumps(result,indent=2))
