"""Independent publication and staff authority regressions; no model calls."""
import pytest
import psycopg
from fastapi import HTTPException

from .test_operations import environment
from .test_private_adapter import private_world
from .test_private_admin import private, enqueue
from .test_admin import browser
from . import admin, db, identity, jobs, rights, safety, worker


@pytest.mark.parametrize('subject', ['original-source', 'owner'])
def test_held_private_text_withdrawal_refunds_at_staff_release(private_world, monkeypatch, subject):
    world = private_world; job = world['admit'](world['quote']())
    monkeypatch.setattr(safety, 'scan', lambda *_a, **kw:
                        safety.Decision('review', 'manual_review', 'policy-v1', 'scanner-v1', True)
                        if kw.get('phase') == 'output' else
                        safety.Decision('allow', 'allowed', 'policy-v1', 'scanner-v1', True))
    worker.execute(worker.claim(job_id=job['id']))
    with db.transaction() as conn:
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == 'validating' and row['result'] is None and row['output_text'] == ''
        case = conn.execute("SELECT * FROM safety_cases WHERE job_id=%s AND phase='output'", (job['id'],)).fetchone()
        if subject == 'owner':
            rights.enqueue_account(conn, subject)
        else:
            rights.enqueue_asset(conn, 'workspaceA', [subject])
    with db.transaction() as conn:
        worker.resolve_quarantined(conn, case, {'status': 'allow', 'reason_code': 'review_approved', 'policy_version': 'policy-v1'})
        row = jobs.internal_job(conn, 'workspaceA', job['id'])
        assert row['state'] == 'failed' and row['charged_credits'] == 0 and row['released_credits'] == 20
        assert row['result'] is None and row['output_text'] == ''
        assert conn.execute('SELECT count(*) n FROM quarantined_results WHERE job_id=%s', (job['id'],)).fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
    assert world['state']['calls'] == 1


def test_staff_lease_superseded_during_private_qualification_retires_grant(private):
    world, registry = private; action = enqueue(private).json()
    receipt = registry.qualify_fixture.return_value
    def supersede(*_a, **_k):
        with db.transaction() as conn:
            conn.execute("UPDATE admin_actions SET lease_token='replacement-owner' WHERE id=%s", (action['id'],))
        return receipt
    registry.qualify_fixture.side_effect = supersede
    assert admin.run_once() is True
    registry.lineage.withdraw_source.assert_called_once_with(
        source_id='private-source-one', event_id='failed-staff-fixture:' + action['id'] + ':private-source-one')
    registry.lineage.withdraw_account.assert_not_called()
    with db.transaction() as conn:
        row = conn.execute('SELECT state,result FROM admin_actions WHERE id=%s', (action['id'],)).fetchone()
        assert row['state'] != 'completed' and row['result'] is None


def test_namespace_on_a_stored_quote_is_immutable_before_admission(private_world):
    q = private_world['quote']()
    with db.transaction() as conn:
        with pytest.raises(psycopg.errors.RaiseException, match='Append-only quote'):
            with conn.transaction():
                conn.execute("UPDATE quotes SET payload=jsonb_set(payload,'{workspace_namespace}','\"workspaceB\"') WHERE id=%s", (q['id'],))
        assert conn.execute('SELECT payload FROM quotes WHERE id=%s', (q['id'],)).fetchone()['payload']['workspace_namespace'] == 'workspaceA'
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0


@pytest.mark.parametrize('action_state', ['running', 'failed'])
def test_registry_activation_without_completed_staff_receipt_cannot_quote(private_world, action_state):
    """A file-registry commit can survive a crash before its PostgreSQL commit."""
    with db.transaction() as conn:
        conn.execute("DELETE FROM admin_actions WHERE kind='private.verify_fixture'")
        conn.execute(
            'INSERT INTO admin_actions(id,operator_id,session_hash,idempotency_key,request_hash,kind,parameters,state,error_code) '
            'VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
            ('admin_orphan', 'operator', identity.token_hash(private_world['sessions']['operator']['token']),
             'orphaned-private-fixture', 'a' * 64, 'private.verify_fixture',
             db.jsonb({'workspace_id': 'workspaceA', 'source_release_id': 'pretrained-release-' + 'a' * 16}),
             action_state, 'interrupted_unknown' if action_state == 'failed' else None),
        )
    with pytest.raises(HTTPException) as rejected:
        private_world['quote']()
    assert rejected.value.status_code == 403 and rejected.value.detail['code'] == 'release_retired'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0


@pytest.mark.parametrize('mutation', [
    {"workspace_namespace": "workspaceB"},
    {"checkpoint_digest": "b" * 64},
    {"release_id": "private-release-" + "b" * 24},
    {"actual_cpu_output": False},
    {"actual_cpu_output": "true"},
])
def test_completed_receipt_must_match_current_private_release(private_world, mutation):
    with db.transaction() as conn:
        conn.execute("UPDATE admin_actions SET result=result||%s WHERE kind='private.verify_fixture' AND state='completed'", (db.jsonb(mutation),))
    with pytest.raises(HTTPException) as rejected:
        private_world['quote']()
    assert rejected.value.status_code == 403 and rejected.value.detail['code'] == 'release_retired'
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM quotes').fetchone()['n'] == 0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n'] == 0
