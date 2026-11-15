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
    monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(tmp_path/'lineage'))
    try:
        from services.api.db import migrate
        migrate()
        with psycopg.connect(isolated) as conn:
            # Full migrations include ancillary maintenance dependencies. Every
            # fixture remains isolated; no shared rows or files are reset.
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES('qa','Independent cleanup','free')")
            conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('qa-project','qa','Independent cleanup')")
            for index in range(101):
                conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at,metadata) VALUES(%s,'qa','qa-project','expired','synthetic.txt','text/plain',0,'synthetic',%s,'2000-01-01','{\"cleaned\":true}')", (f"already-cleaned-{index}", f"qa/already-cleaned-{index}"))
            for index in range(101):
                key = f"qa/expired-{index}"
                path = tmp_path / "objects" / key
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"Synthetic cleanup fixture")
                conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,expires_at) VALUES(%s,'qa','qa-project','expired','synthetic.txt','text/plain',25,'synthetic',%s,'2000-01-01')", (f"expired-{index}", key))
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
