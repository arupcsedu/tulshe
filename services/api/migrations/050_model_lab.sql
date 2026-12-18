-- Model-lab records are metadata only. Native custody remains in admin_actions.
CREATE TABLE model_lab_experiments (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 owner_id text NOT NULL REFERENCES users(id),
 operator_id text NOT NULL REFERENCES users(id),
 session_hash text NOT NULL REFERENCES sessions(token_hash),
 request_id text NOT NULL,
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 config jsonb NOT NULL,
 config_sha256 text NOT NULL,
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','cancel_requested','cancelled','completed','failed','blocked')),
 cancel_requested boolean NOT NULL DEFAULT false,
 worker_id text,
 lease_token text,
 lease_until timestamptz,
 attempt integer NOT NULL DEFAULT 0,
 recovery_required boolean NOT NULL DEFAULT false,
 cleanup_only boolean NOT NULL DEFAULT false,
 error_code text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 finished_at timestamptz,
 UNIQUE(workspace_id,request_id),
 UNIQUE(operator_id,idempotency_key)
);
CREATE INDEX model_lab_queue ON model_lab_experiments(status,lease_until,created_at);
CREATE TABLE model_lab_tasks (
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 role text NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','completed','failed','blocked','cancelled')),
 summary text NOT NULL DEFAULT '',
 evidence jsonb NOT NULL DEFAULT '{}',
 native_action_id text,
 native_phase text CHECK(native_phase IN ('not_submitted','submitted','confirmed','uncertain')),
 updated_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(experiment_id,role)
);
CREATE TABLE model_lab_events (
 id bigserial PRIMARY KEY,
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 role text NOT NULL,
 kind text NOT NULL,
 detail jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE model_lab_measurements (
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 sample_id text NOT NULL,
 variant text NOT NULL CHECK(variant IN ('baseline','candidate')),
 metric_id text NOT NULL,
 measurement jsonb NOT NULL,
 measurement_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(experiment_id,sample_id,variant,metric_id)
);
CREATE TABLE model_lab_reviews (
 id text PRIMARY KEY,
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 reviewer_id text NOT NULL REFERENCES users(id),
 kind text NOT NULL,
 decision text NOT NULL CHECK(decision IN ('approve','reject')),
 evidence_id text NOT NULL,
 notes_ciphertext jsonb NOT NULL,
 config_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(experiment_id,reviewer_id,kind,evidence_id)
);
CREATE TABLE model_lab_versions (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 experiment_id text NOT NULL UNIQUE REFERENCES model_lab_experiments(id),
 kind text NOT NULL CHECK(kind='candidate'),
 state text NOT NULL CHECK(state IN ('experimental','qualified','revoked')),
 pins jsonb NOT NULL,
 pins_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE model_lab_native_actions (
 action_id text PRIMARY KEY,
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 attempt_id text NOT NULL,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 device integer NOT NULL CHECK(device IN (0,4)),
 lease_token text NOT NULL,
 execution_state text NOT NULL DEFAULT 'planned' CHECK(execution_state IN ('planned','preparing','running','uncertain','restoring','done')),
 evidence jsonb NOT NULL DEFAULT '{}',
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(experiment_id,attempt_id)
);
CREATE INDEX model_lab_native_device ON model_lab_native_actions(device,execution_state);
CREATE UNIQUE INDEX model_lab_one_active_device ON model_lab_native_actions(device)
 WHERE execution_state IN ('preparing','running','uncertain','restoring');
CREATE TABLE model_lab_agent_calls (
 id text PRIMARY KEY,
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 slot text NOT NULL,
 role text NOT NULL,
 round integer NOT NULL CHECK(round BETWEEN 0 AND 2),
 body_hash text NOT NULL,
 quote_id text REFERENCES quotes(id),
 job_id text UNIQUE REFERENCES jobs(id),
 credits integer NOT NULL DEFAULT 0 CHECK(credits>=0),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(experiment_id,slot)
);
CREATE FUNCTION model_lab_immutable_configuration() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.workspace_id<>OLD.workspace_id OR NEW.owner_id<>OLD.owner_id OR NEW.operator_id<>OLD.operator_id
 OR NEW.session_hash<>OLD.session_hash OR NEW.request_id<>OLD.request_id OR NEW.request_hash<>OLD.request_hash
 OR NEW.config<>OLD.config OR NEW.config_sha256<>OLD.config_sha256 OR NEW.idempotency_key<>OLD.idempotency_key THEN
  RAISE EXCEPTION 'model lab experiment configuration is immutable';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER model_lab_configuration_immutable BEFORE UPDATE ON model_lab_experiments
 FOR EACH ROW EXECUTE FUNCTION model_lab_immutable_configuration();
