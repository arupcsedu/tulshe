"""D1 bounded cleanup in an isolated PostgreSQL schema and temporary filesystem."""

from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo


def test_cleanup_drains_101_expired_assets_and_skips_previously_cleaned_rows(verification_dsn, tmp_path, monkeypatch):
    from services.api import config
    from services.api.cleanup import cleanup
    schema = f"qa_cleanup_{uuid4().hex}"
    with psycopg.connect(verification_dsn) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {} ").format(sql.Identifier(schema)))
    isolated = make_conninfo(verification_dsn, options=f"-csearch_path={schema}")
    monkeypatch.setattr(config, "DATABASE_URL", isolated)
    monkeypatch.setattr(config, "DATA_ROOT", tmp_path)
    monkeypatch.setenv("TULSHE_STORAGE_BACKEND", "local")
    try:
        with psycopg.connect(isolated) as conn:
            # Narrow independent tables match the maintenance boundary. No shared
            # asset metadata, files, financial records or database are reset.
            conn.execute("CREATE TABLE assets(id text PRIMARY KEY,workspace_id text,project_id text,status text,object_key text,expires_at timestamptz,metadata jsonb NOT NULL DEFAULT '{}')")
            conn.execute("CREATE TABLE upload_sessions(asset_id text PRIMARY KEY,transport_cleaned boolean DEFAULT false,state text,expires_at timestamptz)")
            conn.execute("CREATE TABLE jobs(id text PRIMARY KEY,payload jsonb,updated_at timestamptz)")
            conn.execute("CREATE TABLE runtime_purges(job_id text PRIMARY KEY,workspace_id text,route text,state text,attempts integer,updated_at timestamptz,last_error_class text)")
            conn.execute("CREATE TABLE safety_cases(id text PRIMARY KEY,workspace_id text,job_id text,asset_id text,status text,expires_at timestamptz)")
            conn.execute("CREATE TABLE audit(id text PRIMARY KEY,workspace_id text,user_id text,action text,resource_id text,detail jsonb)")
            for index in range(101):
                conn.execute("INSERT INTO assets(id,workspace_id,status,object_key,expires_at,metadata) VALUES(%s,'qa','expired',%s,'2000-01-01','{\"cleaned\":true}')", (f"already-cleaned-{index}", f"qa/already-cleaned-{index}"))
            for index in range(101):
                key = f"qa/expired-{index}"
                path = tmp_path / "objects" / key
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"Synthetic cleanup fixture")
                conn.execute("INSERT INTO assets(id,workspace_id,status,object_key,expires_at) VALUES(%s,'qa','expired',%s,'2000-01-01')", (f"expired-{index}", key))
        assert cleanup() == 100
        assert len(list((tmp_path / "objects/qa").glob("expired-*"))) == 1
        assert cleanup() == 1
        assert not list((tmp_path / "objects/qa").glob("expired-*"))
        assert cleanup() == 0
        with psycopg.connect(isolated) as conn:
            assert conn.execute("SELECT count(*) FROM audit WHERE action='asset.cleaned'").fetchone()[0] == 101
            assert conn.execute("SELECT count(*) FROM assets WHERE metadata->>'cleaned'='true'").fetchone()[0] == 202
    finally:
        with psycopg.connect(verification_dsn) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
