CREATE TABLE model_lab_campaign_review_targets (
 id text PRIMARY KEY,campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),head_epoch bigint NOT NULL,
 kind text NOT NULL,scope jsonb NOT NULL,scope_sha256 text NOT NULL,
 blind_order jsonb NOT NULL,blinding_digest text NOT NULL,target_digest text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),UNIQUE(campaign_id,head_epoch,kind,scope_sha256)
);
CREATE TRIGGER model_lab_campaign_review_target_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_review_targets
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE UNIQUE INDEX model_lab_campaign_assessment_key ON model_lab_campaign_assessments(reviewer_id,(content->>'idempotency_key'));

ALTER TABLE model_lab_scientific_records DROP CONSTRAINT model_lab_scientific_records_kind_check;
ALTER TABLE model_lab_scientific_records ADD CONSTRAINT model_lab_scientific_records_kind_check CHECK(kind IN ('split_audit','baseline','metric_qualification','power_design','inference_settings','official_evaluation_import','matrix_freeze','technique_result','final_evaluation','distribution_rights','release_publication','no_release_report','resume_qualification','engineering_interruption','statistical_design_review','operational_design_record','critical_safety_evaluation_record','campaign_budget','validation_measurements','native_execution','budget_calibration','official_evaluation_inventory','final_cohort','metric_diagnostic','engineering_calibration','final_selection','heldout_read_admission','actual_final_source_audit','human_measurements','final_measurements','operating_cost_qualification','independent_review','release_rights','release_exception','operating_cost_measurements'));
