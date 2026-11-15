"""Official fixed protocols with injected transport; no vendor calls authorized."""
import base64,dataclasses,hashlib,hmac,io,wave
from datetime import datetime,timezone
from pathlib import Path
import httpx
import pytest
from services.provider_gateway.live import LiveProviderGateway,ProviderPolicy
from services.provider_gateway.gateway import ProviderError,canonical
from services.provider_gateway.real_adapters import VertexLyria

TASK='11111111-1111-4111-8111-111111111111'
NOW=1800000000


def envelope():
    return {'schema_version':'1.0.0','request_id':'qa-request','attempt_id':'qa-attempt','job_id':'qa-job','workspace_id':'qa-workspace','reservation_id':'qa-reservation','provider_id':'runway','model_id':'gen4.5','region':'us','rate_revision':'qa-rate-v1','max_spend_minor':300,'currency':'USD','max_units':5000,'unit':'milliseconds','funding_source':'paid','consent':{'accepted':True,'provider':'runway','region':'us','policy_version':'qa-terms-v1','retention_policy':'qa-retention-v1'},'asset_refs':[],'input':{'prompt':'Independent synthetic vendor-boundary fixture.'},'parameters':{'duration_seconds':5,'ratio':'1280:720','seed':42},'deadline':datetime.fromtimestamp(NOW+60,timezone.utc).isoformat()}


def policy(**changes):
    base=ProviderPolicy('runway',account_id='qa-provider-account',region='us',terms_version='qa-terms-v1',retention_policy='qa-retention-v1',rate_revision='qa-rate-v1',rate_expires_at=NOW+120,cost_ceiling_minor=250,max_provider_credits=100,output_hosts=frozenset({'reviewed-cdn.example'}),terms_approved=True,processor_approved=True,region_approved=True,rates_approved=True,credential=lambda:'synthetic-scoped-vendor-credential')
    return dataclasses.replace(base,**changes)


def gateway(tmp_path,handle,**kwargs):
    return LiveProviderGateway(tmp_path/'gateway.sqlite',policies={'runway':policy()},transport=httpx.MockTransport(handle),clock=lambda:NOW,**kwargs)


def test_even_fully_approved_policy_cannot_enable_paid_transport_or_read_credentials(tmp_path):
    credentials=[]
    configured=policy(credential=lambda:credentials.append(True) or 'synthetic-credential')
    app=LiveProviderGateway(tmp_path/'gateway.sqlite',policies={'runway':configured},clock=lambda:NOW)
    with pytest.raises(ProviderError) as rejected:app.submit(envelope())
    assert rejected.value.code=='PAID_CANARY_DISABLED' and not credentials and app.audit()['attempts']==0
    assert app.capabilities()['live_enabled'] is False


@pytest.mark.parametrize('change',[{'model_id':'unreviewed-model'},{'funding_source':'allowance'},{'max_spend_minor':True},{'region':'different-region'},{'rate_revision':'different-rate'},{'consent':{'accepted':1}},{'asset_refs':['foreign-private-asset']}])
def test_ineligible_scope_consent_funding_or_model_is_rejected_before_any_intent(tmp_path,change):
    calls=[];app=gateway(tmp_path,lambda request:calls.append(request) or httpx.Response(500))
    body=envelope();body.update(change)
    with pytest.raises(ProviderError):app.submit(body)
    assert calls==[] and app.audit()['attempts']==0


def test_lost_acceptance_ack_survives_reopen_without_second_billable_request(tmp_path):
    calls=[]
    def lost(request):calls.append(request);raise httpx.ReadTimeout('Synthetic accepted-then-lost acknowledgement')
    app=gateway(tmp_path,lost);first=app.submit(envelope());assert first['state']=='external_unknown'
    restarted=gateway(tmp_path,lost)
    for _ in range(5):assert restarted.submit(envelope())['state']=='external_unknown'
    assert restarted.poll('qa-request','qa-workspace')['state']=='external_unknown' and len(calls)==1
    with pytest.raises(ProviderError) as conflict:restarted.submit({**envelope(),'input':{'prompt':'Changed immutable input'}})
    assert conflict.value.code=='IDEMPOTENCY_CONFLICT'
    with pytest.raises(ProviderError) as foreign:restarted.status('qa-request','other-workspace')
    assert foreign.value.code=='NOT_FOUND'
    raw=(tmp_path/'gateway.sqlite').read_bytes();assert b'Independent synthetic vendor-boundary fixture' not in raw


