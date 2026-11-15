"""Synthetic supplier HTTP plus actual offline decode; no live vendor permission."""
import hashlib,json,socket
from pathlib import Path
import httpx
import pytest
from services.provider_gateway.ingest import RunwayOutputIngestor,PinnedDNSBackend
from services.provider_gateway.gateway import ProviderError
from services.api import worker
from services.api.provider_reconciliation import join_operations
from services.asset_processing import client as decoder


def public_dns(*args,**kwargs):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))]


def test_supplier_download_cannot_start_without_egress_approval_or_forward_credentials(tmp_path):
    calls=[]
    def forbidden(*args,**kwargs):calls.append(True);raise AssertionError('Default-disabled egress resolved a host')
    ingestor=RunwayOutputIngestor(allowed_hosts={'supplier.example'},resolver=forbidden)
    with pytest.raises(ProviderError) as rejected:ingestor.ingest('https://supplier.example/artifact',tmp_path/'quarantine.mp4',duration_ms=2000,width=1280,height=720)
    assert rejected.value.code=='OUTPUT_EGRESS_DISABLED' and calls==[]


@pytest.mark.parametrize('address',['127.0.0.1','169.254.169.254','::1','10.0.0.1'])
def test_allowlisted_supplier_with_any_nonpublic_dns_answer_is_rejected_before_http(tmp_path,address):
    calls=[]
    def resolver(*args,**kwargs):return public_dns()+[(socket.AF_INET,socket.SOCK_STREAM,6,'',(address,443))]
    ingestor=RunwayOutputIngestor(allowed_hosts={'supplier.example'},transport=httpx.MockTransport(lambda request:calls.append(request) or httpx.Response(500)),resolver=resolver)
    with pytest.raises(ProviderError) as rejected:ingestor.ingest('https://supplier.example/artifact',tmp_path/'quarantine.mp4',duration_ms=2000,width=1280,height=720)
    assert rejected.value.code=='OUTPUT_DNS' and not calls and not (tmp_path/'quarantine.mp4').exists()


def test_pinned_backend_never_re_resolves_or_connects_a_different_origin():
    calls=[]
    class Delegate:
        def connect_tcp(self,*args):calls.append(args);return 'synthetic-TCP-stream'
    backend=PinnedDNSBackend('supplier.example','93.184.216.34',Delegate())
    assert backend.connect_tcp('supplier.example',443,timeout=1)=='synthetic-TCP-stream'
    assert calls[0][:2]==('93.184.216.34',443)
    for host,port in [('other.example',443),('supplier.example',80)]:
        with pytest.raises(ProviderError):backend.connect_tcp(host,port)
    assert len(calls)==1


def test_download_is_fully_decoded_canonicalized_and_quarantined_without_network_or_metadata(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_PROFILE','cpu-dev');monkeypatch.setenv('TULSHE_DECODE_MODE','host')
    source=tmp_path/'synthetic-supplier.mp4';marker='independent-untrusted-metadata-marker'
    decoder.run_ffmpeg(['-f','lavfi','-i','color=c=blue:s=1280x720:r=24:d=2','-metadata','comment='+marker,'-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',str(source)])
    raw=source.read_bytes();assert marker.encode() in raw
    calls=[]
    def download(request):
        calls.append(request)
        return httpx.Response(200,headers={'content-type':'video/mp4','content-length':str(len(raw))},stream=httpx.ByteStream(raw))
    target=tmp_path/'private-quarantine.mp4';ingestor=RunwayOutputIngestor(allowed_hosts={'supplier.example'},transport=httpx.MockTransport(download),resolver=public_dns)
    manifest=ingestor.ingest('https://supplier.example/signed-result?receipt=synthetic',target,duration_ms=2000,width=1280,height=720)
    assert manifest['canonical'] is True and manifest['validation_state']=='quarantined' and manifest['frame_count']==48
    assert manifest['decode_sandbox']['network']=='none' and manifest['decode_sandbox']['full_decode'] is True
    assert hashlib.sha256(target.read_bytes()).hexdigest()==manifest['sha256'] and target.stat().st_mode&0o777==0o600
    assert marker.encode() not in target.read_bytes() and not list(tmp_path.glob('supplier-download-*'))
    assert len(calls)==1 and not {'authorization','cookie','x-workspace-id'}&set(calls[0].headers)


def test_reconciliation_never_cross_binds_jobs_or_converts_supplier_fiat_to_customer_credits(isolated):
    h=isolated;job=h.queued();worker.execute(job)
    good={'workspace_id':h.workspace_id,'job_id':job['id'],'request_id':'qa-supplier-request','reservation_id':job['id'],'model_id':job['payload']['model_id'],'status':'completed','accepted_units':2000,'accepted_unit':'milliseconds','actual_units':2000,'actual_unit':'milliseconds','fiat_amount_minor':250,'currency':'USD','max_spend_minor':300,'invoice_allocation_reconciling':False,'acceptance_reconciling':False}
    with h.db() as conn:
        before=conn.execute('SELECT * FROM journals ORDER BY id').fetchall();postings=conn.execute('SELECT * FROM postings ORDER BY id').fetchall()
        result=join_operations(conn,{'operations':[good,{**good,'workspace_id':'foreign-workspace'},{**good,'fiat_amount_minor':350,'actual_units':3000},{**good,'actual_unit':'vendor_credits','actual_units':100}],'next_cursor':None})
        assert result['read_only'] is True and result['credit_fiat_conversion'] is False
        assert result['operations'][0]['customer_ledger']['charged_credits']==20 and result['operations'][0]['fiat_amount_minor']==250
        assert result['operations'][1]['customer_ledger'] is None and result['operations'][1]['issues']==['workspace_binding_mismatch']
        assert {'supplier_spend_over_cap','supplier_usage_over_cap'}<=set(result['operations'][2]['issues'])
        assert 'supplier_unit_changed' in result['operations'][3]['issues'] and result['operations'][3]['actual_units']==100
        assert conn.execute('SELECT * FROM journals ORDER BY id').fetchall()==before
        assert conn.execute('SELECT * FROM postings ORDER BY id').fetchall()==postings
    assert h.client.get('/internal/operations/provider-reconciliation',headers={'X-Operations-Token':''}).status_code==401
