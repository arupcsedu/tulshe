"""Deletion of private derivations; owned disposable CPU PostgreSQL only."""
from copy import deepcopy

import psycopg
import pytest

from . import assets, chat_jobs, chats, cleanup, config, db, retention
from .test_operations import environment
from .test_chat_access import rows, owned_boundary, derived_export


def deleted_source(conn):
    return chats.delete(conn, {'user_id':'owner'}, {'id':'workspaceA'}, 'chatA')


def pins(payload):
    return {k:v for k,v in payload.items() if k not in {'input','consent','video_planning','content_removed'}}


def test_lineage_deletion_erases_active_quotes_completed_outputs_and_artifact_copies(rows):
    with db.transaction() as conn:
        payload,asset=derived_export(conn,'derivedRetention',['chatA'])
        conn.execute("UPDATE jobs SET output_text='Private copied output',result=%s WHERE id='derivedRetention'",(db.jsonb({'text':'Private copied output'}),))
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) SELECT 'derivedCopy','workspaceB','projectB',status,filename,mime_type,size_bytes,checksum,'derivedCopy',metadata,expires_at FROM assets WHERE id=%s",(asset,))
        abandoned={**deepcopy(payload),'id':'q_abandoned'}
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES('q_abandoned','workspaceA','owner','projectA',%s,now()+interval '1 hour')",(db.jsonb(abandoned),))
        objects=conn.execute('SELECT * FROM assets WHERE id=ANY(%s)',([asset,'derivedCopy'],)).fetchall()
        for row in objects:
            path=assets.path_for(row);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'Synthetic private bytes')
        deleted_source(conn)
    result=retention.cleanup()
    assert result['chat_assets_revoked']>=2
    with db.transaction() as conn:
        job=conn.execute("SELECT * FROM jobs WHERE id='derivedRetention'").fetchone()
        assert job['payload']['content_removed'] and job['payload']['input']=={'prompt':'','asset_ids':[]}
        assert job['output_text']=='' and job['result'] is None
        assert pins(job['payload'])==pins(payload)
        assert job['max_credits']==job['charged_credits']==job['released_credits']==0
        for ident in ('q_derivedRetention','q_abandoned'):
            quote=conn.execute('SELECT * FROM quotes WHERE id=%s',(ident,)).fetchone()
            assert quote['expires_at']>db.now() and quote['payload']['content_removed']
            assert pins(quote['payload'])==pins(payload if ident=='q_derivedRetention'else abandoned)
        assert all(row['status']=='deleted'for row in conn.execute('SELECT status FROM assets WHERE id=ANY(%s)',([asset,'derivedCopy'],)).fetchall())
        assert conn.execute("SELECT payload->>'content_removed' removed FROM jobs WHERE id='legacyA'").fetchone()['removed'] is None
    # The unchanged standard asset cleanup now removes the queued local files.
    cleanup.cleanup()
    for row in objects:assert not assets.path_for(row).exists()


@pytest.mark.parametrize('cause',['project','account'])
def test_source_project_or_account_deletion_erases_derivatives_in_other_live_projects(environment,cause):
    with db.transaction() as conn:
        source=chats.create(conn,{'user_id':'owner'},{'id':'workspaceA'},{},'retention-canonical-source-chat')
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('destination','workspaceA','Separate live project')")
        # Lifecycle storage tests use a real canonical chat ID/body; the ACL
        # fixtures deliberately use short metadata-only IDs and have no body.
        moved={'id':'q_destination','mode':'image','capability_id':'synthetic-image',
               'model_id':'synthetic-image','route':'fixture-image','release_id':'synthetic-retention-v1',
               'price_version':config.PRICE_VERSION,'retention_days':30,'limits':{},
               'input':{'prompt':'Synthetic private copy','asset_ids':[]},'private_chat_ids':[source['id']]}
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES('q_destination','workspaceA','owner','destination',%s,now()+interval '1 hour')",(db.jsonb(moved),))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES('destinationJob','workspaceA','owner','destination','q_destination','destination-key',%s,%s,'completed','released',0)",('f'*64,db.jsonb(moved)))
        if cause=='project':conn.execute('UPDATE projects SET archived=true WHERE id=%s',(source['project_id'],))
        else:conn.execute("UPDATE users SET deleted_at=now() WHERE id='owner'")
    retention.cleanup()
    with db.transaction() as conn:
        assert conn.execute("SELECT archived FROM projects WHERE id='destination'").fetchone()['archived'] is False
        assert conn.execute("SELECT payload->>'content_removed' removed FROM jobs WHERE id='destinationJob'").fetchone()['removed']=='true'
        assert conn.execute("SELECT payload->>'content_removed' removed FROM quotes WHERE id='q_destination'").fetchone()['removed']=='true'


