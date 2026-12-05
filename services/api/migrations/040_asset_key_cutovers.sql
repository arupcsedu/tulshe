-- Explicit one-local-asset migration authority, separate from copy-only bundles.
CREATE TABLE asset_key_cutovers (
  id text PRIMARY KEY,
  workspace_id text NOT NULL REFERENCES workspaces(id),
  asset_id text NOT NULL REFERENCES assets(id),
  operator_id text NOT NULL REFERENCES users(id),
  intent_sha256 text NOT NULL CHECK(intent_sha256 ~ '^[a-f0-9]{64}$'),
  intent jsonb NOT NULL CHECK(jsonb_typeof(intent)='object'),
  state text NOT NULL CHECK(state IN ('prepared','cutover','rolled_back')),
  rollback_authorization_sha256 text CHECK(rollback_authorization_sha256 ~ '^[a-f0-9]{64}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK((state='rolled_back')=(rollback_authorization_sha256 IS NOT NULL))
);
CREATE FUNCTION guard_asset_key_cutover() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP='DELETE' THEN RAISE EXCEPTION 'asset key migration evidence cannot be deleted'; END IF;
  IF (to_jsonb(NEW)-ARRAY['state','updated_at','rollback_authorization_sha256']) IS DISTINCT FROM
     (to_jsonb(OLD)-ARRAY['state','updated_at','rollback_authorization_sha256']) OR
     NOT ((OLD.state='prepared' AND NEW.state='cutover' AND OLD.rollback_authorization_sha256 IS NULL
           AND NEW.rollback_authorization_sha256 IS NULL) OR
          (OLD.state='cutover' AND NEW.state='rolled_back' AND OLD.rollback_authorization_sha256 IS NULL
           AND NEW.rollback_authorization_sha256 IS NOT NULL)) THEN
    RAISE EXCEPTION 'asset key migration immutable intent or state transition changed';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER asset_key_cutover_immutable BEFORE UPDATE OR DELETE ON asset_key_cutovers
FOR EACH ROW EXECUTE FUNCTION guard_asset_key_cutover();
CREATE TABLE asset_key_cutover_requests (
  request_key uuid PRIMARY KEY,
  operation_id text NOT NULL REFERENCES asset_key_cutovers(id) DEFERRABLE INITIALLY DEFERRED,
  phase text NOT NULL CHECK(phase IN ('prepared','cutover','rolled_back')),
  operator_id text NOT NULL REFERENCES users(id),
  profile_sha256 text NOT NULL CHECK(profile_sha256 ~ '^[a-f0-9]{64}$'),
  authorization_sha256 text NOT NULL CHECK(authorization_sha256 ~ '^[a-f0-9]{64}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE(operation_id,phase)
);
