"""Independent canonical quote→MCP→quarantine→asset tests; vendor HTTP is mocked."""
import base64
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import socket
import subprocess
import uuid
import wave

import httpx
import pytest

from services.api import assets,jobs,provider_runtime as runtime,safety,worker
from services.api.billing import grant
from services.api.db import transaction,uid
from services.api.test_publication_safety import actor
from services.provider_gateway.ingest import RunwayOutputIngestor
from services.workers.media.native.conditioned import codec_binary
from tests.verification.backend_web_branch.test_provider_profile import provider_profile

REMOTE='12345678-1234-4234-8234-123456789abc'


@pytest.fixture
def canonical_world(actor,provider_profile,monkeypatch,tmp_path):
    client,login,workspace=actor;raw,profile_file,_=provider_profile;calls=[];downloads=[]
    monkeypatch.setenv('TULSHE_PROVIDER_ENABLED','1')
    # Synthetic fixture authority is explicit and scoped to this test. Keep the
    # product's required-mode policy/release freshness guard fully active.
    policy='synthetic-canonical-policy-v1';scanner='synthetic-canonical-scanner-v1';scans=[]
    monkeypatch.setenv('TULSHE_SAFETY_POLICY_VERSION',policy)
    monkeypatch.setenv('TULSHE_SAFETY_SCANNER_RELEASE',scanner)
    def scan(*args,phase,workspace_id,**kwargs):
        assert workspace_id==workspace
        decision=safety.Decision('allow','allowed',policy,scanner,True)
        scans.append((phase,decision));return decision
    monkeypatch.setattr(safety,'scan',scan)
    with transaction() as conn:
        conn.execute("UPDATE workspaces SET provider_allowlist='[\"runway\",\"vertex-lyria\"]'::jsonb WHERE id=%s",(workspace,))
        grant(conn,workspace,'paid',1000,'independent-provider:'+uid('grant'))
    project=client.post('/v1/projects',json={'name':'Canonical mocked supplier proof'}).json()
    state={'unknown':False,'corrupt':False,'provider':'runway','wav':b'','scanner_calls':scans}
    mp4=tmp_path/'synthetic-provider.mp4'
    subprocess.run([codec_binary('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i','color=c=blue:s=1280x720:r=24:d=2','-c:v','libx264','-threads','2','-preset','ultrafast','-pix_fmt','yuv420p','-y',str(mp4)],check=True,timeout=20)
    def response(request):
        calls.append((request.method,str(request.url)))
        if request.method=='POST':
            if state['unknown']:raise httpx.ReadTimeout('Synthetic original ACK lost')
            if state['provider']=='vertex-lyria':return httpx.Response(200,json={'predictions':[{'mimeType':'audio/wav','audioContent':base64.b64encode(state['wav']).decode()}]})
            return httpx.Response(200,json={'id':REMOTE})
        if request.method=='DELETE':return httpx.Response(204)
        return httpx.Response(200,json={'id':REMOTE,'status':'SUCCEEDED','cost':{'credits':60},'output':['https://outputs.vendor.test/original.mp4']})
    def download(request):
        downloads.append(request)
        return httpx.Response(200,headers={'content-type':'video/mp4'},stream=httpx.ByteStream(b'bad output'*1024 if state['corrupt'] else mp4.read_bytes()))
    def factory(q):return runtime.Runtime(runtime.frozen(q),transport=httpx.MockTransport(response),download_transport=httpx.MockTransport(download),resolver=lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))])
    monkeypatch.setattr(runtime,'runtime_for',factory)
    def submit(provider='runway'):
        if provider=='vertex-lyria':
            state['provider']=provider;lyria=deepcopy(raw);lyria.update(id='independent-lyria',provider_id=provider,model_id='lyria-002',price_credits=21,output_egress_approved=False)
            lyria['policy'].update(region='global',project_id='synthetic-project',cost_ceiling_minor=11,output_hosts=[])
            lyria['execution']['provider_ids']=[provider];profile_file.write_text(json.dumps({'schema_version':'1.0.0','profiles':[lyria]}))
            stream=io.BytesIO()
            with wave.open(stream,'wb') as audio:audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(48000);audio.writeframes(b'\x00\x10\x00\xf0'*(30*48000//2))
            state['wav']=stream.getvalue()
        cap=next(c for c in client.get('/v1/capabilities').json()['capabilities'] if c.get('provider')==provider)
        consent={'accepted':True,'provider':provider,'region':cap['provider_details']['region'],'policy_version':cap['provider_details']['policy_version'],'retention_policy':cap['provider_details']['retention']}
        parameters={'duration_seconds':2,'aspect_ratio':'16:9','seed':42} if provider=='runway' else {'seed':42}
        quoted=client.post('/v1/quotes',json={'project_id':project['id'],'capability_id':cap['id'],'input':{'prompt':'A public synthetic original supplier prompt.','asset_ids':[]},'parameters':parameters,'consent':consent});assert quoted.status_code==201,quoted.text
        q=quoted.json();assert q['funding_source']=='paid'
        admitted=client.post('/v1/jobs',json={'quote_id':q['id']},headers={'Idempotency-Key':uuid.uuid4().hex});assert admitted.status_code in {200,201,202},admitted.text
        return admitted.json(),q
    return client,workspace,submit,state,calls,downloads


@pytest.mark.parametrize('provider',['runway','vertex-lyria'])
def test_paid_canonical_output_is_validated_and_published_once_with_supplier_fiat_separate(canonical_world,provider):
    client,workspace,submit,state,calls,downloads=canonical_world;job,q=submit(provider)
    worker.execute(worker.claim(job_id=job['id']))
    result=client.get('/v1/jobs/'+job['id']).json();assert result['state']=='completed',result.get('error')
    assert any(phase=='output' for phase,_ in state['scanner_calls'])
    for _,decision in state['scanner_calls']:safety.assert_automatic_output_current(decision)
    assert result['charged_credits']==q['max_credits'] and result['charge_state']=='settled'
    manifest=result['result']['assets'][0];assert manifest['synthetic']is True
    assert manifest['provider_id']==provider and manifest['provider_profile_digest']==q['provider_profile_digest']
    assert manifest['amount_minor']is None and manifest['fiat_reconciling']is True
    assert len([c for c in calls if c[0]=='POST'])==1
    assert all('authorization' not in r.headers for r in downloads)
    with transaction() as conn:
        row=conn.execute('SELECT * FROM assets WHERE id=%s',(manifest['asset_id'],)).fetchone()
        with assets.plaintext(row) as path:assert hashlib.sha256(path.read_bytes()).hexdigest()==manifest['sha256']
        assert conn.execute("SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s",(workspace,)).fetchone()['n']==0
        assert conn.execute("SELECT available FROM credit_lots WHERE workspace_id=%s AND source='allowance'",(workspace,)).fetchone()['available']==1000
        assert conn.execute('SELECT count(*) n FROM journals WHERE operation_id=%s',('settle:'+job['id'],)).fetchone()['n']==1


def test_ambiguous_original_acceptance_and_cancel_never_issue_another_supplier_post(canonical_world):
    client,workspace,submit,state,calls,downloads=canonical_world;state['unknown']=True;job,q=submit()
    worker.execute(worker.claim(job_id=job['id']))
    for _ in range(2):
        current=client.get('/v1/jobs/'+job['id']).json();assert current['reconciling']is True and current['charge_state']=='reserved' and current['charged_credits']==0
        client.post('/v1/jobs/'+job['id']+'/cancel')
        with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(job['id'],))
        worker.execute(worker.claim(job_id=job['id']))
    assert len([c for c in calls if c[0]=='POST'])==1 and downloads==[]
    with transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM inference_attempts WHERE job_id=%s',(job['id'],)).fetchone()['n']==1
        assert conn.execute('SELECT sum(held) n FROM credit_lots WHERE workspace_id=%s',(workspace,)).fetchone()['n']==q['max_credits']
        jobs.terminal(conn,workspace,job['id'],'cancelled') # Dispose the synthetic-only receipt.


def test_resumed_completed_supplier_with_invalid_output_fails_without_resubmit_or_charge(canonical_world,monkeypatch):
    client,workspace,submit,state,calls,downloads=canonical_world;job,q=submit();original=RunwayOutputIngestor.ingest
    def lost(*a,**k):raise worker.LeaseLost('Synthetic loss after the original supplier completed')
    monkeypatch.setattr(RunwayOutputIngestor,'ingest',lost);worker.execute(worker.claim(job_id=job['id']))
    with transaction() as conn:conn.execute("UPDATE outbox SET lease_until=now()-interval '1 second' WHERE job_id=%s",(job['id'],))
    state['corrupt']=True;monkeypatch.setattr(RunwayOutputIngestor,'ingest',original)
    worker.execute(worker.claim(job_id=job['id']))
    current=client.get('/v1/jobs/'+job['id']).json();assert current['state']=='failed',current.get('error')
    assert current['charged_credits']==0 and current['released_credits']==q['max_credits'] and current['result']is None
    assert len([c for c in calls if c[0]=='POST'])==1
