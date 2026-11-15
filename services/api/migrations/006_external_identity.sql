CREATE TABLE external_identities (issuer text NOT NULL, subject text NOT NULL, user_id text NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(issuer,subject));
CREATE TABLE oidc_code_uses (code_hash text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE oidc_flows (state_hash text PRIMARY KEY, nonce text NOT NULL, verifier text NOT NULL, return_to text NOT NULL, expires_at timestamptz NOT NULL, consumed boolean NOT NULL DEFAULT false);
