"""Predeclared bounded warm GPU4 technical music campaign through public APIs.

Default prints the frozen plan without requests. --run authorizes exactly one
local campaign: at most200 submission intents,12000 requested audio seconds,
10000 engineering credits and1800 wall seconds. No model/inference retries.
"""
from __future__ import annotations
from datetime import datetime,timezone
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit
from uuid import uuid4
import wave

import httpx

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
PRIVATE=ROOT/'.data/media-envelopes/campaign'
OUT=ROOT/'artifacts/verification/media-envelopes/campaign.json'
MUSIC_IMAGE='sha256:940559207c273584914403c08a3cd90d4d00ce8211db85c6c0baa3acff21841b'
CHECKPOINT='70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106'
MAX_JOBS=200;MAX_AUDIO_SECONDS=12000;MAX_CREDITS=10000;MAX_SECONDS=1800

def stamp():return datetime.now(timezone.utc).isoformat()
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def wilson(successes,total):
    if isinstance(total,bool) or isinstance(successes,bool) or not isinstance(total,int) or not isinstance(successes,int) or not 0<=successes<=total:raise ValueError('Invalid binomial counts')
    if total==0:return None
    z=1.959963984540054;p=successes/total;d=1+z*z/total
    center=(p+z*z/(2*total))/d;half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/d
    return {'lower':max(0,center-half),'upper':min(1,center+half),'confidence':.95,'method':'Wilson score,two-sided'}
def percentile(values,quantile):
    if not values:return None
    return sorted(values)[max(0,math.ceil(quantile*len(values))-1)]
