"""Owned-PG native Temporal finalization; injected Maya/scanner, no native GPU.

The imported fixture refuses missing/default/main DSNs before collection. Root
alone supplies and runs its disposable database. These tests do not launch a
Temporal server, execute a real model or qualify a moderation service.
"""
import asyncio
from copy import deepcopy

import pytest

from services.api.test_maya_publication_owned import (
    maya_studio, environment, held, snapshot, approve, output_rows,
)
from services.api import db, jobs, worker
from services.worker_control import temporal_worker as temporal


@pytest.mark.asyncio
async def test_native_lost_ack_preserves_original_encrypted_safety_hold_and_releases_once(maya_studio):
    state=maya_studio
    case,asset,ciphertext=held(state)
    with db.transaction()as conn:
        original=deepcopy(conn.execute('SELECT * FROM quarantined_results WHERE job_id=%s',(state.job['id'],)).fetchone())
    assert await temporal.fail_native_job(state.job['id'])=='validating'
    assert await temporal.fail_native_job(state.job['id'])=='validating'
    assert snapshot(state)['state']=='validating'
    with db.transaction()as conn:
        assert conn.execute('SELECT * FROM quarantined_results WHERE job_id=%s',(state.job['id'],)).fetchone()==original
        assert conn.execute("SELECT coalesce(sum(held),0) n FROM credit_lots WHERE workspace_id='workspaceA'").fetchone()['n']==60
        assert not conn.execute('SELECT 1 FROM journals WHERE operation_id=%s',('settle:'+state.job['id'],)).fetchone()
    assert state.generations==1
    response=approve(state,case)
    assert response.status_code==200,response.text
    assert approve(state,case).status_code==200
    row=snapshot(state)
    assert row['state']=='completed' and row['charged_credits']==60 and row['released_credits']==0
    assert output_rows(state)[0]['id']==asset['id']
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+state.job['id'],)).fetchone()['n']==1
    assert state.generations==1


@pytest.mark.asyncio
async def test_native_explicit_workflow_cancel_does_not_preserve_a_hold(maya_studio):
    state=maya_studio
    held(state)
    assert await temporal.fail_native_job(state.job['id'],'native_cancelled')=='cancelled'
    assert await temporal.fail_native_job(state.job['id'],'native_cancelled')=='cancelled'
    value=snapshot(state)
    assert value['charged_credits']==0 and value['released_credits']==60
    with db.transaction()as conn:
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+state.job['id'],)).fetchone()['n']==1
        assert not conn.execute('SELECT 1 FROM execution_leases WHERE job_id=%s AND closed_at IS NULL',(state.job['id'],)).fetchone()
    assert state.generations==1


@pytest.mark.asyncio
@pytest.mark.parametrize('change',['ciphertext','case','asset'])
async def test_unprovable_native_held_output_is_refunded_without_new_inference(maya_studio,change):
    state=maya_studio
    case,asset,_ciphertext=held(state)
    with db.transaction()as conn:
        if change=='ciphertext':conn.execute("UPDATE quarantined_results SET result_ciphertext='{}'::jsonb WHERE job_id=%s",(state.job['id'],))
        elif change=='case':conn.execute("UPDATE safety_cases SET status='cancelled' WHERE id=%s",(case,))
        else:conn.execute("UPDATE assets SET status='deleted' WHERE id=%s",(asset['id'],))
    assert await temporal.fail_native_job(state.job['id'])=='failed'
    value=snapshot(state)
    assert value['charged_credits']==0 and value['released_credits']==60 and state.generations==1


@pytest.mark.asyncio
async def test_native_activity_cannot_finish_with_an_active_job_after_lost_publication_lease(maya_studio,monkeypatch):
    state=maya_studio
    state.job=state.admit(state.make_quote())
    calls=[]
    def lose_publication(job):
        calls.append(job['id'])
        # No native generation occurs. Simulate a lease loss at the ordinary
        # worker boundary; the controller must finish the existing hold.
    monkeypatch.setattr(worker,'execute',lose_publication)
    monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_args:None)
    result=await temporal.execute_existing_job(state.job['id'],True)
    assert result==temporal.NATIVE_FINALIZATION_REQUIRED
    assert calls==[state.job['id']] and state.generations==0
    assert await temporal.fail_native_job(state.job['id'])=='failed'
    assert snapshot(state)['released_credits']==60


@pytest.mark.asyncio
async def test_native_activity_recognizes_held_output_without_dispatching_again(maya_studio,monkeypatch):
    state=maya_studio
    held(state)
    monkeypatch.setattr(worker,'execute',lambda *_args:pytest.fail('A retained held result was regenerated'))
    monkeypatch.setattr(temporal.activity,'heartbeat',lambda *_args:None)
    # A late duplicate delivery observes the retained final publication state;
    # its closed outbox is not a new capacity wait or inference opportunity.
    result=await temporal.execute_existing_job(state.job['id'],True)
    assert result=='validating'
    assert state.generations==1
