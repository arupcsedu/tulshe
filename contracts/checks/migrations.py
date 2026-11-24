#!/usr/bin/env python3
"""Real PostgreSQL prefix→head and prior SQL read/write compatibility.

Creates and drops only uniquely named disposable databases. Never downgrades
or mutates the running application database. No model/provider calls.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import argparse
import hashlib
import json
from pathlib import Path
import sys
import uuid
from unittest.mock import patch

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from services.api import config, db

MIGRATIONS = ROOT / "services/api/migrations"
FIXTURE = Path(__file__).with_suffix("") / "previous-app.sql"


@contextmanager
def disposable_database(base):
    name = "tulshe_contract_" + uuid.uuid4().hex
    info = conninfo_to_dict(base)
    info["dbname"] = "postgres"
    with psycopg.connect(make_conninfo(**info), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            info["dbname"] = name
            yield make_conninfo(**info)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def snapshot(conn):
    # Explicit prior-column projections prove compatibility; SELECT * would
    # accidentally couple old consumers to additive column positions.
    queries = {
        "projects":"SELECT id,workspace_id,name,revision,archived FROM projects ORDER BY id",
        "assets":"SELECT id,workspace_id,project_id,status,filename,size_bytes,checksum,object_key FROM assets ORDER BY id",
        "quotes":"SELECT id,workspace_id,user_id,project_id,payload FROM quotes ORDER BY id",
        "jobs":"SELECT id,workspace_id,project_id,quote_id,payload,state,charge_state,max_credits,charged_credits,released_credits,event_cursor,output_text FROM jobs ORDER BY id",
        "events":"SELECT job_id,sequence,type,data FROM job_events ORDER BY job_id,sequence",
        "lots":"SELECT id,workspace_id,source,available,held,expires_at FROM credit_lots ORDER BY id",
        "postings":"SELECT journal_id,lot_id,account,credits FROM postings ORDER BY id",
        "purchases":"SELECT transaction_id,workspace_id,channel,sku,status,credits,currency,amount_minor FROM purchases ORDER BY transaction_id",
        "memberships":"SELECT workspace_id,user_id,role FROM memberships ORDER BY user_id",
    }
    return {key:conn.execute(query).fetchall() for key,query in queries.items()}


def denied(conn, query):
    try:
        with conn.transaction(): conn.execute(query)
    except psycopg.Error: return
    raise AssertionError("Protected prior data mutation was accepted")


def check_prefix(base, prefix, paths):
    with disposable_database(base) as dsn:
        with psycopg.connect(dsn, row_factory=dict_row) as conn:
            conn.execute("CREATE TABLE schema_migrations(version text primary key,applied_at timestamptz not null default now())")
            for path in paths:
                if path.name > prefix: break
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)",(path.name,))
            conn.execute(FIXTURE.read_text())
            if prefix.startswith("001"):
                conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES ('compat_alpha','compat_viewer','billing-manager') ON CONFLICT(workspace_id,user_id) DO UPDATE SET role=excluded.role")
            prior = snapshot(conn)
        # Run the actual production migration entry point, including its
        # advisory lock, transaction and history behavior. Two callers race.
        with patch.object(config,"DATABASE_URL",dsn):
            with ThreadPoolExecutor(max_workers=2) as executor:
                list(executor.map(lambda _:db.migrate(),range(2)))
            db.migrate()
        with psycopg.connect(dsn,row_factory=dict_row) as conn:
            upgraded = snapshot(conn)
            if prefix.startswith("001"):
                next(row for row in prior["memberships"] if row["user_id"]=="compat_viewer")["role"]="billing_manager"
            assert upgraded == prior, "Prior canonical/financial data changed during upgrade"
            assert [r["version"] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")] == [p.name for p in paths]
            assert conn.execute("SELECT count(*) AS n FROM resource_pools").fetchone()["n"]==10
            assert conn.execute("SELECT max_admitted_gpu_millis,policy_version FROM resource_pools WHERE id='gpu-image'").fetchone()=={'max_admitted_gpu_millis':6000000,'policy_version':'local-capacity-v2-long-native'}
            assert conn.execute("SELECT count(*) AS n FROM job_capacity").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM execution_leases").fetchone()["n"]==0, "Historical intervals must not be fabricated by an upgrade"
            assert conn.execute("SELECT count(*) AS n FROM admin_actions").fetchone()['n']==0
            assert conn.execute("SELECT count(*) AS n FROM cache_invalidations").fetchone()['n']==0
            conn.execute("INSERT INTO sessions(token_hash,user_id,csrf_token,expires_at) VALUES(%s,'compat_alice',%s,now()+interval '1 hour')",('1'*64,'synthetic-compat-csrf'))
            conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state) VALUES('compat_action','compat_alice',%s,'compat-key','request-hash','training.verify','{}','queued')",('1'*64,))
            assert conn.execute("SELECT cancellable,cancel_requested,lease_until FROM admin_actions WHERE id='compat_action'").fetchone()=={'cancellable':True,'cancel_requested':False,'lease_until':None}
            denied(conn,"UPDATE admin_actions SET state='unrecognized' WHERE id='compat_action'")
            denied(conn,"INSERT INTO admin_actions SELECT 'compat_duplicate',operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state,cancellable,cancel_requested,lease_token,lease_until,result,error_code,created_at,updated_at FROM admin_actions WHERE id='compat_action'")
            conn.execute("INSERT INTO cache_invalidations(id,event_key,workspace_id,reason) VALUES('compat_cache','compat:event','compat_alpha','source_deleted')")
            denied(conn,"INSERT INTO cache_invalidations(id,event_key,reason) VALUES('compat_unscoped','compat:unscoped','source_deleted')")
            assert conn.execute("SELECT allowance_issued FROM users WHERE id='compat_alice'").fetchone()["allowance_issued"] is False
            # New writer persists a new field; then the frozen prior writer
            # changes only old columns. It must not erase new canonical state.
            conn.execute("UPDATE projects SET timeline=%s::jsonb,is_archived=true WHERE id='compat_project'",('{"clips":[],"captions":[],"width":640,"height":480}',))
            conn.execute("UPDATE projects SET name='Prior writer after rollback',revision=revision+1 WHERE id='compat_project'")
            conn.execute("INSERT INTO project_history(project_id,revision,snapshot) VALUES ('compat_project',2,'{\"name\":\"Prior writer after rollback\"}')")
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES ('compat_old_writer_project','compat_alpha','Old writer insert on new schema')")
            conn.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES ('compat_rollback_journal','compat_alpha','compat-old-write','adjustment')")
            conn.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES ('compat_rollback_journal','compat_lot','wallet',-1),('compat_rollback_journal',null,'consumed',1)")
            conn.execute("UPDATE credit_lots SET available=available-1 WHERE id='compat_lot'")
            conn.execute("INSERT INTO purchases(transaction_id,workspace_id,user_id,channel,sku,status,credits,amount_minor) VALUES ('compat_rollback_purchase','compat_alpha','compat_alice','fixture','credits_1000','pending',0,0)")
        with psycopg.connect(dsn,row_factory=dict_row) as conn:
            row=conn.execute("SELECT name,revision,timeline,is_archived FROM projects WHERE id='compat_project'").fetchone()
            assert row=={"name":"Prior writer after rollback","revision":2,"timeline":{"clips":[],"captions":[],"width":640,"height":480},"is_archived":True}
            assert conn.execute("SELECT timeline->>'width' AS width FROM projects WHERE id='compat_old_writer_project'").fetchone()["width"]=="1280"
            assert conn.execute("SELECT available FROM credit_lots WHERE id='compat_lot'").fetchone()["available"]==979
            assert conn.execute("SELECT cancel_at_period_end,fiat_verified FROM purchases WHERE transaction_id='compat_rollback_purchase'").fetchone()=={"cancel_at_period_end":False,"fiat_verified":True}
            assert all(r["balance"]==0 and r["entries"]==2 for r in conn.execute("SELECT journal_id,sum(credits) AS balance,count(*) AS entries FROM postings GROUP BY journal_id"))
            denied(conn,"UPDATE quotes SET payload=payload||'{\"max_credits\":21}'::jsonb WHERE id='compat_quote'")
            denied(conn,"UPDATE postings SET credits=credits+1 WHERE journal_id='compat_journal'")
            before_reupgrade=snapshot(conn)
        with patch.object(config,"DATABASE_URL",dsn): db.migrate()
        with psycopg.connect(dsn,row_factory=dict_row) as conn:
            assert snapshot(conn)==before_reupgrade, "Re-upgrade changed prior writer data"
        return {"prefix":prefix,"head":paths[-1].name,"applied_migrations":len(paths),
                "prior_data_preserved":True,"prior_reader_writer_on_head":True,"new_field_preserved_after_prior_write":True,
                "concurrent_upgrade":True,"idempotent_reupgrade":True,"financial_guards":True,
                "admin_action_constraints":True,"scoped_cache_outbox":True,
                "historical_execution_intervals_not_fabricated":True,
                "database_dropped_on_exit":True,"destructive_schema_downgrade":False}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    paths=sorted(MIGRATIONS.glob("*.sql"))
    assert paths[-1].name=="035_execution_leases.sql", "Review and explicitly extend compatibility head before claiming new migrations"
    with psycopg.connect(config.DATABASE_URL) as connection:
        server_version=connection.execute("SHOW server_version").fetchone()[0]
    rows=[check_prefix(config.DATABASE_URL,prefix,paths) for prefix in ["001_control_plane.sql","014_scheduler_lanes.sql","030_push.sql","031_resource_admission.sql","032_admin_actions.sql","033_long_native_capacity.sql","034_project_asset_pagination.sql"]]
    result={"status":"passed","postgresql":"actual disposable databases","postgresql_version":server_version,"cases":rows,
        "migration_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        "fixture_sha256":hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
        "rollback_scope":"Prior explicit SQL projections/inserts/updates remain compatible with additive head. This does not qualify an old application binary to enforce the new operational resource policy. Pause admissions/drain new-policy queues before an application rollback; never destructively down-migrate financial/canonical data."}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,sort_keys=True)+"\n")
    print("PASS: 7 real PostgreSQL prefixes →035; concurrent upgrade, prior reader/writer rollback, financial/admin/cache/capacity invariants, no fabricated lease history, idempotent re-upgrade; disposable databases dropped")

if __name__=="__main__": main()
