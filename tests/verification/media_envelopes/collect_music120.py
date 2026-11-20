"""Independent actual120s decode,canonical input/financial and old60-pin audit."""
from datetime import datetime,timezone
import hashlib,json,os,subprocess,sys,time,wave
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT));PRIVATE=ROOT/'.data/music120-proof';OUT=ROOT/'artifacts/verification/media-envelopes/music120'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    from services.asset_processing.client import probe,configuration
    from services.workers.media.native import music120 as native
    from infra.gpu.music120_runtime import fingerprint
    results=json.loads((PRIVATE/'results.json').read_text());browser_path=PRIVATE/'chromium-results.json';browser=json.loads(browser_path.read_text())
    original_path=ROOT/'tests/verification/media_envelopes/inputs.json';original=json.loads(original_path.read_text())
    if set(results)!={'instrumental-120','lyrics-120'}or browser['stats']['expected']!=2 or browser['stats']['unexpected']or browser['stats']['skipped']or browser['errors']:raise ValueError('Two actual unconditional Chromium passes are required')
    expected={p['name'].replace('-60','-120'):{**p,'parameters':{**p['parameters'],'duration_seconds':120}}for p in original['profiles'][:2]}
    ids=[r['job_id']for r in results.values()]
    for _ in range(45):
        with transaction()as c:pending=c.execute("SELECT count(*)n FROM runtime_purges WHERE job_id=ANY(%s)AND state<>'done'",(ids,)).fetchone()['n']
        if not pending:break
        time.sleep(1)
    if pending:raise ValueError('Canonical native120s purge acknowledgments are still pending')
    decoder=configuration()['image_id'];decoded={};ledger={}
    with transaction()as c:
        for name,result in results.items():
            f=expected[name];asset=result['manifest'];path=PRIVATE/(name+'.wav')
            if result['stage']!='passed'or not result['full_playback']or not result['download_sha256_verified']or result['generation_requests']!=1:raise ValueError('The complete public browser proof is absent')
            if path.stat().st_size!=asset['size_bytes']or sha(path)!=asset['sha256']:raise ValueError('Actual120s downloaded bytes differ')
            with wave.open(str(path),'rb')as wav:
                frames=wav.getnframes();rate=wav.getframerate();channels=wav.getnchannels();width=wav.getsampwidth();pcm=wav.readframes(frames)
                if(rate,channels,width,wav.getcomptype())!=(48000,2,2,'NONE')or len(pcm)!=frames*4 or wav.readframes(1):raise ValueError('Full120s independent PCM decode failed')
            if not 119.9<=frames/rate<=120 or round(frames*1000/rate)!=asset['duration_ms']:raise ValueError('Actual output is not the full fixed120s preset')
            native.validate_audio(path.read_bytes(),expected=asset)
            full=probe(path,timeout=60,max_duration_seconds=120,max_tracks=1)
            if full.get('_sandbox',{}).get('image_id')!=decoder or full['_sandbox'].get('full_decode')is not True:raise ValueError('Pinned isolated full decode did not pass')
            job=c.execute('SELECT id,payload,state,charge_state,max_credits,charged_credits,released_credits FROM jobs WHERE id=%s',(result['job_id'],)).fetchone();q=job.pop('payload')
            effective=native.settings(q['input']['prompt'],q['parameters'],lyrics=q['input'].get('lyrics',''),style=q['input'].get('style',''))
            if q['input']['prompt']!=f['prompt']or(q['input'].get('lyrics')or'')!=(f.get('lyrics')or'')or(q['input'].get('style')or'')!=(f.get('style')or'')or effective!=f['parameters']or asset.get('seed')!=effective['seed']:raise ValueError('Actual accepted source inputs differ')
            if q['price_version']!='price_2026_11_v5'or q['max_credits']!=100 or q['route']!=native.ROUTE or q['capability_id']!=native.CAPABILITY or q['adapter_digest']!=native.source_digest()or q['runtime_image_digest']!=asset['runtime_image_digest']:raise ValueError('Accepted native120s price/profile/pins differ')
            attempts=c.execute('SELECT count(*)n FROM inference_attempts WHERE job_id=%s',(result['job_id'],)).fetchone()['n'];settlements=c.execute("SELECT count(*)n FROM journals WHERE job_id=%s AND kind IN ('settle','release')",(result['job_id'],)).fetchone()['n'];outbox=c.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s',(result['job_id'],)).fetchone();purge=c.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(result['job_id'],)).fetchone();held=c.execute('SELECT COALESCE(sum(held),0)n FROM credit_lots WHERE workspace_id=%s',(result['workspace_id'],)).fetchone()['n']
            if job['state']!='completed'or job['charged_credits']!=100 or job['released_credits']or job['charge_state']!='settled'or attempts!=1 or settlements!=1 or outbox['attempts']!=1 or not outbox['done']or outbox['lease_until']is not None or purge['state']!='done'or held:raise ValueError('Exactly-once canonical120s financial/cleanup proof failed')
            decoded[name]={'sha256':sha(path),'size_bytes':path.stat().st_size,'frames':frames,'duration_seconds':frames/rate,'sample_rate':rate,'channels':channels,'sample_width_bytes':width,'complete_pcm_bytes_read':len(pcm),'isolated_probe':full}
            ledger[name]={'job':job,'price_version':q['price_version'],'inference_intents':attempts,'settlement_journals':settlements,'outbox_attempts':outbox['attempts'],'outbox_done':outbox['done'],'execution_lease_cleared':True,'runtime_purge':purge,'wallet_held_credits':held,'accepted_parameters':q['parameters'],'effective_parameters':effective,'pinned_profile_defaults':{k:v for k,v in effective.items()if k not in q['parameters']}}
        global_financial={'unbalanced_journals':c.execute('SELECT count(*)n FROM(SELECT j.id FROM journals j LEFT JOIN postings p ON p.journal_id=j.id GROUP BY j.id HAVING COALESCE(sum(p.credits),0)<>0 OR count(p.id)<2)x').fetchone()['n'],'wallet_projection_drift':c.execute("SELECT count(*)n FROM credit_lots l WHERE l.available<>(SELECT COALESCE(sum(p.credits),0)FROM postings p WHERE p.lot_id=l.id AND p.account='available')OR l.held<>(SELECT COALESCE(sum(p.credits),0)FROM postings p WHERE p.lot_id=l.id AND p.account='held')").fetchone()['n'],'terminal_unsettled':c.execute("SELECT count(*)n FROM jobs WHERE state IN('completed','partial','failed','cancelled')AND charge_state='reserved'").fetchone()['n'],'runtime_purge_pending':c.execute("SELECT count(*)n FROM runtime_purges WHERE state='pending'").fetchone()['n']}
    if any(global_financial.values()):raise ValueError('Global final financial/cleanup invariant failed')
    old=json.loads(subprocess.check_output(['docker','inspect','tulshe-music-gpu4'],text=True))[0];build=json.loads((ROOT/'.data/music120-runtime/build.json').read_text())
    if old['Image']!=build['base_image_digest']or fingerprint(old)!=build['old60_configuration_sha256']:raise ValueError('Old60s image or configuration changed')
    samples=[json.loads(line)for line in(PRIVATE/'gpu4.jsonl').read_text().splitlines()if line.strip()];valid=[s for s in samples if s.get('exit_code')==0]
    result={'schema_version':'1.0.0','observed_at':datetime.now(timezone.utc).isoformat(),'scope':'Two actual public fixed120s English native engineering outputs; full normal-speed browser playback and independent strict decode,not human/P95/yield or production qualification.','browser_cases_passed':2,'profiles':results,'independent_decode':decoded,'ledger':ledger,'global_invariants':global_financial,'old60_exact_image_configuration_unchanged':True,'old60_image_digest':old['Image'],'runtime_image_digest':build['image_digest'],'adapter_digest':native.source_digest(),'device_telemetry':{'kind':'SharedGPU4device-total samples during the browser proof; no per-process/kernel attribution.','samples':len(samples),'first_sample_at':valid[0]['at']if valid else None,'last_sample_at':valid[-1]['at']if valid else None,'peak_used_mib':max(s['memory_used_mib']for s in valid)if valid else None,'minimum_free_mib':min(s['memory_free_mib']for s in valid)if valid else None,'sha256':sha(PRIVATE/'gpu4.jsonl')},'kernel_gpu_seconds':None,'measured_delivered_cost':None,'production_qualified':False,'browser_report':{'path':str(browser_path.relative_to(ROOT)),'sha256':sha(browser_path),'stats':browser['stats']},'input_fixture':{'path':str(original_path.relative_to(ROOT)),'sha256':sha(original_path),'license':original['license']},'verification_source_sha256':{str(p.relative_to(ROOT)):sha(p)for p in[Path(__file__),ROOT/'apps/web/tests/browser/backend-music120.spec.ts']}}
    OUT.mkdir(parents=True,exist_ok=True);(OUT/'actual-web.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'passed':2,'durations':{n:v['duration_seconds']for n,v in decoded.items()},'intents':2,'settlements':2,'global':global_financial,'old60_unchanged':True}))

if __name__=='__main__':main()
