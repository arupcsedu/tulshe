"""Durable cache retirement outbox; producers never perform network I/O."""
import asyncio
from .db import transaction,uid

def store():
    from services.workers.text_cache import configured
    return configured()

def enqueue(conn,workspace_id=None,*,release_id=None,event_key,reason):
    if workspace_id is None and release_id is None:raise ValueError('Cache invalidation requires an explicit workspace or release')
    row=conn.execute("INSERT INTO cache_invalidations(id,event_key,workspace_id,release_id,reason) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(event_key) DO UPDATE SET event_key=EXCLUDED.event_key RETURNING *",(uid('cache_invalidation'),event_key,workspace_id,release_id,reason)).fetchone()
    if (row['workspace_id'],row['release_id'],row['reason'])!=(workspace_id,release_id,reason):raise ValueError('Cache invalidation identity belongs to another scope')
    # A subsequent PostgreSQL rollback may retire extra cache cells; it can never
    # restore private data or make a deleted scope readable.
    store().invalidate(workspace_id,release_id=release_id,event_id=event_key,reason=reason)
    return row['id']

def process_pending(limit=16):
    cache=store();processed=0
    with transaction() as conn:
        rows=conn.execute("SELECT * FROM cache_invalidations WHERE state='pending' ORDER BY created_at,id LIMIT %s FOR UPDATE SKIP LOCKED",(limit,)).fetchall()
        for row in rows:
            try:
                affected=cache.invalidate(row['workspace_id'],release_id=row['release_id'],event_id=row['event_key'],reason=row['reason'])
                asyncio.run(cache.process_pending(limit=4,timeout=10))
                relevant=[cell for cell in cache.status(row['workspace_id']) if (row['release_id'] is None or cell['release_id']==row['release_id']) and ('cell_ids' not in affected or cell['id'] in affected['cell_ids'])]
                if any(not cell['purge_verified'] for cell in relevant):raise RuntimeError('Dedicated cache purge remains pending')
                conn.execute("UPDATE cache_invalidations SET state='done',attempts=attempts+1,last_error_class=NULL,updated_at=now() WHERE id=%s",(row['id'],));processed+=1
            except Exception as error:conn.execute('UPDATE cache_invalidations SET attempts=attempts+1,last_error_class=%s,updated_at=now() WHERE id=%s',(type(error).__name__[:80],row['id']))
    # Also retire expired demo/private cells even without a user deletion event.
    asyncio.run(cache.process_pending(limit=4,timeout=10))
    return processed
