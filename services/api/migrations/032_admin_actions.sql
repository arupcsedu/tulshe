CREATE TABLE admin_actions (
 id text PRIMARY KEY,
 operator_id text NOT NULL REFERENCES users(id),
 session_hash text NOT NULL REFERENCES sessions(token_hash),
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 kind text NOT NULL,
 parameters jsonb NOT NULL,
 state text NOT NULL CHECK(state IN ('queued','running','completed','failed','cancelled')),
 cancellable boolean NOT NULL DEFAULT true,
 cancel_requested boolean NOT NULL DEFAULT false,
 lease_token text,
 lease_until timestamptz,
 result jsonb,
 error_code text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(operator_id,idempotency_key)
);
CREATE INDEX admin_actions_pending ON admin_actions(state,created_at);
CREATE TABLE cache_invalidations (
 id text PRIMARY KEY,
 event_key text NOT NULL UNIQUE,
 workspace_id text,
 release_id text,
 reason text NOT NULL,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','done')),
 attempts integer NOT NULL DEFAULT 0,
 last_error_class text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 CHECK(workspace_id IS NOT NULL OR release_id IS NOT NULL)
);
