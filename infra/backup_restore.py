"""Real encrypted PostgreSQL snapshot/restore without modifying the source DB."""
import argparse,json,os,secrets,subprocess,tempfile,time
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from services.api import config
from services.api.crypto import Keyring,create_keyring,encrypt_file,plaintext_temp

def counts(conn):
    names=[row['table_name'] for row in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema() AND table_type='BASE TABLE' ORDER BY table_name").fetchall()]
    return {name:conn.execute(sql.SQL('SELECT count(*) n FROM {}').format(sql.Identifier(name))).fetchone()['n'] for name in names}

def exercise(container,output,keyring_path=None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    scratch='tulshe_restore_'+secrets.token_hex(6);started=time.monotonic()
    configured=keyring_path or os.getenv('TULSHE_CRYPTO_KEYRING_FILE')
    ring_path=Path(configured) if configured else config.DATA_ROOT/'backup-keyring.json'
    if not ring_path.exists():
        if configured or config.PROFILE!='cpu-dev':raise ValueError('A mounted recoverable backup keyring is required')
        create_keyring(ring_path)
    ring=Keyring(ring_path);ring.read()
    dump=config.DATA_ROOT/'backups'/(scratch+'.dump.enc');dump.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    params=psycopg.conninfo.conninfo_to_dict(config.DATABASE_URL);source_name=params.get('dbname','tulshe');database_user=params.get('user','tulshe')
    temporary_root=Path(os.getenv('TULSHE_PLAINTEXT_TMPDIR','/dev/shm/tulshe'));temporary_root.mkdir(parents=True,exist_ok=True,mode=0o700)
    if temporary_root.stat().st_mode & 0o077:raise ValueError('Backup plaintext scratch must be private tmpfs')
    descriptor,temporary_name=tempfile.mkstemp(prefix='backup-',dir=temporary_root);os.close(descriptor);plain=Path(temporary_name)
    with psycopg.connect(config.DATABASE_URL,row_factory=dict_row) as source:
        source.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        snapshot=source.execute('SELECT pg_export_snapshot() AS id').fetchone()['id'];expected=counts(source)
        try:
            with plain.open('wb') as stream:subprocess.run(['docker','exec',container,'pg_dump','-U',database_user,'-d',source_name,'--no-owner','--no-acl','--format=custom',f'--snapshot={snapshot}'],stdout=stream,check=True)
            encrypted=encrypt_file(plain,dump,context='database-backup:'+scratch,keyring=ring)
        finally:plain.unlink(missing_ok=True)
    with psycopg.connect(config.DATABASE_URL,autocommit=True) as admin:admin.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(scratch)))
    try:
        with plaintext_temp(dump,context='database-backup:'+scratch,keyring=ring,max_bytes=1024*1024*1024) as restored_dump:
            with restored_dump.open('rb') as stream:subprocess.run(['docker','exec','-i',container,'pg_restore','-U',database_user,'-d',scratch,'--no-owner','--no-acl','--exit-on-error'],stdin=stream,check=True)
        params['dbname']=scratch
        with psycopg.connect(**params,row_factory=dict_row) as restored:
            actual=counts(restored)
            invalid=restored.execute('SELECT count(*) n FROM (SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING COALESCE(sum(p.credits),0)<>0 OR count(p.id)<2) x').fetchone()['n']
            drift=restored.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n']
            missing_pins=restored.execute("SELECT count(*) n FROM jobs WHERE payload->>'release_id' IS NULL").fetchone()['n']
        result={'status':'PASS' if expected==actual and invalid==0 and drift==0 and missing_pins==0 else 'FAIL','environment':'local PostgreSQL17.6 encrypted snapshot/restore; no regional failover qualification','source_sha':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'expected_counts':expected,'restored_counts':actual,'unbalanced_journals':invalid,'wallet_projection_drift':drift,'jobs_missing_pins':missing_pins,'scratch_database':scratch,'dump_bytes':dump.stat().st_size,'source_modified':False,'backup_encryption':encrypted,'plaintext_persisted_on_disk':False,'restore_wall_seconds':time.monotonic()-started,'regional_rpo_rto_qualified':False}
        (output/'backup-restore.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
        if result['status']!='PASS':raise RuntimeError('Restore invariant check failed')
        return result
    finally:
        with psycopg.connect(config.DATABASE_URL,autocommit=True) as admin:admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(scratch)))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--container',default='tulshe-postgres');parser.add_argument('--output',default='artifacts/operations');parser.add_argument('--keyring')
    args=parser.parse_args();exercise(args.container,args.output,args.keyring)
