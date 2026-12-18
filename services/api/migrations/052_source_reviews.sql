-- Human source-data review only; never a model/metric/release qualification.
CREATE TABLE model_lab_source_reviews (
 id text PRIMARY KEY,
 campaign_id text NOT NULL REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 reviewer_id text NOT NULL REFERENCES users(id),
 request_id text NOT NULL,
 idempotency_key text NOT NULL,
 request_hash text NOT NULL,
 dataset_manifest_digest text NOT NULL,
 packet_digest text NOT NULL,
 packet_zip_sha256 text NOT NULL,
 decision text NOT NULL CHECK(decision IN ('approve','reject','needs-correction')),
 item_count integer NOT NULL CHECK(item_count=24),
 assessment_ciphertext jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,reviewer_id,packet_digest),
 UNIQUE(campaign_id,reviewer_id,request_id),
 UNIQUE(reviewer_id,idempotency_key)
);
CREATE INDEX model_lab_source_reviews_scope ON model_lab_source_reviews(workspace_id,campaign_id,packet_digest);
CREATE TRIGGER model_lab_source_reviews_immutable BEFORE UPDATE OR DELETE ON model_lab_source_reviews
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
