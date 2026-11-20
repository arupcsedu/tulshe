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


def reconcile():
    """Reclaim only this registry's orphan cells behind the staff claim fence."""
    from ml.private_registry import configured
    from ml.pipeline import digest
    from .db import transaction

    registry=configured()
    with transaction() as conn:
        # Match action creation/claim. A newly claimed action cannot launch
        # between the active-action snapshot and the signed-registry decision.
        conn.execute('SELECT pg_advisory_xact_lock(7092124)')
        def active_releases(state):
            rows=conn.execute(
                "SELECT a.id,a.parameters FROM admin_actions a JOIN users u ON u.id=a.operator_id "
                "JOIN sessions s ON s.token_hash=a.session_hash AND s.user_id=u.id "
                "JOIN session_stepups p ON p.token_hash=s.token_hash "
                "WHERE a.kind='private.verify_fixture' AND a.state='running' "
                "AND a.cancel_requested=false AND a.lease_token IS NOT NULL AND length(a.lease_token)>0 "
                "AND a.lease_until>clock_timestamp() AND u.is_staff=true AND u.deleted_at IS NULL "
                "AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp() "
                "AND p.expires_at>clock_timestamp()"
            ).fetchall()
            active=set()
            for row in rows:
                event=state.get('qualifications',{}).get(digest({'qualification_event':row['id']}))
                if not isinstance(event,dict) or event.get('state') not in {'dispatching','qualified'}:continue
                release=event.get('release_id');namespace=row['parameters'].get('workspace_id')
                if event.get('workspace_namespace')!=namespace:continue
                expected=digest({'release_id':release,'namespace':namespace,'event_id':row['id']})
                if event.get('request_hash')!=expected:continue
                try:manifest=registry.read(release,namespace,allow_retired=True)
                except (OSError,ValueError):continue
                if manifest.get('source_release_id')!=row['parameters'].get('source_release_id'):continue
                active.add(release)
            return frozenset(active)
        def approved_releases(state):
            approved=set()
            for release,cell in state.get('warm',{}).items():
                namespace=cell.get('workspace_namespace')
                try:manifest=registry.read(release,namespace,allow_retired=True)
                except (OSError,ValueError):continue
                if approved_release(conn,{'workspace_namespace':namespace,'release_id':release,
                                          'checkpoint_digest':manifest.get('checkpoint_digest')}):
                    approved.add(release)
            return frozenset(approved)
        return registry.reconcile(active_release_ids=active_releases,
                                  approved_release_ids=approved_releases)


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
