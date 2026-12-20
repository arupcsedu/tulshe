-- Explicit engineering service grant. No scientific run or held-out authority.
ALTER TABLE model_lab_experiments DROP CONSTRAINT model_lab_experiments_operation_check;
ALTER TABLE model_lab_experiments ADD CONSTRAINT model_lab_experiments_operation_check
 CHECK(operation IN ('train_evaluate','production_evaluation','engineering_bootstrap'));
CREATE TABLE model_lab_comparison_bootstraps (
 id text PRIMARY KEY, owner_key text NOT NULL UNIQUE,
 workspace_id text NOT NULL REFERENCES workspaces(id), campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 operator_id text NOT NULL REFERENCES users(id), owner_id text NOT NULL REFERENCES users(id),
 session_hash text NOT NULL REFERENCES sessions(token_hash), head_epoch integer NOT NULL CHECK(head_epoch>0),
 request_id text NOT NULL, profile_sha256 text NOT NULL CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 profile jsonb NOT NULL, attestation jsonb NOT NULL, config jsonb NOT NULL,
 config_sha256 text NOT NULL CHECK(config_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'queued' CHECK(status IN('queued','running','completed','incomplete','uncertain','cancelled')),
 carrier_id text REFERENCES model_lab_experiments(id), worker_id text, lease_token text, lease_until timestamptz,
 reserved_storage bigint NOT NULL DEFAULT 0 CHECK(reserved_storage>=0),
 cancel_requested boolean NOT NULL DEFAULT false,
 receipt jsonb, receipt_sha256 text, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 started_at timestamptz, finished_at timestamptz, UNIQUE(workspace_id,operator_id,request_id)
);
CREATE TABLE model_lab_comparison_bootstrap_phases (
 id text PRIMARY KEY, collection_id text NOT NULL REFERENCES model_lab_comparison_bootstraps(id),
 slot text NOT NULL, kind text NOT NULL CHECK(kind IN('native','pair','storage','boundary')),
 intent jsonb NOT NULL, intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN('started','completed','incomplete')),
 experiment_id text REFERENCES model_lab_experiments(id), receipt jsonb, receipt_sha256 text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), finished_at timestamptz,
 UNIQUE(collection_id,slot)
);
CREATE FUNCTION guard_model_lab_comparison_bootstrap() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Original engineering evidence is immutable'; END IF;
 IF TG_TABLE_NAME='model_lab_comparison_bootstraps' THEN
  IF (to_jsonb(NEW)-ARRAY['status','carrier_id','worker_id','lease_token','lease_until','reserved_storage','cancel_requested','receipt','receipt_sha256','started_at','finished_at']) IS DISTINCT FROM
   (to_jsonb(OLD)-ARRAY['status','carrier_id','worker_id','lease_token','lease_until','reserved_storage','cancel_requested','receipt','receipt_sha256','started_at','finished_at'])
   OR OLD.status NOT IN('queued','running') OR NEW.reserved_storage<OLD.reserved_storage
   OR (OLD.carrier_id IS NOT NULL AND NEW.carrier_id IS DISTINCT FROM OLD.carrier_id)
   OR (OLD.worker_id IS NOT NULL AND NEW.worker_id IS DISTINCT FROM OLD.worker_id)
   OR (OLD.lease_token IS NOT NULL AND NEW.lease_token IS DISTINCT FROM OLD.lease_token)
   OR (OLD.started_at IS NOT NULL AND NEW.started_at IS DISTINCT FROM OLD.started_at)
   OR (OLD.cancel_requested AND NOT NEW.cancel_requested) THEN RAISE EXCEPTION 'Engineering grant/terminal is immutable'; END IF;
  IF OLD.status='running' AND NEW.status='queued' THEN RAISE EXCEPTION 'Original engineering run cannot restart'; END IF;
  IF OLD.status='queued' AND NEW.status NOT IN('queued','running','incomplete','cancelled') THEN RAISE EXCEPTION 'Unclaimed engineering work cannot complete'; END IF;
  IF NEW.status='running' AND (NEW.worker_id IS NULL OR NEW.lease_token IS NULL OR NEW.lease_until IS NULL OR NEW.started_at IS NULL) THEN RAISE EXCEPTION 'Original engineering lease is required'; END IF;
  IF NEW.status IN('completed','incomplete','uncertain','cancelled') AND (NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.finished_at IS NULL) THEN RAISE EXCEPTION 'Terminal engineering receipt is required'; END IF;
 ELSE
  IF OLD.status<>'started' OR (to_jsonb(NEW)-ARRAY['status','experiment_id','receipt','receipt_sha256','finished_at']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['status','experiment_id','receipt','receipt_sha256','finished_at'])
    OR (OLD.experiment_id IS NOT NULL AND NEW.experiment_id IS DISTINCT FROM OLD.experiment_id) THEN RAISE EXCEPTION 'Original engineering phase is immutable'; END IF;
  IF NEW.status<>'started' AND (NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.finished_at IS NULL) THEN RAISE EXCEPTION 'Terminal engineering proof is required'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER comparison_bootstrap_guard BEFORE UPDATE OR DELETE ON model_lab_comparison_bootstraps
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_comparison_bootstrap();
CREATE TRIGGER comparison_bootstrap_phase_guard BEFORE UPDATE OR DELETE ON model_lab_comparison_bootstrap_phases
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_comparison_bootstrap();
