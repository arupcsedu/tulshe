-- Engineering collection only: no scientific run, generation or safety verdict.
CREATE TABLE model_lab_scanner_bootstrap_collections (
 profile_sha256 text PRIMARY KEY CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 owner_key text NOT NULL UNIQUE,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 head_epoch integer NOT NULL CHECK(head_epoch>0),
 profile jsonb NOT NULL, attestation jsonb NOT NULL,
 reserved_scans integer NOT NULL DEFAULT 0 CHECK(reserved_scans BETWEEN 0 AND 2),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE model_lab_scanner_bootstrap_intents (
 id text PRIMARY KEY,
 profile_sha256 text NOT NULL REFERENCES model_lab_scanner_bootstrap_collections(profile_sha256),
 phase text NOT NULL CHECK(phase IN ('input','output')),
 subject_digest text NOT NULL CHECK(subject_digest ~ '^[a-f0-9]{64}$'),
 intent jsonb NOT NULL, intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb, receipt_sha256 text, finished_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(profile_sha256,phase)
);
CREATE FUNCTION guard_model_lab_scanner_bootstrap() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Bootstrap scanner evidence is immutable'; END IF;
 IF TG_TABLE_NAME='model_lab_scanner_bootstrap_collections' THEN
  IF (to_jsonb(NEW)-'reserved_scans') IS DISTINCT FROM (to_jsonb(OLD)-'reserved_scans')
   OR NEW.reserved_scans<>OLD.reserved_scans+1 THEN
   RAISE EXCEPTION 'Bootstrap scanner owner/profile/counter is immutable'; END IF;
 ELSE
  IF OLD.status<>'started' OR (to_jsonb(NEW)-ARRAY['status','receipt','receipt_sha256','finished_at']) IS DISTINCT FROM
   (to_jsonb(OLD)-ARRAY['status','receipt','receipt_sha256','finished_at']) THEN
   RAISE EXCEPTION 'Original bootstrap scanner intent/terminal receipt is immutable'; END IF;
  IF NEW.status='started' OR NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL
   OR NEW.receipt_sha256 !~ '^[a-f0-9]{64}$' OR NEW.finished_at IS NULL THEN
   RAISE EXCEPTION 'Bootstrap terminal receipt required'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER model_lab_scanner_bootstrap_collection_guard BEFORE UPDATE OR DELETE ON model_lab_scanner_bootstrap_collections
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_scanner_bootstrap();
CREATE TRIGGER model_lab_scanner_bootstrap_intent_guard BEFORE UPDATE OR DELETE ON model_lab_scanner_bootstrap_intents
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_scanner_bootstrap();
