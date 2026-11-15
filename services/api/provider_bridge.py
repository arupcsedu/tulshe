"""Scoped control-plane bridge to the durable, local-only provider simulator."""
import os
from datetime import datetime,timedelta
from services.provider_gateway.gateway import ProviderGateway
from . import config,jobs
from .db import transaction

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
