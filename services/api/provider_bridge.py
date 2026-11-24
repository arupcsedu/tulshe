"""Scoped control-plane bridge to the durable, local-only provider simulator."""
import os
from pathlib import Path
import hashlib,shutil
from datetime import datetime,timedelta
from services.provider_gateway.gateway import ProviderGateway
from . import config,jobs
from .db import transaction,jsonb

class ProviderPending(Exception):
    """Original acceptance/result remains unknown; retain its paid hold."""
    def __init__(self,code='provider_reconciling'):self.code=code;super().__init__('The original provider operation is still reconciling.')

def defer(job,code='provider_reconciling'):
    from .worker import _owns
    with transaction() as conn:
        conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],));current=jobs.internal_job(conn,job['workspace_id'],job['id'],True)
        if current['state'] in config.TERMINAL or not _owns(conn,job):return
        conn.execute("UPDATE jobs SET reconciling=true,error=%s WHERE id=%s",(jsonb({'code':code,'message':'Waiting for the original provider operation. Your reservation remains held; no generation was resubmitted.'}),job['id']))
        jobs.emit(conn,job['id'],'state',{'state':current['state'],'reconciling':True,'step':'Reconciling the original provider operation'})
        from .execution_accounting import close as close_lease
        close_lease(conn,job['id'],'provider_deferred',expected_token=job.get('_lease_token'))
        conn.execute("UPDATE outbox SET lease_token=NULL,lease_until=clock_timestamp()+interval '5 seconds' WHERE job_id=%s",(job['id'],))

