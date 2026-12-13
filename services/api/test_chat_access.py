"""Private-chat ACL checks; SQL cases require owned disposable PostgreSQL."""
from copy import deepcopy
import os

from fastapi import HTTPException
from psycopg.conninfo import conninfo_to_dict
import pytest

from . import chat_access as access, config, db
from .test_operations import environment


@pytest.fixture(autouse=True)
def owned_boundary(request):
    if 'environment' not in request.fixturenames:
        return
    supplied = os.getenv('DATABASE_URL')
    if not supplied:
        pytest.skip('Use the explicit owned_postgres CPU wrapper.')
    given = conninfo_to_dict(supplied);configured = conninfo_to_dict(config.DATABASE_URL)
    for value in (given, configured):
        assert value.get('host') == '127.0.0.1'
        assert value.get('port') not in {None, '', '5432', '55432'}
        assert value.get('user') == value.get('dbname') == 'cpu_qa'
    assert given == configured


class NoDatabase:
    def execute(self, *_args, **_kwargs):
        raise AssertionError('Malformed identifiers must not query a database')


@pytest.mark.parametrize('alias', ['j; SELECT 1', 'j.x', '', 'j--', '1j', None])
def test_list_aliases_never_accept_sql_input(alias):
    with pytest.raises(ValueError):access.visible_job_sql(alias)
    with pytest.raises(ValueError):access.visible_asset_sql(alias)


@pytest.mark.parametrize('value', ['', '../job', 'job\x00x', {'id': 'job', 'workspace_id': 'foreign'}])
def test_malformed_or_foreign_job_row_never_reads(value):
    with pytest.raises(HTTPException) as error:access.assert_job(NoDatabase(), 'workspaceA', 'owner', value)
    assert error.value.status_code == 404


@pytest.mark.parametrize('value', ['', '../asset', 'asset\x00x', {'id': 'asset', 'workspace_id': 'foreign'}])
def test_malformed_or_foreign_asset_row_never_reads(value):
    with pytest.raises(HTTPException) as error:access.assert_asset(NoDatabase(), 'workspaceA', 'owner', value)
    assert error.value.status_code == 404


@pytest.fixture
def rows(environment):
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','editor'),('workspaceB','owner','editor')")
        conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('projectA','workspaceA','A'),('projectB','workspaceB','B')")
        for ident, workspace, user, project in [('chatA','workspaceA','owner','projectA'),('chatPeer','workspaceA','other','projectA'),('chatB','workspaceB','other','projectB')]:
            conn.execute('INSERT INTO chat_sessions(id,workspace_id,user_id,project_id,idempotency_key,request_hash) VALUES(%s,%s,%s,%s,%s,%s)',
                         (ident,workspace,user,project,ident,'f'*64))
        def job(ident, workspace='workspaceA', user='owner', project='projectA', binding=None, purpose=None):
            payload={'mode':'image','capability_id':'synthetic-image','model_id':'synthetic-image',
                     'route':'fixture-image','release_id':'synthetic-access-v1','price_version':config.PRICE_VERSION,
                     'limits':{},'input':{'prompt':'Synthetic generated input','asset_ids':[]},'retention_days':30,
                     **({'chat':binding} if binding is not None else {}),**({'internal_purpose':purpose} if purpose else {})}
            conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,%s,%s,%s,%s,now()+interval '5 minutes')", ('q_'+ident,workspace,user,project,db.jsonb(payload)))
            conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,'completed','released',0)",
                         (ident,workspace,user,project,'q_'+ident,ident,'f'*64,db.jsonb(payload)))
        def binding(chat,turn):return {'chat_id':chat,'turn_id':turn,'prompt_sha256':'a'*64}
        job('legacyA');job('privateA',binding=binding('chatA','turnA'))
        job('privatePeer',user='other',binding=binding('chatPeer','turnPeer'))
        job('privateB','workspaceB','other','projectB',binding('chatB','turnB'))
        job('orphan',binding=binding('missing','turnMissing'))
        job('wrongTurn',binding=binding('chatA','turnWrong'))
        job('planningA',purpose='video_prompt_plan');job('planningPeer',user='other',purpose='video_prompt_plan')
        for turn, chat, ordinal, job_id in [('turnA','chatA',1,'privateA'),('turnWrong','chatA',2,'orphan'),('turnPeer','chatPeer',1,'privatePeer'),('turnB','chatB',1,'privateB')]:
            conn.execute("INSERT INTO chat_turns(id,chat_id,ordinal,idempotency_key,request_hash,prompt_sha256,mode,job_id) VALUES(%s,%s,%s,%s,%s,%s,'image',%s)",
                         (turn,chat,ordinal,turn,'f'*64,'a'*64,job_id))
        for ident, workspace, project, origin in [('uploadA','workspaceA','projectA',None),('legacyAsset','workspaceA','projectA','legacyA'),('privateAsset','workspaceA','projectA','privateA'),('legacyCopy','workspaceB','projectB','legacyA'),('privateCopy','workspaceB','projectB','privateA')]:
            metadata={'manifest':{'job_id':origin}} if origin else {}
            conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,%s,%s,'ready','Synthetic fixture','image/png',0,%s,%s,%s,now()+interval '1 day')",(ident,workspace,project,'a'*64,ident,db.jsonb(metadata)))
    return environment


