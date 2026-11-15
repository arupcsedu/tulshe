"""Executable discrete-event replay from exact measured smoke profiles.

This is planning, not a load qualification. Missing research/media envelopes,
small samples, human quality, multi-node scaling and overflow remain explicit.
"""
import argparse,hashlib,heapq,json,math,random
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PRICES={'text':20,'image':20,'research_brief':80,'deep_research':350,'song':50,'speech':60,'video':225}
MIXES={'baseline':{'text':.3,'image':.1,'research_brief':.1,'deep_research':.1,'song':.15,'speech':.1,'video':.15},'music-heavy':{'text':.15,'song':.6,'speech':.1,'video':.15},'video-heavy':{'text':.15,'song':.15,'speech':.1,'video':.6}}

def profiles(root=ROOT):
    files={'text':'services/workers/text-evidence/bridge-smoke.json','image':'services/workers/image/evidence/gpu-smoke.json','speech':'services/workers/media/native/evidence/gpu-smoke.json','song':'services/workers/media/native/evidence/music/gpu-smoke.json','video':'services/workers/media/native/evidence/video/gpu-smoke-resident-v1.json'}
    result={}
    for mode,relative in files.items():
        path=Path(root)/relative
        if not path.is_file():continue
        data=json.loads(path.read_text());records=data.get('records',[{'manifest':data.get('manifest',{}),'wall_seconds':data.get('wall_seconds')}]);selected=[];envelopes=[]
        for record in records:
            manifest=record.get('manifest',{})
            if mode=='image' and manifest.get('width')!=512:continue
            if mode=='speech' and manifest.get('duration_limit_seconds')!=15:continue
            seconds=record.get('completion_seconds',record.get('wall_seconds',manifest.get('completion_seconds')))
            if not isinstance(seconds,(float,int)) or seconds<=0:continue
            selected.append(float(seconds))
            envelopes.append({key:manifest[key] for key in ('width','height','duration_ms','duration_limit_seconds','release_id','runtime_image_digest') if key in manifest})
            if record.get('usage'):envelopes[-1]['observed_input_tokens']=record['usage'].get('input_tokens');envelopes[-1]['observed_output_tokens']=record['usage'].get('output_tokens')
        if selected:result[mode]={'samples_seconds':selected,'source':relative,'source_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'observed_envelopes':envelopes,'admitted':data.get('admitted'),'successful':data.get('successful'),'qualified':False}
    return result

def arrivals(paid_accounts,free_accounts,free_redemption,mix,*,peak=4):
    # PDF Growth paid tier proportions60/32/8; larger accounts are separate brief
    # stress inputs, per ADR0002. Credit-consumption mix is an explicit assumption.
    paid_credits=paid_accounts*(.60*4000+.32*9500+.08*22500)
    free_credits=free_accounts*100*free_redemption
    free_modes={key:value for key,value in mix.items() if key not in {'video','deep_research'}};normalizer=sum(free_modes.values())
    return {mode:peak*(paid_credits*share+free_credits*free_modes.get(mode,0)/normalizer)/(30*24*PRICES[mode]) for mode,share in mix.items()}

def replay(measured,*,paid_accounts,free_accounts,free_redemption,fleet_gpus,mix_name='baseline',horizon_seconds=3600,seed=31,drain=False,hourly_rate=None):
    if mix_name not in MIXES or not 1<=fleet_gpus<=512 or not 1<=horizon_seconds<=86400 or not 0<=free_redemption<=1:raise ValueError('Invalid bounded replay scenario')
    mix=MIXES[mix_name];rates=arrivals(paid_accounts,free_accounts,free_redemption,mix);covered={mode:rate for mode,rate in rates.items() if mode in measured};missing={mode:rate for mode,rate in rates.items() if mode not in measured}
    demand={mode:rate*sum(measured[mode]['samples_seconds'])/len(measured[mode]['samples_seconds']) for mode,rate in covered.items()};total=sum(demand.values()) or 1
    allocation={mode:1 for mode in covered}
    if fleet_gpus<len(allocation):raise ValueError('A covered lane requires at least one independently reserved worker')
    for _ in range(fleet_gpus-len(allocation)):
        mode=max(covered,key=lambda item:demand[item]/allocation[item]);allocation[mode]+=1
    randomizer=random.Random(seed);events=[]
    for mode,rate in rates.items():
        stamp=0
        while rate>0:
            stamp+=randomizer.expovariate(rate/3600)
            if stamp>horizon_seconds:break
            events.append((stamp,mode))
            if len(events)>200000:raise ValueError('Replay event count exceeds its local bound')
    events.sort();workers={mode:[(0,index) for index in range(count)] for mode,count in allocation.items()};waits=[];durations=[];service_seconds=0;blocked=0;drained=0;by_mode={}
    drain_mode=max(demand,key=demand.get) if demand else None
    for arrival,mode in events:
        if mode not in workers:blocked+=1;continue
        pool=workers[mode]
        while pool:
            available,index=heapq.heappop(pool);start=max(available,arrival)
            if drain and mode==drain_mode and index==0 and start>=horizon_seconds/2:drained+=1;continue
            break
        else:blocked+=1;continue
        service=randomizer.choice(measured[mode]['samples_seconds']);finish=start+service;heapq.heappush(pool,(finish,index));waits.append(start-arrival);durations.append(finish-arrival);service_seconds+=service;by_mode[mode]=by_mode.get(mode,0)+1
    def percentile(values,p):return sorted(values)[max(0,math.ceil(len(values)*p)-1)] if values else None
    limitations=['Discrete-event planning only; no80/152-GPU fleet was allocated.','Observed smoke outputs are the exact listed small presets; no scaling to8k/2k text,60/120second music or720p/1080p video is implied.','Tiny successful samples do not establish production yield, quality or tail confidence.','Contracted overflow, multi-node transport, safety throughput, CPU/storage/search bottlenecks and residency remain unqualified.']
    if missing:limitations.append('No measured compatible profile exists for: '+', '.join(sorted(missing)))
    return {'scenario':{'paid_accounts':paid_accounts,'free_accounts':free_accounts,'paid_redemption':1,'free_redemption':free_redemption,'fleet_gpus':fleet_gpus,'mix':mix_name,'peak_factor':4,'horizon_seconds':horizon_seconds,'seed':seed,'one_worker_drained':drain},'credit_mix_assumption':mix,'arrivals_per_hour':rates,'worker_allocation':allocation,'offered_events':len(events),'profile_covered_events':len(durations),'blocked_unmeasured_or_drained':blocked,'worker_drains':drained,'completed_by_mode':by_mode,'modeled_queue_seconds':{'p50':percentile(waits,.5),'p95':percentile(waits,.95),'maximum':max(waits) if waits else None},'modeled_end_to_end_seconds':{'p50':percentile(durations,.5),'p95':percentile(durations,.95),'maximum':max(durations) if durations else None},'modeled_service_gpu_seconds':service_seconds,'modeled_gpu_cost_usd':service_seconds*hourly_rate/3600 if hourly_rate is not None else None,'measurement_sources':measured,'fleet_qualified':False,'limitations':limitations}

def campaign(output,root=ROOT):
    measured=profiles(root);runs=[]
    for paid,free,fleet in [(100,1500,4),(20000,200000,80),(20000,200000,152)]:
        for mix,redemption,drain in [('baseline',.35,False),('baseline',1,False),('music-heavy',.35,False),('video-heavy',.35,False),('baseline',.35,True)]:
            # Pilot cannot concurrently reserve five measured lanes on fourGPUs;
            # replay only the baseline four native text/image/speech/song cells.
            selected={key:value for key,value in measured.items() if fleet>=5 or key!='video'}
            runs.append(replay(selected,paid_accounts=paid,free_accounts=free,free_redemption=redemption,fleet_gpus=fleet,mix_name=mix,drain=drain))
    result={'profile':'measured-smoke-driven-discrete-event-planning','source_discrepancy':'docs/dev/decisions/0002-design-source-divergences.md','runs':runs,'actual_fleet_load_test':False}
    path=Path(output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,indent=2)+'\n');return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='infra/evidence/p5/fleet-replay.json');args=parser.parse_args();result=campaign(args.output);print(json.dumps({'runs':len(result['runs']),'path':args.output,'fleet_qualified':False}))
