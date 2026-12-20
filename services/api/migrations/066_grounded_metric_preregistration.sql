-- Metadata only: no pixels, annotations, credentials, private paths or keys.
CREATE TABLE model_lab_metric_preregistrations (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 head_epoch integer NOT NULL CHECK(head_epoch>0),
 operator_id text NOT NULL REFERENCES users(id),
 dataset_digest text NOT NULL CHECK(dataset_digest ~ '^[a-f0-9]{64}$'),
 protocol_sha256 text NOT NULL CHECK(protocol_sha256 ~ '^[a-f0-9]{64}$'),
 issuer_profile_sha256 text NOT NULL CHECK(issuer_profile_sha256 ~ '^[a-f0-9]{64}$'),
 content jsonb NOT NULL,
 content_sha256 text NOT NULL CHECK(content_sha256 ~ '^[a-f0-9]{64}$'),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(workspace_id,protocol_sha256)
);
CREATE TABLE model_lab_metric_reserved_groups (
 preregistration_id text NOT NULL REFERENCES model_lab_metric_preregistrations(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 dataset_digest text NOT NULL CHECK(dataset_digest ~ '^[a-f0-9]{64}$'),
 source_fingerprint text NOT NULL CHECK(source_fingerprint ~ '^[a-f0-9]{64}$'),
 group_id text NOT NULL,
 split text NOT NULL CHECK(split IN ('calibration','assessment')),
 PRIMARY KEY(workspace_id,source_fingerprint)
);
CREATE TABLE model_lab_metric_enrollments (
 preregistration_id text NOT NULL REFERENCES model_lab_metric_preregistrations(id),
 case_id text NOT NULL,
 experiment_id text NOT NULL REFERENCES model_lab_experiments(id),
 experiment_config_sha256 text NOT NULL CHECK(experiment_config_sha256 ~ '^[a-f0-9]{64}$'),
 variant text NOT NULL CHECK(variant IN ('baseline','candidate')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(preregistration_id,case_id), UNIQUE(experiment_id,variant)
);
CREATE TABLE model_lab_metric_executions (
 id text PRIMARY KEY,
 owner_key text NOT NULL UNIQUE CHECK(owner_key ~ '^[a-f0-9]{64}$'),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 head_epoch integer NOT NULL CHECK(head_epoch>0),
 operator_id text NOT NULL REFERENCES users(id),
 intent jsonb NOT NULL, intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN ('started','completed','incomplete')),
 receipt jsonb, receipt_sha256 text, error_class text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), finished_at timestamptz
);
CREATE FUNCTION guard_model_lab_metric_preregistration() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Metric preregistration and source reservations are immutable'; END IF;
 IF TG_TABLE_NAME IN ('model_lab_metric_preregistrations','model_lab_metric_enrollments') THEN NEW.created_at=clock_timestamp(); END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER model_lab_metric_preregistration_clock BEFORE INSERT OR UPDATE OR DELETE ON model_lab_metric_preregistrations
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_metric_preregistration();
CREATE TRIGGER model_lab_metric_reservation_guard BEFORE UPDATE OR DELETE ON model_lab_metric_reserved_groups
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_metric_preregistration();
CREATE TRIGGER model_lab_metric_enrollment_guard BEFORE INSERT OR UPDATE OR DELETE ON model_lab_metric_enrollments
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_metric_preregistration();
CREATE FUNCTION guard_model_lab_metric_execution() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.status<>'started' OR NEW.receipt IS NOT NULL OR NEW.receipt_sha256 IS NOT NULL OR NEW.finished_at IS NOT NULL OR NEW.error_class IS NOT NULL THEN
   RAISE EXCEPTION 'Execution must start prospectively without a receipt'; END IF;
  NEW.created_at=clock_timestamp(); RETURN NEW;
 END IF;
 IF TG_OP='DELETE' OR OLD.status<>'started' THEN RAISE EXCEPTION 'Original metric execution is immutable'; END IF;
 IF (to_jsonb(NEW)-ARRAY['status','receipt','receipt_sha256','error_class','finished_at']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['status','receipt','receipt_sha256','error_class','finished_at'])
    OR NEW.status NOT IN ('completed','incomplete') OR NEW.finished_at IS NULL THEN
  RAISE EXCEPTION 'Original execution intent and terminal receipt are immutable'; END IF;
 IF NEW.status='completed' AND (NEW.receipt IS NULL OR NEW.receipt_sha256 IS NULL OR NEW.receipt_sha256 !~ '^[a-f0-9]{64}$' OR NEW.error_class IS NOT NULL) THEN
  RAISE EXCEPTION 'Completed metric execution requires its authenticated receipt'; END IF;
 NEW.finished_at=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER model_lab_metric_execution_guard BEFORE INSERT OR UPDATE OR DELETE ON model_lab_metric_executions
 FOR EACH ROW EXECUTE FUNCTION guard_model_lab_metric_execution();
