"""Canonical immutable revisions in nonce-owned PostgreSQL; no native services."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import pytest
import psycopg
from psycopg import sql
from fastapi import HTTPException

from . import config, db, identity, model_lab_curriculum as core, model_lab_revisions as revisions
from .test_operations import environment
from .test_model_lab_curriculum_owned import (owned, owned_boundary, create, listing,
    imported_fixture, import_request, review_packet_fixture)
from .test_model_lab_cohorts_owned import advance
from .test_model_lab_source_reviews_owned import source, submit, summary


@pytest.fixture
def controller(owned):
    """Synthetic locks prove CPU custody logic; they never attest native work."""
    state=owned['tmp']/'two-a100'
    for path in [state,state/'devices',state/'devices/0',state/'devices/4']:
        path.mkdir(mode=0o700,exist_ok=True)
    for path in [state/'controller.lock',state/'devices/4/gpu4.lock']:
        path.write_bytes(b'');path.chmod(0o600)
    applied=state/'applied.json'
    applied.write_text(json.dumps({'profile':'two-a100','allowed_devices':[0,4],'cells':{'synthetic':{}}}))
    applied.chmod(0o600)
    owned['controller']=state
    return owned


def revise(env,parent,*,key='revision-two',epoch=None,user='operator',reason='Correct source captions and freeze a genuinely new independent cohort.',**extra):
    ident=parent['id']if isinstance(parent,dict)else parent
    expected=parent['head_epoch']if epoch is None and isinstance(parent,dict)else(epoch or 1)
    return env['client'].post('/v1/model-lab/curriculum/campaigns/'+ident+'/revisions',
        headers={**env['headers'](user),'Idempotency-Key':key},
        json={'request_id':key,'expected_head_epoch':expected,'reason':reason,**extra})


def test_revision_linear_head_resets_proofs_without_mutating_history(controller):
    env=controller;imported_fixture(env);first=create(env).json();assert import_request(env,first['id']).status_code==200
    _,archive=review_packet_fixture(env);old_zip=archive.read_bytes()
    with db.transaction()as conn:
        before=conn.execute('SELECT config_sha256,policy FROM model_lab_campaigns WHERE id=%s',(first['id'],)).fetchone()
        old_receipts=core._receipts(conn,first['id'])
    result=revise(env,first);assert result.status_code==201,result.text
    second=result.json();assert second['revision']==second['head_epoch']==2 and second['is_current']is True
    assert second['supersedes_campaign_id']==first['id']and second['receipts']==[]and second['review_packet']is None
    assert second['dataset_manifest_digest']is None and second['state']=='planned'
    stages=listing(env).json()['stages'];assert stages[0]['campaign']['id']==second['id']and stages[1]['locked']
    assert [c['revision']for c in stages[0]['history']]==[2,1]
    assert stages[0]['history'][1]['is_current']is False
    with db.transaction()as conn:
        assert conn.execute('SELECT config_sha256,policy FROM model_lab_campaigns WHERE id=%s',(first['id'],)).fetchone()==before
        assert core._receipts(conn,first['id'])==old_receipts
        assert conn.execute('SELECT count(*)n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT count(*)n FROM model_lab_source_reviews WHERE campaign_id=%s',(second['id'],)).fetchone()['n']==0
    archive.write_bytes(b'Global source packet changed after revision.')
    response=env['client'].get('/v1/model-lab/curriculum/campaigns/'+first['id']+'/review-packet',headers=env['headers']())
    assert response.status_code==200 and response.content==old_zip


def test_replay_recovers_archived_revision_after_another_revision(controller):
    env=controller;first=create(env).json();second=revise(env,first).json();third=revise(env,second,key='revision-three').json()
    replay=revise(env,first);assert replay.status_code==201 and replay.json()['id']==second['id']
    assert replay.json()['is_current']is False
    assert listing(env).json()['stages'][0]['campaign']['id']==third['id']
    stale=revise(env,first,key='different-stale');assert stale.status_code==409 and stale.json()['detail']['code']=='campaign_head_changed'
    conflict=revise(env,first,reason='A different valid immutable revision reason conflicts with the first.')
    assert conflict.status_code==409 and conflict.json()['detail']['code']=='idempotency_conflict'


def test_concurrent_exact_revisions_have_one_child(controller):
    env=controller;first=create(env).json()
    with ThreadPoolExecutor(max_workers=4)as pool:results=list(pool.map(lambda _:revise(env,first),range(4)))
    assert all(r.status_code==201 for r in results),[r.text for r in results]
    assert len({r.json()['id']for r in results})==1
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*)n FROM model_lab_campaigns').fetchone()['n']==2
        assert conn.execute('SELECT epoch FROM model_lab_curriculum_heads').fetchone()['epoch']==2


@pytest.mark.parametrize('condition',['nonstaff','viewer','stepup','foreign'])
def test_revision_authority_and_fresh_authentication(controller,condition):
    env=controller;first=create(env).json();user='operator'
    with db.transaction()as conn:
        if condition=='nonstaff':user='owner'
        if condition=='viewer':conn.execute("UPDATE memberships SET role='viewer'WHERE user_id='operator'")
        if condition=='stepup':conn.execute("UPDATE session_stepups SET expires_at=now()WHERE token_hash IN(SELECT token_hash FROM sessions WHERE user_id='operator')")
        if condition=='foreign':
            user='other';conn.execute("UPDATE users SET is_staff=true WHERE id='other'")
    response=revise(env,first,user=user)
    assert response.status_code in {403,404}
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_campaigns').fetchone()['n']==1


@pytest.mark.parametrize('extra',[{'expected_head_epoch':True},{'reason':'short'},{'reason':'x'*2001},{'path':'/private'},{'state':'closed'}])
def test_revision_cannot_accept_status_paths_or_invalid_metadata(controller,extra):
    env=controller;first=create(env).json();assert revise(env,first,**extra).status_code==422


@pytest.mark.parametrize('condition',['controller_lock','gpu_lock','maintenance','poison','legacy_poison','symlink_fault','missing_lock','changed_deployment','planned_training'])
def test_controller_requires_independent_idle_drained_custody(controller,condition):
    env=controller;first=create(env).json();state=env['controller'];locked=None
    if condition in {'controller_lock','gpu_lock'}:
        path=state/('controller.lock'if condition=='controller_lock'else'devices/4/gpu4.lock')
        locked=os.open(path,os.O_RDWR);fcntl.flock(locked,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if condition=='maintenance':
        (state/'maintenance').mkdir(mode=0o700);(state/'maintenance/4.json').write_text('{}')
    if condition=='poison':(state/'devices/4/gpu4.lock.poison').write_text('Undrained child')
    if condition=='legacy_poison':
        path=env['tmp']/'media-gpu4';path.mkdir(mode=0o700);(path/'legacy.poison').write_text('Undrained child')
    if condition=='symlink_fault':(state/'devices/4/alias').symlink_to(env['tmp'])
    if condition=='missing_lock':(state/'controller.lock').unlink()
    if condition=='changed_deployment':(state/'applied.json').write_text('{"profile":"wrong"}')
    if condition=='planned_training':
        with db.transaction()as conn:
            session=identity.token_hash(env['sessions']['operator']['token'])
            conn.execute("INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state)VALUES('planned','operator',%s,'planned','sha','training.native','{}','failed')",(session,))
            conn.execute("INSERT INTO native_training_actions(action_id,workspace_id,owner_id,device,execution_state)VALUES('planned','workspaceA','operator',4,'planned')")
    try:
        response=revise(env,first);assert response.status_code==409,response.text
        assert response.json()['detail']['code']=='campaign_revision_busy'
    finally:
        if locked is not None:os.close(locked)
    with db.transaction()as conn:
        assert conn.execute('SELECT epoch FROM model_lab_curriculum_heads').fetchone()['epoch']==1
        assert conn.execute('SELECT count(*)n FROM model_lab_campaigns').fetchone()['n']==1


def test_superseded_proof_and_native_checks_reject_before_file_or_media_read(controller):
    env=controller;first=create(env).json();revise(env,first)
    from ml.ltx_lab import kubric
    def forbidden(*args,**kwargs):pytest.fail('Superseded campaign attempted private proof/media read')
    env['monkeypatch'].setattr(kubric,'verify_import',forbidden)
    env['monkeypatch'].setattr(core,'_private_record',forbidden)
    result=import_request(env,first['id']);assert result.status_code==409 and result.json()['detail']['code']=='campaign_superseded'
    operations=[
        lambda c:core.register_import_from_root(c,first['id'],env['tmp'],'a'*64,workspace_id='workspaceA',operator_id='operator'),
        lambda c:core.register_native_profile_from_files(c,first['id'],env['tmp']/'missing',env['tmp']/'missing',workspace_id='workspaceA',operator_id='operator'),
        lambda c:core.register_camera_diagnostic_from_file(c,first['id'],env['tmp']/'missing',workspace_id='workspaceA',operator_id='operator'),
        lambda c:core.register_native_activation_from_file(c,first['id'],env['tmp']/'missing',workspace_id='workspaceA',operator_id='operator'),
        lambda c:core.require_training_ready(c,first['id'],workspace_id='workspaceA',comparison_id='S00',dataset_digest='a'*64,matrix_digest='b'*64,recipe_digest='c'*64)]
    for operation in operations:
        with pytest.raises(HTTPException)as rejected,db.transaction()as conn:operation(conn)
        assert rejected.value.detail['code']=='campaign_superseded'


def test_archived_source_review_is_readable_but_new_submit_denied(source,controller):
    assert submit(source).status_code==201
    env=source['env'];old=listing(env).json()['stages'][0]['campaign'];new=revise(env,old).json()
    response=summary(source);assert response.status_code==200
    body=response.json();assert body['counts']['total']==1 and body['own_review']['request_id']=='source-review-one'
    assert body['authorization']['reason_code']=='campaign_superseded'
    response=submit(source);assert response.status_code==409 and response.json()['detail']['code']=='campaign_superseded'
    assert new['review_packet']is None and new['receipts']==[]


def test_database_refuses_head_rollback_deletion_and_invalid_parent(controller):
    env=controller;first=create(env).json();second=revise(env,first).json()
    mutations=[("UPDATE model_lab_curriculum_heads SET campaign_id=%s,epoch=1",(first['id'],)),
               ("DELETE FROM model_lab_curriculum_heads",()),
               ("UPDATE model_lab_curriculum_heads SET epoch=epoch+1",())]
    for sql,args in mutations:
        with pytest.raises(Exception),db.transaction()as conn:conn.execute(sql,args)
    with pytest.raises(Exception),db.transaction()as conn:
        conn.execute("INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256,revision,head_epoch,supersedes_campaign_id,revision_reason)VALUES('bad','workspaceA','operator','kubric5d-tiny-v1','bad','bad','sha','{}','sha',4,4,%s,'This parent skips the immutable revision chain.')",(second['id'],))


def test_listing_bounded_before_hydration_and_old_request_exact_recovery(controller):
    env=controller;first=create(env).json();current=first
    for _ in range(23):current=advance(current)
    original=core._public;hydrated=[]
    def observed(row,receipts):hydrated.append(row['revision']);return original(row,receipts)
    env['monkeypatch'].setattr(core,'_public',observed)
    stage=listing(env).json()['stages'][0]
    assert len(stage['history'])==20 and len(hydrated)==20
    assert stage['campaign']['id']==current['id']and min(hydrated)==5
    url='/v1/model-lab/curriculum/campaigns/by-request/'+first['request_id']
    response=env['client'].get(url,headers=env['headers']('owner'));assert response.status_code==200
    assert response.json()['id']==first['id']and response.json()['is_current']is False
    assert env['client'].get(url,headers=env['headers']('other','workspaceB')).status_code==404


def test_orphan_successor_does_not_fall_back_to_older_head(controller):
    env=controller;first=create(env).json()
    with db.transaction()as conn:
        conn.execute("INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256,revision,head_epoch,supersedes_campaign_id,revision_reason)VALUES('orphan','workspaceA','operator','kubric5d-tiny-v1','orphan','orphan','sha','{}','sha',2,2,%s,'An operator recovery must reconcile this partial successor.')",(first['id'],))
    response=listing(env).json();assert response['stages'][0]['campaign']is None
    assert response['stages'][0]['locked']and response['stages'][1]['locked']
    assert revise(env,first).status_code==409


def test_packet_pin_is_explicit_idempotent_and_uses_same_approved_read(controller):
    env=controller;imported_fixture(env);first=create(env).json();import_request(env,first['id'])
    _,archive=review_packet_fixture(env,pin=False)
    assert listing(env).json()['stages'][0]['campaign']['review_packet']is None
    from services.model_lab import review_packets
    entry,raw=review_packets.read(core._dataset_root(),'b'*64);calls=[]
    def swapped(*args):
        calls.append(True)
        return(entry,raw)if len(calls)==1 else({**entry,'packet_digest':'f'*64},b'Unapproved bytes')
    env['monkeypatch'].setattr(review_packets,'read',swapped)
    with db.transaction()as conn:
        pinned=core.pin_review_packet_for_campaign(conn,first['id'],workspace_id='workspaceA',operator_id='operator',expected_packet_digest=entry['packet_digest'],expected_zip_sha256=entry['sha256'])
        assert pinned==entry
    assert len(calls)==1
    with db.transaction()as conn:
        assert core.pin_review_packet_for_campaign(conn,first['id'],workspace_id='workspaceA',operator_id='operator',expected_packet_digest=entry['packet_digest'],expected_zip_sha256=entry['sha256'])==entry
        assert conn.execute('SELECT count(*)n FROM model_lab_campaign_packets').fetchone()['n']==1
    assert len(calls)==1
    response=env['client'].get('/v1/model-lab/curriculum/campaigns/'+first['id']+'/review-packet',headers=env['headers']())
    assert response.status_code==200 and response.content==raw


def test_packet_pin_rejects_wrong_explicit_pins_without_binding(controller):
    env=controller;imported_fixture(env);first=create(env).json();import_request(env,first['id']);review_packet_fixture(env,pin=False)
    with pytest.raises(HTTPException)as rejected,db.transaction()as conn:
        core.pin_review_packet_for_campaign(conn,first['id'],workspace_id='workspaceA',operator_id='operator',expected_packet_digest='f'*64,expected_zip_sha256='e'*64)
    assert rejected.value.detail['code']=='model_lab_packet_pin_mismatch'
    with db.transaction()as conn:assert conn.execute('SELECT count(*)n FROM model_lab_campaign_packets').fetchone()['n']==0


def test_nonlocking_listing_and_revision_finish_concurrently(controller):
    env=controller;first=create(env).json()
    with ThreadPoolExecutor(max_workers=3)as pool:
        reads=[pool.submit(listing,env)for _ in range(2)]
        write=pool.submit(revise,env,first)
        assert write.result(timeout=15).status_code==201
        assert all(read.result(timeout=15).status_code==200 for read in reads)
    assert listing(env).json()['stages'][0]['campaign']['head_epoch']==2


def test_roll_forward_migration_preserves_legacy_campaign_and_receipts(owned):
    """Exercise 052→053 in a separate nonce schema on the same owned PG."""
    namespace='revision_legacy_'+secrets.token_hex(8)
    with psycopg.connect(config.DATABASE_URL,autocommit=True)as conn:
        conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(namespace)))
        try:
            conn.execute(sql.SQL('SET search_path TO {}').format(sql.Identifier(namespace)))
            migrations=Path(core.__file__).with_name('migrations')
            for path in sorted(migrations.glob('*.sql')):
                if path.name<'053_':conn.execute(path.read_text())
            conn.execute("INSERT INTO users(id,email,name,is_staff)VALUES('legacy-op','legacy@example.test','Legacy',true)")
            conn.execute("INSERT INTO workspaces(id,name,plan)VALUES('legacy-w','Legacy','creator')")
            conn.execute("INSERT INTO model_lab_campaigns(id,workspace_id,operator_id,dataset_id,request_id,idempotency_key,request_hash,policy,config_sha256)VALUES('legacy-c','legacy-w','legacy-op','kubric5d-tiny-v1','legacy','legacy','request-sha','{\"native_training_admitted\":false}','untouched-config')")
            conn.execute("INSERT INTO model_lab_curriculum_receipts(id,campaign_id,kind,slot,source,content,content_sha256)VALUES('legacy-r','legacy-c','dataset_import','import','importer','{}','untouched-proof')")
            before=conn.execute('SELECT id,policy,config_sha256,created_at FROM model_lab_campaigns').fetchone()
            conn.execute((migrations/'053_campaign_revisions.sql').read_text())
            assert conn.execute('SELECT id,policy,config_sha256,created_at FROM model_lab_campaigns').fetchone()==before
            assert conn.execute('SELECT revision,head_epoch,supersedes_campaign_id FROM model_lab_campaigns').fetchone()==(1,1,None)
            assert conn.execute('SELECT campaign_id,epoch FROM model_lab_curriculum_heads').fetchone()==('legacy-c',1)
            assert conn.execute('SELECT content_sha256 FROM model_lab_curriculum_receipts').fetchone()==('untouched-proof',)
        finally:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(namespace)))
