-- Prospective wall observations only: these rows grant no compute/science admission.
CREATE TABLE model_lab_coordinator_collections (
 profile_sha256 text PRIMARY KEY CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 owner_key text NOT NULL UNIQUE,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 profile jsonb NOT NULL,
 attestation jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE model_lab_coordinator_intents (
 id text PRIMARY KEY,
 profile_sha256 text NOT NULL UNIQUE REFERENCES model_lab_coordinator_collections(profile_sha256),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 owner_key text NOT NULL UNIQUE,
 phase text NOT NULL CHECK(phase IN ('comparison_coordinator','case_coordinator')),
 intent jsonb NOT NULL,
 intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb,
 receipt_sha256 text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((status='started' AND receipt IS NULL AND receipt_sha256 IS NULL) OR
       (status<>'started' AND receipt IS NOT NULL AND receipt_sha256 IS NOT NULL AND receipt_sha256 ~ '^[a-f0-9]{64}$'))
);
CREATE TABLE model_lab_coordinator_worker_receipts (
 job_id text PRIMARY KEY REFERENCES jobs(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 intent jsonb NOT NULL,
 intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb,
 receipt_sha256 text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((status='started' AND receipt IS NULL AND receipt_sha256 IS NULL) OR
       (status<>'started' AND receipt IS NOT NULL AND receipt_sha256 IS NOT NULL AND receipt_sha256 ~ '^[a-f0-9]{64}$'))
);
CREATE FUNCTION guard_model_lab_coordinator_clock() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' OR TG_TABLE_NAME='model_lab_coordinator_collections' THEN
  RAISE EXCEPTION 'Coordinator identity/evidence is immutable';
 END IF;
 IF OLD.status<>'started' OR NEW.status NOT IN ('completed','incomplete') OR
    (to_jsonb(NEW)-'status'-'receipt'-'receipt_sha256') IS DISTINCT FROM
    (to_jsonb(OLD)-'status'-'receipt'-'receipt_sha256') OR
    NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.receipt_sha256 !~ '^[a-f0-9]{64}$' THEN
  RAISE EXCEPTION 'Coordinator intent/original terminal evidence is immutable';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER model_lab_coordinator_collection_guard BEFORE UPDATE OR DELETE ON model_lab_coordinator_collections
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_coordinator_clock();
CREATE TRIGGER model_lab_coordinator_intent_guard BEFORE UPDATE OR DELETE ON model_lab_coordinator_intents
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_coordinator_clock();
CREATE TRIGGER model_lab_coordinator_worker_guard BEFORE UPDATE OR DELETE ON model_lab_coordinator_worker_receipts
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_coordinator_clock();
