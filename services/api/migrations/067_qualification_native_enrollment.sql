-- Original finite qualification-only native enrollment; no scientific run.
CREATE TABLE model_lab_qualification_collections (
 id text PRIMARY KEY, owner_key text NOT NULL UNIQUE,
 workspace_id text NOT NULL REFERENCES workspaces(id), campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 operator_id text NOT NULL REFERENCES users(id), owner_id text NOT NULL REFERENCES users(id),
 session_hash text NOT NULL REFERENCES sessions(token_hash), head_epoch integer NOT NULL CHECK(head_epoch>0),
 preregistration_id text NOT NULL UNIQUE REFERENCES model_lab_metric_preregistrations(id),
 request_id text NOT NULL, profile_sha256 text NOT NULL CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 profile jsonb NOT NULL, attestation jsonb NOT NULL, config jsonb NOT NULL, config_sha256 text NOT NULL CHECK(config_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'queued' CHECK(status IN('queued','running','completed','incomplete','uncertain','cancelled')),
 worker_id text, lease_token text, lease_until timestamptz,
 reserved_storage bigint NOT NULL DEFAULT 0 CHECK(reserved_storage>=0), cancel_requested boolean NOT NULL DEFAULT false,
 receipt jsonb, receipt_sha256 text, created_at timestamptz NOT NULL DEFAULT clock_timestamp(), started_at timestamptz, finished_at timestamptz,
 UNIQUE(workspace_id,operator_id,request_id)
);
CREATE TABLE model_lab_qualification_pairs (
 id text PRIMARY KEY, collection_id text NOT NULL REFERENCES model_lab_qualification_collections(id),
 slot text NOT NULL, intent jsonb NOT NULL, intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN('started','queued','completed','incomplete')),
 experiment_id text UNIQUE REFERENCES model_lab_experiments(id), pair_sha256 text,
 receipt jsonb, receipt_sha256 text, created_at timestamptz NOT NULL DEFAULT clock_timestamp(), finished_at timestamptz,
 UNIQUE(collection_id,slot)
);
CREATE FUNCTION guard_qualification_native_enrollment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Original qualification enrollment is immutable'; END IF;
 IF TG_TABLE_NAME='model_lab_qualification_collections' THEN
  IF (to_jsonb(NEW)-ARRAY['status','worker_id','lease_token','lease_until','reserved_storage','cancel_requested','receipt','receipt_sha256','started_at','finished_at']) IS DISTINCT FROM
   (to_jsonb(OLD)-ARRAY['status','worker_id','lease_token','lease_until','reserved_storage','cancel_requested','receipt','receipt_sha256','started_at','finished_at'])
   OR OLD.status NOT IN('queued','running') OR NEW.reserved_storage<OLD.reserved_storage
   OR (OLD.worker_id IS NOT NULL AND NEW.worker_id IS DISTINCT FROM OLD.worker_id)
   OR (OLD.lease_token IS NOT NULL AND NEW.lease_token IS DISTINCT FROM OLD.lease_token)
   OR (OLD.started_at IS NOT NULL AND NEW.started_at IS DISTINCT FROM OLD.started_at)
   OR (OLD.cancel_requested AND NOT NEW.cancel_requested) THEN RAISE EXCEPTION 'Qualification grant is immutable'; END IF;
  IF (OLD.status='queued' AND NEW.status NOT IN('queued','running','incomplete','cancelled'))
   OR (OLD.status='running' AND NEW.status='queued') THEN RAISE EXCEPTION 'Original qualification cannot restart'; END IF;
  IF NEW.status='running' AND (NEW.worker_id IS NULL OR NEW.lease_token IS NULL OR NEW.lease_until IS NULL OR NEW.started_at IS NULL) THEN RAISE EXCEPTION 'Original qualification lease required'; END IF;
  IF NEW.status IN('completed','incomplete','uncertain','cancelled') AND (NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.finished_at IS NULL) THEN RAISE EXCEPTION 'Original terminal receipt required'; END IF;
 ELSE
  IF OLD.status NOT IN('started','queued') OR
   (to_jsonb(NEW)-ARRAY['status','experiment_id','pair_sha256','receipt','receipt_sha256','finished_at']) IS DISTINCT FROM
   (to_jsonb(OLD)-ARRAY['status','experiment_id','pair_sha256','receipt','receipt_sha256','finished_at'])
   OR (OLD.experiment_id IS NOT NULL AND NEW.experiment_id IS DISTINCT FROM OLD.experiment_id)
   OR (OLD.pair_sha256 IS NOT NULL AND NEW.pair_sha256 IS DISTINCT FROM OLD.pair_sha256)
   OR (OLD.status='queued' AND NEW.status='started') THEN RAISE EXCEPTION 'Original qualification pair immutable'; END IF;
  IF NEW.status='queued' AND (NEW.experiment_id IS NULL OR NEW.pair_sha256 IS NULL) THEN RAISE EXCEPTION 'Original parent binding required'; END IF;
  IF NEW.status IN('completed','incomplete') AND (NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.finished_at IS NULL) THEN RAISE EXCEPTION 'Original pair receipt required'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER qualification_collection_guard BEFORE UPDATE OR DELETE ON model_lab_qualification_collections
 FOR EACH ROW EXECUTE FUNCTION guard_qualification_native_enrollment();
CREATE TRIGGER qualification_pair_guard BEFORE UPDATE OR DELETE ON model_lab_qualification_pairs
 FOR EACH ROW EXECUTE FUNCTION guard_qualification_native_enrollment();
