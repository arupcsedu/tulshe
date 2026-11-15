CREATE TABLE rights_withdrawals(
 id text PRIMARY KEY,
 event_key text NOT NULL UNIQUE,
 kind text NOT NULL CHECK(kind IN ('asset','account')),
 subject_id text NOT NULL,
 workspace_id text REFERENCES workspaces(id),
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','done')),
 attempts integer NOT NULL DEFAULT 0,
 last_error_class text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX rights_subject ON rights_withdrawals(kind,subject_id);
