/** Pure CPU/file controls. No HTTP server, sessions, application DB or browser. */
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {EventEmitter} from 'node:events';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {parseArguments,webOrigin,readSession,createOutput,writeOnce,requestPolicy,
  phaseSummary,phaseCells,cameraDiagnostics,diagnosticText,V4_REPORTS,cleanupBrowser,relayReadOnlyRoute} from './verify_model_lab_dashboard.mjs';

const ORIGIN='http://127.0.0.1:5173';
const argumentsFor = () => ['--session-profile','/private/session.json','--workspace','workspace_alpha',
  '--experiment','lab_existing','--web-url',ORIGIN,'--output','/private/new-result'];
const code = expected => error => error.code===expected;
const fixture = action => {
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'tulshe-readonly-dashboard-'));fs.chmodSync(folder,0o700);
  try{return action(folder);}finally{fs.rmSync(folder,{recursive:true,force:true});}
};
const profile = () => ({token:'explicit-synthetic-session-token',csrf_token:'explicit-synthetic-csrf-token',
  user:{id:'synthetic_user'},workspaces:[{id:'workspace_alpha'}]});
const saveProfile = (folder,value=profile()) => {
  const filename=path.join(folder,'session.json');fs.writeFileSync(filename,JSON.stringify(value),{mode:0o600});return filename;
};

test('CLI requires explicit existing scope and finite bounded limits',()=>{
  const value=parseArguments(argumentsFor());assert.equal(value.origin,ORIGIN);assert.equal(value.timeoutSeconds,90);
  assert.equal(value.maxFeedPages,8);assert.equal(value.screenshot,false);
  assert.throws(()=>parseArguments([]),code('REQUIRED_ARGUMENT'));
  assert.throws(()=>parseArguments([...argumentsFor(),'--workspace','other']),code('DUPLICATE_OPTION'));
  assert.throws(()=>parseArguments([...argumentsFor(),'--token','not-supported']),code('INVALID_ARGUMENT'));
  for(const limit of ['0','14','181','NaN','Infinity','1e3','-1'])
    assert.throws(()=>parseArguments([...argumentsFor(),'--timeout-seconds',limit]),code('INVALID_FINITE_LIMIT'));
});
for(const address of ['http://example.com','http://127.0.0.1.evil/','file:///tmp/','http://user:secret@127.0.0.1:5173/',
  ORIGIN+'/path',ORIGIN+'/?token=hidden',ORIGIN+'/#/model-lab']) {
  test('reject non-root or non-loopback URL '+address.split('?')[0],()=>assert.throws(()=>webOrigin(address),code('INVALID_LOOPBACK_URL')));
}
test('root loopback origins are accepted without adding an external API origin',()=>{
  assert.equal(webOrigin(ORIGIN),ORIGIN);assert.equal(webOrigin('http://[::1]:5173/'),'http://[::1]:5173');
  assert.equal(webOrigin('https://localhost:5173/'),'https://localhost:5173');
});

