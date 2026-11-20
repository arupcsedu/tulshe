"""Recheck private deployment rights at every publication boundary."""
from . import jobs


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
