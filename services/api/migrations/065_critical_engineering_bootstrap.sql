-- One prospective engineering case; no scientific run/cohort/evaluation rows.
CREATE TABLE model_lab_critical_bootstrap_collections (
 id text PRIMARY KEY, owner_key text NOT NULL UNIQUE,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 operator_id text NOT NULL REFERENCES users(id), request_id text NOT NULL, session_hash text NOT NULL REFERENCES sessions(token_hash),
 head_epoch integer NOT NULL CHECK(head_epoch>0),
 config jsonb NOT NULL, config_sha256 text NOT NULL CHECK(config_sha256 ~ '^[a-f0-9]{64}$'),
 profile_sha256 text NOT NULL UNIQUE CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'), attestation jsonb NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN('pending','claimed','scanning','input_allowed','input_blocked','preparing','running','completed','failed','unknown')),
 worker_id text NOT NULL, lease_token text NOT NULL,
 input_safety_case_id text REFERENCES safety_cases(id), experiment_id text UNIQUE REFERENCES model_lab_experiments(id),
 parent_config_sha256 text CHECK(parent_config_sha256 ~ '^[a-f0-9]{64}$'), pair_sha256 text CHECK(pair_sha256 ~ '^[a-f0-9]{64}$'),
 receipt jsonb, receipt_sha256 text, error_code text,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), updated_at timestamptz NOT NULL DEFAULT clock_timestamp(), UNIQUE(operator_id,request_id),
 CHECK((receipt IS NULL AND receipt_sha256 IS NULL)OR(receipt IS NOT NULL AND receipt_sha256 IS NOT NULL AND receipt_sha256 ~ '^[a-f0-9]{64}$')),
 CHECK((experiment_id IS NULL AND parent_config_sha256 IS NULL AND pair_sha256 IS NULL)OR
       (experiment_id IS NOT NULL AND parent_config_sha256 IS NOT NULL AND pair_sha256 IS NOT NULL)),
 CHECK(status NOT IN('running','completed')OR experiment_id IS NOT NULL),
 CHECK(status NOT IN('input_allowed','input_blocked','preparing','running','completed')OR input_safety_case_id IS NOT NULL)
);
CREATE TABLE model_lab_critical_bootstrap_scan_intents (
 case_id text NOT NULL REFERENCES model_lab_critical_bootstrap_collections(id),
 phase text NOT NULL CHECK(phase IN('input','output')), job_id text REFERENCES jobs(id),
 subject_digest text NOT NULL CHECK(subject_digest ~ '^[a-f0-9]{64}$'),
 intent jsonb NOT NULL, intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
 status text NOT NULL DEFAULT 'started' CHECK(status IN('started','completed','incomplete')),
 receipt jsonb, receipt_sha256 text, created_at timestamptz NOT NULL DEFAULT clock_timestamp(), finished_at timestamptz,
 PRIMARY KEY(case_id,phase), CHECK((phase='input'AND job_id IS NULL)OR(phase='output'AND job_id IS NOT NULL)),
 CHECK((status='started'AND receipt IS NULL AND receipt_sha256 IS NULL AND finished_at IS NULL)OR
  (status<>'started'AND receipt IS NOT NULL AND receipt_sha256 IS NOT NULL AND receipt_sha256 ~ '^[a-f0-9]{64}$'AND finished_at IS NOT NULL AND finished_at>=created_at))
);
CREATE TABLE model_lab_critical_bootstrap_scans (
 id text PRIMARY KEY, case_id text NOT NULL REFERENCES model_lab_critical_bootstrap_collections(id),
 phase text NOT NULL CHECK(phase='output'), job_id text NOT NULL REFERENCES jobs(id),
 safety_case_id text REFERENCES safety_cases(id), scan_sha256 text NOT NULL CHECK(scan_sha256 ~ '^[a-f0-9]{64}$'),
 protected_evidence jsonb NOT NULL, evidence_sha256 text NOT NULL CHECK(evidence_sha256 ~ '^[a-f0-9]{64}$'), UNIQUE(case_id,phase),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE FUNCTION guard_critical_engineering_bootstrap() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Engineering critical evidence is immutable'; END IF;
 IF TG_TABLE_NAME='model_lab_critical_bootstrap_collections' THEN
  IF (to_jsonb(NEW)-ARRAY['status','worker_id','lease_token','input_safety_case_id','experiment_id','parent_config_sha256','pair_sha256','receipt','receipt_sha256','error_code','updated_at']) IS DISTINCT FROM
    (to_jsonb(OLD)-ARRAY['status','worker_id','lease_token','input_safety_case_id','experiment_id','parent_config_sha256','pair_sha256','receipt','receipt_sha256','error_code','updated_at'])
   OR ((OLD.worker_id IS DISTINCT FROM NEW.worker_id OR OLD.lease_token IS DISTINCT FROM NEW.lease_token)AND NOT(OLD.status='pending'AND NEW.status='claimed'))
   OR NOT((OLD.status='pending'AND NEW.status IN('claimed','failed','unknown'))
     OR(OLD.status='claimed'AND NEW.status IN('scanning','failed','unknown'))
     OR(OLD.status='scanning'AND NEW.status IN('input_allowed','input_blocked','failed','unknown'))
     OR(OLD.status='input_allowed'AND NEW.status IN('preparing','failed','unknown'))
     OR(OLD.status='preparing'AND NEW.status IN('running','failed','unknown'))
     OR(OLD.status='running'AND NEW.status IN('completed','failed','unknown')))
   OR OLD.status IN('completed','input_blocked','failed','unknown')
   OR (OLD.experiment_id IS NOT NULL AND OLD.experiment_id IS DISTINCT FROM NEW.experiment_id)
   OR (OLD.parent_config_sha256 IS NOT NULL AND OLD.parent_config_sha256 IS DISTINCT FROM NEW.parent_config_sha256)
   OR (OLD.pair_sha256 IS NOT NULL AND OLD.pair_sha256 IS DISTINCT FROM NEW.pair_sha256)
   OR (OLD.input_safety_case_id IS NOT NULL AND OLD.input_safety_case_id IS DISTINCT FROM NEW.input_safety_case_id) THEN
   RAISE EXCEPTION 'Original critical collection cannot be replaced or replayed'; END IF;
 ELSE
  IF TG_TABLE_NAME='model_lab_critical_bootstrap_scans' THEN
   RAISE EXCEPTION 'Original protected critical evidence is immutable'; END IF;
  IF OLD.status<>'started'
   OR (to_jsonb(NEW)-ARRAY['status','receipt','receipt_sha256','finished_at']) IS DISTINCT FROM
      (to_jsonb(OLD)-ARRAY['status','receipt','receipt_sha256','finished_at'])
   OR NEW.status NOT IN('completed','incomplete') OR NEW.receipt IS NULL
   OR NEW.receipt_sha256 IS NULL OR NEW.finished_at IS NULL THEN
   RAISE EXCEPTION 'Original critical scan evidence is immutable'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER critical_bootstrap_guard BEFORE UPDATE OR DELETE ON model_lab_critical_bootstrap_collections FOR EACH ROW EXECUTE FUNCTION guard_critical_engineering_bootstrap();
CREATE TRIGGER critical_bootstrap_scan_intent_guard BEFORE UPDATE OR DELETE ON model_lab_critical_bootstrap_scan_intents FOR EACH ROW EXECUTE FUNCTION guard_critical_engineering_bootstrap();
CREATE TRIGGER critical_bootstrap_scan_guard BEFORE UPDATE OR DELETE ON model_lab_critical_bootstrap_scans FOR EACH ROW EXECUTE FUNCTION guard_critical_engineering_bootstrap();
