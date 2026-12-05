-- Model readiness work is separate from quotes, jobs and every credit ledger.
CREATE TABLE model_preparations (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 user_id text NOT NULL REFERENCES users(id),
 idempotency_key text NOT NULL,
 request_hash text NOT NULL CHECK(request_hash ~ '^[a-f0-9]{64}$'),
 capability_id text NOT NULL CHECK(capability_id IN ('text-qwen35-9b','image-flux-klein-pair-edit')),
 profile_id text NOT NULL,
 physical_device smallint NOT NULL CHECK(physical_device=0),
 inventory_sha256 text NOT NULL CHECK(inventory_sha256 ~ '^[a-f0-9]{64}$'),
 profile jsonb NOT NULL,
 state text NOT NULL CHECK(state IN ('queued','preparing','ready','failed','uncertain','expired')),
 created_at timestamptz NOT NULL DEFAULT now(),
 queued_until timestamptz NOT NULL DEFAULT now()+interval '5 minutes',
 expires_at timestamptz NOT NULL DEFAULT now()+interval '15 minutes',
 started_at timestamptz,
 activation_token text,
 activation_intent jsonb,
 ready_until timestamptz,
 finished_at timestamptz,
 error jsonb,
 UNIQUE(workspace_id,idempotency_key),
 CHECK((activation_token IS NULL)=(activation_intent IS NULL)),
 CHECK((activation_token IS NULL)=(started_at IS NULL)),
 CHECK(state NOT IN ('preparing','uncertain') OR activation_token IS NOT NULL),
 CHECK(ready_until IS NULL OR state='ready'),
 CHECK(state NOT IN ('ready','failed','expired') OR finished_at IS NOT NULL)
);
CREATE UNIQUE INDEX one_live_model_preparation_per_workspace ON model_preparations(workspace_id)
 WHERE state IN ('queued','preparing');
CREATE INDEX model_preparation_fifo ON model_preparations(created_at,id) WHERE state='queued';
CREATE TABLE model_preparation_device (
 physical_device smallint PRIMARY KEY CHECK(physical_device=0),
 profile_id text,
 protected_until timestamptz
);
INSERT INTO model_preparation_device(physical_device) VALUES(0);
CREATE FUNCTION guard_model_preparation_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Preparation receipts cannot be deleted'; END IF;
 IF (to_jsonb(NEW)-ARRAY['state','started_at','activation_token','activation_intent','ready_until','finished_at','error'])
    IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['state','started_at','activation_token','activation_intent','ready_until','finished_at','error']) THEN
   RAISE EXCEPTION 'Preparation identity is immutable';
 END IF;
 IF OLD.activation_token IS NOT NULL AND
   (NEW.activation_token IS DISTINCT FROM OLD.activation_token OR NEW.activation_intent IS DISTINCT FROM OLD.activation_intent OR NEW.started_at IS DISTINCT FROM OLD.started_at) THEN
   RAISE EXCEPTION 'Original activation intent is immutable';
 END IF;
 IF OLD.state IN ('ready','failed','expired') AND NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Terminal preparation is immutable'; END IF;
 IF OLD.state='uncertain' AND NEW.state NOT IN ('uncertain','ready','failed') THEN RAISE EXCEPTION 'Uncertain activation cannot be replayed'; END IF;
 IF OLD.state='preparing' AND NEW.state='queued' THEN RAISE EXCEPTION 'Original activation cannot be requeued'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER model_preparation_identity BEFORE UPDATE OR DELETE ON model_preparations
 FOR EACH ROW EXECUTE FUNCTION guard_model_preparation_identity();
