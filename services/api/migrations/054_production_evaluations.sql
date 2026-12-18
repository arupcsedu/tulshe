-- Private serving qualification is a separate operation, never a training run.
ALTER TABLE model_lab_experiments ADD COLUMN operation text NOT NULL DEFAULT 'train_evaluate'
 CHECK(operation IN ('train_evaluate','production_evaluation'));
CREATE OR REPLACE FUNCTION model_lab_immutable_configuration() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.workspace_id<>OLD.workspace_id OR NEW.owner_id<>OLD.owner_id OR NEW.operator_id<>OLD.operator_id
 OR NEW.session_hash<>OLD.session_hash OR NEW.request_id<>OLD.request_id OR NEW.request_hash<>OLD.request_hash
 OR NEW.config<>OLD.config OR NEW.config_sha256<>OLD.config_sha256 OR NEW.idempotency_key<>OLD.idempotency_key
 OR NEW.operation<>OLD.operation THEN RAISE EXCEPTION 'model lab experiment configuration is immutable'; END IF;
 RETURN NEW;
END; $$;
CREATE TABLE model_lab_production_evaluations (
 experiment_id text PRIMARY KEY REFERENCES model_lab_experiments(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 head_epoch bigint NOT NULL CHECK(head_epoch>0),
 approved_pair_id text NOT NULL,
 pair_digest text NOT NULL,
 request_body_digest text NOT NULL,
 authority_sha256 text NOT NULL,
 source_adapter_campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_production_evaluations_immutable BEFORE UPDATE OR DELETE ON model_lab_production_evaluations
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE TABLE model_lab_production_pairs (
 workspace_id text NOT NULL REFERENCES workspaces(id),
 approved_pair_id text NOT NULL,
 identity_sha256 text NOT NULL,
 pair_digest text NOT NULL,
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 head_epoch bigint NOT NULL CHECK(head_epoch>0),
 operator_id text NOT NULL REFERENCES users(id),
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,approved_pair_id)
);
CREATE TRIGGER model_lab_production_pairs_immutable BEFORE UPDATE OR DELETE ON model_lab_production_pairs
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
CREATE UNIQUE INDEX model_lab_one_production_variant ON jobs
 (workspace_id,(payload->'model_lab_production_context'->>'experiment_id'),
 (payload->'model_lab_production_context'->>'variant'))
 WHERE payload->>'internal_purpose'='model_lab_production';