def denied(call):
    with pytest.raises(HTTPException) as error:call()
    assert error.value.status_code == 404


def visible_jobs(conn, user):
    return [r['id'] for r in conn.execute('SELECT j.id FROM jobs j WHERE j.workspace_id=%s AND '+access.visible_job_sql('j')+' ORDER BY j.id',('workspaceA',user)).fetchall()]


def visible_assets(conn, workspace, user):
    return [r['id'] for r in conn.execute('SELECT a.id FROM assets a WHERE a.workspace_id=%s AND '+access.visible_asset_sql('a')+' ORDER BY a.id',(workspace,user)).fetchall()]


def derived_export(conn, ident, lineage, user='owner'):
    payload=deepcopy(conn.execute("SELECT payload FROM jobs WHERE id='legacyA'").fetchone()['payload'])
    payload.update(id='q_'+ident,private_chat_ids=lineage)
    conn.execute("INSERT INTO quotes(id,workspace_id,user_id,project_id,payload,expires_at) VALUES(%s,'workspaceA',%s,'projectA',%s,now()+interval '5 minutes')",('q_'+ident,user,db.jsonb(payload)))
    conn.execute("INSERT INTO jobs(id,workspace_id,user_id,project_id,quote_id,idempotency_key,request_hash,payload,state,charge_state,max_credits) VALUES(%s,'workspaceA',%s,'projectA',%s,%s,%s,%s,'completed','released',0)",(ident,user,'q_'+ident,ident,'f'*64,db.jsonb(payload)))
    asset='asset_'+ident
    conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES(%s,'workspaceA','projectA','ready','Derived fixture','application/pdf',0,%s,%s,%s,now()+interval '1 day')",(asset,'a'*64,asset,db.jsonb({'manifest':{'job_id':ident}})))
    return payload,asset


def test_owned_private_derived_export_and_artifact_inherit_source_chat_owner(rows):
    with db.transaction() as conn:
        payload,asset=derived_export(conn,'derivedA',['chatA'])
        assert access.lineage_live(conn,payload,'owner')
        assert access.lineage_live(conn,payload)  # Canonical quote supplies owner.
        assert not access.lineage_live(conn,payload,'other')
        assert access.assert_job(conn,'workspaceA','owner','derivedA')['id']=='derivedA'
        assert access.assert_asset(conn,'workspaceA','owner',asset)['id']==asset
        denied(lambda:access.assert_job(conn,'workspaceA','other','derivedA'))
        denied(lambda:access.assert_asset(conn,'workspaceA','other',asset))
        assert 'derivedA' in visible_jobs(conn,'owner') and 'derivedA' not in visible_jobs(conn,'other')
        assert asset in visible_assets(conn,'workspaceA','owner') and asset not in visible_assets(conn,'workspaceA','other')
        for user in ('owner','other'):
            assert access.assert_job(conn,'workspaceA',user,'legacyA')['id']=='legacyA'
            assert access.assert_asset(conn,'workspaceA',user,'legacyAsset')['id']=='legacyAsset'
        assert access.visible_job_sql().count('%s')==access.visible_asset_sql().count('%s')==1


