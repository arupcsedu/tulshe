"""Actual local PostgreSQL epoch-fence drill in a disposable schema.

This proves shared-database financial writer fencing. It cannot prove physical
old-primary isolation or multi-region consensus after a database split brain.
"""
from concurrent.futures import ThreadPoolExecutor
import argparse,json,os,secrets,subprocess,time
from pathlib import Path
import psycopg
from psycopg import sql
from fastapi import HTTPException
from services.api import config,billing,operations
from services.api.db import migrate,transaction

def exercise(output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);original=config.DATABASE_URL;schema='fence_drill_'+secrets.token_hex(8);started=time.monotonic()
    with psycopg.connect(original,autocommit=True) as conn:conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    config.DATABASE_URL=psycopg.conninfo.make_conninfo(original,options='-csearch_path='+schema)
    previous={name:os.environ.get(name) for name in ('TULSHE_WRITER_FENCE_REQUIRED','TULSHE_WRITER_CELL','TULSHE_WRITER_EPOCH')}
    os.environ.update(TULSHE_WRITER_FENCE_REQUIRED='1',TULSHE_WRITER_CELL='cellA',TULSHE_WRITER_EPOCH='1')
    try:
        migrate()
        with transaction() as conn:
            conn.execute("INSERT INTO users(id,email,name,is_staff) VALUES('operator','operator@example.test','Synthetic operator',true)")
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('wallet','Synthetic failover wallet','creator')")
            conn.execute("UPDATE operations_writer_fence SET active_cell='cellA',epoch=1,lease_until=now()+interval '5 minutes' WHERE id=1")
        def attempt(item):
            cell,epoch,origin=item
            try:
                with transaction() as conn:
                    operations.check_writer(conn,cell,epoch)
                    billing.grant(conn,'wallet','paid',1,origin)
                return 'accepted'
            except HTTPException as error:
                if error.status_code!=503:raise
                return 'fenced'
        with ThreadPoolExecutor(max_workers=4) as pool:before=list(pool.map(attempt,[('cellA',1,'before:'+str(i)) for i in range(10)]))
        with transaction() as conn:promoted=operations.promote_writer(conn,cell='cellB',expected_epoch=1,minutes=5,operator_id='operator')
        os.environ.update(TULSHE_WRITER_CELL='cellB',TULSHE_WRITER_EPOCH='2')
        with ThreadPoolExecutor(max_workers=8) as pool:
            after=list(pool.map(attempt,[('cellA',1,'stale:'+str(i)) for i in range(10)]+[('cellB',2,'current:'+str(i)) for i in range(10)]))
        replay=attempt(('cellB',2,'current:0'))
        with transaction() as conn:
            total=conn.execute('SELECT sum(available) n FROM credit_lots').fetchone()['n']
            lots=conn.execute('SELECT count(*) n FROM credit_lots').fetchone()['n']
            unbalanced=conn.execute('SELECT count(*) n FROM (SELECT journal_id FROM postings GROUP BY journal_id HAVING sum(credits)<>0) x').fetchone()['n']
            drift=conn.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available')").fetchone()['n']
            conn.execute("UPDATE operations_writer_fence SET lease_until=now()-interval '1 second' WHERE id=1")
        expired=attempt(('cellB',2,'expired'))
        result={'status':'PASS' if before.count('accepted')==10 and after[:10].count('fenced')==10 and after[10:].count('accepted')==10 and expired=='fenced' and total==20 and lots==20 and unbalanced==0 and drift==0 else 'FAIL','profile':'local-postgresql-writer-failover','source_sha':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'primary_accepted':before.count('accepted'),'old_epoch_fenced':after[:10].count('fenced'),'new_epoch_accepted':after[10:].count('accepted'),'duplicate_grant_replayed':replay,'expired_lease_fenced':expired=='fenced','credit_total':int(total),'credit_lots':lots,'unbalanced_journals':unbalanced,'wallet_projection_drift':drift,'wall_seconds':time.monotonic()-started,'source_application_tables_modified':False,'regional_wal_fencing_qualified':False}
        (output/'writer-failover.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
        if result['status']!='PASS':raise RuntimeError('Local writer fencing drill failed')
        return result
    finally:
        config.DATABASE_URL=original
        for name,value in previous.items():
            if value is None:os.environ.pop(name,None)
            else:os.environ[name]=value
        with psycopg.connect(original,autocommit=True) as conn:conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='infra/evidence/p5');args=parser.parse_args();exercise(args.output)
