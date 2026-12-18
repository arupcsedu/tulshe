-- Curriculum metadata does not grant native execution or publication authority.
CREATE TABLE model_lab_campaigns (
 id text PRIMARY KEY,
 workspace_id text NOT NULL REFERENCES workspaces(id),
 operator_id text NOT NULL REFERENCES users(id),
 dataset_id text NOT NULL CHECK(dataset_id IN ('kubric5d-tiny-v1','multiface-subset-v1','dl3dv-selected-v1','finevideo-subset-v1')),
 request_id text NOT NULL,
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 policy jsonb NOT NULL,
 config_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,dataset_id),
 UNIQUE(workspace_id,request_id),
 UNIQUE(operator_id,idempotency_key)
);
CREATE TABLE model_lab_curriculum_receipts (
 id text PRIMARY KEY,
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 kind text NOT NULL CHECK(kind IN ('dataset_import','split_audit','resource_profile','baseline','metric_qualification','matrix_freeze','technique_result','final_evaluation','independent_review','distribution_rights','release_publication','no_release_report','native_activation')),
 slot text NOT NULL,
 source text NOT NULL CHECK(source IN ('importer','verifier','native_controller','independent_human','release_controller')),
 content jsonb NOT NULL,
 content_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,kind,slot)
);
CREATE TABLE model_lab_curriculum_operations (
 id text PRIMARY KEY,
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 operator_id text NOT NULL REFERENCES users(id),
 request_id text NOT NULL,
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 result_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,request_id),
 UNIQUE(operator_id,idempotency_key)
);
CREATE FUNCTION model_lab_curriculum_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'model lab curriculum records are immutable';
END; $$;
CREATE TRIGGER model_lab_campaign_immutable BEFORE UPDATE OR DELETE ON model_lab_campaigns
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TRIGGER model_lab_curriculum_receipt_immutable BEFORE UPDATE OR DELETE ON model_lab_curriculum_receipts
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TRIGGER model_lab_curriculum_operation_immutable BEFORE UPDATE OR DELETE ON model_lab_curriculum_operations
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