@pytest.mark.parametrize('change',["UPDATE chat_sessions SET deleted_at=now() WHERE id='chatA'", "DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='owner'", "UPDATE users SET deleted_at=now() WHERE id='owner'", "UPDATE projects SET archived=true WHERE id='projectA'"])
def test_owned_derived_export_is_revoked_when_any_source_scope_is_lost(rows,change):
    with db.transaction() as conn:
        payload,asset=derived_export(conn,'derivedA',['chatA'])
        conn.execute(change)
        assert not access.lineage_live(conn,payload,'owner')
        assert not access.lineage_live(conn,payload)
        denied(lambda:access.assert_job(conn,'workspaceA','owner','derivedA'))
        denied(lambda:access.assert_asset(conn,'workspaceA','owner',asset))
        assert 'derivedA' not in visible_jobs(conn,'owner')
        assert asset not in visible_assets(conn,'workspaceA','owner')


def test_owned_multiple_private_sources_require_all_canonical_chats_even_across_workspaces(rows):
    with db.transaction() as conn:
        conn.execute("INSERT INTO chat_sessions(id,workspace_id,user_id,project_id,idempotency_key,request_hash) VALUES('chatOwnB','workspaceB','owner','projectB','own-source-workspace-b',%s)",('f'*64,))
        payload,asset=derived_export(conn,'derivedMulti',['chatA','chatOwnB'])
        assert access.lineage_live(conn,payload,'owner')
        assert access.assert_asset(conn,'workspaceA','owner',asset)['id']==asset
        # A source can be copied across workspaces but still requires membership
        # and ownership in its original canonical workspace.
        conn.execute("DELETE FROM memberships WHERE workspace_id='workspaceB' AND user_id='owner'")
        assert not access.lineage_live(conn,payload)
        denied(lambda:access.assert_job(conn,'workspaceA','owner','derivedMulti'))
        denied(lambda:access.assert_asset(conn,'workspaceA','owner',asset))
        assert 'derivedMulti' not in visible_jobs(conn,'owner')


@pytest.mark.parametrize('lineage',[None,[],{},'chatA',[1],['chatA','chatA'],['missing'],['chatPeer'],['chatA']*33])
def test_owned_malformed_or_foreign_private_lineage_never_falls_back_to_shared(rows,lineage):
    with db.transaction() as conn:
        payload,asset=derived_export(conn,'derivedBad',lineage)
        assert not access.lineage_live(conn,payload,'owner')
        denied(lambda:access.assert_job(conn,'workspaceA','owner','derivedBad'))
        denied(lambda:access.assert_asset(conn,'workspaceA','owner',asset))
        assert 'derivedBad' not in visible_jobs(conn,'owner')
        assert asset not in visible_assets(conn,'workspaceA','owner')


def test_owned_runtime_lineage_owner_comes_from_the_immutable_quote(rows):
    with db.transaction() as conn:
        payload,_=derived_export(conn,'derivedA',['chatA'])
        changed={**payload,'private_chat_ids':['chatPeer']}
        assert not access.lineage_live(conn,changed)
        assert not access.lineage_live(conn,{**payload,'id':'q_absent'})
        assert not access.lineage_live(NoDatabase(),{'private_chat_ids':[]},'owner')
        assert access.lineage_live(NoDatabase(),{})


