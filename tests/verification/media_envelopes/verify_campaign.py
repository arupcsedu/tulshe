"""Read-only independent reconciliation of the retained warm music cohort."""
from collections import Counter
from datetime import datetime,timezone
import hashlib,json,math,os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
PRIVATE=ROOT/'.data/media-envelopes/campaign'
PUBLIC=ROOT/'artifacts/verification/media-envelopes'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    record=json.loads((PUBLIC/'campaign.json').read_text());plan=json.loads((PRIVATE/'plan.json').read_text())
    if sha(PRIVATE/'plan.json')!=record['plan_sha256']:raise ValueError('Frozen plan changed')
    source=ROOT/'tests/verification/media_envelopes/campaign.py'
    if sha(source)!=record['source_sha256']:raise ValueError('Executing driver source changed')
    rows=record['cases'];admitted=[r for r in rows if r.get('job_id')];valid=[r for r in admitted if r.get('technical_valid')]
    if len({r['index']for r in rows})!=len(rows) or len({r['job_id']for r in admitted})!=len(admitted):raise ValueError('Duplicate case or canonical job')
    intents=[r for r in rows if r.get('submission_intent')]
    if len(intents)>200 or sum(r['max_credits']for r in intents)>10000 or len(intents)*60>12000:raise ValueError('Authorized hard cap was exceeded')
    if record['elapsed_seconds']>1800:raise ValueError('Thirty-minute wall cap exceeded')
    if len(plan)!=200 or Counter(r['kind']for r in plan)!={'instrumental':100,'lyrics':100}:raise ValueError('Predeclared case mix differs')
    snapshots=[]
    with transaction()as c:
        for row in admitted:
            expected=plan[row['index']]
            job=c.execute('SELECT id,payload,state,charge_state,max_credits,charged_credits,released_credits FROM jobs WHERE id=%s',(row['job_id'],)).fetchone()
            payload=job.pop('payload')
            if payload['input']!=expected['input'] or payload['parameters']!=expected['parameters'] or payload['capability_id']!='song-acestep15' or payload['runtime_image_digest']!='sha256:940559207c273584914403c08a3cd90d4d00ce8211db85c6c0baa3acff21841b' or payload['checkpoint_digest']!='70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106':raise ValueError('Accepted input/model pin differs from the frozen plan')
            settlement=c.execute("SELECT count(*) n FROM journals WHERE job_id=%s AND kind IN ('settle','release')",(row['job_id'],)).fetchone()['n']
            outbox=c.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s',(row['job_id'],)).fetchone()
            purge=c.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(row['job_id'],)).fetchone()
            terminal=job['state']in {'completed','partial','failed','cancelled'}
            if terminal and(settlement!=1 or job['charge_state']=='reserved' or not outbox['done']or outbox['lease_until']is not None):raise ValueError('Canonical terminal settlement/lease is incomplete')
            if outbox['attempts']!=1:raise ValueError('A canonical outbox executed more than once')
            if purge and purge['state']!='done':raise ValueError('Runtime purge remains pending')
            if row.get('technical_valid'):
                asset=row['output']['manifest'];path=PRIVATE/'audio'/f"{row['index']:03d}.wav"
                if job['state']!='completed' or job['charged_credits']!=50 or job['released_credits']!=0:raise ValueError('Successful canonical price/terminal differs')
                if sha(path)!=asset['sha256'] or path.stat().st_size!=asset['size_bytes']:raise ValueError('Retained output hash/size changed')
                decoded=row['output']['isolated_decoder']
                if decoded.get('full_decode')is not True or decoded['image_id']!=record['decoder_image_digest']:raise ValueError('Pinned isolated decode proof missing')
                if asset['seed']!=expected['parameters']['seed'] or asset['num_inference_steps']!=8 or not 59900<=asset['duration_ms']<=60000:raise ValueError('Output seed/step/duration differs')
            snapshots.append({'index':row['index'],'job_id':row['job_id'],'state':job['state'],'settlement_journals':settlement,'outbox_attempts':outbox['attempts'],'lease_cleared':outbox['lease_until']is None,'runtime_purge':purge})
        wallet=c.execute('SELECT COALESCE(sum(available),0) available,COALESCE(sum(held),0) held FROM credit_lots WHERE workspace_id=%s',(record['workspace_id'],)).fetchone()
        imbalance=c.execute('SELECT count(*) n FROM (SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING COALESCE(sum(p.credits),0)<>0 OR count(p.id)<2)x').fetchone()['n']
        drift=c.execute("SELECT count(*) n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='available') OR l.held<>(SELECT COALESCE(sum(p.credits),0) FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n']
        if imbalance or drift or wallet['held']:raise ValueError('Actual ledger projections do not reconcile')
    n=len(admitted);s=len(valid);z=1.959963984540054
    if n:
        p=s/n;denom=n+z*z
        lower=(s+z*z/2-z*math.sqrt(s*(n-s)/n+z*z/4))/denom
        upper=(s+z*z/2+z*math.sqrt(s*(n-s)/n+z*z/4))/denom
        reported=record['summary']['technical_yield_wilson95']
        if abs(reported['lower']-max(0,lower))>1e-12 or abs(reported['upper']-min(1,upper))>1e-12:raise ValueError('Reported Wilson interval is incorrect')
    else:lower=upper=None
    latency=sorted(r['admission_to_terminal_client_seconds']for r in admitted if'admission_to_terminal_client_seconds'in r)
    p95=latency[math.ceil(.95*len(latency))-1]if latency else None
    if p95!=record['summary']['admission_to_terminal_client_seconds']['p95']:raise ValueError('Reported latency quantile is incorrect')
    output={'schema_version':'1.0.0','verified_at':datetime.now(timezone.utc).isoformat(),'audit_status':'passed','admitted':n,'technical_valid':s,'unadmitted':200-n,'mix':dict(Counter(r['kind']for r in admitted)),'unique_output_sha256':len({r['output']['manifest']['sha256']for r in valid}),'wilson95':{'lower':lower,'upper':upper},'p95_admission_to_terminal_client_seconds':p95,'wallet':wallet,'unbalanced_journals':imbalance,'wallet_projection_drift':drift,'jobs':snapshots,'campaign_sha256':sha(PUBLIC/'campaign.json'),'driver_sha256':sha(source),'verifier_sha256':sha(Path(__file__)),'qualification':'Independent audit of this bounded predeclared warm technical cohort. A Wilson interval uses a binomial observation model; deterministic benign requests,warm shared-host arrivals and correlated failures do not establish a general production population. Human lyric quality,intelligibility,Bengali,safety and landed cost remain separate.','production_qualified':False}
    (PUBLIC/'campaign-independent.json').write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps({k:output[k]for k in ['audit_status','admitted','technical_valid','unadmitted','unique_output_sha256','wilson95','p95_admission_to_terminal_client_seconds','wallet']}))

if __name__=='__main__':main()