for(const method of ['POST','PUT','PATCH','DELETE','OPTIONS','CONNECT']) {
  test('request boundary blocks '+method+' before network',()=>{
    assert.deepEqual(requestPolicy(ORIGIN,method,ORIGIN+'/v1/jobs'),{allow:false,fatal:true,reason:'WRITE_ATTEMPT'});
  });
}
test('same-origin GET/HEAD only and foreign/unsupported channels rejected',()=>{
  assert.equal(requestPolicy(ORIGIN,'GET',ORIGIN+'/v1/model-lab/experiments/lab_existing').allow,true);
  assert.equal(requestPolicy(ORIGIN,'HEAD',ORIGIN+'/src/App.tsx').allow,true);
  for(const address of ['https://example.com/','http://localhost:5173/','http://127.0.0.1:8000/','data:text/plain,hidden'])
    assert.deepEqual(requestPolicy(ORIGIN,'GET',address),{allow:false,fatal:true,reason:'FOREIGN_ORIGIN'});
});
for(const route of ['/v1/assets/private/download-content','/v1/model-lab/experiments/lab_existing/artifacts',
  '/v1/model-lab/campaign/one/review-packet','/v1/a/%64ownload-content','/v1/a/preview']) {
  test('protected bytes disabled before network '+route,()=>assert.deepEqual(requestPolicy(ORIGIN,'GET',ORIGIN+route),
    {allow:false,fatal:false,reason:'PROTECTED_MEDIA_DISABLED'}));
}
test('media resource requests are disabled independently of their extension',()=>{
  assert.equal(requestPolicy(ORIGIN,'GET',ORIGIN+'/opaque','media').reason,'PROTECTED_MEDIA_DISABLED');
});
const routed = status => {
  const calls=[],response={status:()=>status},violations=[];
  const network={allowed_get_head:0,write_attempts:0,foreign_origin_attempts:0,protected_media_requests_cancelled:0,redirects_blocked:0};
  const route={request:()=>({method:()=> 'GET',url:()=>ORIGIN+'/src/App.tsx',resourceType:()=> 'script'}),
    fetch:async options=>{calls.push(['fetch',options]);return response;},
    fulfill:async options=>calls.push(['fulfill',options]),abort:async reason=>calls.push(['abort',reason]),
    continue:()=>assert.fail('Redirect-unsafe route.continue must never be used')};
  return {route,calls,response,violations,network};
};
for(const status of [301,302,303,307,308])test('redirect '+status+' is blocked before any second hop',async()=>{
  const value=routed(status);await relayReadOnlyRoute(value.route,ORIGIN,value.network,value.violations,()=>1000);
  assert.deepEqual(value.calls,[['fetch',{maxRedirects:0,maxRetries:0,timeout:1000}],['abort','blockedbyclient']]);
  assert.deepEqual(value.violations,['REDIRECT_ATTEMPT']);assert.equal(value.network.redirects_blocked,1);
});
test('allowed transport relays only the genuine original response without replacement',async()=>{
  const value=routed(200);await relayReadOnlyRoute(value.route,ORIGIN,value.network,value.violations,()=>1000);
  assert.equal(value.calls[1][0],'fulfill');assert.deepEqual(Object.keys(value.calls[1][1]),['response']);
  assert.equal(value.calls[1][1].response,value.response);assert.deepEqual(value.violations,[]);
});
test('forbidden write/foreign/media requests never invoke HTTP transport',async()=>{
  for(const [method,address,type]of [['POST',ORIGIN+'/v1/jobs','fetch'],['GET','https://example.com/','document'],['GET',ORIGIN+'/v1/assets/private','fetch']]){
    const value=routed(200);value.route.request=()=>({method:()=>method,url:()=>address,resourceType:()=>type});
    await relayReadOnlyRoute(value.route,ORIGIN,value.network,value.violations,()=>1000);
    assert.equal(value.calls.length,1);assert.equal(value.calls[0][0],'abort');
  }
});
test('network relay errors fail except allowed GET cancellation during owned cleanup',async()=>{
  for(const closing of [false,true]){
    const value=routed(200);value.route.fetch=async()=>{throw Error('synthetic cancellation');};
    await relayReadOnlyRoute(value.route,ORIGIN,value.network,value.violations,()=>1000,()=>closing);
    assert.deepEqual(value.violations,closing?[]:['NETWORK_RELAY_FAILED']);
  }
});

