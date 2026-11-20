"""Recheck private deployment rights at every publication boundary."""
from . import jobs


def approved_release(conn, cap):
    """A signed file activation alone cannot authorize public API serving.

    Qualification may survive a controller crash before its PostgreSQL commit.
    Bind availability to the completed server action and its exact pinned result.
    """
    return bool(conn.execute(
        "SELECT 1 FROM admin_actions WHERE kind='private.verify_fixture' AND state='completed' "
        "AND cancel_requested=false AND parameters->>'workspace_id'=%s "
        "AND result->>'workspace_namespace'=%s AND result->>'release_id'=%s "
        "AND result->>'checkpoint_digest'=%s AND result->'actual_cpu_output'='true'::jsonb LIMIT 1",
        (cap.get('workspace_namespace'),cap.get('workspace_namespace'),cap.get('release_id'),cap.get('checkpoint_digest')),
    ).fetchone())


def publishable(conn, job):
    from .rights import withdrawn
    if not withdrawn(conn, job['payload']):
        return True
    conn.execute("UPDATE jobs SET output_text='',result=NULL WHERE id=%s", (job['id'],))
    jobs.terminal(conn, job['workspace_id'], job['id'], 'failed', error={
        'code':'release_withdrawn',
        'message':'The private model or its source rights changed. Your hold was released.',
    })
    return False
