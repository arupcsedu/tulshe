from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import uuid
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from . import config

def now():
    return datetime.now(timezone.utc)

def uid(prefix):
    return f"{prefix}_{uuid.uuid4().hex}"

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()

def jsonb(value):
    return Jsonb(value)

@contextmanager
def transaction():
    with psycopg.connect(config.DATABASE_URL, row_factory=dict_row) as conn:
        with conn.transaction():
            yield conn

def migrate():
    with transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(7092121)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations(version text primary key, applied_at timestamptz not null default now())")
        for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
            if not conn.execute("SELECT 1 FROM schema_migrations WHERE version=%s", (path.name,)).fetchone():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (path.name,))

def audit(conn, workspace_id, user_id, action, resource_id=None, detail=None):
    conn.execute("INSERT INTO audit(id,workspace_id,user_id,action,resource_id,detail) VALUES (%s,%s,%s,%s,%s,%s)",
                 (uid("audit"), workspace_id, user_id, action, resource_id, jsonb(detail or {})))
