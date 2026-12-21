-- Original per-request custom prompt/command custody; never scientific approval.
CREATE TABLE model_lab_private_video_previews (
 experiment_id text PRIMARY KEY REFERENCES model_lab_experiments(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 profile_id text NOT NULL CHECK(length(profile_id) BETWEEN 1 AND 120),
 profile_sha256 text NOT NULL CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
 source_pair_identity_sha256 text NOT NULL CHECK(source_pair_identity_sha256 ~ '^[a-f0-9]{64}$'),
 pair_identity_sha256 text NOT NULL CHECK(pair_identity_sha256 ~ '^[a-f0-9]{64}$'),
 request_body_digest text NOT NULL CHECK(request_body_digest ~ '^[a-f0-9]{64}$'),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_private_video_previews_immutable
 BEFORE UPDATE OR DELETE ON model_lab_private_video_previews
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
