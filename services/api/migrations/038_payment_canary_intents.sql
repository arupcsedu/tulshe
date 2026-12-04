CREATE TABLE payment_canary_authorizations(
 id text PRIMARY KEY,policy_hash text NOT NULL,policy jsonb NOT NULL,
 max_calls integer NOT NULL CHECK(max_calls BETWEEN 1 AND 5),
 max_minor integer NOT NULL CHECK(max_minor BETWEEN 1 AND 50000),
 used_calls integer NOT NULL DEFAULT 0 CHECK(used_calls>=0),
 used_minor integer NOT NULL DEFAULT 0 CHECK(used_minor>=0),
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK(used_calls<=max_calls),CHECK(used_minor<=max_minor)
);
CREATE TABLE channel_checkout_intents(
 id text PRIMARY KEY,workspace_id text NOT NULL REFERENCES workspaces(id),
 user_id text NOT NULL REFERENCES users(id),product_id text NOT NULL,
 idempotency_key text NOT NULL,request_hash text NOT NULL,
 request_body jsonb NOT NULL,body_hash text NOT NULL,upstream_key text NOT NULL UNIQUE,
 scope jsonb NOT NULL,reference_hash text UNIQUE,state text NOT NULL CHECK(state IN('dispatching','accepted','unknown','failed')),
 response jsonb,deadline timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,idempotency_key)
);
ALTER TABLE channel_links ADD COLUMN checkout_intent_id text REFERENCES channel_checkout_intents(id);
CREATE UNIQUE INDEX channel_links_one_original_checkout ON channel_links(checkout_intent_id) WHERE checkout_intent_id IS NOT NULL;
CREATE INDEX channel_checkout_intents_scope ON channel_checkout_intents(workspace_id,id);