def test_owned_jobs_are_private_in_direct_reads_and_list_queries(rows):
    with db.transaction() as conn:
        assert access.assert_job(conn,'workspaceA','owner','privateA')['id']=='privateA'
        assert access.assert_job(conn,'workspaceA','other','privatePeer')['id']=='privatePeer'
        denied(lambda:access.assert_job(conn,'workspaceA','other','privateA'))
        denied(lambda:access.assert_job(conn,'workspaceB','owner','privateA'))
        denied(lambda:access.assert_job(conn,'workspaceA','owner','orphan'))
        denied(lambda:access.assert_job(conn,'workspaceA','owner','wrongTurn'))
        assert visible_jobs(conn,'owner')==['legacyA','planningA','privateA']
        assert visible_jobs(conn,'other')==['legacyA','planningPeer','privatePeer']


def test_owned_internal_planning_text_is_private_even_without_outer_chat_job(rows):
    with db.transaction() as conn:
        assert access.assert_job(conn,'workspaceA','owner','planningA')['id']=='planningA'
        assert access.assert_job(conn,'workspaceA','other','planningPeer')['id']=='planningPeer'
        denied(lambda:access.assert_job(conn,'workspaceA','other','planningA'))
        denied(lambda:access.assert_job(conn,'workspaceA','owner','planningPeer'))


@pytest.mark.parametrize('binding_change',[None,'deleted','wrong_prompt','foreign_owner','missing_turn','null_binding'])
def test_owned_chat_linked_planning_stage_never_reopens_deleted_or_invalid_chat(rows,binding_change):
    with db.transaction() as conn:
        conn.execute("UPDATE chat_turns SET job_id=NULL WHERE id='turnA'")
        binding={'chat_id':'chatA','turn_id':'turnA','prompt_sha256':'a'*64}
        if binding_change=='wrong_prompt':binding['prompt_sha256']='b'*64
        elif binding_change=='foreign_owner':binding.update(chat_id='chatPeer',turn_id='turnPeer')
        elif binding_change=='missing_turn':binding['turn_id']='absent'
        payload={'chat':None if binding_change=='null_binding' else binding}
        conn.execute("INSERT INTO video_prompt_plans(id,workspace_id,user_id,project_id,idempotency_key,request_hash,state,payload,expires_at) VALUES('planStage','workspaceA','owner','projectA','plan-stage-private-key',%s,'cancelled',%s,now()+interval '30 minutes')",('f'*64,db.jsonb(payload)))
        conn.execute("INSERT INTO video_prompt_plan_stages(plan_id,stage,job_id) VALUES('planStage','context','planningA')")
        if binding_change=='deleted':conn.execute("UPDATE chat_sessions SET deleted_at=now() WHERE id='chatA'")
        if binding_change is None:
            assert access.assert_job(conn,'workspaceA','owner','planningA')['id']=='planningA'
            assert 'planningA' in visible_jobs(conn,'owner')
        else:
            denied(lambda:access.assert_job(conn,'workspaceA','owner','planningA'))
            assert 'planningA' not in visible_jobs(conn,'owner')
        # The other user's older non-chat planning job remains creator-private.
        assert access.assert_job(conn,'workspaceA','other','planningPeer')['id']=='planningPeer'
        denied(lambda:access.assert_job(conn,'workspaceA','other','planningA'))


def test_owned_expired_plan_keeps_chat_stage_restriction_via_hash_only_binding(rows):
    with db.transaction() as conn:
        binding={'chat_id':'chatA','turn_id':'turnA','prompt_sha256':'a'*64}
        conn.execute("INSERT INTO video_prompt_plans(id,workspace_id,user_id,project_id,idempotency_key,request_hash,state,payload,expires_at) VALUES('expiredPlan','workspaceA','owner','projectA','expired-plan-stage-private-key',%s,'expired',%s,now()-interval '1 minute')",('f'*64,db.jsonb({'chat':binding,'content_removed':True})))
        conn.execute("INSERT INTO video_prompt_plan_stages(plan_id,stage,job_id) VALUES('expiredPlan','context','planningA')")
        assert access.assert_job(conn,'workspaceA','owner','planningA')['id']=='planningA'
        conn.execute("UPDATE chat_sessions SET deleted_at=now() WHERE id='chatA'")
        denied(lambda:access.assert_job(conn,'workspaceA','owner','planningA'))
        assert 'planningA' not in visible_jobs(conn,'owner')


