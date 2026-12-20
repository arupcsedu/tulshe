"""Pure dispatcher custody: no database, profile, model, GPU or provider."""
from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from . import model_lab_bootstrap_api as api
from services.model_lab import bootstrap_worker as worker


def request(body_id='original'):
    return Request({'type':'http','method':'POST','headers':[(b'idempotency-key',body_id.encode())]})


def test_disabled_consumer_has_no_import_claim_or_execution(monkeypatch):
    monkeypatch.delenv(worker.ENABLED_ENV,raising=False)
    monkeypatch.setattr(worker,'backend',lambda *a:pytest.fail('disabled worker cannot import a backend'))
    with pytest.raises(ValueError,match='DISABLED'):
        worker.run_once('original_worker')


def test_dispatch_only_executes_one_original_claim_and_never_retries(monkeypatch):
    monkeypatch.setenv(worker.ENABLED_ENV,'1'); calls=[]
    def backend(kind):
        return SimpleNamespace(claim=lambda who:calls.append(('claim',kind,who))or(None if kind=='critical'else{'id':'original'}))
    def execute(row):
        calls.append(('execute',row['id']));raise RuntimeError('private input, never logged here')
    monkeypatch.setattr(worker,'backend',backend)
    monkeypatch.setattr(worker,'executor',lambda kind:SimpleNamespace(execute=execute))
    with pytest.raises(RuntimeError):worker.run_once('original_worker')
    assert calls==[('claim','critical','original_worker'),('claim','comparison','original_worker'),('execute','original')]


def test_missing_executor_contract_cannot_consume_an_original(monkeypatch):
    monkeypatch.setenv(worker.ENABLED_ENV,'1')
    monkeypatch.setattr(worker,'executor',lambda kind:object())
    monkeypatch.setattr(worker,'backend',lambda kind:pytest.fail('missing executor cannot reach claim'))
    with pytest.raises(ValueError,match='EXECUTOR_UNAVAILABLE'):worker.run_once('original_worker')


def test_admission_releases_auth_transaction_before_atomic_backend_admission(monkeypatch):
    active=False;queries=[];user={'user_id':'operator','token_hash':'a'*64};workspace={'id':'workspace'}
    @contextmanager
    def transaction():
        nonlocal active
        assert not active;active=True
        try:yield SimpleNamespace(execute=lambda q:queries.append(q))
        finally:active=False
    def admit(conn,u,w,body):
        assert conn is None and not active and u is user and w is workspace
        return {'id':'original'}
    monkeypatch.setattr(api,'transaction',transaction)
    monkeypatch.setattr(api,'_operator',lambda conn,req,**kw:(user,workspace))
    monkeypatch.setattr(api,'_backend',lambda kind:SimpleNamespace(admit_catalog=admit))
    monkeypatch.setenv(worker.ENABLED_ENV,'1')
    assert api.admit(request(),'comparison',{'request_id':'original','profile_id':'approved','expected_head_epoch':1})=={'id':'original'}
    assert queries==['SET TRANSACTION READ ONLY']


@pytest.mark.parametrize('change',[{'path':'/private'},{'funded':True},{'expected_head_epoch':True},{'profile_id':'../private'},{'request_id':'different'}])
def test_opaque_http_body_refuses_paths_authority_and_conflicting_idempotency(monkeypatch,change):
    monkeypatch.setattr(api,'_backend',lambda kind:object())
    with pytest.raises(HTTPException)as error:
        api.admit(request(),'comparison',{'request_id':'original','profile_id':'approved','expected_head_epoch':1,**change})
    assert error.value.status_code==422


def test_public_error_never_discloses_raw_profile_or_provider_content():
    for message in ['/private/credential.json','provider error secret=fixture', 'BOUND_PROFILE_CHANGED']:
        with pytest.raises(HTTPException)as error:api._blocked(ValueError(message))
        assert error.value.status_code==409
        if message!='BOUND_PROFILE_CHANGED':assert message not in str(error.value.detail)


def test_worker_module_and_cli_are_disabled_without_loading_application_config(monkeypatch):
    monkeypatch.delenv(worker.ENABLED_ENV,raising=False)
    monkeypatch.setattr(worker,'run_once',lambda *a:pytest.fail('CLI cannot claim while disabled'))
    with pytest.raises(SystemExit)as error:worker.main(['--once'])
    assert error.value.code==2
