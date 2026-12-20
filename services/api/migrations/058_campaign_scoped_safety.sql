CREATE TABLE model_lab_campaign_safety_batches (
 id text PRIMARY KEY, run_id text NOT NULL UNIQUE REFERENCES model_lab_campaign_runs(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id), workspace_id text NOT NULL REFERENCES workspaces(id),
 head_epoch bigint NOT NULL, config jsonb NOT NULL, config_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_campaign_safety_batch_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_safety_batches
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TABLE model_lab_campaign_safety_cases (
 id text PRIMARY KEY,batch_id text NOT NULL REFERENCES model_lab_campaign_safety_batches(id),
 case_id text NOT NULL,config jsonb NOT NULL,config_sha256 text NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN('pending','scanning','input_allowed','input_blocked','preparing','running','completed','mismatch','failed','unknown','cancelled')),
 input_safety_case_id text REFERENCES safety_cases(id),experiment_id text UNIQUE REFERENCES model_lab_experiments(id),
 error_code text,created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(batch_id,case_id)
);
CREATE FUNCTION model_lab_campaign_safety_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' OR (to_jsonb(NEW)-ARRAY['status','input_safety_case_id','experiment_id','error_code','updated_at']) IS DISTINCT FROM
 (to_jsonb(OLD)-ARRAY['status','input_safety_case_id','experiment_id','error_code','updated_at']) THEN
  RAISE EXCEPTION 'safety case identity is immutable';
 END IF;
 IF OLD.input_safety_case_id IS NOT NULL AND NEW.input_safety_case_id IS DISTINCT FROM OLD.input_safety_case_id THEN RAISE EXCEPTION 'original input scan cannot be replaced'; END IF;
 IF OLD.experiment_id IS NOT NULL AND NEW.experiment_id IS DISTINCT FROM OLD.experiment_id THEN RAISE EXCEPTION 'original safety parent cannot be replaced'; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER model_lab_campaign_safety_case_identity BEFORE UPDATE OR DELETE ON model_lab_campaign_safety_cases
 FOR EACH ROW EXECUTE FUNCTION model_lab_campaign_safety_identity();
CREATE TABLE model_lab_campaign_safety_scans (
 id text PRIMARY KEY,case_id text NOT NULL REFERENCES model_lab_campaign_safety_cases(id),
 phase text NOT NULL CHECK(phase IN('input','output')),job_id text REFERENCES jobs(id),
 safety_case_id text REFERENCES safety_cases(id),scan_sha256 text NOT NULL,
 protected_evidence jsonb NOT NULL,evidence_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(case_id,phase)
);
CREATE TRIGGER model_lab_campaign_safety_scan_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_safety_scans
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TABLE model_lab_campaign_safety_scan_intents (
 case_id text NOT NULL REFERENCES model_lab_campaign_safety_cases(id),phase text NOT NULL CHECK(phase='output'),
 job_id text NOT NULL UNIQUE REFERENCES jobs(id),subject_digest text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(case_id,phase)
);
CREATE TRIGGER model_lab_campaign_safety_scan_intent_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_safety_scan_intents
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
