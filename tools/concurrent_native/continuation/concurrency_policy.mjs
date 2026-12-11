// Pure engineering scope and dispatch guards. No network, database or GPU calls.
import fs from 'node:fs';
import path from 'node:path';
export const MAIN_APPROVAL='MAIN_ALICE_ONE_PAIR_MAX245_AFTER_ORIGINAL';
export const need=(value,code)=>{if(!value){const error=new Error(code);error.name=code;throw error;}};
const same=(a,b)=>JSON.stringify(a,Object.keys(a??{}).sort())===JSON.stringify(b,Object.keys(b??{}).sort());
const finite=x=>typeof x==='number'&&Number.isFinite(x)&&x>=0;
const uuid=x=>typeof x==='string'&&/^GPU-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(x);
export function mainOrigins(values,env){
 need(env.TULSHE_NATIVE_WEB_LOAD==='1'&&env.TULSHE_CONCURRENT_MAIN_WEB_LOAD===MAIN_APPROVAL&&values['main-approval']===MAIN_APPROVAL,'ROOT_MAIN_OPT_IN_REQUIRED');
 const exact={web:'http://localhost:5173','api-origin':'http://localhost:8000','asset-origin':'http://127.0.0.1:8000'};
 for(const[key,wanted]of Object.entries(exact)){const u=new URL(values[key]);need(u.origin===wanted&&!u.username&&!u.password&&u.pathname==='/'&&!u.search&&!u.hash,'EXACT_MAIN_ORIGINS_REQUIRED');}
 need(typeof env.TULSHE_CONCURRENT_PROJECT_ROOT==='string'&&path.isAbsolute(env.TULSHE_CONCURRENT_PROJECT_ROOT),'EXPLICIT_PROJECT_ROOT_REQUIRED');
 return {web:exact.web,api:exact['api-origin'],asset:exact['asset-origin']};
}
export function mainPlan(plan){
 need(plan?.schema_version==='1.0.0'&&plan.root_main_scope===MAIN_APPROVAL&&plan.max_total_credits===245&&plan.campaign_deadline_seconds===1800&&plan.video_gate_max_wait_seconds===600,'FINITE_MAIN_PLAN_REQUIRED');
 need(plan.baseline_available_credits===430&&plan.baseline_held_credits===0&&plan.waves?.length===1,'EXACT_BASELINE_AND_TWO_WAVES');
 const ids=new Set();
 for(const wave of plan.waves){
  need(Array.isArray(wave)&&wave.length===2,'EXACT_PAIR_REQUIRED');
  need(wave.filter(d=>d.capability==='video-kandinsky-native720').length===1&&wave.filter(d=>d.capability==='text-qwen35-9b').length===1,'ONLY_TEXT0_VIDEO4');
  for(const d of wave){need(d.user==='alice'&&!ids.has(d.id),'ONLY_ALICE_AND_DISTINCT_CASES');ids.add(d.id);
   need(typeof d.prompt==='string'&&d.prompt.trim()&&Buffer.byteLength(d.prompt)<=32768,'ORIGINAL_BOUNDED_PROMPT');
   need(Number.isSafeInteger(d.timeout_seconds)&&d.timeout_seconds>=1&&d.timeout_seconds<=900,'FINITE_CASE_TIMEOUT');
   if(d.capability==='video-kandinsky-native720')need(d.group==='video'&&same(d.parameters,{width:1280,height:720,duration_seconds:5,num_inference_steps:10,seed:42}),'EXACT_APPROVED_NATIVE720_PARAMETERS');
   else need(d.group==='text'&&same(d.parameters,{max_output_tokens:512}),'EXACT_TEXT512_CAP');
  }
 }
 need(ids.size===2,'TWO_CASES_MAXIMUM');return plan;
}
export function deviceConfig(value){
 need(value&&Object.keys(value).sort().join(',')==='clock_id,expected_devices,gate_ttl_seconds,interval_seconds,maximum_seconds,owner,schema_version','CLOSED_DEVICE_CONFIG');
 need(value.schema_version==='tulshe-concurrent-device-config-v1'&&/^[a-f0-9]{32}$/.test(value.owner)&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(value.clock_id),'DEVICE_OWNER_AND_CLOCK');
 need(value.expected_devices&&Object.keys(value.expected_devices).sort().join(',')==='0,4'&&uuid(value.expected_devices['0'])&&uuid(value.expected_devices['4'])&&value.expected_devices['0']!==value.expected_devices['4'],'EXACT_PHYSICAL_0_AND_4');
 need(value.maximum_seconds===1800&&value.interval_seconds===0.25&&value.gate_ttl_seconds===2,'EXACT_SAMPLER_BOUNDS');return value;
}
export function activityGate(snapshot,cfg,{now,after}){
 deviceConfig(cfg);need(snapshot?.schema_version==='tulshe-concurrent-nvml-gate-v1'&&snapshot.owner===cfg.owner&&snapshot.clock_id===cfg.clock_id&&snapshot.status==='observing','GATE_IDENTITY');
 need(Number.isSafeInteger(snapshot.round)&&snapshot.round>=1&&finite(now)&&finite(after)&&finite(snapshot.observed_monotonic)&&after<=snapshot.observed_monotonic&&snapshot.observed_monotonic<=now&&now-snapshot.observed_monotonic<=2,'GATE_STALE_OR_PREJOB');
 need(Array.isArray(snapshot.devices)&&snapshot.devices.length===2&&snapshot.devices.map(x=>x.physical_device).sort().join(',')==='0,4','GATE_DEVICE_SET');
 for(const row of snapshot.devices){need(row.uuid===cfg.expected_devices[String(row.physical_device)]&&row.clock_id===cfg.clock_id&&finite(row.monotonic)&&after<=row.monotonic&&row.monotonic<=snapshot.observed_monotonic&&now-row.monotonic<=2,'GATE_WRONG_DEVICE_OR_STALE');}
 const video=snapshot.devices.find(x=>x.physical_device===4);need(video.utilization_code===0&&finite(video.gpu_utilization_percent)&&video.gpu_utilization_percent>0&&video.gpu_utilization_percent<=100,'GPU4_NOT_RECENTLY_ACTIVE');
 return {owner:cfg.owner,round:snapshot.round,observed_monotonic:snapshot.observed_monotonic,video_sample_monotonic:video.monotonic,video_utilization_percent:video.gpu_utilization_percent,gate_age_seconds:now-video.monotonic,scope:'Recent NVML sampled device activity only; no per-request attribution or simultaneous-kernel inference.',exact_simultaneous_kernel_proof:false};
}
export function activeVideoPeer(peer,canonicalObservedAt,now){
 need(peer&&peer.admission==='accepted'&&peer.canonical?.state==='processing'&&peer.finished_at===null&&!['completed','partial','failed','cancelled','rejected','unknown','timeout'].includes(peer.outcome),'VIDEO_PEER_NOT_PROCESSING');
 need(finite(canonicalObservedAt)&&finite(now)&&canonicalObservedAt<=now&&now-canonicalObservedAt<=2,'VIDEO_CANONICAL_OBSERVATION_STALE');
 return true;
}
export function strictActivityIdentity(snapshot,cfg,now){
 deviceConfig(cfg);need(snapshot?.schema_version==='tulshe-concurrent-nvml-gate-v1'&&snapshot.owner===cfg.owner&&snapshot.clock_id===cfg.clock_id&&snapshot.status==='observing'&&Number.isSafeInteger(snapshot.round)&&snapshot.round>=1,'GATE_IDENTITY_OR_SCHEMA');
 need(finite(now)&&finite(snapshot.observed_monotonic),'GATE_MALFORMED_CLOCK');need(snapshot.observed_monotonic<=now,'GATE_FUTURE_SAMPLE');need(Array.isArray(snapshot.devices)&&snapshot.devices.length===2&&snapshot.devices.every(r=>Number.isInteger(r.physical_device))&&snapshot.devices.map(r=>r.physical_device).sort().join(',')==='0,4','GATE_DEVICE_SET');
 for(const row of snapshot.devices){need(row.uuid===cfg.expected_devices[String(row.physical_device)]&&row.clock_id===cfg.clock_id,'GATE_WRONG_DEVICE');need(finite(row.monotonic)&&row.monotonic<=snapshot.observed_monotonic,'GATE_MALFORMED_CLOCK');need(row.monotonic<=now,'GATE_FUTURE_SAMPLE');}
 const video=snapshot.devices.find(r=>r.physical_device===4);need(video.utilization_code===0&&finite(video.gpu_utilization_percent)&&video.gpu_utilization_percent<=100,'GATE_UTILIZATION_UNAVAILABLE_OR_MALFORMED');return snapshot;
}
export const retryableGateError=error=>['GATE_STALE_OR_PREJOB','GATE_WRONG_DEVICE_OR_STALE','VIDEO_CANONICAL_OBSERVATION_STALE','GPU4_NOT_RECENTLY_ACTIVE'].includes(error?.name);
export async function waitPostJournalGate({refreshPeer,readSnapshot,cfg,after,clock,sleep,maximumSeconds=10,onAttempt=()=>{}}){
 need(finite(maximumSeconds)&&maximumSeconds>0&&maximumSeconds<=10,'POST_JOURNAL_GATE_WAIT_BOUND');const started=clock(),deadline=started+maximumSeconds;let attempts=0,lastRetry=null;
 while(clock()<deadline){
  attempts++;onAttempt({attempts,last_retry_code:lastRetry,started_at:started});
  try{
   const observed=await refreshPeer(Math.max(1,Math.min(2000,Math.floor((deadline-clock())*1000))));need(clock()<deadline,'POST_JOURNAL_GATE_WAIT_EXPIRED');activeVideoPeer(observed.peer,observed.canonicalObservedAt,clock());const snapshot=strictActivityIdentity(readSnapshot(),cfg,clock());const gate=activityGate(snapshot,cfg,{now:clock(),after});return{gate,started_at:started,finished_at:clock(),attempts,last_retry_code:lastRetry};
  }catch(error){if(!retryableGateError(error))throw error;lastRetry=error.name;}
  const remaining=deadline-clock();if(remaining>0)await sleep(Math.min(250,remaining*1000));
 }
 const error=new Error('POST_JOURNAL_GATE_WAIT_EXPIRED');error.name='POST_JOURNAL_GATE_WAIT_EXPIRED';throw error;
}
export function dispatchBudget(caseIDs){
 need(caseIDs.length===2&&new Set(caseIDs).size===2,'EXACT_TWO_DISPATCH_CASES');const rows=new Map(caseIDs.map(id=>[id,{quoteClaimed:false,quoteID:null,jobClaimed:false}]));let credits=0,jobs=0;
 const row=id=>{need(rows.has(id),'UNPLANNED_CASE');return rows.get(id);};
 return {
  claimQuote(id){const r=row(id);need(!r.quoteClaimed&&!r.jobClaimed,'QUOTE_REPLAY_REFUSED');r.quoteClaimed=true;},
  acceptQuote(id,quoteID,maxCredits){const r=row(id);need(r.quoteClaimed&&!r.quoteID&&!r.jobClaimed&&typeof quoteID==='string'&&Number.isSafeInteger(maxCredits)&&maxCredits>=0&&credits+maxCredits<=245,'QUOTE_PIN_OR_245_CREDIT_CAP');r.quoteID=quoteID;credits+=maxCredits;},
  claimJob(id,quoteID){const r=row(id);need(r.quoteClaimed&&r.quoteID===quoteID&&!r.jobClaimed&&jobs<2,'JOB_REPLAY_OR_SCOPE_REFUSED');r.jobClaimed=true;jobs++;},
  get credits(){return credits;},get jobs(){return jobs;},
 };
}
export function ownedPrivateJSON(filename,maximum=4*1024**2){
 const p=path.resolve(filename),before=fs.lstatSync(p);need(fs.realpathSync(p)===p&&before.isFile()&&!before.isSymbolicLink()&&before.nlink===1&&before.uid===process.getuid()&&!(before.mode&0o077)&&before.size>0&&before.size<=maximum,'PRIVATE_SNAPSHOT_REQUIRED');
 const fd=fs.openSync(p,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW);
 try{const opened=fs.fstatSync(fd),raw=fs.readFileSync(fd),after=fs.fstatSync(fd),linked=fs.lstatSync(p);for(const key of['dev','ino','size','mtimeMs','ctimeMs'])need(before[key]===opened[key]&&before[key]===after[key]&&before[key]===linked[key],'SNAPSHOT_CHANGED');return {raw,value:JSON.parse(raw.toString('utf8'))};}finally{fs.closeSync(fd);}
}
export function readActivitySnapshot(filename,reader=ownedPrivateJSON){
 // The owned sampler atomically replaces gate.json. Re-read only an observed
 // replacement race before any POST; never retry a dispatch or another error.
 let last;
 for(let attempt=0;attempt<3;attempt++){
  try{return reader(filename).value;}catch(error){last=error;if(error?.name!=='SNAPSHOT_CHANGED')throw error;}
 }
 throw last;
}
export function mainPreflight(value,wallNow=Date.now()){
 need(value?.schema_version==='tulshe-final-main-readonly-v1'&&value.passed===true&&value.read_only_database===true&&value.native_model_or_generation_calls===0,'ROOT_MAIN_PREFLIGHT_REQUIRED');
 need(value.wallet?.available===430&&value.wallet?.held===0&&Object.values(value.checks??{}).length>=14&&Object.values(value.checks).every(v=>v===0),'MAIN_LEDGER_NOT_IDLE_OR_BALANCE_CHANGED');
 need(value.http_readiness?.['8000']===200&&value.http_readiness?.['8001']===200&&value.http_readiness?.['5173']===200,'MAIN_NOT_READY');
 const instant=Date.parse(value.observed_at);need(Number.isFinite(instant)&&wallNow-instant>=0&&wallNow-instant<=120000,'MAIN_PREFLIGHT_STALE');return value;
}