def test_late_conflicting_terminal_observation_cannot_replace_completed_artifact(tmp_path):
    statuses=['SUCCEEDED','FAILED'];clock=[NOW];calls=[]
    def handle(request):
        calls.append(request)
        if request.method=='POST':return httpx.Response(200,json={'id':TASK})
        state=statuses.pop(0)
        return httpx.Response(200,json={'id':TASK,'status':state,'output':['https://reviewed-cdn.example/result.mp4'],'cost':{'credits':75}})
    app=LiveProviderGateway(tmp_path/'gateway.sqlite',policies={'runway':policy()},transport=httpx.MockTransport(handle),clock=lambda:clock[0]);app.submit(envelope())
    clock[0]+=6;completed=app.poll('qa-request','qa-workspace');assert completed['state']=='completed' and completed['outputs']
    clock[0]+=6;late=app.poll('qa-request','qa-workspace')
    assert late['state']=='completed' and late['outputs']==completed['outputs'] and late['provider_usage']==completed['provider_usage']


def test_cancel_after_completion_preserves_the_committed_terminal_evidence(tmp_path):
    calls=[]
    def handle(request):
        calls.append(request)
        if request.method=='POST':return httpx.Response(200,json={'id':TASK})
        if request.method=='DELETE':return httpx.Response(204)
        return httpx.Response(200,json={'id':TASK,'status':'SUCCEEDED','output':['https://reviewed-cdn.example/result.mp4']})
    app=gateway(tmp_path,handle);app.submit(envelope());done=app.poll('qa-request','qa-workspace');assert done['state']=='completed'
    cancelled=app.cancel('qa-request','qa-workspace')
    assert cancelled['state']=='completed' and cancelled['outputs']==done['outputs']


def test_supplier_invoice_scope_sign_replay_and_variance_remain_distinct_from_estimates(tmp_path):
    secret=b'qa-independent-invoice-ingest-private-secret'
    app=gateway(tmp_path,lambda request:httpx.Response(200,json={'id':TASK,'estimatedCost':{'amount':100}}),invoice_secret=secret)
    submitted=app.submit(envelope());assert submitted['amount_minor'] is None and submitted['fiat_reconciling'] is True
    line={'invoice_id':'qa-invoice','line_id':'line-1','request_id':'qa-request','workspace_id':'qa-workspace','provider_id':'runway','account_id':'qa-provider-account','operation_id':TASK,'currency':'USD','amount_minor':200,'source_sha256':'a'*64,'allocation':'operation','line_type':'charge'}
    def ingest(value):return app.reconcile_invoice(value,hmac.new(secret,canonical(value).encode(),hashlib.sha256).hexdigest())
    for _ in range(2):assert ingest(line)['amount_minor']==200
    assert app.audit()['invoice_lines']==1
    credit={**line,'line_id':'line-2','amount_minor':50,'line_type':'credit'}
    assert ingest(credit)['amount_minor']==150
    unallocated={**line,'line_id':'line-3','operation_id':'different-task','amount_minor':1000}
    assert ingest(unallocated)['amount_minor']==150
    with pytest.raises(ProviderError):ingest({**line,'amount_minor':201})
    over={**line,'line_id':'line-4','amount_minor':200};assert ingest(over)['invoice_state']=='verified_over_cap'
    with pytest.raises(ProviderError) as rejected:app.submit({**envelope(),'request_id':'qa-second','attempt_id':'qa-second-attempt'})
    assert rejected.value.code=='CIRCUIT_OPEN'


def test_fixed_lyria_duration_is_measured_and_audio_is_quarantined_without_invented_fiat():
    adapter=VertexLyria();configured=policy(provider_id='vertex-lyria',project_id='qa-project-123',region='us-central1')
    value=envelope();value.update(provider_id='vertex-lyria',model_id='lyria-002',region='us-central1',max_units=32800,parameters={'seed':42})
    path,payload=adapter.prepare(value,configured)
    assert path.endswith('/publishers/google/models/lyria-002:predict') and payload['instances'][0]['seed']==42
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as stream:
        stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(b'\x01\x02'*(48000*32))
    raw=buffer.getvalue();result=adapter.parse_submit({'predictions':[{'mimeType':'audio/wav','audioContent':base64.b64encode(raw).decode()}]},configured)
    assert result['state']=='completed' and result['provider_usage'] is None and result['remote_id'] is None
    assert result['delivered_duration_ms']==32000 and result['artifact_bytes']==raw
    assert result['outputs'][0]['validation_state']=='quarantined' and result['outputs'][0]['sha256']==hashlib.sha256(raw).hexdigest()
    for changed in [{'max_units':120000},{'input':{'prompt':'fixture','lyrics':'Not an eligible vocal song.'}},{'parameters':{'duration_seconds':30}}]:
        with pytest.raises(ProviderError):adapter.prepare({**value,**changed},configured)
