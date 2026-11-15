"""Exercise a real PostgreSQL snapshot/restore without modifying the source DB."""
import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from services.api import config

TABLES=["schema_migrations","users","external_identities","oidc_code_uses","oidc_flows","workspaces","memberships","sessions","projects","project_history","assets","quotes","jobs","job_events","outbox","credit_lots","reservations","journals","postings","purchases","purchase_events","fiat_events","audit","policy_reports"]

def counts(conn):return {name:conn.execute(sql.SQL("SELECT count(*) n FROM {}").format(sql.Identifier(name))).fetchone()["n"] for name in TABLES}

def exercise(container,output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    scratch="tulshe_restore_"+secrets.token_hex(6)
    dump=config.DATA_ROOT/"backups"/(scratch+".dump");dump.parent.mkdir(parents=True,exist_ok=True)
    with psycopg.connect(config.DATABASE_URL,row_factory=dict_row) as source:
        source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot=source.execute("SELECT pg_export_snapshot() AS id").fetchone()["id"]
        expected=counts(source)
        with dump.open("wb") as stream:
            subprocess.run(["docker","exec",container,"pg_dump","-U","tulshe","-d","tulshe","--no-owner","--no-acl","--format=custom",f"--snapshot={snapshot}"],stdout=stream,check=True)
    with psycopg.connect(config.DATABASE_URL,autocommit=True) as admin:admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(scratch)))
    try:
        with dump.open("rb") as stream:subprocess.run(["docker","exec","-i",container,"pg_restore","-U","tulshe","-d",scratch,"--no-owner","--no-acl","--exit-on-error"],stdin=stream,check=True)
        params=psycopg.conninfo.conninfo_to_dict(config.DATABASE_URL);params["dbname"]=scratch
        with psycopg.connect(**params,row_factory=dict_row) as restored:
            actual=counts(restored)
            invalid=restored.execute("SELECT count(*) n FROM (SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING COALESCE(sum(p.credits),0)<>0 OR count(p.id)<2) x").fetchone()["n"]
            drift=restored.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()["n"]
            missing_pins=restored.execute("SELECT count(*) n FROM jobs WHERE payload->>'release_id' IS NULL").fetchone()["n"]
        result={"status":"PASS" if expected==actual and invalid==0 and drift==0 and missing_pins==0 else "FAIL","environment":"local PostgreSQL17.6 snapshot/restore; no regional failover qualification","source_sha":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),"expected_counts":expected,"restored_counts":actual,"unbalanced_journals":invalid,"wallet_projection_drift":drift,"jobs_missing_pins":missing_pins,"scratch_database":scratch,"dump_bytes":dump.stat().st_size,"source_modified":False}
        (output/"backup-restore.json").write_text(json.dumps(result,indent=2)+"\n")
        print(json.dumps(result,indent=2))
        if result["status"]!="PASS":raise RuntimeError("Restore invariant check failed")
    finally:
        with psycopg.connect(config.DATABASE_URL,autocommit=True) as admin:admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(scratch)))

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--container",default="tulshe-postgres");parser.add_argument("--output",default="artifacts/operations")
    args=parser.parse_args();exercise(args.container,args.output)
