ALTER TABLE oidc_flows ADD COLUMN purpose text NOT NULL DEFAULT 'sign_in' CHECK(purpose IN ('sign_in','step_up'));
ALTER TABLE oidc_flows ADD COLUMN session_hash text REFERENCES sessions(token_hash);