def test_deleting_source_cancels_queued_and_processing_derivatives_without_touching_shared_jobs(rows):
    with db.transaction() as conn:
        derived_export(conn,'queuedDerived',['chatA']);derived_export(conn,'runningDerived',['chatA'])
        conn.execute("UPDATE jobs SET state=CASE WHEN id='queuedDerived' THEN 'queued' ELSE 'processing' END WHERE id IN ('queuedDerived','runningDerived')")
        deleted_source(conn)
        queued=conn.execute("SELECT state,cancel_requested FROM jobs WHERE id='queuedDerived'").fetchone()
        running=conn.execute("SELECT state,cancel_requested FROM jobs WHERE id='runningDerived'").fetchone()
        assert queued=={'state':'cancelled','cancel_requested':True}
        assert running=={'state':'processing','cancel_requested':True}
        assert conn.execute("SELECT cancel_requested FROM jobs WHERE id='legacyA'").fetchone()['cancel_requested'] is False


def test_cross_workspace_derivative_is_runtime_revoked_without_foreign_workspace_or_job_locks(rows):
    with db.transaction() as conn:
        payload=deepcopy(conn.execute("SELECT payload FROM jobs WHERE id='legacyA'").fetchone()['payload'])
        payload.update(id='q_foreignDestination',private_chat_ids=['chatA'])
        conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES('q_foreignDestination','workspaceB','owner','projectB',%s,now()+interval '1 hour')",(db.jsonb(payload),))
        conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES('foreignDestination','workspaceB','owner','projectB','q_foreignDestination','foreign-destination-key',%s,%s,'queued','released',0)",('f'*64,db.jsonb(payload)))
        assert chat_jobs.runtime_live(conn,payload)
        calls=[]
        class RecordingConnection:
            def execute(self,query,params=()):
                calls.append((str(query),params))
                if 'FOR UPDATE'in str(query):
                    assert params not in [('workspaceB',),('foreignDestination',)]
                return conn.execute(query,params)
        deleted_source(RecordingConnection())
        assert not chat_jobs.runtime_live(conn,payload)
        assert conn.execute("SELECT state,cancel_requested FROM jobs WHERE id='foreignDestination'").fetchone()=={'state':'queued','cancel_requested':False}
        assert not any('UPDATE jobs SET cancel_requested'in query and params==('foreignDestination',)for query,params in calls)


def test_unexpired_quote_erasure_cannot_use_another_owners_deleted_chat_or_change_pins(rows):
    with db.transaction() as conn:
        own,_=derived_export(conn,'ownRetention',['chatA'])
        foreign,_=derived_export(conn,'foreignRetention',['chatPeer'])
        conn.execute("UPDATE chat_sessions SET deleted_at=now() WHERE id IN ('chatA','chatPeer')")
    for ident,payload in [('foreignRetention',foreign),('ownRetention',{**own,'release_id':'tampered-release'})]:
        with pytest.raises(psycopg.Error,match='Append-only quote'):
            with db.transaction() as conn:
                conn.execute('UPDATE quotes SET payload=%s WHERE id=%s',(db.jsonb(retention.erased_payload(payload)),'q_'+ident))
    with db.transaction() as conn:
        conn.execute("UPDATE quotes SET payload=%s WHERE id='q_ownRetention'",(db.jsonb(retention.erased_payload(own)),))
