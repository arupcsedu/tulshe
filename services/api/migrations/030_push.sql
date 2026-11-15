-- Push tokens are encrypted; secrets are one-way hashes. No customer content.
CREATE TABLE IF NOT EXISTS push_installations (
 installation_id uuid PRIMARY KEY,
 device_secret_hash text NOT NULL,
 binding_id uuid NOT NULL,
 revocation_secret_hash text NOT NULL,
 client_revision bigint NOT NULL CHECK(client_revision > 0),
 request_digest text NOT NULL,
 user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 session_hash text NOT NULL,
 platform text NOT NULL CHECK(platform IN ('ios','android')),
 app_id text NOT NULL,
 encrypted_token text,
 token_hash text,
 token_revision bigint NOT NULL DEFAULT 1,
 consent_version text NOT NULL,
 enabled boolean NOT NULL DEFAULT false,
 token_expires_at timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS push_active_token_unique
 ON push_installations(platform,app_id,token_hash) WHERE enabled AND token_hash IS NOT NULL;
CREATE TABLE IF NOT EXISTS push_scopes (
 installation_id uuid NOT NULL REFERENCES push_installations(installation_id) ON DELETE CASCADE,
 workspace_id text NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
 PRIMARY KEY(installation_id,workspace_id)
);
CREATE TABLE IF NOT EXISTS push_deliveries (
 id uuid PRIMARY KEY,
 installation_id uuid NOT NULL REFERENCES push_installations(installation_id) ON DELETE CASCADE,
 user_id text NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 workspace_id text NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
 job_id text NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 sequence bigint NOT NULL CHECK(sequence > 0),
 state text NOT NULL CHECK(state IN ('completed','partial','failed','cancelled')),
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','leased','retry','sent','dead','cancelled')),
 attempts integer NOT NULL DEFAULT 0,
 available_at timestamptz NOT NULL DEFAULT now(),
 expires_at timestamptz NOT NULL,
 lease_until timestamptz,
 lease_owner uuid,
 last_error text,
 provider_message_id text,
 created_at timestamptz NOT NULL DEFAULT now(),
 sent_at timestamptz,
 UNIQUE(installation_id,job_id,sequence)
);
CREATE INDEX IF NOT EXISTS push_due ON push_deliveries(available_at,id) WHERE status IN ('pending','retry','leased');