@pytest.mark.parametrize('change',["UPDATE chat_sessions SET deleted_at=now() WHERE id='chatA'", "DELETE FROM memberships WHERE workspace_id='workspaceA' AND user_id='owner'", "UPDATE users SET deleted_at=now() WHERE id='owner'", "UPDATE projects SET archived=true WHERE id='projectA'"])
def test_owned_chat_deletion_identity_and_scope_loss_immediately_revoke(rows,change):
    with db.transaction() as conn:
        conn.execute(change)
        denied(lambda:access.assert_job(conn,'workspaceA','owner','privateA'))
        denied(lambda:access.assert_asset(conn,'workspaceA','owner','privateAsset'))
        assert 'privateA' not in visible_jobs(conn,'owner')
        assert 'privateAsset' not in visible_assets(conn,'workspaceA','owner')


def test_owned_job_binding_cannot_claim_another_turn_or_prompt_hash(rows):
    with db.transaction() as conn:
        conn.execute("UPDATE chat_turns SET prompt_sha256=%s WHERE id='turnA'",('b'*64,))
        denied(lambda:access.assert_job(conn,'workspaceA','owner','privateA'))
        assert 'privateA' not in visible_jobs(conn,'owner')


def test_owned_uploads_legacy_outputs_and_permitted_copies_keep_existing_sharing(rows):
    with db.transaction() as conn:
        for user in ('owner','other'):
            assert access.assert_job(conn,'workspaceA',user,'legacyA')['id']=='legacyA'
            for ident in ('uploadA','legacyAsset'):
                assert access.assert_asset(conn,'workspaceA',user,ident)['id']==ident
        assert access.assert_asset(conn,'workspaceB','other','legacyCopy')['id']=='legacyCopy'
        denied(lambda:access.assert_asset(conn,'workspaceA','other','privateAsset'))
        denied(lambda:access.assert_asset(conn,'workspaceB','other','privateCopy'))
        assert access.assert_asset(conn,'workspaceB','owner','privateCopy')['id']=='privateCopy'
        assert visible_assets(conn,'workspaceA','other')==['legacyAsset','uploadA']
        assert visible_assets(conn,'workspaceB','other')==['legacyCopy']
        assert visible_assets(conn,'workspaceB','owner')==['legacyCopy','privateCopy']


def test_owned_reversible_project_archive_keeps_read_access_without_lru_touch(rows):
    with db.transaction() as conn:
        before=conn.execute("SELECT last_used_at FROM chat_sessions WHERE id='chatA'").fetchone()
        conn.execute("UPDATE projects SET is_archived=true WHERE id='projectA'")
        access.assert_job(conn,'workspaceA','owner','privateA')
        access.assert_asset(conn,'workspaceA','owner','privateAsset')
        visible_jobs(conn,'owner');visible_assets(conn,'workspaceA','owner')
        assert conn.execute("SELECT last_used_at FROM chat_sessions WHERE id='chatA'").fetchone()==before


def test_owned_account_export_applies_private_job_and_generated_asset_filters(rows,monkeypatch):
    from . import chats,data_export
    observed=[]
    def no_chat_bodies(*args,**kwargs):
        observed.append(kwargs);return []
    monkeypatch.setattr(chats,'export_chats',no_chat_bodies)
    with db.transaction() as conn:
        user={'user_id':'other','email':'other@example.test','name':'Other'}
        content,assets=data_export.snapshot(conn,user,workspace_id='workspaceA')
        assert [job['id'] for job in content['jobs']]==['planningPeer','privatePeer']
        assert {asset['id'] for asset in assets}=={'uploadA','legacyAsset'}
        assert content['chats']==[] and observed[0]['workspace_id']=='workspaceA'
        assert 0<observed[0]['max_bytes']<data_export.MAX_JSON


