-- Retain authenticated delivery as scientific evidence.  It is an intermediate
-- transport record, not a curriculum closure: only release_publication projects
-- the final, independently reviewed release into the curriculum receipts.
-- Migration 057 is already deployed and must remain byte-for-byte unchanged.
ALTER TABLE model_lab_scientific_records
 DROP CONSTRAINT model_lab_scientific_records_kind_check;
ALTER TABLE model_lab_scientific_records
 ADD CONSTRAINT model_lab_scientific_records_kind_check CHECK(kind IN (
 'split_audit','baseline','metric_qualification','power_design','inference_settings',
 'official_evaluation_import','matrix_freeze','technique_result','final_evaluation',
 'distribution_rights','release_publication','no_release_report','resume_qualification',
 'engineering_interruption','statistical_design_review','operational_design_record',
 'critical_safety_evaluation_record','campaign_budget','validation_measurements',
 'native_execution','budget_calibration','official_evaluation_inventory','final_cohort',
 'metric_diagnostic','engineering_calibration','final_selection','heldout_read_admission',
 'actual_final_source_audit','human_measurements','final_measurements',
 'operating_cost_qualification','independent_review','release_rights','release_exception',
 'operating_cost_measurements','release_delivery'
));
