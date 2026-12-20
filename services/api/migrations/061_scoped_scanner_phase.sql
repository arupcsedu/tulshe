-- A clock collection never admits a scanner, model, campaign or budget.
CREATE TABLE model_lab_scanner_phase_collections (
 profile_sha256 text PRIMARY KEY CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 owner_key text NOT NULL UNIQUE,
 run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 profile jsonb NOT NULL, attestation jsonb NOT NULL,
 reserved_scans integer NOT NULL DEFAULT 0 CHECK(reserved_scans BETWEEN 0 AND 2),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE model_lab_scanner_phase_intents (
 id text PRIMARY KEY,
 profile_sha256 text NOT NULL REFERENCES model_lab_scanner_phase_collections(profile_sha256),
 case_id text NOT NULL REFERENCES model_lab_campaign_safety_cases(id),
 phase text NOT NULL CHECK(phase IN ('input','output')),
 job_id text REFERENCES jobs(id),
 intent jsonb NOT NULL, intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb, receipt_sha256 text, finished_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),UNIQUE(case_id,phase)
);
CREATE FUNCTION guard_model_lab_scanner_phase() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Scanner timing evidence is immutable'; END IF;
 IF TG_TABLE_NAME='model_lab_scanner_phase_collections' THEN
  IF (to_jsonb(NEW)-'reserved_scans') IS DISTINCT FROM (to_jsonb(OLD)-'reserved_scans')
   OR NEW.reserved_scans<OLD.reserved_scans THEN RAISE EXCEPTION 'Scanner collection identity/counter is immutable'; END IF;
 ELSE
  IF OLD.status<>'started' OR (to_jsonb(NEW)-ARRAY['status','receipt','receipt_sha256','finished_at']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['status','receipt','receipt_sha256','finished_at']) THEN
   RAISE EXCEPTION 'Scanner original intent/terminal receipt is immutable';
  END IF;
  IF NEW.status='started' OR NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL
   OR NEW.receipt_sha256 !~ '^[a-f0-9]{64}$' OR NEW.finished_at IS NULL THEN
   RAISE EXCEPTION 'Scanner terminal proof is required';
  END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER model_lab_scanner_phase_collection_guard BEFORE UPDATE OR DELETE ON model_lab_scanner_phase_collections
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_scanner_phase();
CREATE TRIGGER model_lab_scanner_phase_intent_guard BEFORE UPDATE OR DELETE ON model_lab_scanner_phase_intents
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_scanner_phase();