def plan_cases():
    instruments=['gentle piano and soft strings','warm acoustic guitar and light hand percussion','clear marimba and a quiet bass','mellow electric piano and brushed drums','soft flute and plucked strings','bright acoustic ukulele and a simple bass','gentle harp and a sustained pad','warm cello and a quiet piano','soft bells and a simple acoustic guitar','clear woodwinds and light rhythmic percussion']
    themes=['a peaceful community garden','a bright fictional morning','neighbors sharing a friendly workshop','a quiet imaginary riverside walk','an original geometric world of colors']
    lyrics=json.loads((ROOT/'tests/verification/media_envelopes/inputs.json').read_text())['profiles'][1]['lyrics']
    rows=[]
    for index in range(MAX_JOBS):
        vocal=index%2==1
        rows.append({'index':index,'kind':'lyrics' if vocal else 'instrumental','capability_id':'song-acestep15',
                     'input':{'prompt':f'An original gentle composition about {themes[(index//2)%len(themes)]},using {instruments[(index//10)%len(instruments)]}.','lyrics':lyrics if vocal else '', 'style':'Warm original acoustic music with English singing' if vocal else 'Original instrumental music without voices','asset_ids':[]},
                     'parameters':{'duration_seconds':60,'inference_steps':8,'bpm':[90,100,110,120,130][(index//2)%5],'language':'en','seed':1200+index},'maximum_credits':50})
    validate_budget(rows)
    return rows
def validate_budget(rows):
    if len(rows)>MAX_JOBS or sum(r['parameters']['duration_seconds'] for r in rows)>MAX_AUDIO_SECONDS or sum(r['maximum_credits'] for r in rows)>MAX_CREDITS:raise ValueError('The predeclared campaign hard cap would be exceeded')
    if len({r['index'] for r in rows})!=len(rows):raise ValueError('Duplicate campaign index')
    for row in rows:
        if row['capability_id']!='song-acestep15' or row['parameters']['duration_seconds']!=60 or row['parameters']['inference_steps']!=8 or row['maximum_credits']!=50:raise ValueError('An immutable campaign profile differs')

def save(record):
    path=PRIVATE/'progress.json';temp=path.with_suffix('.tmp');temp.write_text(json.dumps(record,indent=2)+'\n');os.replace(temp,path)
def append_event(value):
    with (PRIVATE/'events.jsonl').open('a') as out:out.write(json.dumps({'at':stamp(),**value})+'\n');out.flush();os.fsync(out.fileno())
def request(client,method,path,**kwargs):
    response=client.request(method,path,**kwargs)
    if response.status_code not in {200,201,202}:
        try:code=response.json().get('error',{}).get('code','http_error')
        except ValueError:code='invalid_error_body'
        raise RuntimeError(f'HTTP_{response.status_code}_{code}')
    return response.json()

def seed_workspace():
    from services.api.db import transaction
    suffix=uuid4().hex;user='music_campaign_user_'+suffix;workspace='music_campaign_workspace_'+suffix
    with transaction() as c:
        c.execute('INSERT INTO users(id,email,name,allowance_issued) VALUES(%s,%s,%s,true)',(user,user+'@example.test','Synthetic bounded music campaign'))
        c.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,%s,'team')",(workspace,'Synthetic bounded warm music campaign'))
        c.execute("INSERT INTO memberships(workspace_id,user_id,role) VALUES(%s,%s,'owner')",(workspace,user))
        lot=user+'_lot';journal=user+'_journal';origin=user+'_engineering_grant'
        c.execute("INSERT INTO credit_lots(id,workspace_id,source,available,origin,expires_at) VALUES(%s,%s,'allowance',%s,%s,now()+interval '30 days')",(lot,workspace,MAX_CREDITS,origin))
        c.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES(%s,%s,%s,'grant')",(journal,workspace,origin))
        c.execute("INSERT INTO postings(journal_id,lot_id,account,credits) VALUES(%s,%s,'available',%s),(%s,%s,'issuance',%s)",(journal,lot,MAX_CREDITS,journal,lot,-MAX_CREDITS))
    return user,workspace

def verify_output(client,job,case,path,decoder_image):
    from services.asset_processing.client import probe
    asset=job['result']['assets'][0]
    for key,expected in [('runtime_image_digest',MUSIC_IMAGE),('checkpoint_digest',CHECKPOINT),('num_inference_steps',8),('seed',case['parameters']['seed']),('duration_limit_seconds',60),('sample_rate',48000),('channels',2),('synthetic',False),('qualified',False),('instrumental',case['kind']=='instrumental')]:
        if asset.get(key)!=expected:raise ValueError('Output pin/parameter mismatch: '+key)
    if not 59900<=asset['duration_ms']<=60000 or asset['size_bytes']>11520044:raise ValueError('Output envelope mismatch')
    link=request(client,'GET',f"/v1/assets/{asset['asset_id']}/download")['url'];u=urlsplit(link)
    if u.scheme!='http' or u.hostname not in {'localhost','127.0.0.1'} or u.port not in {8000,8001}:raise ValueError('Download escaped the approved local API')
    response=client.get(link);response.raise_for_status();data=response.content
    if len(data)!=asset['size_bytes'] or hashlib.sha256(data).hexdigest()!=asset['sha256']:raise ValueError('Download integrity mismatch')
    path.write_bytes(data);path.chmod(0o600)
    with wave.open(str(path),'rb') as wav:
        frames=wav.getnframes();rate=wav.getframerate();channels=wav.getnchannels();width=wav.getsampwidth();raw=wav.readframes(frames)
        if (rate,channels,width,wav.getcomptype())!=(48000,2,2,'NONE') or len(raw)!=frames*4 or wav.readframes(1):raise ValueError('Independent complete PCM decode failed')
    if not 59.9<=frames/rate<=60 or round(frames*1000/rate)!=asset['duration_ms']:raise ValueError('Independent audio duration mismatch')
    full=probe(path,timeout=30,max_duration_seconds=60,max_tracks=1)
    if full.get('_sandbox',{}).get('full_decode') is not True or full['_sandbox'].get('image_id')!=decoder_image:raise ValueError('Pinned isolated full decode did not pass')
    stream=full['streams'][0]
    if len(full['streams'])!=1 or stream['codec_name']!='pcm_s16le' or int(stream['sample_rate'])!=48000 or stream['channels']!=2:raise ValueError('Isolated audio stream differs')
    return {'manifest':asset,'download_sha256_verified':True,'size_bytes':len(data),'frames':frames,'duration_seconds':frames/rate,'isolated_decoder':full['_sandbox']}

def observe_finance(record):
    from services.api.db import transaction
    with transaction() as c:
        for row in record['cases']:
            if not row.get('job_id'):continue
            j=c.execute('SELECT state,charge_state,max_credits,charged_credits,released_credits FROM jobs WHERE id=%s',(row['job_id'],)).fetchone()
            settlement=c.execute("SELECT count(*) n FROM journals WHERE job_id=%s AND kind IN ('settle','release')",(row['job_id'],)).fetchone()['n']
            outbox=c.execute('SELECT attempts,done FROM outbox WHERE job_id=%s',(row['job_id'],)).fetchone()
            purge=c.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(row['job_id'],)).fetchone()
            row['financial']={'job':j,'settlement_journals':settlement,'outbox':outbox,'runtime_purge':purge}
            if j['state'] in {'completed','partial','failed','cancelled'} and (settlement!=1 or j['charge_state']=='reserved'):record['financial_findings'].append({'index':row['index'],'issue':'terminal_settlement_invariant'})
            if outbox and outbox['attempts']!=1:record['financial_findings'].append({'index':row['index'],'issue':'outbox_attempt_count'})
            if purge and purge['state']!='done':record['financial_findings'].append({'index':row['index'],'issue':'runtime_purge_pending'})
        record['global_invariants']={
            'unbalanced_journals':c.execute('SELECT count(*) n FROM (SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING COALESCE(sum(p.credits),0)<>0 OR count(p.id)<2)x').fetchone()['n'],
            'wallet_projection_drift':c.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n'],
            'terminal_unsettled':c.execute("SELECT count(*) n FROM jobs WHERE state IN ('completed','partial','failed','cancelled') AND charge_state='reserved'").fetchone()['n'],
            'runtime_purge_pending':c.execute("SELECT count(*) n FROM runtime_purges WHERE state='pending'").fetchone()['n'],
            'deletion_backlog':c.execute("SELECT count(*) n FROM assets WHERE (status IN ('deleted','expired') OR expires_at<=now()) AND COALESCE(metadata->>'cleaned','false')<>'true'").fetchone()['n'],
        }
        record['held_credits']=c.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots WHERE workspace_id=%s',(record['workspace_id'],)).fetchone()['n']

def summarize(record):
    rows=record['cases'];admitted=[r for r in rows if r.get('job_id')];valid=[r for r in admitted if r.get('technical_valid') is True]
    observed=Counter(r.get('observed_state','unknown') for r in admitted)
    outcomes=Counter(r.get('outcome','unclassified') for r in rows)
    latency=[r['admission_to_terminal_client_seconds'] for r in admitted if 'admission_to_terminal_client_seconds' in r]
    intervals=wilson(len(valid),len(admitted))
    return {'planned':MAX_JOBS,'submission_intents':sum(bool(r.get('submission_intent')) for r in rows),'admitted':len(admitted),'not_admitted':MAX_JOBS-len(admitted),'technical_valid':len(valid),'terminal_states':dict(observed),'client_outcomes':dict(outcomes),'technical_yield':len(valid)/len(admitted) if admitted else None,'technical_yield_wilson95':intervals,'admission_to_terminal_client_seconds':{'sample_count':len(latency),'p50':percentile(latency,.5),'p95':percentile(latency,.95),'maximum':max(latency) if latency else None,'quantile_method':'nearest-rank'},'cohort_complete':len(admitted)==MAX_JOBS and all(r.get('observed_state')in {'completed','partial','failed','cancelled'} for r in admitted),'bounded_warm_technical_yield_98_percent_lower_ci_met':bool(len(admitted)==MAX_JOBS and intervals and intervals['lower']>=.98),'production_qualified':False}

def run():
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    from services.asset_processing.client import configuration
    cases=plan_cases();PRIVATE.mkdir(parents=True,exist_ok=True);(PRIVATE/'audio').mkdir(exist_ok=True)
    marker=PRIVATE/'execution-started.json'
    with marker.open('x') as f:json.dump({'started_at':stamp(),'max_jobs':MAX_JOBS,'max_credits':MAX_CREDITS,'max_audio_seconds':MAX_AUDIO_SECONDS,'max_seconds':MAX_SECONDS},f)
    if shutil.disk_usage(PRIVATE).free<4*1024**3:raise RuntimeError('Insufficient private output space')
    with transaction() as c:
        if c.execute("SELECT count(*) n FROM jobs WHERE state NOT IN ('completed','partial','failed','cancelled')").fetchone()['n']:raise RuntimeError('Canonical jobs are active before reserved GPU4 campaign')
    start=time.monotonic();deadline=start+MAX_SECONDS;cutoff=deadline-120
    user,workspace=seed_workspace()
    record={'schema_version':'1.0.0','started_at':stamp(),'scope':'Predeclared warm sequential technical-only English music cohort on one unchanged GPU4 runtime with shared idle cells; not production-shaped/human quality or fleet qualification.','hard_caps':{'submission_intents':MAX_JOBS,'requested_audio_seconds':MAX_AUDIO_SECONDS,'engineering_credits':MAX_CREDITS,'wall_seconds':MAX_SECONDS},'offered_concurrency':1,'user_id':user,'workspace_id':workspace,'plan_sha256':hashlib.sha256(json.dumps(cases,sort_keys=True).encode()).hexdigest(),'cases':[],'financial_findings':[],'kernel_gpu_seconds':None,'measured_delivered_cost':None,'production_qualified':False}
    (PRIVATE/'plan.json').write_text(json.dumps(cases,indent=2)+'\n');record['plan_sha256']=sha(PRIVATE/'plan.json');record['fixture_sha256']=sha(ROOT/'tests/verification/media_envelopes/inputs.json');record['decoder_image_digest']=configuration()['image_id'];save(record)
    sample_log=(PRIVATE/'sampler.log').open('ab');sampler=subprocess.Popen([sys.executable,str(ROOT/'tests/verification/media_envelopes/sample.py'),'--seconds',str(MAX_SECONDS+30),'--output',str(PRIVATE/'gpu4.jsonl')],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=sample_log,stderr=sample_log,start_new_session=True)
    try:
        with httpx.Client(base_url='http://localhost:8000',timeout=20,trust_env=False,follow_redirects=False) as client:
            session=request(client,'POST','/v1/auth/dev-session',json={'user_id':user})
            me=request(client,'GET','/v1/me');client.headers.update({'X-Workspace-ID':workspace,'X-CSRF-Token':me['csrf_token']})
            project=request(client,'POST','/v1/projects',json={'name':'Frozen200 warm technical music cohort'})
            for case in cases:
                if time.monotonic()>=cutoff:
                    record['stopped_admissions_reason']='28-minute admission cutoff reserves tail for cancellation/cleanup';break
                row={'index':case['index'],'kind':case['kind'],'seed':case['parameters']['seed'],'started_at':stamp(),'technical_valid':False}
                record['cases'].append(row);save(record)
                try:
                    quote=request(client,'POST','/v1/quotes',json={'project_id':project['id'],'capability_id':'song-acestep15','input':case['input'],'parameters':case['parameters']})
                    if quote['max_credits']!=50 or quote['runtime_image_digest']!=MUSIC_IMAGE or quote['checkpoint_digest']!=CHECKPOINT or quote['parameters']!=case['parameters']:raise ValueError('Frozen price/runtime/parameters differ before admission')
                    row.update(quote_id=quote['id'],max_credits=quote['max_credits'],submission_intent=True,idempotency_key='music-cohort-'+str(case['index'])+'-'+uuid4().hex)
                    append_event({'index':case['index'],'event':'submission_intent','quote_id':quote['id'],'idempotency_key':row['idempotency_key'],'maximum_credits':50});save(record)
                    submitted=time.monotonic()
                    try:job=request(client,'POST','/v1/jobs',json={'quote_id':quote['id']},headers={'Idempotency-Key':row['idempotency_key']})
                    except httpx.TransportError:
                        with transaction() as c:known=c.execute('SELECT id FROM jobs WHERE workspace_id=%s AND idempotency_key=%s',(workspace,row['idempotency_key'])).fetchone()
                        if not known:raise RuntimeError('Submission_unknown_no_redispatch')
                        job=request(client,'GET','/v1/jobs/'+known['id'])
                        row['submission_response_recovered_by_status']=True
                    row['job_id']=job['id'];row['admitted_at']=stamp();save(record)
                    terminal=None;job_deadline=min(submitted+180,deadline-60)
                    while time.monotonic()<job_deadline:
                        terminal=request(client,'GET','/v1/jobs/'+job['id'])
                        if terminal['state'] in {'completed','partial','failed','cancelled'}:break
                        time.sleep(.25)
                    else:
                        row['client_timed_out']=True
                        request(client,'POST','/v1/jobs/'+job['id']+'/cancel')
                        for _ in range(120):
                            terminal=request(client,'GET','/v1/jobs/'+job['id'])
                            if terminal['state'] in {'completed','partial','failed','cancelled'}:break
                            time.sleep(.25)
                    row['observed_state']=terminal['state'];row['admission_to_terminal_client_seconds']=time.monotonic()-submitted
                    if terminal['state']=='completed':
                        row['output']=verify_output(client,terminal,case,PRIVATE/'audio'/f"{case['index']:03d}.wav",record['decoder_image_digest']);row['technical_valid']=True
                        row['outcome']='completed_after_client_timeout' if row.get('client_timed_out') else 'completed_verified'
                    else:row['outcome']='timed_out' if row.get('client_timed_out') else terminal['state'];row['canonical_error_code']=(terminal.get('error')or{}).get('code')
                    row['finished_at']=stamp();row['total_client_seconds']=time.monotonic()-submitted
                    append_event({'index':case['index'],'event':'observed','job_id':row['job_id'],'state':row['observed_state'],'outcome':row['outcome'],'technical_valid':row['technical_valid']});save(record)
                    if case['index']%10==0:print(json.dumps({'admitted':len([r for r in record['cases'] if r.get('job_id')]),'verified':sum(r.get('technical_valid',False) for r in record['cases']),'elapsed_seconds':round(time.monotonic()-start,1)}),flush=True)
                except Exception as error:
                    row['outcome']='verification_error' if row.get('job_id') else 'not_admitted';row['error_type']=type(error).__name__;row['error_code']=getattr(error,'code',str(error) if isinstance(error,(RuntimeError,ValueError)) else 'transport_or_io_error');save(record)
                    if row.get('submission_intent') and not row.get('job_id'):record['stopped_admissions_reason']='Uncertain or rejected original submission retained; no resubmission';break
                    if not row.get('job_id'):record['stopped_admissions_reason']='Pre-admission invariant failed';break
        observe_finance(record)
    finally:
        sampler.terminate()
        try:sampler.wait(timeout=8)
        except subprocess.TimeoutExpired:sampler.kill();sampler.wait(timeout=3)
        sample_log.close()
        record['completed_at']=stamp();record['elapsed_seconds']=time.monotonic()-start
        record['summary']=summarize(record)
        record['not_admitted_plan_indices']=[c['index'] for c in cases if c['index'] not in {r['index'] for r in record['cases'] if r.get('job_id')}]
        record['source_sha256']=sha(Path(__file__));record['private_event_log_sha256']=sha(PRIVATE/'events.jsonl') if (PRIVATE/'events.jsonl').exists() else None
        samples=[json.loads(line) for line in (PRIVATE/'gpu4.jsonl').read_text().splitlines() if line.strip()]
        valid=[s for s in samples if s.get('exit_code')==0]
        record['device_telemetry']={'kind':'GPU4shared-device-total','samples':len(samples),'peak_used_mib':max(s['memory_used_mib'] for s in valid) if valid else None,'minimum_free_mib':min(s['memory_free_mib'] for s in valid) if valid else None,'sha256':sha(PRIVATE/'gpu4.jsonl')}
        save(record);OUT.parent.mkdir(parents=True,exist_ok=True);OUT.write_text(json.dumps(record,indent=2)+'\n')
        print(json.dumps(record['summary'],indent=2),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',action='store_true');args=parser.parse_args()
    if args.run:run()
    else:
        rows=plan_cases();print(json.dumps({'planned':len(rows),'kinds':dict(Counter(r['kind'] for r in rows)),'requested_audio_seconds':sum(r['parameters']['duration_seconds'] for r in rows),'maximum_engineering_credits':sum(r['maximum_credits'] for r in rows),'max_wall_seconds':MAX_SECONDS,'model_calls':0},indent=2))

if __name__=='__main__':main()
