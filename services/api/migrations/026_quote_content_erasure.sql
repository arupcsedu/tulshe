-- Accepted financial/route terms remain immutable. Only irreversible content
-- erasure is permitted after expiry/deletion and after any admitted job stops.
CREATE FUNCTION immutable_quote_except_erasure() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP='UPDATE'
     AND (to_jsonb(NEW)-'payload')=(to_jsonb(OLD)-'payload')
     AND NEW.payload=(OLD.payload-'input'-'consent')||'{"input":{"prompt":"","asset_ids":[]},"content_removed":true}'::jsonb
     AND (OLD.expires_at<=now() OR EXISTS(SELECT 1 FROM projects p WHERE p.id=OLD.project_id AND p.archived))
     AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.quote_id=OLD.id AND j.state NOT IN ('completed','partial','failed','cancelled'))
  THEN RETURN NEW;
  END IF;
  RAISE EXCEPTION 'Append-only quote; only eligible content erasure is permitted';
END $$;
DROP TRIGGER immutable_quote ON quotes;
CREATE TRIGGER immutable_quote BEFORE UPDATE OR DELETE ON quotes FOR EACH ROW EXECUTE FUNCTION immutable_quote_except_erasure();