test('private owned regular single-link profile returns only necessary credentials in memory',()=>fixture(folder=>{
  const filename=saveProfile(folder),result=readSession(filename,'workspace_alpha');
  assert.deepEqual(result,{token:profile().token,userID:'synthetic_user'});assert.equal(result.csrf_token,undefined);
  assert.throws(()=>readSession(filename,'different_workspace'),code('SESSION_SCOPE_INVALID'));
  fs.chmodSync(filename,0o644);assert.throws(()=>readSession(filename,'workspace_alpha'),code('SESSION_PRIVATE_REGULAR_FILE_REQUIRED'));
}));
test('profile symlinks, ancestor symlinks and hardlinks fail before browser use',()=>fixture(folder=>{
  const filename=saveProfile(folder),link=path.join(folder,'linked.json');fs.symlinkSync(filename,link);
  assert.throws(()=>readSession(link,'workspace_alpha'),code('SYMLINK_PATH_REJECTED'));
  const ancestor=path.join(folder,'alias');fs.symlinkSync(folder,ancestor);
  assert.throws(()=>readSession(path.join(ancestor,'session.json'),'workspace_alpha'),code('SYMLINK_PATH_REJECTED'));
  fs.linkSync(filename,path.join(folder,'hardlink.json'));
  assert.throws(()=>readSession(filename,'workspace_alpha'),code('SESSION_PRIVATE_REGULAR_FILE_REQUIRED'));
}));
test('oversized, directory, malformed and missing-user profiles are rejected',()=>fixture(folder=>{
  const filename=saveProfile(folder);fs.writeFileSync(filename,'x'.repeat(65537));
  assert.throws(()=>readSession(filename,'workspace_alpha'),code('SESSION_PRIVATE_REGULAR_FILE_REQUIRED'));
  assert.throws(()=>readSession(folder,'workspace_alpha'),code('SESSION_PRIVATE_REGULAR_FILE_REQUIRED'));
  fs.writeFileSync(filename,'not JSON');assert.throws(()=>readSession(filename,'workspace_alpha'),code('SESSION_JSON_INVALID'));
  const value=profile();delete value.user.id;fs.writeFileSync(filename,JSON.stringify(value));
  assert.throws(()=>readSession(filename,'workspace_alpha'),code('SESSION_SCOPE_INVALID'));
}));
test('new output directory and files are private, create-only and cannot overwrite evidence',()=>fixture(folder=>{
  const out=createOutput(path.join(folder,'result'));writeOnce(out,'verification.json',Buffer.from('{}'));
  assert.equal(fs.statSync(out).mode&0o777,0o700);assert.equal(fs.statSync(path.join(out,'verification.json')).mode&0o777,0o600);
  assert.throws(()=>createOutput(out),error=>error.code==='EEXIST');
  assert.throws(()=>writeOnce(out,'verification.json',Buffer.from('changed')),error=>error.code==='EEXIST');
  assert.equal(fs.readFileSync(path.join(out,'verification.json'),'utf8'),'{}');
  assert.throws(()=>writeOnce(out,'../session.json',Buffer.from('changed')),code('OUTPUT_NAME_INVALID'));
  fs.chmodSync(folder,0o755);assert.throws(()=>createOutput(path.join(folder,'other')),code('PRIVATE_OUTPUT_PARENT_REQUIRED'));
}));

const timingRow = () => ({phase:'agent',label:'Master agent',role:'master',variant:null,status:'measured',wall_seconds:1.234,
  scope:'one_canonical_model_agent_call_with_cleanup',budget_qualified:false});
const timing = () => ({schema_version:'tulshe-model-lab-phase-summary-v1',status:'recorded',records:[timingRow()],
  quality_qualified:false,gpu_busy_measured:false,operating_cost_measured:false});
