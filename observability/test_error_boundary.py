import logging
from fastapi import FastAPI,HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from .error_boundary import SafeErrorBoundary

def test_raw_database_exception_never_reaches_response_or_uvicorn_trace(caplog):
    app=FastAPI();app.add_middleware(SafeErrorBoundary)
    @app.get('/broken')
    def broken():raise RuntimeError("failing row contains private prompt and bearer-secret")
    with caplog.at_level(logging.ERROR),TestClient(app) as client:response=client.get('/broken?token=signed-secret')
    assert response.status_code==500 and response.json()['error']['code']=='request_failed'
    assert 'RuntimeError' in caplog.text
    for marker in ('private prompt','bearer-secret','signed-secret','failing row'):assert marker not in response.text+caplog.text
    assert all(record.exc_info is None for record in caplog.records)

def test_typed_api_errors_are_preserved():
    app=FastAPI();app.add_middleware(SafeErrorBoundary)
    @app.get('/typed')
    def typed():raise HTTPException(422,{'code':'unsupported_parameter','message':'Choose a declared option.'})
    with TestClient(app) as client:response=client.get('/typed')
    assert response.status_code==422 and response.json()['detail']['code']=='unsupported_parameter'

def test_stream_exception_ends_transport_without_traceback_or_error_body(caplog):
    app=FastAPI();app.add_middleware(SafeErrorBoundary)
    async def chunks():
        yield b'data: {"cursor":"synthetic:1"}\n\n'
        raise RuntimeError('private streaming database row')
    @app.get('/stream')
    def stream():return StreamingResponse(chunks(),media_type='text/event-stream')
    with caplog.at_level(logging.ERROR),TestClient(app) as client:response=client.get('/stream')
    assert response.status_code==200 and 'synthetic:1' in response.text
    assert 'private streaming database row' not in response.text+caplog.text
