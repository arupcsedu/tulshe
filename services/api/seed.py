"""Repeatable local fixtures; grants are deduplicated through immutable origins."""
from datetime import timedelta
from . import config
from .db import transaction, migrate, now
from .billing import grant

def seed():
    if config.PROFILE!="cpu-dev":
        raise RuntimeError("Synthetic identities may only be seeded in cpu-dev")
    migrate()
    with transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(7092122)")
        for ident,email,name in [("user_alice","alice@example.test","Alice Rivera"),("user_bob","bob@example.test","Bob Chen"),("user_viewer","viewer@example.test","Sam Lee")]:
            conn.execute("INSERT INTO users(id,email,name) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(ident,email,name))
        conn.execute("INSERT INTO users(id,email,name,is_staff) VALUES('user_operator','operator@example.test','Local Operations',true) ON CONFLICT DO NOTHING")
        for ident,name,plan,user,role in [("workspace_alpha","Rivera Studio","creator","user_alice","owner"),("workspace_beta","Field Notes","free","user_bob","owner")]:
            conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(ident,name,plan))
            conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(ident,user,role))
            grant(conn,ident,"allowance",config.PLANS[plan]["credits"],f"seed:{ident}:allowance",now()+timedelta(days=30))
        grant(conn,"workspace_alpha","paid",1000,"seed:workspace_alpha:paid")
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspace_alpha','user_viewer','viewer') ON CONFLICT DO NOTHING")

if __name__=="__main__":
    seed()
    print("Migrated PostgreSQL and seeded cpu-dev fixtures (existing data preserved).")