def run_live_provider(job,cancelled):
    """Route all supplier actions through the frozen five-tool MCP handlers."""
    from . import provider_runtime as runtime
    from .worker import _owns,LeaseLost,attempt_folder
    from services.provider_gateway.gateway import ProviderError
    q=job['payload'];ident=job['id'];workspace=job['workspace_id'];request=ident+'_provider';service=None;new_intent=False;output_stage=False
    try:
        service=runtime.runtime_for(q);profile=service.profile
        try:operation=service.call('generation.status.v1',{'request_id':request,'workspace_id':workspace})
        except ProviderError as error:
            if error.code!='NOT_FOUND':raise
            operation=None
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,));current=jobs.internal_job(conn,workspace,ident,True)
            if not _owns(conn,job):raise LeaseLost('Provider dispatch lease was superseded')
            if current['state'] in config.TERMINAL:return None
            if current['cancel_requested'] and operation is None:
                old=conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()
                if not old:jobs.terminal(conn,workspace,ident,'cancelled');return None
            inserted=conn.execute('INSERT INTO inference_attempts(job_id,workspace_id,route,request_hash,lease_token) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING job_id',(ident,workspace,q['route'],q['input_digest'],job.get('_lease_token'))).fetchone();new_intent=bool(inserted)
            conn.execute('UPDATE jobs SET reconciling=true WHERE id=%s',(ident,))
        if operation is None:
            if not new_intent:raise ProviderPending('provider_acceptance_unknown')
            active=runtime.profiles(strict=True).get(profile.id);runtime.require(active is not None and active.digest==profile.digest,'PROVIDER_PROFILE_CHANGED')
            from .operations import assert_route
            with transaction() as conn:assert_route(conn,q,accepted=True)
            if cancelled():
                with transaction() as conn:
                    conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,));jobs.internal_job(conn,workspace,ident,True)
                    if _owns(conn,job):jobs.terminal(conn,workspace,ident,'cancelled')
                return None
            params=runtime.parameters(profile,{'input':q['input'],'parameters':q['parameters']});consent={key:q['consent'][key] for key in ['accepted','provider','region','policy_version','retention_policy']}
            envelope={'schema_version':'1.0.0','request_id':request,'attempt_id':ident+'_attempt1','job_id':ident,'workspace_id':workspace,'reservation_id':ident,'provider_id':profile.provider,'model_id':q['model_id'],'region':profile.raw['policy']['region'],'rate_revision':profile.raw['policy']['rate_revision'],'max_spend_minor':profile.raw['policy']['cost_ceiling_minor'],'currency':'USD','max_units':params['duration_seconds']*1000 if profile.provider=='runway' else 32800,'unit':'milliseconds','funding_source':'paid','consent':consent,'asset_refs':[],'input':{'prompt':q['input']['prompt']},'parameters':params,'deadline':(datetime.fromisoformat(q['created_at'])+timedelta(seconds=profile.raw['deadline_seconds'])).isoformat()}
            operation=service.call('generation.submit.v1',{'envelope':envelope})
        if operation.get('provider_id')!=profile.provider or operation.get('model_id')!=q['model_id']:raise ProviderPending('provider_scope_unknown')
        if cancelled() and operation['state'] not in {'failed','cancelled','completed'}:operation=service.call('generation.cancel.v1',{'request_id':request,'workspace_id':workspace})
        elif operation['state'] not in {'failed','cancelled','completed'}:operation=service.call('usage.reconcile.v1',{'request_id':request,'workspace_id':workspace})
        if operation['state'] in {'cancelled','failed'}:
            with transaction() as conn:
                conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,));jobs.internal_job(conn,workspace,ident,True)
                if _owns(conn,job):jobs.terminal(conn,workspace,ident,operation['state'],error={'code':'provider_'+operation['state'],'message':'The original provider operation did not produce a validated output. Your hold was released.'})
            return None
        if operation['state']!='completed':raise ProviderPending('provider_acceptance_unknown' if operation['state'] in {'external_unknown','submitting'} else 'provider_reconciling')
        if cancelled():raise InterruptedError('Provider output cancelled before custody')
        output_stage=True
        outputs=operation.get('outputs',[])
        if len(outputs)!=1:raise ProviderError('OUTPUT_FORMAT','One quarantined provider output is required')
        folder=attempt_folder(job);folder.mkdir(parents=True,exist_ok=True,mode=0o700)
        if profile.provider=='runway':
            from services.provider_gateway.ingest import RunwayOutputIngestor
            p=runtime.parameters(profile,{'input':q['input'],'parameters':q['parameters']});width,height=map(int,p['ratio'].split(':'));path=folder/'provider.mp4'
            if path.exists():path.unlink()
            options={'allowed_hosts':profile.policy().output_hosts,'transport':service.download_transport,'egress_approved':profile.raw['output_egress_approved']}
            if service.resolver is not None:options['resolver']=service.resolver
            metadata=RunwayOutputIngestor(**options).ingest(outputs[0]['url'],path,duration_ms=p['duration_seconds']*1000,width=width,height=height,cancelled=cancelled);mime='video/mp4'
        else:
            from services.asset_processing.client import validate_content
            from services.provider_gateway.real_adapters import validate_lyria_wav
            expected=hashlib.sha256(request.encode()).hexdigest()+'.wav';runtime.require(outputs[0].get('quarantine_key')==expected,'OUTPUT_SCOPE');source=service.gateway.path.parent/'quarantine'/expected
            runtime.require(source.is_file() and not source.is_symlink() and 44<source.stat().st_size<=8*1024*1024,'OUTPUT_FORMAT');data=source.read_bytes();measured=validate_lyria_wav(data);runtime.require(measured['sha256']==outputs[0].get('sha256'),'OUTPUT_INTEGRITY');path=folder/'provider.wav'
            with path.open('wb') as stream:os.chmod(path,0o600);stream.write(data)
            scan=validate_content({'mime_type':'audio/wav','size_bytes':len(data),'sha256':measured['sha256']},path,cancelled=cancelled);runtime.require(scan.get('_sandbox',{}).get('full_decode')is True,'OUTPUT_DECODE_REQUIRED');metadata={**measured,'size_bytes':len(data),'mime_type':'audio/wav','codec':'pcm','decode_sandbox':scan['_sandbox'],'validation_state':'quarantined'};mime='audio/wav'
        if cancelled():raise InterruptedError('Provider output cancelled before canonical publication')
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(workspace,));current=jobs.internal_job(conn,workspace,ident,True)
            if not _owns(conn,job):raise LeaseLost('Provider publication lease was superseded')
            if current['state'] in config.TERMINAL:return None
            if current['cancel_requested']:raise InterruptedError('Provider output cancelled')
            conn.execute('UPDATE jobs SET reconciling=false,error=NULL WHERE id=%s',(ident,))
        provenance={'environment_profile':operation['environment_profile'],'synthetic':operation['synthetic'],'live_vendor_qualified':False,'provider_id':profile.provider,'provider_profile_id':profile.id,'provider_profile_digest':profile.digest,'provider_request_id':request,'remote_id':operation.get('remote_id'),'provider_usage':operation.get('provider_usage'),'amount_minor':operation.get('amount_minor'),'currency':'USD','fiat_reconciling':operation.get('fiat_reconciling',True),'invoice_state':operation.get('invoice_state','unknown'),'release_id':q['release_id'],'model_id':q['model_id']}
        metadata['license']='Supplier output rights and handling are governed by the accepted provider policy.'
        return path,mime,metadata,{'provenance':provenance}
    except (ProviderPending,LeaseLost,InterruptedError):
        shutil.rmtree(attempt_folder(job),ignore_errors=True);raise
    except Exception as error:
        shutil.rmtree(attempt_folder(job),ignore_errors=True)
        from services.asset_processing.client import SandboxError
        if output_stage and isinstance(error,(ProviderError,SandboxError)):raise
        # A prior local/gateway intent may already represent a paid supplier
        # operation. Transport/storage failures cannot become a free retry.
        with transaction() as conn:existing=conn.execute('SELECT 1 FROM inference_attempts WHERE job_id=%s',(ident,)).fetchone()
        if existing:
            if service is None:raise ProviderPending('provider_reconciliation_required') from None
            try:record=service.gateway.status(request,workspace)
            except Exception:record=None
            if record is None and not new_intent or record and record['state'] not in {'completed','failed','cancelled'}:raise ProviderPending('provider_reconciliation_required') from None
        raise

