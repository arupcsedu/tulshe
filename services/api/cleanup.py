"""Retryable asset cleanup; access is revoked before physical removal."""
import argparse
from . import assets,object_store
from .db import transaction,audit

def cleanup():
    with transaction() as conn:
        rows=conn.execute("SELECT * FROM assets WHERE (status IN ('deleted','expired') OR expires_at<=now()) AND COALESCE(metadata->>'cleaned','false')<>'true' FOR UPDATE SKIP LOCKED LIMIT 100").fetchall()
        for row in rows:
            if row["metadata"].get("cleaned"):continue
            conn.execute("UPDATE assets SET status=CASE WHEN status='deleted' THEN 'deleted' ELSE 'expired' END WHERE id=%s",(row["id"],))
            assets.path_for(row).unlink(missing_ok=True)
            if object_store.enabled():object_store.S3Store().delete(row["object_key"])
            conn.execute("UPDATE assets SET metadata=metadata||'{\"cleaned\":true}'::jsonb WHERE id=%s",(row["id"],))
            audit(conn,row["workspace_id"],None,"asset.cleaned",row["id"])
    return len(rows)

if __name__=="__main__":print({"processed":cleanup()})
