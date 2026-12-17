"""Canonical paid provider custody against mocked HTTPS and real offline codecs."""
import base64,copy,hashlib,io,json,socket,subprocess,wave
from datetime import timedelta
from pathlib import Path
import httpx,pytest
from fastapi import HTTPException
from .test_operations import environment
from . import assets,billing,config,db,jobs,provider_runtime as runtime,provider_bridge,safety,worker,runtime_cleanup
from .db import now
from services.workers.media.native.conditioned import codec_binary

REMOTE='12345678-1234-4234-8234-123456789abc'
def write_private(path,value):path.write_text(json.dumps(value));path.chmod(0o600)
def wav():
    output=io.BytesIO()
    with wave.open(output,'wb') as stream:stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(48000);stream.writeframes(b'\x10\x00'*48000*30)
    return output.getvalue()

def configure_profiles(root):
    """Synthetic test-only operator facts; caller must inject MockTransport."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True);credential=root/'vendor.key';credential.write_text('synthetic-provider-key-never-used-on-network');credential.chmod(0o600);service=root/'mcp.key';service.write_text('synthetic-mcp-key-never-used-on-network');service.chmod(0o600);expiry=(now()+timedelta(hours=2)).isoformat();rows=[]
    for provider,model,price,cost in [('runway','gen4.5',124,65),('vertex-lyria','lyria-002',21,11)]:
        rows.append({'id':'provider-test-'+provider,'enabled':True,'provider_id':provider,'model_id':model,'release_id':provider+'-mock-v1','label':provider+' · synthetic protocol test','price_credits':price,'price_approved':True,'deadline_seconds':300,'service_token_file':str(service),'output_egress_approved':True,'policy':{'account_id':'synthetic-account','region':'us' if provider=='runway' else 'global','project_id':'' if provider=='runway' else 'synthetic-project','terms_version':'test-terms-v1','retention_policy':'Synthetic test only; no supplier transfer','rate_revision':'test-rate-v1','rate_expires_at':expiry,'cost_ceiling_minor':cost,'max_provider_credits':100,'output_hosts':['outputs.vendor.test'],'terms_approved':True,'processor_approved':True,'region_approved':True,'rates_approved':True,'credential_file':str(credential)},'execution':{'enabled':True,'authorization_id':'test-authorization-'+provider,'qualification_sha256':'a'*64,'expires_at':expiry,'max_calls':10,'max_spend_minor':1000,'provider_ids':[provider]}})
    file=root/'profiles.json';write_private(file,{'schema_version':'1.0.0','profiles':rows});return file,rows

@pytest.fixture
def provider_world(environment,monkeypatch):
    env=environment;root=env['tmp'];file,raw=configure_profiles(root/'operator');monkeypatch.setenv('TULSHE_PROVIDER_ENABLED','1');monkeypatch.setenv('TULSHE_PROVIDER_PROFILES_FILE',str(file));monkeypatch.setenv('TULSHE_TEXT_CACHE_ROOT',str(root/'cache'));monkeypatch.setenv('TULSHE_LINEAGE_ROOT',str(root/'lineage'))
    monkeypatch.setattr(safety,'scan',lambda *_a,**_k:safety.Decision('allow','synthetic','policy-v1','scanner-v1',True))
    monkeypatch.setenv('TULSHE_OBJECT_ENCRYPTION','1')
    with db.transaction() as conn:
        conn.execute("UPDATE workspaces SET provider_allowlist='[\"runway\",\"vertex-lyria\"]'::jsonb WHERE id='workspaceA'");conn.execute("INSERT INTO projects(id,workspace_id,name) VALUES('provider_project','workspaceA','Synthetic provider integration')");billing.grant(conn,'workspaceA','paid',1000,'provider-paid');billing.grant(conn,'workspaceA','allowance',5000,'provider-allowance')
    state={'scenario':'complete','posts':[],'methods':[],'downloads':[],'tools':[]};audio=wav();video=root/'synthetic.mp4';subprocess.run([codec_binary('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i','color=c=blue:s=1280x720:r=24:d=2','-c:v','libx264','-threads','2','-preset','ultrafast','-pix_fmt','yuv420p','-y',str(video)],check=True,timeout=15);payload=video.read_bytes()
    def vendor(request):
        state['methods'].append(request.method)
        if request.method=='POST':
            state['posts'].append(request)
            if state['scenario']=='lost':raise httpx.ReadTimeout('Synthetic original acceptance lost')
            if state['scenario']=='lease-lost':
                with db.transaction() as conn:conn.execute("UPDATE outbox SET lease_token='newer-worker',lease_until=now()+interval '120 seconds'")
            if 'lyria-002:predict' in request.url.path:return httpx.Response(200,json={'predictions':[{'mimeType':'audio/wav','audioContent':base64.b64encode(audio).decode()}]})
            return httpx.Response(200,json={'id':REMOTE})
        if request.method=='DELETE':return httpx.Response(204)
        return httpx.Response(200,json={'id':REMOTE,'status':'SUCCEEDED','cost':{'credits':60},'output':['https://outputs.vendor.test/video.mp4']})
    def download(request):
        state['downloads'].append(request);assert 'authorization' not in request.headers
        return httpx.Response(200,headers={'content-type':'video/mp4'},stream=httpx.ByteStream(b'not-media'*200 if state['scenario']=='corrupt' else payload))
    original_call=runtime.Runtime.call
    def call(service,name,args):state['tools'].append(name);return original_call(service,name,args)
    monkeypatch.setattr(runtime.Runtime,'call',call)
    def service(q):return runtime.Runtime(runtime.frozen(q),transport=httpx.MockTransport(vendor),download_transport=httpx.MockTransport(download),resolver=lambda *_a,**_k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',443))])
    monkeypatch.setattr(runtime,'runtime_for',service)
    def quote(provider='runway',consent=True):
        cap=next(c for c in runtime.capabilities('creator',30) if c['provider']==provider);details=cap['provider_details'];body={'project_id':'provider_project','capability_id':cap['id'],'input':{'prompt':'A blue cube rotates slowly on a plain background in one fixed shot.','asset_ids':[]},'parameters':{'duration_seconds':2,'aspect_ratio':'16:9','seed':42} if provider=='runway' else {'seed':42},'consent':{'accepted':consent,'provider':provider,'region':details['region'],'policy_version':details['policy_version'],'retention_policy':details['retention_policy'],'accepted_at':now().isoformat()}}
        with db.transaction() as conn:return jobs.quote(conn,conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone(),{'user_id':'owner'},body)
    def admit(q):
        with db.transaction() as conn:return jobs.admit(conn,conn.execute("SELECT * FROM workspaces WHERE id='workspaceA'").fetchone(),{'user_id':'owner'},q['id'],'provider-key-'+q['id'])
    return {**env,'raw':raw,'file':file,'state':state,'quote':quote,'admit':admit,'service':service}

@pytest.mark.parametrize('provider',['runway','vertex-lyria'])
def test_mocked_paid_quote_mcp_validated_encrypted_publish_and_one_settlement(provider_world,provider):
    env=provider_world;q=env['quote'](provider);assert q['funding_source']=='paid' and q['provider_profile_digest'];job=env['admit'](q);claim=worker.claim(queue='provider');assert claim['id']==job['id'];worker.execute(claim)
    with db.transaction() as conn:
        row=jobs.get_job(conn,'workspaceA',job['id']);assert row['state']=='completed' and row['charged_credits']==q['max_credits'] and row['reconciling']is False
        artifact=conn.execute('SELECT * FROM assets WHERE workspace_id=%s',('workspaceA',)).fetchone();assert artifact['status']=='ready' and artifact['metadata']['encryption']
        assert artifact['metadata']['manifest']['synthetic']is True and artifact['metadata']['manifest']['provider_profile_digest']==q['provider_profile_digest'];assert artifact['metadata']['manifest']['decode_sandbox']['full_decode']is True
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']==1
        assert {r['source'] for r in conn.execute('SELECT l.source FROM reservations r JOIN credit_lots l ON l.id=r.lot_id WHERE r.job_id=%s',(job['id'],)).fetchall()}=={'paid'}
        with assets.plaintext(artifact) as path:assert hashlib.sha256(path.read_bytes()).hexdigest()==artifact['checksum']
    assert len(env['state']['posts'])==1 and 'generation.submit.v1' in env['state']['tools']
    assert runtime_cleanup.cleanup()==1
    assert not list((runtime.root()/'quarantine').glob('*.wav'))

def test_unknown_original_acceptance_preserves_paid_hold_and_never_resubmits(provider_world):
    env=provider_world;env['state']['scenario']='lost';job=env['admit'](env['quote']());worker.execute(worker.claim(queue='provider'))
    for _ in range(2):
        with db.transaction() as conn:conn.execute('UPDATE outbox SET lease_until=NULL WHERE job_id=%s',(job['id'],))
        worker.execute(worker.claim(queue='provider'))
    with db.transaction() as conn:
        row=jobs.get_job(conn,'workspaceA',job['id']);assert row['state']=='processing' and row['reconciling'] and row['charged_credits']==0
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==124
        assert conn.execute('SELECT count(*) n FROM assets').fetchone()['n']==0
    assert len(env['state']['posts'])==1 and env['state']['tools'].count('generation.submit.v1')==1

def test_unknown_cancel_retains_hold_without_resubmitting_or_claiming_confirmation(provider_world):
    env=provider_world;env['state']['scenario']='lost';job=env['admit'](env['quote']());worker.execute(worker.claim(queue='provider'))
    with db.transaction() as conn:conn.execute('UPDATE jobs SET cancel_requested=true WHERE id=%s',(job['id'],));conn.execute('UPDATE outbox SET lease_until=NULL WHERE job_id=%s',(job['id'],))
    worker.execute(worker.claim(queue='provider'))
    with db.transaction() as conn:
        current=jobs.get_job(conn,'workspaceA',job['id']);assert current['state']=='processing' and current['reconciling'] and current['charge_state']=='reserved'
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==124
    assert env['state']['methods']==['POST']

def test_lease_lost_during_submit_cannot_cancel_or_poll_another_workers_operation(provider_world):
    env=provider_world;env['state']['scenario']='lease-lost';job=env['admit'](env['quote']());worker.execute(worker.claim(queue='provider'))
    assert env['state']['methods']==['POST'] and 'generation.cancel.v1' not in env['state']['tools'] and 'usage.reconcile.v1' not in env['state']['tools']
    with db.transaction() as conn:
        current=jobs.get_job(conn,'workspaceA',job['id']);assert current['state']=='processing' and current['reconciling'] and current['charged_credits']==0
        assert conn.execute('SELECT lease_token FROM outbox WHERE job_id=%s',(job['id'],)).fetchone()['lease_token']=='newer-worker'

def test_renewed_authorization_only_reconciles_original_supplier_scope(provider_world,monkeypatch):
    env=provider_world;accepted=env['quote']();original=runtime.frozen(accepted);renewed=copy.deepcopy(original.raw);renewed['execution']['authorization_id']='renewed-status-only';renewed['execution']['expires_at']=(now()+timedelta(hours=3)).isoformat();current=runtime.parse(renewed)
    service=runtime.Runtime(original,transport=httpx.MockTransport(lambda _request:pytest.fail('no submission permitted')),reconciliation=current)
    assert service.reconciliation_only and service.gateway.execution_profile.authorization_id=='renewed-status-only'
    with pytest.raises(runtime.ProviderError,match='unavailable'):service.call('generation.submit.v1',{})
    changed=copy.deepcopy(renewed);changed['policy']['account_id']='other-account'
    with pytest.raises(runtime.ProviderError):runtime.Runtime(original,reconciliation=runtime.parse(changed))

def test_resumed_completed_but_invalid_output_refunds_without_another_post(provider_world):
    env=provider_world;q=env['quote']();job=env['admit'](q);claim=worker.claim(queue='provider')
    # The first bridge acquires canonical custody; simulate a crash before
    # publication, leaving the original completed vendor receipt durable.
    path,*_=provider_bridge.run_live_provider(claim,lambda:False);path.unlink();env['state']['scenario']='corrupt'
    with db.transaction() as conn:conn.execute('UPDATE outbox SET lease_until=NULL,lease_token=NULL WHERE job_id=%s',(job['id'],))
    worker.execute(worker.claim(queue='provider'))
    with db.transaction() as conn:
        row=jobs.get_job(conn,'workspaceA',job['id']);assert row['state']=='failed' and row['released_credits']==124 and row['charged_credits']==0
    assert len(env['state']['posts'])==1

def test_explicit_transfer_consent_and_current_profile_required_before_hold(provider_world):
    env=provider_world
    with pytest.raises(HTTPException):env['quote'](consent=False)
    accepted=env['quote']();changed=copy.deepcopy(env['raw']);changed[0]['price_credits']+=1;write_private(env['file'],{'schema_version':'1.0.0','profiles':changed})
    with pytest.raises(HTTPException) as error:env['admit'](accepted)
    assert error.value.status_code==409
    with db.transaction() as conn:assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==0

def test_provider_review_keeps_private_original_then_publishes_without_reinference(provider_world,monkeypatch):
    env=provider_world
    monkeypatch.setattr(safety,'scan',lambda *_a,phase,**_k:safety.Decision('allow' if phase=='input' else 'review','synthetic','policy-v1','scanner-v1',True))
    job=env['admit'](env['quote']('vertex-lyria'));worker.execute(worker.claim(queue='provider'))
    with db.transaction() as conn:
        held=jobs.get_job(conn,'workspaceA',job['id']);assert held['state']=='validating' and held['reconciling']is False and held['result']is None and held['charge_state']=='reserved'
        artifact=conn.execute('SELECT * FROM assets').fetchone();assert artifact['status']=='scanning' and artifact['metadata']['encryption'];digest=artifact['checksum']
        assert conn.execute('SELECT result_ciphertext FROM quarantined_results').fetchone()
    # Gateway payload can be destroyed while the validated encrypted bytes are
    # held; approval must publish those same bytes without supplier inference.
    assert runtime_cleanup.cleanup()==1
    with db.transaction() as conn:
        case=conn.execute("SELECT * FROM safety_cases WHERE phase='output'").fetchone();worker.resolve_quarantined(conn,case,{'status':'allow','policy_version':'policy-v1'})
        completed=jobs.get_job(conn,'workspaceA',job['id']);assert completed['state']=='completed' and completed['charged_credits']==21
        assert completed['result']['assets'][0]['sha256']==digest
        assert conn.execute("SELECT count(*) n FROM journals WHERE operation_id=%s",('settle:'+job['id'],)).fetchone()['n']==1
    assert len(env['state']['posts'])==1

def test_paid_provider_cannot_spend_the_large_allowance_balance(provider_world):
    env=provider_world;quoted=env['quote']()
    with db.transaction() as conn:conn.execute("UPDATE credit_lots SET available=0 WHERE source='paid'")
    with pytest.raises(HTTPException):env['admit'](quoted)
    with db.transaction() as conn:
        assert conn.execute('SELECT count(*) n FROM jobs').fetchone()['n']==0
        assert conn.execute('SELECT sum(held) n FROM credit_lots').fetchone()['n']==0
