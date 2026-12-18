-- Roll forward immutable experiments into a linear revision chain. Existing
-- rows/configuration hashes are not updated or deleted by this migration.
ALTER TABLE model_lab_campaigns ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK(revision>0);
ALTER TABLE model_lab_campaigns ADD COLUMN head_epoch bigint NOT NULL DEFAULT 1 CHECK(head_epoch>0);
ALTER TABLE model_lab_campaigns ADD COLUMN supersedes_campaign_id text UNIQUE REFERENCES model_lab_campaigns(id);
ALTER TABLE model_lab_campaigns ADD COLUMN revision_reason text NOT NULL DEFAULT '';
ALTER TABLE model_lab_campaigns DROP CONSTRAINT model_lab_campaigns_workspace_id_dataset_id_key;
ALTER TABLE model_lab_campaigns ADD UNIQUE(workspace_id,dataset_id,revision);
ALTER TABLE model_lab_campaigns ADD UNIQUE(id,workspace_id,dataset_id,head_epoch);

CREATE TABLE model_lab_curriculum_heads (
 workspace_id text NOT NULL REFERENCES workspaces(id),
 dataset_id text NOT NULL,
 campaign_id text NOT NULL UNIQUE,
 epoch bigint NOT NULL CHECK(epoch>0),
 PRIMARY KEY(workspace_id,dataset_id),
 FOREIGN KEY(campaign_id,workspace_id,dataset_id,epoch)
  REFERENCES model_lab_campaigns(id,workspace_id,dataset_id,head_epoch)
);
INSERT INTO model_lab_curriculum_heads(workspace_id,dataset_id,campaign_id,epoch)
 SELECT workspace_id,dataset_id,id,1 FROM model_lab_campaigns;

CREATE FUNCTION model_lab_head_transition() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE successor model_lab_campaigns;
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'canonical campaign heads cannot be deleted'; END IF;
 SELECT * INTO successor FROM model_lab_campaigns WHERE id=NEW.campaign_id;
 IF NEW.workspace_id<>OLD.workspace_id OR NEW.dataset_id<>OLD.dataset_id OR NEW.epoch<>OLD.epoch+1
  OR successor.supersedes_campaign_id IS DISTINCT FROM OLD.campaign_id
  OR successor.revision<>(SELECT revision+1 FROM model_lab_campaigns WHERE id=OLD.campaign_id) THEN
  RAISE EXCEPTION 'canonical campaign head transitions must advance one immutable revision';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER model_lab_head_transition BEFORE UPDATE OR DELETE ON model_lab_curriculum_heads
 FOR EACH ROW EXECUTE FUNCTION model_lab_head_transition();

CREATE FUNCTION model_lab_revision_parent() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE parent model_lab_campaigns;
BEGIN
 IF NEW.supersedes_campaign_id IS NULL THEN
  IF NEW.revision<>1 OR NEW.head_epoch<>1 THEN RAISE EXCEPTION 'initial campaign revision must be one'; END IF;
 ELSE
  SELECT * INTO parent FROM model_lab_campaigns WHERE id=NEW.supersedes_campaign_id;
  IF NOT FOUND OR parent.workspace_id<>NEW.workspace_id OR parent.dataset_id<>NEW.dataset_id
   OR NEW.revision<>parent.revision+1 OR NEW.head_epoch<>parent.head_epoch+1
   OR length(btrim(NEW.revision_reason))<20 OR length(NEW.revision_reason)>2000 THEN
   RAISE EXCEPTION 'invalid immutable revision parent';
  END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER model_lab_revision_parent BEFORE INSERT ON model_lab_campaigns
 FOR EACH ROW EXECUTE FUNCTION model_lab_revision_parent();

CREATE TABLE model_lab_campaign_packets (
 campaign_id text PRIMARY KEY REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 dataset_manifest_digest text NOT NULL,
 packet_digest text NOT NULL,
 zip_sha256 text NOT NULL,
 entry jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TRIGGER model_lab_campaign_packets_immutable BEFORE UPDATE OR DELETE ON model_lab_campaign_packets
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();

CREATE TABLE model_lab_final_cohorts (
 campaign_id text PRIMARY KEY REFERENCES model_lab_campaigns(id),
 workspace_id text NOT NULL REFERENCES workspaces(id),
 dataset_id text NOT NULL,
 head_epoch bigint NOT NULL,
 dataset_manifest_digest text NOT NULL,
 split_sha256 text NOT NULL,
 cohort_digest text NOT NULL,
 group_records jsonb NOT NULL,
 groups_digest text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(campaign_id,cohort_digest),
 UNIQUE(campaign_id,workspace_id,dataset_id,cohort_digest),
 FOREIGN KEY(campaign_id,workspace_id,dataset_id,head_epoch)
  REFERENCES model_lab_campaigns(id,workspace_id,dataset_id,head_epoch)
);
CREATE TRIGGER model_lab_final_cohorts_immutable BEFORE UPDATE OR DELETE ON model_lab_final_cohorts
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();

CREATE TABLE model_lab_heldout_exposures (
 workspace_id text NOT NULL REFERENCES workspaces(id),
 dataset_id text NOT NULL,
 source_group_id text NOT NULL,
 source_fingerprint text NOT NULL,
 campaign_id text NOT NULL,
 cohort_digest text NOT NULL,
 exposure_receipt_sha256 text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(workspace_id,dataset_id,source_group_id),
 UNIQUE(workspace_id,dataset_id,source_fingerprint),
 FOREIGN KEY(campaign_id,workspace_id,dataset_id,cohort_digest)
  REFERENCES model_lab_final_cohorts(campaign_id,workspace_id,dataset_id,cohort_digest)
);
CREATE TRIGGER model_lab_heldout_exposures_immutable BEFORE UPDATE OR DELETE ON model_lab_heldout_exposures
 FOR EACH ROW EXECUTE FUNCTION model_lab_curriculum_immutable();
