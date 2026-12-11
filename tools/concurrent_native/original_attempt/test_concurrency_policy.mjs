import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {MAIN_APPROVAL,mainOrigins,mainPlan,deviceConfig,activityGate,activeVideoPeer,dispatchBudget,ownedPrivateJSON,readActivitySnapshot,mainPreflight} from './concurrency_policy.mjs';
const HERE=path.dirname(fileURLToPath(import.meta.url));
const ENV={TULSHE_NATIVE_WEB_LOAD:'1',TULSHE_CONCURRENT_MAIN_WEB_LOAD:MAIN_APPROVAL,TULSHE_CONCURRENT_PROJECT_ROOT:'/source-only'};
const VALUES={web:'http://localhost:5173','api-origin':'http://localhost:8000','asset-origin':'http://127.0.0.1:8000','main-approval':MAIN_APPROVAL};
const CFG={schema_version:'tulshe-concurrent-device-config-v1',owner:'a'.repeat(32),clock_id:'00000000-0000-0000-0000-000000000000',expected_devices:{0:'GPU-00000000-0000-0000-0000-000000000000',4:'GPU-00000000-0000-0000-0000-000000000004'},maximum_seconds:1800,interval_seconds:.25,gate_ttl_seconds:2};
const clone=x=>JSON.parse(JSON.stringify(x));
const snapshot=()=>({schema_version:'tulshe-concurrent-nvml-gate-v1',status:'observing',owner:CFG.owner,clock_id:CFG.clock_id,round:1,observed_monotonic:100,devices:[{physical_device:0,uuid:CFG.expected_devices[0],clock_id:CFG.clock_id,monotonic:99.9,gpu_utilization_percent:0,utilization_code:0},{physical_device:4,uuid:CFG.expected_devices[4],clock_id:CFG.clock_id,monotonic:100,gpu_utilization_percent:10,utilization_code:0}]});
test('main requires both native and exact root main opt-ins',()=>{
 assert.deepEqual(mainOrigins(VALUES,ENV),{web:VALUES.web,api:VALUES['api-origin'],asset:VALUES['asset-origin']});
 for(const env of [{},{...ENV,TULSHE_NATIVE_WEB_LOAD:'0'},{...ENV,TULSHE_CONCURRENT_MAIN_WEB_LOAD:'1'},{...ENV,TULSHE_CONCURRENT_PROJECT_ROOT:'relative'}])assert.throws(()=>mainOrigins(VALUES,env));
 assert.throws(()=>mainOrigins({...VALUES,'main-approval':'generic'},ENV));
});
test('only exact main localhost origins and scoped signed-asset alias',()=>{
 for(const change of [{web:'http://127.0.0.1:5173'},{web:'http://localhost:5175'},{'api-origin':'http://localhost:8001'},{'asset-origin':'http://localhost:8000'},{web:'http://x:y@localhost:5173'},{web:'http://localhost:5173/?x=1'}])assert.throws(()=>mainOrigins({...VALUES,...change},ENV));
});
test('plan is four Alice jobs, native720 preset and512-token text only',()=>{
 const p=JSON.parse(fs.readFileSync(path.join(HERE,'plan.json')));assert.equal(mainPlan(p),p);
 for(const change of [v=>v.max_total_credits=501,v=>v.waves.push(v.waves[0]),v=>v.waves[0][0].user='bob',v=>v.waves[0][1].parameters.max_output_tokens=513,v=>v.waves[0][0].parameters.num_inference_steps=11]){const q=clone(p);change(q);assert.throws(()=>mainPlan(q));}
});
test('sole quote and job claims remain consumed and never replay',()=>{
 const b=dispatchBudget(['v1','t1','v2','t2']);for(const[id,n]of [['v1',225],['t1',20],['v2',225],['t2',20]]){b.claimQuote(id);b.acceptQuote(id,'q-'+id,n);b.claimJob(id,'q-'+id);assert.throws(()=>b.claimQuote(id));assert.throws(()=>b.claimJob(id,'q-'+id));}
 assert.equal(b.jobs,4);assert.equal(b.credits,490);assert.throws(()=>b.claimQuote('extra'));
});
test('unknown quote result cannot authorize a job or automatic second quote',()=>{
 const b=dispatchBudget(['v1','t1','v2','t2']);b.claimQuote('v1');assert.throws(()=>b.claimJob('v1','unacknowledged'));assert.throws(()=>b.claimQuote('v1'));assert.equal(b.jobs,0);
});
test('500 credit maximum refuses excess even before any further job',()=>{
 const b=dispatchBudget(['v1','t1','v2','t2']);b.claimQuote('v1');b.acceptQuote('v1','q1',225);b.claimQuote('v2');b.acceptQuote('v2','q2',225);b.claimQuote('t1');b.acceptQuote('t1','q3',20);b.claimQuote('t2');assert.throws(()=>b.acceptQuote('t2','q4',40));assert.equal(b.credits,470);assert.equal(b.jobs,0);
});
test('fresh exact GPU4 positive activity releases only sampled gate',()=>{
 const result=activityGate(snapshot(),CFG,{now:100.5,after:99});assert.equal(result.video_utilization_percent,10);assert.equal(result.exact_simultaneous_kernel_proof,false);
});
const peer=()=>({admission:'accepted',canonical:{state:'processing'},finished_at:null,outcome:'not_started'});
test('fresh accepted processing video is the only admissible peer',()=>assert.equal(activeVideoPeer(peer(),100,100.5),true));
test('completed video refuses even if sampled activity is still positive',()=>{const p=peer();p.canonical.state='completed';p.outcome='completed';assert.throws(()=>activeVideoPeer(p,100,100.5));});
test('failed or otherwise terminal video cannot release text',()=>{for(const outcome of['failed','partial','cancelled','rejected','unknown','timeout']){const p=peer();p.outcome=outcome;assert.throws(()=>activeVideoPeer(p,100,100.5));}const p=peer();p.finished_at=100.2;assert.throws(()=>activeVideoPeer(p,100,100.5));});
test('unacknowledged or queued video cannot release text',()=>{const p=peer();p.admission='unknown';assert.throws(()=>activeVideoPeer(p,100,100.5));const q=peer();q.canonical.state='queued';assert.throws(()=>activeVideoPeer(q,100,100.5));});
test('stale missing or future canonical observation refuses',()=>{for(const time of[97,null,101])assert.throws(()=>activeVideoPeer(peer(),time,100.5));});
test('a simulated journal fsync delay invalidates earlier peer and activity checks',()=>{
 const beforeJournal=100.5,afterJournal=103;assert.equal(activeVideoPeer(peer(),100,beforeJournal),true);assert.equal(activityGate(snapshot(),CFG,{now:beforeJournal,after:99}).round,1);
 assert.throws(()=>activeVideoPeer(peer(),100,afterJournal));assert.throws(()=>activityGate(snapshot(),CFG,{now:afterJournal,after:99}));
 const fresh=snapshot();fresh.observed_monotonic=103;fresh.devices[0].monotonic=102.9;fresh.devices[1].monotonic=103;assert.equal(activeVideoPeer(peer(),103,103.1),true);assert.equal(activityGate(fresh,CFG,{now:103.1,after:99}).round,1);
});
test('sole text POST rechecks peer and snapshot after fsynced journal before dispatch',()=>{
 const s=fs.readFileSync(path.join(HERE,'performance_web_main.mjs'),'utf8');const begin=s.indexOf("if(url.pathname==='/v1/jobs'){");const end=s.indexOf("need(Buffer.byteLength(text)<=MAX_JSON,'ADMISSION_SIZE')",begin);assert.ok(begin>=0&&end>begin);const job=s.slice(begin,end),journal=job.indexOf('timing.before_send_journal=journal.append'),peerCheck=job.indexOf('activeVideoPeer(peer,'),snapshotCheck=job.indexOf('activityGate(readActivitySnapshot(opt.gate)'),submitted=job.indexOf('item.submitted_at=now()'),fetch=job.indexOf('()=>route.fetch(');assert.ok(journal>=0&&journal<peerCheck&&peerCheck<snapshotCheck&&snapshotCheck<submitted&&submitted<fetch);assert.equal((job.match(/budget.claimJob/g)??[]).length,1);assert.ok(job.includes('CAMPAIGN_DISPATCH_DEADLINE_AFTER_JOURNAL'));
});
test('stale future pre-job closed wrong-device and inactive gates refuse',()=>{
 const variants=[s=>s.observed_monotonic=97,s=>s.observed_monotonic=101,s=>s.status='closed',s=>s.owner='b'.repeat(32),s=>s.clock_id='11111111-1111-1111-1111-111111111111',s=>s.devices[1].uuid=CFG.expected_devices[0],s=>s.devices[1].gpu_utilization_percent=0,s=>s.devices[1].utilization_code=3,s=>s.devices.pop()];
 for(const change of variants){const s=snapshot();change(s);assert.throws(()=>activityGate(s,CFG,{now:100.5,after:99}));}
 assert.throws(()=>activityGate(snapshot(),CFG,{now:100.5,after:100.1}));assert.throws(()=>activityGate(snapshot(),CFG,{now:103,after:99}));
});
test('device config is exact two UUIDs with fixed finite cadence andTTL',()=>{
 assert.equal(deviceConfig(CFG),CFG);for(const change of[c=>c.maximum_seconds=1801,c=>c.interval_seconds=.5,c=>c.gate_ttl_seconds=3,c=>c.expected_devices[4]=c.expected_devices[0],c=>c.extra=true]){const cfg=clone(CFG);change(cfg);assert.throws(()=>deviceConfig(cfg));}
});
test('private snapshot source rejects public mode or symlink',()=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'concurrent-source-test-'));
 try{const p=path.join(root,'gate.json');fs.writeFileSync(p,'{}',{mode:0o600});assert.deepEqual(ownedPrivateJSON(p).value,{});const link=path.join(root,'link');fs.symlinkSync(p,link);assert.throws(()=>ownedPrivateJSON(link));fs.chmodSync(p,0o644);assert.throws(()=>ownedPrivateJSON(p));}finally{fs.rmSync(root,{recursive:true});}
});
test('only atomic gate replacement races get at most three read-only re-reads',()=>{
 let calls=0;const race=()=>{const e=new Error('replacement');e.name='SNAPSHOT_CHANGED';return e;};assert.deepEqual(readActivitySnapshot('unused',()=>{calls++;if(calls<3)throw race();return{value:{fresh:true}};}),{fresh:true});assert.equal(calls,3);
 calls=0;assert.throws(()=>readActivitySnapshot('unused',()=>{calls++;throw race();}));assert.equal(calls,3);calls=0;assert.throws(()=>readActivitySnapshot('unused',()=>{calls++;throw new Error('other');}));assert.equal(calls,1);
});
test('main preflight requires fresh idle655 baseline without held credits',()=>{
 const v={schema_version:'tulshe-final-main-readonly-v1',passed:true,read_only_database:true,native_model_or_generation_calls:0,wallet:{available:655,held:0},checks:Object.fromEntries(Array.from({length:14},(_,i)=>['check'+i,0])),http_readiness:{5173:200,8000:200,8001:200},observed_at:new Date(100000).toISOString()};assert.equal(mainPreflight(v,100001),v);
 for(const change of [x=>x.wallet.held=1,x=>x.wallet.available=654,x=>x.checks.check0=1,x=>x.http_readiness[8000]=503]){const q=clone(v);change(q);assert.throws(()=>mainPreflight(q,100001));}assert.throws(()=>mainPreflight(v,230001));
});
test('new variant preserves original once-only browser dispatch/timing controls',()=>{
 const s=fs.readFileSync(path.join(HERE,'performance_web_main.mjs'),'utf8');assert.ok(s.includes('maxRedirects:0,maxRetries:0'));assert.ok(s.includes('budget.claimJob(d.id,body.quote_id);item.job_posts++'));assert.ok(s.includes('r.job_activity_gate=activityGate'));assert.ok(s.includes("if(d.group==='text')await waitForVideoActivity(d)"));assert.equal((s.match(/activeVideoPeer\(peer,/g)??[]).length,2);assert.ok(s.includes('createDispatchJournal'));assert.ok(s.includes('await Promise.allSettled'));assert.ok(s.includes('signedAssetURL'));
});

test('required SHA256 CLI flags pass the same option-name regex',()=>{const source=fs.readFileSync(path.join(HERE,'performance_web_main.mjs'),'utf8');assert.ok(source.includes('need(/^--[a-z][a-z0-9-]*$/.test(process.argv[i])'));const flag=/^--[a-z][a-z0-9-]*$/;for(const value of['--device-config-sha256','--main-preflight-sha256'])assert.ok(flag.test(value));for(const value of['--','--2bad','--bad/name'])assert.equal(flag.test(value),false);});
