-- Prospective engineering timing only. These rows grant no job/science admission.
CREATE TABLE model_lab_phase_collections (
 profile_sha256 text PRIMARY KEY CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 owner_key text NOT NULL UNIQUE,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 profile jsonb NOT NULL,
 attestation jsonb NOT NULL,
 reserved_jobs integer NOT NULL DEFAULT 0 CHECK(reserved_jobs BETWEEN 0 AND 11),
 reserved_credits integer NOT NULL DEFAULT 0 CHECK(reserved_credits BETWEEN 0 AND 630),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE model_lab_phase_intents (
 id text PRIMARY KEY,
 profile_sha256 text NOT NULL REFERENCES model_lab_phase_collections(profile_sha256),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 owner_key text NOT NULL,
 unit_key text NOT NULL,
 phase text NOT NULL CHECK(phase IN ('media','agent')),
 intent jsonb NOT NULL,
 intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 job_id text UNIQUE REFERENCES jobs(id),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb,
 receipt_sha256 text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(owner_key,unit_key)
);
CREATE TABLE model_lab_phase_worker_receipts (
 job_id text PRIMARY KEY REFERENCES jobs(id),
 phase_intent_id text NOT NULL UNIQUE REFERENCES model_lab_phase_intents(id),
 intent jsonb NOT NULL,
 intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb,
 receipt_sha256 text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE FUNCTION guard_model_lab_phase_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Phase evidence is immutable'; END IF;
 IF TG_TABLE_NAME='model_lab_phase_collections' THEN
  IF (to_jsonb(NEW)-'reserved_jobs'-'reserved_credits') IS DISTINCT FROM
     (to_jsonb(OLD)-'reserved_jobs'-'reserved_credits') OR
     NEW.reserved_jobs<OLD.reserved_jobs OR NEW.reserved_credits<OLD.reserved_credits THEN
   RAISE EXCEPTION 'Phase collection identity/counters are immutable';
  END IF;
 ELSE
  IF OLD.status<>'started' OR NEW.status NOT IN ('started','completed','incomplete') OR
     (to_jsonb(NEW)-'status'-'receipt'-'receipt_sha256'-'job_id') IS DISTINCT FROM
     (to_jsonb(OLD)-'status'-'receipt'-'receipt_sha256'-'job_id') THEN
   RAISE EXCEPTION 'Phase intent or terminal receipt is immutable';
  END IF;
  IF (TG_TABLE_NAME='model_lab_phase_worker_receipts' OR OLD.job_id IS NOT NULL) AND NEW.job_id IS DISTINCT FROM OLD.job_id THEN
   RAISE EXCEPTION 'Phase original job cannot be replaced';
  END IF;
  IF (NEW.status='started' AND (NEW.receipt IS NOT NULL OR NEW.receipt_sha256 IS NOT NULL)) OR
     (NEW.status<>'started' AND (NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.receipt_sha256 !~ '^[a-f0-9]{64}$')) THEN
   RAISE EXCEPTION 'Phase terminal proof is required';
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER model_lab_phase_collection_guard BEFORE UPDATE OR DELETE ON model_lab_phase_collections FOR EACH ROW EXECUTE FUNCTION guard_model_lab_phase_receipt();
CREATE TRIGGER model_lab_phase_intent_guard BEFORE UPDATE OR DELETE ON model_lab_phase_intents FOR EACH ROW EXECUTE FUNCTION guard_model_lab_phase_receipt();
CREATE TRIGGER model_lab_phase_worker_guard BEFORE UPDATE OR DELETE ON model_lab_phase_worker_receipts FOR EACH ROW EXECUTE FUNCTION guard_model_lab_phase_receipt();
