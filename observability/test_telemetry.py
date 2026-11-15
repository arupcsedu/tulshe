import json,time
from datetime import datetime,timezone
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from . import telemetry as module
from .telemetry import Telemetry,TelemetryMiddleware,labels,private_collector,job_started,token_observed,job_finished

def test_actual_otel_exporters_and_metric_payload_exclude_sensitive_fields():
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    spans=InMemorySpanExporter();metrics=InMemoryMetricReader();meter=Telemetry(span_exporter=spans,metric_reader=metrics)
    secret={'prompt':'private prompt','workspace_id':'tenant-secret','token':'bearer-secret','url':'https://private/?token=secret','receipt':'receipt-secret','stage':'inference','mode':'text','engine':'native-vllm-text'}
    with meter.span('tulshe.job',secret):meter.count('tulshe_jobs',attributes=secret);meter.observe('tulshe_job_duration_seconds',.4,secret)
    serialized=json.dumps([dict(span.attributes) for span in spans.get_finished_spans()])+metrics.get_metrics_data().to_json()+meter.prometheus()
    for marker in ('private prompt','tenant-secret','bearer-secret','receipt-secret','https://private'):assert marker not in serialized
    assert len(spans.get_finished_spans())==1 and 'tulshe_jobs' in serialized
    assert 'inference' in serialized;meter.close()

def test_http_spans_use_templates_never_query_or_user_content(monkeypatch):
    meter=Telemetry();monkeypatch.setattr(module,'_GLOBAL',meter)
    app=FastAPI();app.add_middleware(TelemetryMiddleware)
    @app.get('/v1/jobs/{ident}')
    def job(ident:str):return {'id':ident}
    with TestClient(app) as client:
        assert client.get('/v1/jobs/private-resource?token=secret').status_code==200
    text=meter.prometheus();assert '/v1/jobs/{ident}' in text and 'private-resource' not in text and 'secret' not in text

def test_measured_timing_and_authoritative_units_are_distinct_from_chunks(monkeypatch):
    meter=Telemetry();monkeypatch.setattr(module,'_GLOBAL',meter)
    job={'created_at':datetime.now(timezone.utc),'payload':{'mode':'text','route':'native-vllm-text','environment_profile':'gpu-staging'}}
    timing=job_started(job);token_observed(timing);token_observed(timing)
    job_finished(timing,'completed',charged_credits=20,usage={'input_tokens':10,'output_tokens':7,'cached_tokens':0,'authoritative':True})
    text=meter.prometheus();assert 'tulshe_stream_chunks_total' in text and 'tulshe_output_tokens_total' in text and ' 7' in text
    assert 'tulshe_text_ttft_seconds_count' in text and 'tulshe_stream_chunk_interval_seconds_count' in text

@pytest.mark.parametrize('origin',['https://public.example','http://127.0.0.1/x','http://127.0.0.1?token=secret','http://user:pass@localhost','file:///tmp/collector'])
def test_collector_cannot_exfiltrate_to_unapproved_origins(origin):
    with pytest.raises(ValueError):private_collector(origin)

def test_unknown_names_values_and_nonfinite_units_fail_closed():
    meter=Telemetry();assert labels({'mode':'private prompt','workspace':'tenant'})=={'mode':'unknown'}
    for name,value in [('private_prompt',1),('tulshe_jobs',float('nan')),('tulshe_jobs',-1)]:
        with pytest.raises(ValueError):meter.count(name,value)

def test_actual_otel_trace_spool_is_encrypted_and_rotates_keys(tmp_path):
    from opentelemetry.sdk.metrics.export import InMemoryMetricReader
    from services.api.crypto import Keyring,create_keyring
    from .encrypted_export import EncryptedSpanExporter
    path=tmp_path/'keys.json';create_keyring(path);ring=Keyring(path)
    exporter=EncryptedSpanExporter(tmp_path/'traces.enc',keyring=ring)
    meter=Telemetry(span_exporter=exporter,metric_reader=InMemoryMetricReader())
    with meter.span('tulshe.job',{'mode':'text','prompt':'private prompt','workspace_id':'private tenant'}):pass
    first=ring.status()['active_key_id'];ring.rotate()
    with meter.span('tulshe.stage',{'stage':'storage'}):pass
    raw=exporter.path.read_text();records=list(exporter.records())
    assert 'private prompt' not in raw and 'storage' not in raw and 'tulshe.job' not in raw
    assert len(records)==2 and records[0]['attributes']=={'mode':'text'}
    assert json.loads(raw.splitlines()[0])['key_id']==first
    assert json.loads(raw.splitlines()[1])['key_id']!=first
    meter.close()