def gateway():
    return ProviderGateway(config.DATA_ROOT/"provider-fixture.sqlite")

def run_provider(job):
    from .worker import _owns,LeaseLost
    q=job["payload"]
    ident=job["id"]
    audio=q["route"]=="fixture-provider-audio"
    envelope={"schema_version":"1.0.0","request_id":f"{ident}_provider","attempt_id":f"{ident}_attempt1","job_id":ident,"reservation_id":ident,"provider_id":"fixture-provider","model_id":"external-audio-fixture" if audio else "external-video-fixture","region":"us","rate_revision":"fixture-rate-v1","max_spend_minor":11 if audio else 65,"currency":"USD","max_units":120 if audio else 5,"unit":"seconds","consent":q["consent"],"asset_refs":[],"input":{"prompt":q["input"]["prompt"]},"deadline":(datetime.fromisoformat(q["created_at"])+timedelta(minutes=15)).isoformat()}
    with transaction() as conn:
        conn.execute("SELECT id FROM workspaces WHERE id=%s FOR UPDATE",(job["workspace_id"],))
        current=jobs.internal_job(conn,job["workspace_id"],ident,True)
        if not _owns(conn,job):raise LeaseLost('Provider lease was superseded')
        if current["state"] in config.TERMINAL:return None
        conn.execute("UPDATE jobs SET reconciling=true WHERE id=%s",(ident,))
        jobs.emit(conn,ident,"progress",{"step":"Submitting authorized local provider fixture","reconciling":True})
    service=gateway()
    operation=service.submit(envelope,simulate_lost_ack=os.getenv("TULSHE_PROVIDER_LOST_ACK")=="1")
    with transaction() as conn:
        current=jobs.internal_job(conn,job["workspace_id"],ident)
        if current["cancel_requested"]:service.cancel(envelope["request_id"])
    operation=service.poll(envelope["request_id"])
    if operation["state"]=="cancelled":
        with transaction() as conn:
            conn.execute('SELECT id FROM workspaces WHERE id=%s FOR UPDATE',(job['workspace_id'],))
            jobs.internal_job(conn,job['workspace_id'],ident,True)
            if not _owns(conn,job):raise LeaseLost('Provider lease was superseded')
            jobs.terminal(conn,job["workspace_id"],ident,"cancelled")
        return None
    if operation["state"] not in {"completed","failed"}:operation=service.complete_fixture(envelope["request_id"])
    if operation["state"]!="completed":raise ValueError("Provider failed")
    return {"provenance":{"environment_profile":"cpu-dev","synthetic":True,"provider_id":"fixture-provider","remote_id":operation["remote_id"],"provider_request_id":operation["request_id"],"amount_minor":operation["amount_minor"],"currency":operation["currency"],"usage_units":operation["usage_units"],"release_id":q["release_id"],"notice":"Local asynchronous provider simulator; no vendor call or invoice"}}
