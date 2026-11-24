"""Independent public staff-boundary and publication race verification."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import jsonschema
import pytest

from services.api import admin, db, identity
from services.workers import gpu_snapshot

ROOT=Path(__file__).resolve().parents[3]


def snapshot():
    vectors=json.loads((ROOT/'contracts/fixtures/contract-vectors.json').read_text())
    return deepcopy(next(row['value'] for row in vectors['snapshots'] if row['id']=='gpu-deployment-observed'))


def queue(env,key='observe'):
    response=env['client'].post('/v1/admin/actions',headers={**env['headers']('operator'),'Idempotency-Key':key},
        json={'kind':'operations.gpu_snapshot','parameters':{}})
    assert response.status_code==202,response.text
    return response.json()


def stored(ident):
    with db.transaction() as conn:
        return conn.execute('SELECT * FROM admin_actions WHERE id=%s',(ident,)).fetchone()


def test_ordinary_user_cannot_read_or_enqueue_gpu_observations(browser,monkeypatch):
    calls=[]
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',lambda **kwargs:calls.append(kwargs))
    assert browser['client'].get('/v1/admin/overview',headers=browser['headers']()).status_code==403
    response=browser['client'].post('/v1/admin/actions',headers={**browser['headers'](),'Idempotency-Key':'owner'},json={'kind':'operations.gpu_snapshot'})
    assert response.status_code==403
    assert admin.run_once() is False
    assert calls==[]


def test_gpu_observation_is_parameterless_idempotent_and_requires_fresh_stepup(browser):
    first=queue(browser)
    assert queue(browser)['id']==first['id']
    for parameters in [{'device':0},{'command':'docker ps'},{'activate':'text'},{'url':'http://unapproved.test'}]:
        response=browser['client'].post('/v1/admin/actions',headers={**browser['headers']('operator'),'Idempotency-Key':'bad'},json={'kind':'operations.gpu_snapshot','parameters':parameters})
        assert response.status_code==422
    with db.transaction() as conn:
        conn.execute('UPDATE session_stepups SET expires_at=now() WHERE token_hash=%s',(identity.token_hash(browser['sessions']['operator']['token']),))
    assert browser['client'].get('/v1/admin/overview',headers=browser['headers']('operator')).status_code==403


def test_completed_snapshot_is_saved_without_model_registry_or_api_docker_calls(browser,monkeypatch):
    expected=snapshot();calls=[]
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',lambda **kwargs:(calls.append(kwargs) or deepcopy(expected)))
    from ml import pretrained_registry
    def forbidden(*args,**kwargs):raise AssertionError('Snapshot must not initialize a model registry or inspect Docker from API reads')
    monkeypatch.setattr(pretrained_registry,'configured',forbidden)
    monkeypatch.setattr(gpu_snapshot,'_docker',forbidden)
    before=browser['client'].get('/v1/admin/overview',headers=browser['headers']('operator')).json()['gpu_deployment']
    assert before=={'latest_action':None,'snapshot':None}
    action=queue(browser)
    assert admin.run_once() is True
    assert len(calls)==1
    response=browser['client'].get('/v1/admin/overview',headers=browser['headers']('operator'))
    assert response.status_code==200,response.text
    value=response.json()['gpu_deployment']
    assert value['snapshot']==expected
    assert value['latest_action']['id']==action['id'] and value['latest_action']['state']=='completed'
    assert stored(action['id'])['result']==expected
    document=json.loads((ROOT/'contracts/openapi.json').read_text())
    jsonschema.Draft202012Validator({'$ref':'#/components/schemas/GPUDeploymentOverview','components':document['components']}).validate(value)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']==0


@pytest.mark.parametrize('revoke',[
    "UPDATE users SET is_staff=false WHERE id='operator'",
    "UPDATE session_stepups SET expires_at=now()-interval '1 second'",
    "UPDATE sessions SET revoked_at=now()",
    "UPDATE admin_actions SET lease_until=now()-interval '1 second' WHERE state='running'",
])
def test_authority_lost_during_collection_cannot_publish(browser,monkeypatch,revoke):
    def collect(**kwargs):
        with db.transaction() as conn:conn.execute(revoke)
        return snapshot()
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',collect)
    action=queue(browser)
    assert admin.run_once()
    row=stored(action['id'])
    assert row['state']=='failed'
    assert row['result'] is None
    assert row['error_code']=='authorization_changed'


def test_cancellation_during_collection_cannot_publish_or_reopen(browser,monkeypatch):
    action=queue(browser)
    def collect(**kwargs):
        response=browser['client'].post('/v1/admin/actions/'+action['id']+'/cancel',headers=browser['headers']('operator'))
        assert response.status_code==200,response.text
        return snapshot()
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',collect)
    assert admin.run_once()
    row=stored(action['id']);assert row['state']=='cancelled' and row['result'] is None
    assert admin.run_once() is False


def test_failed_refresh_retains_prior_saved_observation_without_exposing_exception(browser,monkeypatch):
    expected=snapshot()
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',lambda **kwargs:deepcopy(expected))
    queue(browser,'first');assert admin.run_once()
    def failed(**kwargs):raise RuntimeError('PRIVATE_RAW_DOCKER_CREDENTIAL_AND_PATH')
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',failed)
    latest=queue(browser,'second');assert admin.run_once()
    response=browser['client'].get('/v1/admin/overview',headers=browser['headers']('operator'))
    assert response.status_code==200
    assert 'PRIVATE_RAW_DOCKER' not in response.text
    value=response.json()['gpu_deployment']
    assert value['snapshot']==expected
    assert value['latest_action']['id']==latest['id']
    assert value['latest_action']['state']=='failed' and value['latest_action']['error_code']=='gpu_snapshot_failed'


def test_invalid_saved_snapshot_never_exposes_extra_fields(browser,monkeypatch):
    monkeypatch.setattr(gpu_snapshot,'collect_snapshot',lambda **kwargs:snapshot())
    action=queue(browser);assert admin.run_once()
    damaged=snapshot();damaged['raw_docker']={'Authorization':'PRIVATE_RAW_HEADER'}
    with db.transaction() as conn:conn.execute('UPDATE admin_actions SET result=%s WHERE id=%s',(db.jsonb(damaged),action['id']))
    response=browser['client'].get('/v1/admin/overview',headers=browser['headers']('operator'))
    assert response.status_code==200
    assert 'PRIVATE_RAW_HEADER' not in response.text
    assert response.json()['gpu_deployment']['snapshot'] is None


def test_get_only_transport_rejects_mutations_even_via_its_underlying_http_client(monkeypatch):
    calls=[]
    class Transport(httpx.BaseTransport):
        def handle_request(self,request):
            calls.append(request.method)
            return httpx.Response(200,json={'ApiVersion':'1.52'} if request.url.path=='/version' else [])
    monkeypatch.setattr(httpx,'HTTPTransport',lambda **kwargs:Transport())
    from infra.gpu import two_a100
    docker=gpu_snapshot._docker(two_a100)
    try:
        assert docker.call('GET','/containers/json')==[]
        for method in ['POST','DELETE','PUT','PATCH']:
            with pytest.raises(ValueError):docker.call(method,'/containers/private/start')
            with pytest.raises(ValueError):docker.client.request(method,'/containers/private/start')
    finally:docker.client.close()
    assert calls==['GET','GET']


def test_observer_failure_keeps_running_and_allocation_unknown_without_secret_text(tmp_path,monkeypatch):
    state=tmp_path/'two-a100';state.mkdir();(state/'applied.json').write_text('{}')
    def failed(*args):raise RuntimeError('PRIVATE_DAEMON_BODY')
    controller=SimpleNamespace(STATE=state,layout=lambda:None,status=failed)
    result=gpu_snapshot.collect_snapshot(data_root=tmp_path,controller=controller,docker_factory=lambda _:SimpleNamespace(client=SimpleNamespace(close=lambda:None)))
    assert result['controller_state']=='unavailable' and result['reason_code']=='observation_failed'
    assert all(item['running_profiles'] is None and item['foreign_allocation_count'] is None for item in result['devices'])
    assert 'PRIVATE_DAEMON_BODY' not in json.dumps(result)