test('all timing states match exact UI cells without inventing unavailable zeroes',()=>{
  assert.deepEqual(phaseCells(phaseSummary(timing()).records[0]),['Master agent','Recorded','1.23 s','one canonical model agent call with cleanup']);
  for(const state of ['pending','unavailable']) {
    const value=timing();value.records[0].status=state;value.records[0].wall_seconds=null;
    const row=phaseSummary(value).records[0];assert.equal(phaseCells(row)[2],'Not recorded');
  }
  const value=timing();value.records[0].wall_seconds=.001;assert.equal(phaseCells(phaseSummary(value).records[0])[2],'<0.01 s');
  value.status='unrecorded';value.records=[];assert.equal(phaseSummary(value).status,'unrecorded');
});
for(const mutate of [v=>v.quality_qualified=true,v=>v.gpu_busy_measured=true,v=>v.records[0].budget_qualified=true,
  v=>v.records[0].wall_seconds=0,v=>v.records[0].wall_seconds=Infinity,v=>v.records[0].wall_seconds=NaN,
  v=>v.records[0].wall_seconds=7201,v=>v.records[0].status='unknown',v=>v.records[0].role='arbitrary',
  v=>v.records[0].scope='gpu_seconds',v=>v.status='unrecorded',v=>v.records=Array.from({length:12},timingRow)]) {
  test('invalid timing or scope never becomes a displayed measurement '+String(mutate),()=>{
    const value=timing();mutate(value);assert.throws(()=>phaseSummary(value),error=>/^PHASE_/.test(error.code));
  });
}

const engineering = () => ({campaign_id:'campaign_existing',head_epoch:1,scientific_training_admitted:false,
  techniques_completed:false,quality_qualified:false,release_qualified:false,
  metric_diagnostics:V4_REPORTS.map((report,index)=>({report_sha256:report,content_sha256:String(index+1).repeat(64),
    method_id:'kubric-cycle-lk-sift-optical-diagnostic-v4',scope:'primary-camera-command',qualified:false,
    blockers:['independently_identified_background','fresh_generated_unknown_intrinsics_assessment']}))});
test('both immutable v4 IDs and negative flags are required, distinct from UI ID visibility',()=>{
  const rows=cameraDiagnostics(engineering(),'campaign_existing');assert.deepEqual(rows.map(v=>v.report_sha256),V4_REPORTS);
  assert.match(diagnosticText(rows[0]),/Qualification pending or failed independently identified background/);
  assert.throws(()=>cameraDiagnostics(engineering(),'other_campaign'),code('ENGINEERING_SUMMARY_INVALID'));
});
for(const mutate of [v=>v.metric_diagnostics.pop(),v=>v.metric_diagnostics[0].qualified=true,
  v=>v.quality_qualified=true,v=>v.metric_diagnostics[0].report_sha256='not-a-hash',
  v=>v.metric_diagnostics[0].method_id='different-method',v=>v.metric_diagnostics[0].blockers=[],
  v=>v.metric_diagnostics[1].report_sha256=v.metric_diagnostics[0].report_sha256]) {
  test('missing/relabeled/positive diagnostic fails closed '+String(mutate),()=>{
    const value=engineering();mutate(value);assert.throws(()=>cameraDiagnostics(value,'campaign_existing'));
  });
}
test('owned browser teardown continues past throwing close and confirms exact child exit',async()=>{
  const order=[];const child=new EventEmitter();child.exitCode=null;child.signalCode=null;
  child.kill=signal=>{order.push(signal);setImmediate(()=>{child.signalCode=signal;child.emit('exit');});};
  const context={close(){order.push('context');throw Error('explicit synthetic close failure');}};
  const browser={async close(){order.push('browser');}};
  const server={async close(){order.push('server');throw Error('explicit synthetic close failure');},process(){return child;}};
  assert.equal(await cleanupBrowser(context,browser,server),true);assert.deepEqual(order,['context','browser','server','SIGTERM']);
});
test('CLI setup failure never echoes supplied credential-like argument or stack',()=>{
  const script=fileURLToPath(new URL('./verify_model_lab_dashboard.mjs',import.meta.url));
  const value=spawnSync(process.execPath,[script,'--token','synthetic-secret-that-must-not-appear'],{encoding:'utf8'});
  assert.equal(value.status,1);assert.match(value.stderr,/INVALID_ARGUMENT/);
  assert.ok(!value.stdout.includes('synthetic-secret')&&!value.stderr.includes('synthetic-secret')&&!value.stderr.includes(' at '));
});
