"""Authenticated readiness and ledger snapshot; never start or call a model."""
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import httpx

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))


def main():
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    from tests.verification.runtime_recovery.recover import state
    from services.api.db import transaction
    from services.api.operations import database_metrics
    baseline=json.loads((ROOT/'artifacts/verification/runtime-recovery/recovery.json').read_text())['preflight']['containers']
    cells={};errors=[]
    for name,expected in baseline.items():
        row=json.loads(subprocess.check_output(['docker','inspect',name],text=True))[0]
        current=state(row);cells[name]=current
        if not row['State']['Running'] or any(current[k]!=expected[k] for k in ['container_id','runtime_image_digest','configuration_sha256']):
            errors.append('canonical_identity_or_readiness:'+name)
    row=json.loads(subprocess.check_output(['docker','inspect','tulshe-music-120-gpu4'],text=True))[0]
    cells['tulshe-music-120-gpu4']=state(row)
    music=json.loads((ROOT/'artifacts/verification/media-envelopes/music120/actual-web.json').read_text())
    if not row['State']['Running'] or row['Image']!=music['runtime_image_digest']:errors.append('music120_identity')
    video_runtime=ROOT/'.data/video720-runtime/runtime.json'
    if video_runtime.is_file():
        video_config=json.loads(video_runtime.read_text())
        row=json.loads(subprocess.check_output(['docker','inspect','tulshe-video-720-gpu4'],text=True))[0]
        cells['tulshe-video-720-gpu4']=state(row)
        if not row['State']['Running'] or row['Image']!=video_config['runtime_image_digest']:errors.append('video720_identity')
    with httpx.Client(base_url='http://127.0.0.1:8000',timeout=20,trust_env=False) as client:
        session=client.post('/v1/auth/dev-session',json={'user_id':'user_alice'}).json()
        client.headers.update({'Authorization':'Bearer '+session['token'],'X-Workspace-ID':'workspace_alpha'})
        response=client.get('/v1/capabilities');response.raise_for_status();catalog=response.json()
        native=[{k:cap.get(k) for k in ['id','model_id','route','release_id','checkpoint_digest','runtime_image_digest',
                                       'adapter_digest','available','qualified','unavailable_reason']}
                for cap in catalog['capabilities'] if cap.get('environment_profile') in {'gpu-staging','research-staging'}]
        blocked={cap['id'] for cap in native if not cap['available']}
        private=[{k:cap.get(k) for k in ['id','route','release_id','workspace_namespace','available','qualified']}
                 for cap in catalog['capabilities'] if cap.get('environment_profile')=='cpu-private-pretrained-staging']
        if blocked!={'video-ltx25-audio','image-z-turbo'}:errors.append('unexpected_native_availability')
        http={'api':response.status_code,'web':httpx.get('http://127.0.0.1:5173',timeout=5).status_code,
              's3_api':httpx.get('http://127.0.0.1:8001/healthz',timeout=5).status_code}
    with transaction() as conn:
        metrics=database_metrics(conn)
        counts={'nonterminal_jobs':conn.execute("SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchone()['n'],
                'active_execution_leases':conn.execute('SELECT count(*) n FROM outbox WHERE done=false AND lease_until>now()').fetchone()['n'],
                'held_credits':conn.execute('SELECT coalesce(sum(held),0) n FROM credit_lots').fetchone()['n']}
        financial={k:metrics[k] for k in ['unbalanced_journals','wallet_projection_drift','terminal_unsettled','runtime_purge_pending','deletion_backlog']}
    spec=importlib.util.spec_from_file_location('owned_service_status',ROOT/'tools/dev-services.py')
    manager=importlib.util.module_from_spec(spec);spec.loader.exec_module(manager)
    services={name:manager.alive(manager.record(name)) for name in manager.SERVICES}
    if not all(services.values()):errors.append('managed_service_not_running')
    if any(code!=200 for code in http.values()):errors.append('http_readiness')
    if any(financial.values()):errors.append('financial_or_cleanup_backlog')
    if any(counts.values()):errors.append('outstanding_work_or_credit_holds')
    stamp=datetime.datetime.now(datetime.timezone.utc)
    result={'observed_at':stamp.isoformat(),'scope':'Dated canonical identity/configuration and financial queries; creates one local development session for authenticated catalog readiness. Known blocked LTX and alternate Z-Image profiles remain unavailable; this is not output or release qualification.',
            'collector_path':str(Path(__file__).resolve().relative_to(ROOT)),
            'collector_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'candidate_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
            'canonical_cells_restored_unchanged':10,'additional_music120_cell':True,'native_cells':cells,
            'catalog_native_profiles':native,'catalog_private_profiles':private,
            'additional_video720_cell':'tulshe-video-720-gpu4' in cells,
            'available_native_profiles':sum(cap['available'] for cap in native),
            'known_blocked_native_profiles':sorted(blocked),'price_version':catalog['price_version'],'services':services,
            'http':http,**counts,'financial':financial,'gpu_indices':[0,1,2,4],'display_gpu_excluded':3,
            'model_generation_calls_by_collector':0,'general_web_active':any(cap['route']=='approved-web-readonly' and cap['available'] for cap in catalog['capabilities']),
            'errors':errors,'passed':not errors}
    target=ROOT/'artifacts/verification/recursive-20261120'/('runtime-'+stamp.strftime('%Y%m%dT%H%M%SZ')+'.json')
    target.write_text(json.dumps(result,indent=2,default=str)+'\n')
    print(json.dumps({'output':str(target.relative_to(ROOT)),'passed':not errors,'errors':errors,'services_running':sum(services.values()),
                      'native_cells':len(cells),'available_native_profiles':result['available_native_profiles'],**counts,'financial':financial}))
    if errors:raise SystemExit(1)


if __name__=='__main__':main()
