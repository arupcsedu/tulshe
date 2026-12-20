-- Campaign execution is separate from engineering probes and immutable science.
CREATE TABLE model_lab_scientific_records (
 id text PRIMARY KEY,
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 head_epoch bigint NOT NULL CHECK(head_epoch>0),
 kind text NOT NULL CHECK(kind IN ('split_audit','baseline','metric_qualification','power_design','inference_settings','official_evaluation_import','matrix_freeze','technique_result','final_evaluation','distribution_rights','release_publication','no_release_report','resume_qualification','engineering_interruption','statistical_design_review','operational_design_record','critical_safety_evaluation_record','campaign_budget','validation_measurements','native_execution','budget_calibration','official_evaluation_inventory','final_cohort','metric_diagnostic','engineering_calibration','final_selection','heldout_read_admission','actual_final_source_audit')),
 slot text NOT NULL,
 authority_sha256 text NOT NULL,
 envelope_sha256 text NOT NULL,
 content jsonb NOT NULL,
 content_sha256 text NOT NULL,
 operator_id text NOT NULL REFERENCES users(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,kind,slot)
);
CREATE TRIGGER model_lab_scientific_immutable BEFORE UPDATE OR DELETE ON model_lab_scientific_records
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();

CREATE TABLE model_lab_campaign_runs (
 id text PRIMARY KEY,
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 operator_id text NOT NULL REFERENCES users(id),
 session_hash text NOT NULL REFERENCES sessions(token_hash),
 head_epoch bigint NOT NULL,
 request_id text NOT NULL,
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 config jsonb NOT NULL,
 config_sha256 text NOT NULL,
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','cancel_requested','cancelled','completed','failed','blocked','uncertain')),
 cancel_requested boolean NOT NULL DEFAULT false,
 worker_id text,
 lease_token text,
 lease_until timestamptz,
 error_code text,
 started_at timestamptz,
 finished_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,request_id),
 UNIQUE(operator_id,idempotency_key)
);
CREATE INDEX model_lab_campaign_queue ON model_lab_campaign_runs(status,lease_until,created_at);
CREATE TABLE model_lab_campaign_attempts (
 id text PRIMARY KEY,
 run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 comparison_id text NOT NULL,
 ordinal integer NOT NULL CHECK(ordinal>=0),
 config jsonb NOT NULL,
 config_sha256 text NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','preparing','running','awaiting_evaluation','completed','failed','uncertain','cancelled')),
 native_action_id text UNIQUE,
 execution_config jsonb,execution_config_sha256 text,
 receipt_id text REFERENCES model_lab_scientific_records(id),
 error_code text,
 started_at timestamptz,
 finished_at timestamptz,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,comparison_id),
 UNIQUE(run_id,ordinal)
);
CREATE TABLE model_lab_campaign_agent_calls (
 run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 attempt_id text NOT NULL REFERENCES model_lab_campaign_attempts(id),
 role text NOT NULL CHECK(role IN ('data_developer','training_developer','evaluation_developer','data_verifier','training_verifier','evaluation_verifier','master')),
 round integer NOT NULL CHECK(round BETWEEN 0 AND 2),
 slot text NOT NULL,
 request_sha256 text NOT NULL,
 quote_id text REFERENCES quotes(id),
 job_id text UNIQUE REFERENCES jobs(id),
 credits integer NOT NULL DEFAULT 0 CHECK(credits>=0),
 decision jsonb,
 decision_sha256 text,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(run_id,slot)
);
CREATE TABLE model_lab_campaign_events (
 id bigserial PRIMARY KEY,
 run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 attempt_id text REFERENCES model_lab_campaign_attempts(id),
 role text NOT NULL,
 kind text NOT NULL,
 detail jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_campaign_event_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_events
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();

CREATE FUNCTION model_lab_campaign_execution_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'campaign executions cannot be deleted'; END IF;
 IF TG_TABLE_NAME='model_lab_campaign_runs' THEN
  IF (to_jsonb(NEW)-ARRAY['status','cancel_requested','worker_id','lease_token','lease_until','error_code','started_at','finished_at','updated_at']) IS DISTINCT FROM
     (to_jsonb(OLD)-ARRAY['status','cancel_requested','worker_id','lease_token','lease_until','error_code','started_at','finished_at','updated_at']) THEN
   RAISE EXCEPTION 'campaign execution configuration is immutable';
  END IF;
 ELSE
  IF (to_jsonb(NEW)-ARRAY['status','native_action_id','execution_config','execution_config_sha256','receipt_id','error_code','started_at','finished_at','updated_at']) IS DISTINCT FROM
     (to_jsonb(OLD)-ARRAY['status','native_action_id','execution_config','execution_config_sha256','receipt_id','error_code','started_at','finished_at','updated_at']) THEN
   RAISE EXCEPTION 'campaign attempt configuration is immutable';
  END IF;
  IF OLD.execution_config IS NOT NULL AND (NEW.execution_config IS DISTINCT FROM OLD.execution_config OR NEW.execution_config_sha256 IS DISTINCT FROM OLD.execution_config_sha256) THEN
   RAISE EXCEPTION 'bound validation selection cannot be replaced';
  END IF;
  IF OLD.native_action_id IS NOT NULL AND NEW.native_action_id IS DISTINCT FROM OLD.native_action_id THEN
   RAISE EXCEPTION 'original native action cannot be replaced';
  END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER model_lab_campaign_run_identity BEFORE UPDATE OR DELETE ON model_lab_campaign_runs
 FOR EACH ROW EXECUTE FUNCTION model_lab_campaign_execution_identity();
CREATE TRIGGER model_lab_campaign_attempt_identity BEFORE UPDATE OR DELETE ON model_lab_campaign_attempts
 FOR EACH ROW EXECUTE FUNCTION model_lab_campaign_execution_identity();

CREATE TABLE model_lab_measurement_units (
 id text PRIMARY KEY, campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id), head_epoch bigint NOT NULL CHECK(head_epoch>0),
 content jsonb NOT NULL,content_sha256 text NOT NULL UNIQUE,
 source_receipt_id text NOT NULL REFERENCES model_lab_scientific_records(id),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_measurement_unit_immutable BEFORE UPDATE OR DELETE ON model_lab_measurement_units
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TABLE model_lab_campaign_assessments (
 id text PRIMARY KEY,campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),head_epoch bigint NOT NULL CHECK(head_epoch>0),
 reviewer_id text NOT NULL REFERENCES users(id),kind text NOT NULL, evidence_digest text NOT NULL,
 content jsonb NOT NULL,content_sha256 text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,head_epoch,reviewer_id,kind,evidence_digest)
);
CREATE TRIGGER model_lab_campaign_assessment_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_assessments
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TABLE model_lab_campaign_reservations (
 run_id text PRIMARY KEY REFERENCES model_lab_campaign_runs(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),head_epoch bigint NOT NULL,
 matrix_digest text NOT NULL,budget jsonb NOT NULL,planned_native_operations integer NOT NULL CHECK(planned_native_operations>=0),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_campaign_reservation_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_reservations
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TABLE model_lab_campaign_dispatches (
 action_id text PRIMARY KEY,run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 attempt_id text NOT NULL UNIQUE REFERENCES model_lab_campaign_attempts(id),
 intent jsonb NOT NULL,intent_sha256 text NOT NULL,
 status text NOT NULL DEFAULT 'reserved' CHECK(status IN('reserved','running','completed','failed','uncertain')),
 receipt jsonb,receipt_sha256 text,created_at timestamptz NOT NULL DEFAULT now(),updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE model_lab_campaign_pairs (
 id text PRIMARY KEY,run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 attempt_id text NOT NULL REFERENCES model_lab_campaign_attempts(id),sample_id text NOT NULL,seed bigint NOT NULL,
 experiment_id text NOT NULL UNIQUE REFERENCES model_lab_experiments(id),
 pair jsonb NOT NULL,pair_sha256 text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(attempt_id,sample_id,seed)
);
CREATE TRIGGER model_lab_campaign_pair_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_pairs
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();

CREATE TABLE model_lab_campaign_storage_reservations (
 id text PRIMARY KEY,run_id text NOT NULL REFERENCES model_lab_campaign_runs(id),
 scope text NOT NULL,bytes bigint NOT NULL CHECK(bytes>0),detail jsonb NOT NULL,
 detail_sha256 text NOT NULL,created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(run_id,scope)
);
CREATE TRIGGER model_lab_campaign_storage_reservation_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_storage_reservations
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