def test_owned_cold_user_prompt_export_is_private_and_never_promotes_or_touches_lru(environment):
    from . import chats,data_export
    with db.transaction() as conn:
        conn.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES('workspaceA','other','editor')")
        own=chats.create(conn,{'user_id':'owner'},{'id':'workspaceA'},{},'own-chat-export-key')
        peer=chats.create(conn,{'user_id':'other'},{'id':'workspaceA'},{},'peer-chat-export-key')
        chats.add_turn(conn,{'user_id':'owner'},{'id':'workspaceA'},own['id'],
                       {'prompt':'Retain this user-authored first sentence. Another sentence.','mode':'text','capability_id':'auto'},'owner-turn-export-key')
        chats.add_turn(conn,{'user_id':'other'},{'id':'workspaceA'},peer['id'],
                       {'prompt':'Peer private prompt must not be exported.','mode':'text','capability_id':'auto'},'peer-turn-export-key')
        conn.execute("UPDATE chat_sessions SET last_used_at=now()-interval '20 days' WHERE id=%s",(own['id'],))
    chats.cleanup()
    with db.transaction() as conn:
        before=conn.execute('SELECT last_used_at,memory_tier,storage_locator,revision FROM chat_sessions WHERE id=%s',(own['id'],)).fetchone()
        assert before['memory_tier']=='long_term'
        content,_=data_export.snapshot(conn,{'user_id':'owner','email':'owner@example.test','name':'Owner'},workspace_id='workspaceA')
        assert [entry['chat']['id'] for entry in content['chats']]==[own['id']]
        assert content['chats'][0]['turns'][0]['prompt']=='Retain this user-authored first sentence. Another sentence.'
        assert 'Peer private prompt' not in str(content)
        after=conn.execute('SELECT last_used_at,memory_tier,storage_locator,revision FROM chat_sessions WHERE id=%s',(own['id'],)).fetchone()
        assert after==before


def test_owned_project_asset_pages_filter_private_outputs_before_limit(rows):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from .editing import router
    app=FastAPI();app.include_router(router)
    with db.transaction() as conn:
        conn.execute("INSERT INTO assets(id,workspace_id,project_id,status,filename,mime_type,size_bytes,checksum,object_key,metadata,expires_at) VALUES('aaaPrivate','workspaceA','projectA','ready','Private generated name','image/png',0,%s,'aaaPrivate',%s,now()+interval '1 day')",('a'*64,db.jsonb({'manifest':{'job_id':'privateA'}})))
    with TestClient(app) as client:
        headers=rows['headers']('other','workspaceA')
        first=client.get('/v1/projects/projectA/assets?limit=1',headers=headers)
        assert first.status_code==200,first.text
        assert [r['id'] for r in first.json()['items']]==['legacyAsset']
        assert first.json()['next_cursor']
        second=client.get('/v1/projects/projectA/assets',params={'limit':1,'cursor':first.json()['next_cursor']},headers=headers)
        assert second.status_code==200,second.text
        assert [r['id'] for r in second.json()['items']]==['uploadA']
        assert second.json()['next_cursor'] is None


def test_owned_editor_export_cannot_bypass_private_report_or_asset_access(rows,monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from . import editing
    admitted=[]
    monkeypatch.setattr(editing.jobs,'quote',lambda _c,_w,_u,body:admitted.append(body) or {'id':'synthetic-review-quote'})
    app=FastAPI();app.include_router(editing.router)
    with db.transaction() as conn:
        conn.execute('UPDATE projects SET timeline=%s WHERE id=%s',(db.jsonb({'clips':[{'asset_id':'privateAsset','offset_ms':0,'duration_ms':1000}]}),'projectA'))
    with TestClient(app) as client:
        peer=rows['headers']('other','workspaceA')
        for body in [{'format':'html','report_job_id':'privateA'},{'format':'mp4'}]:
            response=client.post('/v1/projects/projectA/exports/quote',headers=peer,json=body)
            assert response.status_code==404,response.text
        assert admitted==[]
        response=client.post('/v1/projects/projectA/exports/quote',headers=rows['headers'](),json={'format':'mp4'})
        assert response.status_code==201,response.text
        assert len(admitted)==1 and admitted[0]['input']['timeline']['clips'][0]['asset_id']=='privateAsset'
