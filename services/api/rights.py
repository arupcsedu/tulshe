"""Durable source/account withdrawal and immediate dependent-release blocking."""
from .db import transaction,uid
from .errors import fail


def store():
    from ml.lineage import configured
    return configured()

def enqueue_asset(conn,workspace,assets):
    for ident in assets:
        conn.execute("INSERT INTO rights_withdrawals(id,event_key,kind,subject_id,workspace_id) VALUES(%s,%s,'asset',%s,%s) ON CONFLICT(event_key) DO NOTHING",(uid('rights'),'asset:'+ident,ident,workspace))
        from .cache_lifecycle import enqueue
        enqueue(conn,workspace,event_key='cache:asset:'+ident,reason='asset_deleted_or_retained')

def enqueue_account(conn,user):
    from .cache_lifecycle import enqueue
    for row in conn.execute('SELECT workspace_id FROM memberships WHERE user_id=%s',(user,)).fetchall():enqueue(conn,row['workspace_id'],event_key='cache:account:'+user+':'+row['workspace_id'],reason='account_deleted')
    conn.execute("INSERT INTO rights_withdrawals(id,event_key,kind,subject_id) VALUES(%s,%s,'account',%s) ON CONFLICT(event_key) DO NOTHING",(uid('rights'),'account:'+user,user))

def withdrawn(conn,cap):
    if cap.get('route')=='native-private-adapter':
        from .native_private import withdrawn as native_withdrawn
        return native_withdrawn(conn,cap)
    if cap.get('route') not in {'trained-smollm-cpu','trained-private-smollm-cpu'}:return False
    lineage=store();release=cap['release_id']
    if cap.get('route')=='trained-private-smollm-cpu':
        from ml.private_registry import configured
        namespace=cap.get('workspace_namespace')
        if not namespace or cap.get('workspace_id',namespace)!=namespace:return True
        try:
            registry=configured();registry.assert_allowed(release,namespace,cap.get('checkpoint_digest'))
            dependencies=registry.dependencies(release,namespace)
        except (OSError,ValueError):return True
        from .private_adapter import approved_release
        if not approved_release(conn,cap):return True
    else:dependencies=lineage.dependencies(release)
    if lineage.is_withdrawn(release):return True
    sources=dependencies.get('source_ids',[]);accounts=dependencies.get('account_ids',[])
    if not sources and not accounts:return False
    return bool(conn.execute("SELECT 1 FROM rights_withdrawals WHERE (kind='asset' AND subject_id=ANY(%s)) OR (kind='account' AND subject_id=ANY(%s)) LIMIT 1",(sources,accounts)).fetchone())

def assert_allowed(conn,cap):
    if withdrawn(conn,cap):fail(503,'release_retired','This model release was withdrawn because a dependent source or consent is no longer eligible.')

def backfill(limit=1000):
    with transaction() as conn:
        assets=conn.execute("""INSERT INTO rights_withdrawals(id,event_key,kind,subject_id,workspace_id)
          SELECT 'rights_backfill_'||md5('asset:'||a.id),'asset:'||a.id,'asset',a.id,a.workspace_id FROM assets a
          WHERE (a.status IN ('deleted','expired','rejected') OR a.expires_at<=now())
          AND NOT EXISTS(SELECT 1 FROM rights_withdrawals w WHERE w.event_key='asset:'||a.id)
          LIMIT %s ON CONFLICT(event_key) DO NOTHING""",(limit,)).rowcount
        accounts=conn.execute("""INSERT INTO rights_withdrawals(id,event_key,kind,subject_id)
          SELECT 'rights_backfill_'||md5('account:'||u.id),'account:'||u.id,'account',u.id FROM users u
          WHERE u.deleted_at IS NOT NULL AND NOT EXISTS(SELECT 1 FROM rights_withdrawals w WHERE w.event_key='account:'||u.id)
          LIMIT %s ON CONFLICT(event_key) DO NOTHING""",(limit,)).rowcount
    return assets+accounts

def _enqueue_retired_caches(conn,release_ids):
    from .cache_lifecycle import enqueue
    for release in sorted(set(release_ids)):
        enqueue(conn,release_id=release,event_key='cache:release-retired:'+release,reason='release_retired')

def cleanup(limit=100):
    from ml.pretrained_registry import configured
    backfill()
    lineage=store();registry=None;processed=0
    lineage.expire()
    with transaction() as conn:
        rows=conn.execute("SELECT * FROM rights_withdrawals WHERE state='pending' ORDER BY created_at,id LIMIT %s FOR UPDATE SKIP LOCKED",(limit,)).fetchall()
        for row in rows:
            try:
                if row['kind']=='asset':lineage.withdraw_source(source_id=row['subject_id'],event_id=row['event_key'])
                else:lineage.withdraw_account(row['subject_id'],event_id=row['event_key'])
                if registry is None:registry=configured()
                result=lineage.apply_withdrawals(registry)
                _enqueue_retired_caches(conn,result['retired_releases'])
                conn.execute("UPDATE rights_withdrawals SET state='done',attempts=attempts+1,last_error_class=NULL,updated_at=now() WHERE id=%s",(row['id'],));processed+=1
            except Exception as error:conn.execute('UPDATE rights_withdrawals SET attempts=attempts+1,last_error_class=%s,updated_at=now() WHERE id=%s',(type(error).__name__[:80],row['id']))
    result=lineage.apply_withdrawals(registry or configured())
    # Signed lineage survives a PostgreSQL rollback/crash after file retirement.
    # Reconcile historic IDs so that boundary never loses cache invalidation.
    with transaction() as conn:_enqueue_retired_caches(conn,result['retired_releases']+lineage.retired_release_ids())
    return processed
