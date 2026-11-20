"""Disposable PostgreSQL qualification pause/restore; no live controls or GPU."""
from copy import deepcopy
import pytest

from services.api.test_operations import environment
from services.api.test_music120_api import music_world
from services.api import db, jobs
from infra.gpu import qualify_video_sr as host


def rows():
    with db.transaction() as conn:
        return conn.execute("SELECT * FROM operations_controls WHERE scope='model' ORDER BY resource_id").fetchall()


def test_owned_gpu4_pause_and_restore_round_trip_preserves_prior_controls(environment):
    model = host.GPU4_MODELS[0]
    with db.transaction() as conn:
        conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id,expires_at) VALUES('model',%s,false,false,'recovered','operator',now()+interval '1 hour')", (model,))
        conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('model',%s,true,false,'maintenance','operator')", (host.GPU4_MODELS[1],))
        conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('model','unrelated',true,true,'safety','operator')")
    before = deepcopy(rows()); saved = {}
    host.pause_models('a' * 16, saved)
    assert len(saved) == 4
    assert saved[host.GPU4_MODELS[1]]['changed'] is False
    assert all(row['paused'] for row in rows())
    host.restore_models(saved, 'a' * 16)
    assert rows() == before


def test_changed_operator_control_is_never_overwritten_and_restore_is_atomic(environment):
    saved = {}; host.pause_models('b' * 16, saved)
    with db.transaction() as conn:
        conn.execute("UPDATE operations_controls SET unsafe=true,reason_code='safety',updated_at=now()+interval '1 second' WHERE scope='model' AND resource_id=%s", (host.GPU4_MODELS[-1],))
    before = deepcopy(rows())
    with pytest.raises(RuntimeError, match='MODEL_CONTROL_CHANGED_DURING_SR'):
        host.restore_models(saved, 'b' * 16)
    assert rows() == before


def test_existing_unsafe_gpu4_control_refuses_pause_without_partial_mutation(environment):
    with db.transaction() as conn:
        conn.execute("INSERT INTO operations_controls(scope,resource_id,paused,unsafe,reason_code,operator_id) VALUES('model',%s,true,true,'safety','operator')", (host.GPU4_MODELS[-1],))
    before = deepcopy(rows())
    with pytest.raises(RuntimeError, match='EXISTING_UNSAFE_MODEL_CONTROL'):
        host.pause_models('c' * 16, {})
    assert rows() == before


def test_drain_includes_new_music120_admissions_and_releases_after_terminal(music_world):
    host.require_drained()
    job = music_world['admit'](music_world['quote']())
    with pytest.raises(RuntimeError, match='GPU4_ADMISSION_NOT_DRAINED'):
        host.require_drained()
    with db.transaction() as conn:
        jobs.terminal(conn, 'workspaceA', job['id'], 'cancelled')
    host.require_drained()
    assert music_world['state']['calls'] == 0
