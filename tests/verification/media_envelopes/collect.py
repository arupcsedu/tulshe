"""Independently decode scheduled native envelope WAVs and reconcile their jobs."""
from datetime import datetime, timezone
import array
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import wave

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
PRIVATE=ROOT/'.data/media-envelopes'
OUT=ROOT/'artifacts/verification/media-envelopes'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    os.environ.update(json.loads((ROOT/'.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    from services.api.operations import database_metrics
    from services.asset_processing.client import probe,configuration
    results=json.loads((PRIVATE/'results.json').read_text())
    fixture_path=ROOT/'tests/verification/media_envelopes/inputs.json'
    fixture=json.loads(fixture_path.read_text());expected={r['name']:r for r in fixture['profiles']}
    if set(results)!=set(expected):raise ValueError('All three exact scheduled profiles must be present')
    browser_path=PRIVATE/'chromium-results.json';browser=json.loads(browser_path.read_text())
    if browser['stats']['expected']!=3 or browser['stats']['unexpected'] or browser['stats']['skipped'] or browser['errors']:raise ValueError('Three unconditional browser passes are required')
    decoder=configuration()['image_id'];decoded={};ledger={}
    if results['instrumental-60']['manifest']['sha256']==results['lyrics-60']['manifest']['sha256']:
        raise ValueError('Distinct instrumental and lyric-conditioned inputs returned identical waveforms')
    with transaction() as conn:
        for name,result in results.items():
            f=expected[name];asset=result['manifest'];path=PRIVATE/(name+'.wav')
            accepted=conn.execute('SELECT payload FROM jobs WHERE id=%s',(result['job_id'],)).fetchone()['payload']
            effective_parameters=dict(accepted['parameters']);defaulted={}
            if 'seed' not in effective_parameters:
                if f['id']!='song-acestep15' or f['parameters']['seed']!=42 or asset.get('seed')!=42:raise ValueError('An undeclared seed default differs from the pinned music profile: '+name)
                effective_parameters['seed']=42;defaulted={'seed':42}
            if accepted['input']['prompt']!=f['prompt'] or effective_parameters!=f['parameters'] or (accepted['input'].get('lyrics') or '')!=(f.get('lyrics') or '') or (accepted['input'].get('style') or '')!=(f.get('style') or '') or accepted['capability_id']!=f['id']:raise ValueError('Canonical accepted inputs differ from fixture: '+name)
            if result['case_stage']!='passed' or not result['full_playback'] or not result['download_sha256_verified'] or result['generation_requests']!=1:raise ValueError('Incomplete browser proof: '+name)
            if result['prompt_sha256']!=hashlib.sha256(f['prompt'].encode()).hexdigest() or result['parameters']!=f['parameters']:raise ValueError('Accepted inputs differ from scheduled fixture: '+name)
            if path.stat().st_size!=asset['size_bytes'] or sha(path)!=asset['sha256']:raise ValueError('Downloaded bytes differ from accepted output: '+name)
            with wave.open(str(path),'rb') as wav:
                frames=wav.getnframes();rate=wav.getframerate();channels=wav.getnchannels();width=wav.getsampwidth();pcm=wav.readframes(frames)
                if wav.getcomptype()!='NONE' or width!=2 or len(pcm)!=frames*channels*width or wav.readframes(1):raise ValueError('Incomplete PCM decode: '+name)
            values=array.array('h',pcm)
            if sys.byteorder!='little':values.byteswap()
            peak=max(abs(v) for v in values);mean_square=sum(v*v for v in values)/len(values)
            if peak<16 or mean_square<4:raise ValueError('Independent decoded output is empty or nearly silent: '+name)
            duration=frames/rate
            if not f['minimum_output_ms']/1000<=duration<=60 or round(duration*1000)!=asset['duration_ms']:raise ValueError('Output does not exercise the admitted duration envelope: '+name)
            expected_format=(24000,1) if name.startswith('speech') else (48000,2)
            if (rate,channels)!=expected_format:raise ValueError('Output audio format differs from the native profile: '+name)
            full=probe(path,timeout=45,max_duration_seconds=60,max_tracks=1)
            if full.get('_sandbox',{}).get('full_decode') is not True or full['_sandbox'].get('image_id')!=decoder:raise ValueError('The pinned isolated full decode did not pass: '+name)
            streams=full.get('streams',[])
            if len(streams)!=1 or streams[0].get('codec_name')!='pcm_s16le' or int(streams[0]['sample_rate'])!=rate or streams[0]['channels']!=channels:raise ValueError('Isolated stream format mismatch: '+name)
            decoded[name]={'sha256':sha(path),'size_bytes':path.stat().st_size,'frames':frames,'sample_rate':rate,'channels':channels,'sample_width_bytes':width,'duration_seconds':duration,'full_pcm_bytes_read':len(pcm),'signal_peak_pcm16':peak,'signal_rms_pcm16':math.sqrt(mean_square),'isolated_probe':full}
            job=conn.execute("SELECT id,state,charge_state,max_credits,charged_credits,released_credits,EXTRACT(EPOCH FROM updated_at-created_at) admission_to_terminal_seconds FROM jobs WHERE id=%s",(result['job_id'],)).fetchone()
            job['admission_to_terminal_seconds']=float(job['admission_to_terminal_seconds'])
            settlement=conn.execute("SELECT count(*) n FROM journals WHERE job_id=%s AND kind IN ('settle','release')",(result['job_id'],)).fetchone()['n']
            outbox=conn.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s',(result['job_id'],)).fetchone()
            purge=conn.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s',(result['job_id'],)).fetchone()
            held=conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots WHERE workspace_id=%s',(result['workspace_id'],)).fetchone()['n']
            if job['state']!='completed' or job['charge_state']!='settled' or job['charged_credits']!=job['max_credits'] or settlement!=1 or held or outbox['attempts']!=1 or not outbox['done'] or outbox['lease_until'] is not None or not purge or purge['state']!='done':raise ValueError('Exactly-once settlement/purge invariant failed: '+name)
            ledger[name]={'job':job,'settlement_journals':settlement,'outbox_attempts':outbox['attempts'],'outbox_done':outbox['done'],'execution_lease_cleared':True,'held_credits':held,'runtime_purge':purge,'accepted_parameters':accepted['parameters'],'pinned_profile_defaults':defaulted,'effective_parameters':effective_parameters}
        metrics=database_metrics(conn)
        financial={k:metrics[k] for k in ['unbalanced_journals','wallet_projection_drift','terminal_unsettled','runtime_purge_pending','deletion_backlog']}
        if any(financial.values()):raise ValueError('Financial or cleanup backlog remains')
    samples=[json.loads(line) for line in (PRIVATE/'gpu4.jsonl').read_text().splitlines() if line.strip()]
    valid=[s for s in samples if s.get('exit_code')==0]
    if not valid:raise ValueError('Actual bounded GPU4 device samples are required')
    record={
        'schema_version':'1.0.0','collected_at':datetime.now(timezone.utc).isoformat(),
        'scope':'Two actual60-second English ACE music outputs and one1000-character stock-TTS/60-second-maximum public web job,unchanged exact model/runtime/steps. Chromium only; technical point acceptance.',
        'browser_cases_passed':3,'profiles':results,'independent_decode':decoded,'ledger':ledger,'global_invariants':financial,
        'telemetry':{'kind':'Shared GPU4 device totals sampled every approximately0.5seconds; not per-process or kernel attribution.','samples':len(samples),'successful_samples':len(valid),'gpu_uuid':valid[0]['gpu_uuid'],'device_peak_used_mib':max(s['memory_used_mib'] for s in valid),'device_min_free_mib':min(s['memory_free_mib'] for s in valid),'private_path':str((PRIVATE/'gpu4.jsonl').relative_to(ROOT)),'sha256':sha(PRIVATE/'gpu4.jsonl')},
        'kernel_gpu_seconds':None,'measured_delivered_cost':None,'production_qualified':False,
        'retained_collector_history':[{'issue':'The first independent collector assumed flattened quote input rather than the canonical nested input envelope.','exit_code':1,'new_jobs':0,'resolution':'Read the accepted nested input and distinguish the pinned music seed42 default from explicit quote parameters.'}],
        'qualification_limits':['Two music outputs and one TTS case do not establishP95 latency,98%technical yield or statistical production acceptance.','Lyrics ordering,intelligibility,full spoken text completion,native-speaker Bengali and human model quality were not assessed.','TTSduration is a maximum;1000inputcharacters do not promise60seconds of speech or complete delivery of every word.','Native torch peak allocations and generation wall time remain distinct from sampled shared-device totals; kernel GPU-seconds and actual landed costs remain unknown.'],
        'inputs':{'fixture':str(fixture_path.relative_to(ROOT)),'fixture_sha256':sha(fixture_path),'license':fixture['license']},
        'browser_report':{'path':str(browser_path.relative_to(ROOT)),'sha256':sha(browser_path),'stats':browser['stats']},
        'source_sha256':{str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__),ROOT/'tests/verification/media_envelopes/sample.py',ROOT/'apps/web/tests/browser/backend-media-envelopes.spec.ts']},
    }
    OUT.mkdir(parents=True,exist_ok=True);(OUT/'summary.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({'passed':3,'durations':{n:v['duration_seconds'] for n,v in decoded.items()},'financial':financial,'device_peak_used_mib':record['telemetry']['device_peak_used_mib']}))

if __name__=='__main__':main()
