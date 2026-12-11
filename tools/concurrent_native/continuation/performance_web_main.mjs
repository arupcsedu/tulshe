#!/usr/bin/env node
// Explicit engineering workload. No direct API mutation, retries or cancellation.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {createHash, randomBytes} from 'node:crypto';
import {mainOrigins,mainPlan,deviceConfig,activityGate,activeVideoPeer,strictActivityIdentity,retryableGateError,waitPostJournalGate,dispatchBudget,ownedPrivateJSON,readActivitySnapshot,mainPreflight} from './concurrency_policy.mjs';
let createSnapshotGate,createDispatchJournal,observeExchange,syncParent;
const TIMING_SHA='7f5fcbb3d20eb145b88688452bdd6b96a22bc91a7abdb34f889e7a7694b917c7';
const PARENT_HARNESS_SHA='093093128ce8cb21fe870e9a6463eeb2240555de60bc7ca5b60b2c4a0f7b98e5';

const ROOT = process.env.TULSHE_CONCURRENT_PROJECT_ROOT ? path.resolve(process.env.TULSHE_CONCURRENT_PROJECT_ROOT) : null;
const MAX_JSON = 4 * 1024**2, MAX_ASSET = 128 * 1024**2, POLL_MS = 1500;
const TERMINAL = new Set(['completed','partial','failed','cancelled']);
const PIN_FIELDS = ['model_id','release_id','checkpoint_digest','runtime_image_digest','tokenizer_digest','template_digest',
  'upstream_revision','cache_profile_digest','deployment_cell_id','text_profile_sha256','output_profile'];
const NATIVE = {
  'text-qwen35-9b':['text','text','native-vllm-text'],
  'text-qwen38-27b':['text','text','native-sglang-text'],
  'text-qwen38-27b-64k-bf16':['text','text','native-sglang-text-64k-bf16'],
  'speech-qwen3-06b':['music','speech','native-qwen3-tts'],
  'speech-maya-bn':['music','speech','native-maya-tts'],
  'song-acestep15':['music','song','native-acestep-music'],
  'song-acestep15-120':['music','song','native-acestep-music-120'],
  'effects-moss':['music','effects','native-moss-effects'],
  'image-flux-klein':['image','image','native-diffusers-image'],
  'image-z-turbo':['image','image','native-diffusers-image'],
  'video-kandinsky6-lite':['video','video','native-kandinsky6-video'],
  'video-kandinsky720':['video','video','native-kandinsky-video-720'],
  'video-kandinsky-native720':['video','video','native-kandinsky-video-hd'],
  'video-kandinsky-native1080-crop':['video','video','native-kandinsky-video-hd'],
  'research-model-brief':['research','research','wikipedia-qwen38-research'],
  'research-model-deep':['research','research','wikipedia-qwen38-research'],
  'research-original-reasoning':['research','research','original-corpus-qwen38-reasoning'],
  'research-web-reasoned-brief':['research','research','approved-web-qwen38-research'],
  'research-web-reasoned-deep':['research','research','approved-web-qwen38-research'],
  'research-primary-reasoned-brief':['research','research','approved-web-qwen38-research'],
  'research-primary-reasoned-deep':['research','research','approved-web-qwen38-research'],
};
const ACCOUNTS = {alice:{id:'user_alice',workspace:'workspace_alpha',button:/^Alice /},
  bob:{id:'user_bob',workspace:'workspace_beta',button:/^Bob /}};
const now = () => Number(process.hrtime.bigint()) / 1e9;
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
class Guard extends Error {constructor(code){super(code);this.code=code;}}
const need = (value, code) => {if(!value)throw new Guard(code);};
const integer = value => Number.isSafeInteger(value) && value >= 0;
const ident = value => typeof value==='string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/.test(value);
const sha = value => typeof value==='string' && /^[a-f0-9]{64}$/.test(value);
const packed = value => JSON.stringify(value,(_,v)=>v && typeof v==='object'&&!Array.isArray(v)
  ? Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
const digest = value => createHash('sha256').update(packed(value)).digest('hex');
const code = error => error instanceof Guard ? error.code : /^[A-Za-z0-9_]{1,80}$/.test(error?.name??'') ? error.name : 'UNEXPECTED_FAILURE';
function privateRead(filename, maximum=MAX_JSON){
  const filenamePath=path.resolve(filename), stat=fs.lstatSync(filenamePath);
  need(fs.realpathSync(filenamePath)===filenamePath&&stat.isFile()&&!stat.isSymbolicLink()&&stat.nlink===1&&stat.uid===process.getuid()&&
    !(stat.mode&0o077)&&stat.size>0&&stat.size<=maximum,'PRIVATE_INPUT_REQUIRED');
  const fd=fs.openSync(filenamePath,fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW);
  try {const opened=fs.fstatSync(fd);need(opened.ino===stat.ino&&opened.dev===stat.dev,'INPUT_CHANGED');return fs.readFileSync(fd,'utf8');}
  finally {fs.closeSync(fd);}
}
function writeNew(filename,value){
  const fd=fs.openSync(filename,fs.constants.O_WRONLY|fs.constants.O_CREAT|fs.constants.O_EXCL|fs.constants.O_NOFOLLOW,0o600);
  try {fs.writeFileSync(fd,typeof value==='string'?value:JSON.stringify(value,null,2)+'\n');fs.fsyncSync(fd);}
  finally {fs.closeSync(fd);}
  syncParent(filename);
}
function atomic(filename,value){
  const temporary=filename+'.'+randomBytes(8).toString('hex');writeNew(temporary,value);
  try {fs.renameSync(temporary,filename);syncParent(filename);}finally {if(fs.existsSync(temporary))fs.unlinkSync(temporary);}
}
function options(){
  const values={};
  for(let i=2;i<process.argv.length;i+=2){need(/^--[a-z][a-z0-9-]*$/.test(process.argv[i])&&process.argv[i+1]!==undefined,'CLI_ARGUMENT');
    const name=process.argv[i].slice(2);need(!Object.hasOwn(values,name),'CLI_DUPLICATE');values[name]=process.argv[i+1];}
  need(Object.keys(values).every(key=>['plan','output','web','api-origin','asset-origin','expected-head','parallel','clock-proof','main-approval','device-config','device-config-sha256','gate','main-preflight','main-preflight-sha256'].includes(key)),'CLI_ARGUMENT');
  for(const key of ['plan','output','web','api-origin','asset-origin','expected-head','clock-proof','main-approval','device-config','device-config-sha256','gate','main-preflight','main-preflight-sha256'])need(values[key],'CLI_REQUIRED');
  need(process.env.TULSHE_NATIVE_WEB_LOAD==='1','EXPLICIT_NATIVE_WEB_LOAD_REQUIRED');
  need(/^[a-f0-9]{40}$/.test(values['expected-head']),'EXPECTED_HEAD_REQUIRED');
  Object.assign(values,mainOrigins(values,process.env));need(ROOT&&fs.realpathSync(ROOT)===ROOT,'CANONICAL_EXPLICIT_PROJECT_ROOT');
  values.parallel=Number(values.parallel??2);need(values.parallel===2,'EXACT_PAIR_PARALLELISM');
  const device=ownedPrivateJSON(values['device-config']);need(sha(values['device-config-sha256'])&&createHash('sha256').update(device.raw).digest('hex')===values['device-config-sha256'],'DEVICE_CONFIG_PIN');values.devices=deviceConfig(device.value);
  const preflight=ownedPrivateJSON(values['main-preflight']);need(sha(values['main-preflight-sha256'])&&createHash('sha256').update(preflight.raw).digest('hex')===values['main-preflight-sha256'],'MAIN_PREFLIGHT_PIN');mainPreflight(preflight.value);
  values.gate=path.resolve(values.gate);const gateParent=path.dirname(values.gate),gateStat=fs.lstatSync(gateParent);need(path.isAbsolute(values.gate)&&fs.realpathSync(gateParent)===gateParent&&gateStat.isDirectory()&&gateStat.uid===process.getuid()&&!(gateStat.mode&0o077)&&path.basename(values.gate)==='gate.json','PRIVATE_SAMPLER_GATE_REQUIRED');
  values.output=path.resolve(values.output);
  const parent=path.dirname(values.output), stat=fs.statSync(parent);
  need(fs.realpathSync(parent)===parent&&stat.isDirectory()&&stat.uid===process.getuid()&&!(stat.mode&0o077)&&
    !fs.existsSync(values.output),'NEW_PRIVATE_OUTPUT_REQUIRED');
  return values;
}
function planFrom(filename){
  // Plans may be tracked0644 public original fixtures; evidence inputs stay private.
  const p=path.resolve(filename), st=fs.lstatSync(p);
  need(fs.realpathSync(p)===p&&st.isFile()&&!st.isSymbolicLink()&&st.size>0&&st.size<=MAX_JSON,'PLAN_FILE');
  const plan=JSON.parse(fs.readFileSync(p,'utf8'));
  need(plan.schema_version==='1.0.0'&&ident(plan.campaign_id)&&plan.campaign_id.length<=80&&Array.isArray(plan.waves)&&plan.waves.length>=1&&plan.waves.length<=10&&
    integer(plan.max_total_credits)&&plan.max_total_credits>0&&plan.max_total_credits<=20000,'PLAN_BOUNDS');
  const ids=new Set();let count=0;
  for(const wave of plan.waves){need(Array.isArray(wave)&&wave.length>=1&&wave.length<=10,'WAVE_BOUND');
    for(const d of wave){count++;need(d&&typeof d==='object'&&!Array.isArray(d)&&Object.keys(d).every(k=>
      ['id','user','capability','group','prompt','parameters','lyrics','style','timeout_seconds','end_to_end_seconds'].includes(k)),'CASE_FIELDS');
      const profile=NATIVE[d.capability];need(ident(d.id)&&d.id.length<=80&&!ids.has(d.id)&&ACCOUNTS[d.user]&&profile&&d.group===profile[0],'NATIVE_CASE');
      ids.add(d.id);need(typeof d.prompt==='string'&&d.prompt.trim().length>0&&Buffer.byteLength(d.prompt)<=32768,'ORIGINAL_PROMPT');
      need(d.parameters&&typeof d.parameters==='object'&&!Array.isArray(d.parameters)&&Object.keys(d.parameters).length<=16,'PARAMETERS');
      if(d.lyrics!==undefined)need(['song-acestep15','song-acestep15-120'].includes(d.capability)&&typeof d.lyrics==='string'&&
        Buffer.byteLength(d.lyrics)<=16000&&/^[\x09\x0a\x0d\x20-\x7e]*$/.test(d.lyrics)&&(d.parameters.language??'en')==='en','ORIGINAL_ENGLISH_ACE_LYRICS_ONLY');
      if(d.style!==undefined)need(['song-acestep15','song-acestep15-120'].includes(d.capability)&&
        typeof d.style==='string'&&Buffer.byteLength(d.style)<=500,'ORIGINAL_ACE_STYLE_ONLY');
      for(const key of ['timeout_seconds','end_to_end_seconds'])if(d[key]!==undefined)need(integer(d[key])&&d[key]>=1&&d[key]<=2400,'TIME_BOUND');
    }}
  need(count===2,'CAMPAIGN_CASE_BOUND');return mainPlan(plan);
}
function emptyCase(d,campaign){
  const mode=NATIVE[d.capability][1];
  return {case_id:d.id,cohort:campaign+':'+d.capability,mode,offered_at:null,submitted_at:null,first_output_at:null,
    first_output_kind:'none',finished_at:null,admission:'not_offered',outcome:'not_started',quote_posts:0,job_posts:0,
    job_id:null,pins_sha256:null,model_id:null,release_id:null,runtime_image_digest:null,checkpoint_digest:null,
    canonical:null,usage:null,mechanical_valid:null,
    targets:{ttft_seconds:mode==='text'?2.5:null,end_to_end_seconds:d.end_to_end_seconds??(mode==='text'?120:1800)}};
}
function canonical(row){
  need(['queued','processing','validating',...TERMINAL].includes(row.state)&&['reserved','settled','released'].includes(row.charge_state)&&
    ['max_credits','charged_credits','released_credits'].every(k=>integer(row[k]))&&row.charged_credits+row.released_credits<=row.max_credits,'CANONICAL_ACCOUNTING');
  need(!TERMINAL.has(row.state)||(row.charge_state!=='reserved'&&row.charged_credits+row.released_credits===row.max_credits),'CANONICAL_TERMINAL_UNSETTLED');
  return Object.fromEntries(['state','charge_state','max_credits','charged_credits','released_credits'].map(k=>[k,row[k]]));
}
function usage(value){
  if(!value||typeof value!=='object')return null;
  const input=value.input_tokens??value.prompt_tokens, output=value.output_tokens??value.completion_tokens;
  if(!integer(input)||!integer(output))return null;
  const total=value.total_tokens??input+output;
  if(!integer(total)||total!==input+output)return null;
  return {authoritative:value.authoritative===true,input_tokens:input,output_tokens:output,total_tokens:total};
}
function definite(status,value){
  if(status>=400&&status<500&&![401,403,408].includes(status))return true;
  const error=value?.error??value?.detail??{};
  return status===403&&['release_retired','route_suspended','private_namespace_denied'].includes(error.code)||
    status===503&&['route_unavailable','capacity_unavailable','tokenizer_unavailable','release_retired','route_suspended'].includes(error.code);
}
function signedAssetURL(url, expectedID=null){
  const match=url.pathname.match(/^\/v1\/assets\/([A-Za-z0-9_-]{1,160})\/download-content$/);
  const names=[...url.searchParams.keys()], expires=url.searchParams.get('expires'), instant=Date.now()/1000;
  need(match&&(!expectedID||match[1]===expectedID)&&!url.username&&!url.password&&!url.hash&&url.search.length<=512&&
    names.length===3&&new Set(names).size===3&&names.every(key=>['expires','sid','token'].includes(key))&&
    /^[1-9][0-9]{9}$/.test(expires??'')&&Number(expires)>=instant-30&&Number(expires)<=instant+600&&
    sha(url.searchParams.get('sid'))&&sha(url.searchParams.get('token')),'SIGNED_ASSET_SCOPE');
  return url;
}
async function main(){
  process.umask(0o077);const opt=options(), plan=planFrom(opt.plan);
  const timingPath=path.join(ROOT,'tools/performance_timing.mjs');need(createHash('sha256').update(fs.readFileSync(timingPath)).digest('hex')===TIMING_SHA,'PINNED_TIMING_HELPER');({createSnapshotGate,createDispatchJournal,observeExchange,syncParent}=await import(pathToFileURL(timingPath).href));
  const campaignDeadline=now()+1800;
  const head=execFileSync('git',['rev-parse','HEAD'],{cwd:ROOT,encoding:'utf8'}).trim();
  need(head===opt['expected-head'],'SOURCE_HEAD_CHANGED');
  need(!execFileSync('git',['status','--porcelain','--untracked-files=no'],{cwd:ROOT,encoding:'utf8'}).trim(),'TRACKED_SOURCE_DIRTY');
  const boot=fs.readFileSync('/proc/sys/kernel/random/boot_id','utf8').trim();
  need(/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(boot)&&boot===opt.devices.clock_id,'LINUX_BOOT_CLOCK');
  let bracket=null;
  if(opt['clock-proof']){bracket=JSON.parse(privateRead(opt['clock-proof']));
    need(bracket.clock_id===boot&&bracket.same_monotonic_origin_bracket_verified===true&&
      [bracket.python_before,bracket.node_hrtime,bracket.python_after].every(Number.isFinite)&&
      bracket.python_before<=bracket.node_hrtime&&bracket.node_hrtime<=bracket.python_after,'CLOCK_BRACKET');}
  fs.mkdirSync(opt.output,{mode:0o700});
  const report={schema_version:'1.0.0',campaign_id:plan.campaign_id,source_head:head,clock_id:boot,started_monotonic:now(),
    finished_monotonic:null,cases:plan.waves.flat().map(d=>emptyCase(d,plan.campaign_id)),execution_leases:[],hardware:[],kernel_traces:[],economic_evidence:null};
  const raw={schema_version:'1.0.0',plan,plan_sha256:digest(plan),source_context:{local_head:head,expected_head:opt['expected-head'],
    tracked_source_clean:true,harness_sha256:createHash('sha256').update(fs.readFileSync(fileURLToPath(import.meta.url))).digest('hex'),
    live_site_source_head_independently_verified:false,
    timing_helper_sha256:createHash('sha256').update(fs.readFileSync(path.join(ROOT,'tools/performance_timing.mjs'))).digest('hex')},clock:{method:'Node process.hrtime.bigint /1e9 on Linux',
    clock_id:boot,shared_python_origin_bracket:bracket,scope:'Driver callback receipt times; browser performance.now is never mixed into host intervals.'},
    options:{web:opt.web,api:opt.api,asset_origin:opt.asset,parallel:opt.parallel},cases:plan.waves.flat().map(d=>({id:d.id,definition:d,phase:'not_prepared',errors:[]})),
    errors:[],unexpected_origins:[],blocked_mutations:[],credit_maximum_committed:0,quality_qualified:false,production_slo_qualified:false,economic_qualified:false};
  const rowByID=new Map(report.cases.map(x=>[x.case_id,x])), rawByID=new Map(raw.cases.map(x=>[x.id,x]));
  const allowed=new Set([opt.web,opt.api]);let browser,halt=false;
  const budget=dispatchBudget(plan.waves.flat().map(d=>d.id)),videoForText=new Map(plan.waves.map(w=>[w.find(d=>d.group==='text').id,w.find(d=>d.group==='video').id]));
  raw.main_scope={explicit_opt_in:true,parent_harness_sha256:PARENT_HARNESS_SHA,device_config_sha256:opt['device-config-sha256'],root_preflight_sha256:opt['main-preflight-sha256'],maximum_jobs:2,maximum_credits:245,sampled_activity_is_not_exact_kernel_overlap:true};
  const snapshots=createSnapshotGate(()=>{atomic(path.join(opt.output,'input.json'),report);atomic(path.join(opt.output,'raw.json'),raw);});
  const save=()=>snapshots.request();
  const journal=createDispatchJournal(path.join(opt.output,'dispatch-journal.ndjson'));
  raw.persistence={full_snapshots:'Deferred while any case in a measured batch is active; flushed after every batch.',
    custody:'Per-case durable intent precedes the batch. Compact journal fsync precedes each POST; no automatic replay. A crash may leave snapshots stale; intents/journal determine unknown dispatches.',
    timing:'Raw HTTP timestamps are host callback observations, not server timing or TTFB. Deliberate GPU4 gate wait remains in offered-at E2E; submitted-at latency is separate. Journal costs and concurrent driver overhead are not subtracted.'};
  const allowedURL=(value,contentOnly=false,assetID=null)=>{
    const u=new URL(value);
    need((allowed.has(u.origin)||contentOnly&&opt.asset&&u.origin===opt.asset)&&!u.username&&!u.password,'UNKNOWN_ORIGIN');
    return contentOnly?signedAssetURL(u,assetID):u;
  };
  const markError=(r,error,stage)=>{const value={stage,code:code(error)};r.errors.push(value);raw.errors.push({id:r.id,...value});save();};
  save();
  async function setup(d){
    const item=rowByID.get(d.id), r=rawByID.get(d.id), account=ACCOUNTS[d.user];
    const context=await browser.newContext({acceptDownloads:false,serviceWorkers:'block'});let page;
    const state={context,account,quote:null,cap:null,projectPosts:0,authPosts:0,intent:false,intentPrepared:false,inflight:new Set(),admissionObserved:false};
    r.timing={schema_version:'1.0.0',clock:'host-process-hrtime',
      scope:'Route fetch return, text receipt, classification and browser fulfillment callbacks; no server clock or TTFB assertion.',quote:{},job:{}};
    const block=async(route,reason)=>{raw.blocked_mutations.push({id:d.id,method:route.request().method(),pathname:new URL(route.request().url()).pathname,code:reason});save();await route.abort('blockedbyclient');};
    await context.route('**/*',async route=>{
      const request=route.request(), url=new URL(request.url()), method=request.method();
      if(['data:','blob:'].includes(url.protocol))return route.continue();
      if(opt.asset&&url.origin===opt.asset){
        try{need(method==='GET','ASSET_ALIAS_GET_ONLY');signedAssetURL(url);return route.continue();}
        catch(error){raw.unexpected_origins.push({id:d.id,origin:url.origin,code:code(error)});save();return route.abort('blockedbyclient');}
      }
      if(!allowed.has(url.origin)){raw.unexpected_origins.push({id:d.id,origin:url.origin});save();return route.abort('blockedbyclient');}
      if(['GET','HEAD','OPTIONS'].includes(method))return route.continue();
      if(method!=='POST')return block(route,'UNPLANNED_MUTATION');
      try{
        const body=request.postDataJSON();
        if(url.pathname==='/v1/auth/dev-session'){
          need(!item.offered_at&&state.authPosts===0&&body.user_id===account.id,'NORMAL_LOGIN_ONLY');state.authPosts++;return route.continue();
        }
        if(url.pathname==='/v1/projects'){
          need(state.intent&&item.quote_posts===0&&state.projectPosts===0,'ONE_UI_PROJECT_ONLY');state.projectPosts++;return route.continue();
        }
        need(state.intent&&state.cap,'NO_ADMISSION_INTENT');
        if(url.pathname==='/v1/quotes'){
          need(now()<campaignDeadline,'CAMPAIGN_DISPATCH_DEADLINE');
          need(item.quote_posts===0&&item.job_posts===0&&body.capability_id===d.capability&&body.selection==='explicit'&&
            body.mode_group===d.group&&body.input?.prompt===d.prompt&&!(body.input?.asset_ids?.length)&&!body.consent&&
            Object.entries(d.parameters).every(([key,value])=>packed(body.parameters?.[key])===packed(value))&&
            (d.lyrics===undefined||body.input?.lyrics===d.lyrics)&&(d.style===undefined||body.input?.style===d.style),'EXPLICIT_NATIVE_QUOTE_ONLY');
          budget.claimQuote(d.id);item.quote_posts++;save();
          const timing=r.timing.quote, requestSHA=digest(body);
          timing.before_send_journal=journal.append({case_id:d.id,phase:'quote',event:'before_send',request_sha256:requestSHA});
          const {response,text}=await observeExchange(timing,()=>route.fetch({maxRedirects:0,maxRetries:0,timeout:45000}),now);
          need(Buffer.byteLength(text)<=MAX_JSON,'QUOTE_SIZE');const value=JSON.parse(text);r.quote_status=response.status();r.quote=value;
          if(response.ok()){
            need(value.capability_id===d.capability&&value.model_id===state.cap.model_id&&value.route===NATIVE[d.capability][2]&&
              value.workspace_id===account.workspace&&ident(value.id)&&integer(value.max_credits),'QUOTE_NATIVE_SCOPE');
            for(const key of ['model_id','release_id','runtime_image_digest','checkpoint_digest'])need(typeof value[key]==='string','QUOTE_PINS');
            need(sha(value.checkpoint_digest)&&/^sha256:[a-f0-9]{64}$/.test(value.runtime_image_digest),'QUOTE_PINS');
            need(raw.credit_maximum_committed+value.max_credits<=plan.max_total_credits,'ENGINEERING_CREDIT_BUDGET');
            budget.acceptQuote(d.id,value.id,value.max_credits);raw.credit_maximum_committed=budget.credits;state.quote=value;
            for(const key of ['model_id','release_id','runtime_image_digest','checkpoint_digest'])item[key]=value[key];
            item.pins_sha256=digest(Object.fromEntries(PIN_FIELDS.filter(k=>Object.hasOwn(value,k)).map(k=>[k,value[k]])));
          }else{item.admission='rejected';item.outcome='rejected';}
          timing.classified_at=now();timing.classification=response.ok()?'accepted':'rejected';
          timing.response_journal=journal.append({case_id:d.id,phase:'quote',event:'classified_response',request_sha256:requestSHA,
            classification:timing.classification,identity_sha256:typeof value.id==='string'?digest(value.id):null});
          save();await route.fulfill({response});timing.browser_fulfilled_at=now();return;
        }
        if(url.pathname==='/v1/jobs'){
          need(item.job_posts===0&&item.quote_posts===1&&state.quote&&body.quote_id===state.quote.id,'ONE_PINNED_JOB_ONLY');
          need(now()<campaignDeadline,'CAMPAIGN_DISPATCH_DEADLINE');
          budget.claimJob(d.id,body.quote_id);item.job_posts++;save();
          const timing=r.timing.job, requestSHA=digest(body);
          timing.before_send_journal=journal.append({case_id:d.id,phase:'job',event:'before_send',request_sha256:requestSHA});
          need(now()<campaignDeadline,'CAMPAIGN_DISPATCH_DEADLINE_AFTER_JOURNAL');
          if(d.group==='text'){
            const peerID=videoForText.get(d.id),peer=rowByID.get(peerID),peerRaw=rawByID.get(peerID);need(peer&&peer.submitted_at!==null&&ident(peer.job_id),'VIDEO_SUBMISSION_REQUIRED');
            r.post_journal_gate_wait=await waitPostJournalGate({cfg:opt.devices,after:peer.submitted_at,clock:now,sleep,maximumSeconds:10,readSnapshot:()=>readActivitySnapshot(opt.gate),onAttempt:value=>{r.post_journal_gate_wait=value;},refreshPeer:async timeout=>{
              const u=allowedURL(new URL('/v1/jobs/'+encodeURIComponent(peer.job_id),opt.api).href);const response=await state.page.request.get(u.href,{headers:{'X-Workspace-ID':state.account.workspace},timeout,maxRedirects:0});need(response.ok(),'SCOPED_VIDEO_REFRESH_FAILED');const text=await response.text();need(Buffer.byteLength(text)<=MAX_JSON,'SCOPED_JSON_SIZE');const latest=JSON.parse(text);need(latest.id===peer.job_id&&latest.workspace_id===state.account.workspace,'SCOPED_VIDEO_IDENTITY');peer.canonical=canonical(latest);peerRaw.canonical=latest;peerRaw.canonical_observed_at=now();return{peer,canonicalObservedAt:peerRaw.canonical_observed_at};
            }});
            need(now()<campaignDeadline,'CAMPAIGN_DISPATCH_DEADLINE_AFTER_GATE');activeVideoPeer(peer,peerRaw.canonical_observed_at,now());r.job_activity_gate=activityGate(strictActivityIdentity(readActivitySnapshot(opt.gate),opt.devices,now()),opt.devices,{now:now(),after:peer.submitted_at});
          }
          item.submitted_at=now();
          const {response,text}=await observeExchange(timing,()=>route.fetch({maxRedirects:0,maxRetries:0,timeout:45000}),now);
          need(Buffer.byteLength(text)<=MAX_JSON,'ADMISSION_SIZE');const value=JSON.parse(text);r.admission_status=response.status();r.admission=value;
          state.admissionObserved=true;
          if(response.ok()){
            need(ident(value.id)&&value.workspace_id===account.workspace,'JOB_SCOPE');item.job_id=value.id;item.admission='accepted';
          }else if(definite(response.status(),value)){item.admission='rejected';item.outcome='rejected';}
          else{item.admission='unknown';item.outcome='unknown';halt=true;}
          timing.classified_at=now();timing.classification=item.admission;
          timing.response_journal=journal.append({case_id:d.id,phase:'job',event:'classified_response',request_sha256:requestSHA,
            classification:item.admission,identity_sha256:typeof value.id==='string'?digest(value.id):null});
          save();await route.fulfill({response});timing.browser_fulfilled_at=now();return;
        }
        return block(route,'UNPLANNED_POST');
      }catch(error){markError(r,error,'request_guard');if(item.job_posts||item.quote_posts){
          if(item.admission!=='accepted')item.admission='unknown';item.outcome='unknown';halt=true;}
        return route.abort('blockedbyclient');}
    });
    await context.routeWebSocket('**/*',socket=>{
      const u=new URL(socket.url()), http=u.protocol==='wss:'?'https:':'http:';
      if(http+'//'+u.host===opt.web)socket.connectToServer();
      else{raw.unexpected_origins.push({id:d.id,origin:u.origin});save();socket.close();}
    });
    try{
      page=await context.newPage();state.page=page;page.setDefaultTimeout(45000);
      await page.goto(opt.web,{waitUntil:'domcontentloaded'});
      await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
      await page.getByRole('button',{name:account.button}).click();
      await page.getByRole('button',{name:'Sign out',exact:true}).waitFor({state:'visible',timeout:90000});
      await page.getByLabel('Model',{exact:true}).waitFor({state:'visible',timeout:90000});
      const get=async pathname=>{
        const u=allowedURL(new URL(pathname,opt.api).href);need(u.pathname.startsWith('/v1/'),'SCOPED_GET_ONLY');
        const response=await page.request.get(u.href,{headers:{'X-Workspace-ID':account.workspace},timeout:15000,maxRedirects:0});
        need(response.ok(),'SCOPED_GET_FAILED');const text=await response.text();need(Buffer.byteLength(text)<=MAX_JSON,'SCOPED_JSON_SIZE');return JSON.parse(text);
      };state.get=get;
      const feed=await get('/v1/capabilities'), cap=feed.capabilities?.find(x=>x.id===d.capability);
      need(cap?.available===true&&cap.external===false&&!cap.provider&&cap.route===NATIVE[d.capability][2]&&
        !String(cap.model_id).includes('fixture'),'NATIVE_PROFILE_UNAVAILABLE');
      if(d.lyrics!==undefined)need(cap.inputs?.includes('lyrics')&&cap.languages?.includes('en')&&
        (!cap.limits?.max_lyrics_characters||d.lyrics.length<=cap.limits.max_lyrics_characters),'DECLARED_ENGLISH_LYRICS_LIMIT');
      state.cap=cap;r.capability=cap;
      await page.getByLabel('Creation type',{exact:true}).selectOption(d.group);
      await page.getByLabel('Model',{exact:true}).selectOption(d.capability);
      const details=page.locator('details.advanced-options');
      if(Object.keys(d.parameters).length&&await details.count()&&await details.getAttribute('open')===null)await details.locator('summary').click();
      for(const [key,value]of Object.entries(d.parameters)){
        const spec=cap.parameters?.[key];need(spec,'UNDECLARED_PARAMETER');
        if(spec.enum)need(spec.enum.includes(value),'PARAMETER_ENUM');
        if(typeof value==='number')need(Number.isFinite(value)&&(spec.minimum===undefined||value>=spec.minimum)&&(spec.maximum===undefined||value<=spec.maximum),'PARAMETER_RANGE');
        const control=page.getByLabel(String(spec.title??key.replaceAll('_',' ')),{exact:true});
        if(Array.isArray(spec.enum))await control.selectOption(String(value));else await control.fill(String(value));
      }
      await page.getByLabel('Prompt',{exact:true}).fill(d.prompt);
      if(d.lyrics!==undefined)await page.getByLabel('Song lyrics',{exact:true}).fill(d.lyrics);
      if(d.style!==undefined)await page.getByLabel('Musical style',{exact:true}).fill(d.style);
      if(item.mode==='text'){
        const callback='tulsheVisible_'+randomBytes(8).toString('hex');
        await page.exposeFunction(callback,()=>{
          if(item.submitted_at!==null&&item.finished_at===null&&item.first_output_at===null){
            item.first_output_at=now();item.first_output_kind='visible_text';r.first_visible_callback_at=item.first_output_at;save();}
        });
        await page.evaluate(name=>{
          let delivered=false;
          const inspect=()=>{if(delivered)return;for(const node of document.querySelectorAll('.text-output')){
            const clone=node.cloneNode(true);for(const button of clone.querySelectorAll('button'))button.remove();
            const style=getComputedStyle(node), rect=node.getBoundingClientRect();
            if(clone.textContent?.trim()&&style.visibility!=='hidden'&&style.display!=='none'&&rect.width>0&&rect.height>0){
              delivered=true;void window[name]().catch(()=>{});return;}}};
          const observer=new MutationObserver(inspect);observer.observe(document.body,{subtree:true,childList:true,characterData:true,attributes:true});inspect();
        },callback);
      }
      r.phase='prepared';save();return state;
    }catch(error){markError(r,error,'preparation');await context.close();return null;}
  }
  async function download(d,state,asset){
    const id=asset.asset_id;need(ident(id)&&sha(asset.sha256),'ASSET_IDENTITY');
    const metadata=await state.get('/v1/assets/'+encodeURIComponent(id));
    need(metadata.id===id&&metadata.workspace_id===state.account.workspace&&metadata.sha256===asset.sha256,'ASSET_SCOPE');
    const size=metadata.size_bytes, mime=metadata.mime_type;
    need(integer(size)&&size>0&&size<=MAX_ASSET&&['image/png','audio/wav','video/mp4','application/pdf'].includes(mime)&&
      (!asset.mime_type||asset.mime_type===mime)&&(!asset.size_bytes||asset.size_bytes===size),'ASSET_LIMITS');
    const link=await state.get('/v1/assets/'+encodeURIComponent(id)+'/download');
    need(link.asset_id===id&&typeof link.url==='string','ASSET_DOWNLOAD_LINK');
    const url=allowedURL(link.url,true,id);
    need(url.pathname==='/v1/assets/'+encodeURIComponent(id)+'/download-content','ASSET_CONTENT_SCOPE');
    // This exact endpoint authorizes the scoped signed URL itself. Do not move
    // session cookies across a backend alias or persist the signed query.
    const response=await fetch(url,{method:'GET',redirect:'error',signal:AbortSignal.timeout(120000),
      headers:{'Accept':mime}});
    need(response.status===200&&response.headers.get('content-type')?.split(';')[0].trim()===mime,'ASSET_CONTENT_TYPE');
    const declared=response.headers.get('content-length');
    if(declared!==null)need(/^\d+$/.test(declared)&&Number(declared)===size,'ASSET_CONTENT_LENGTH');
    const name=d.id+'-'+id+({'image/png':'.png','audio/wav':'.wav','video/mp4':'.mp4','application/pdf':'.pdf'}[mime]);
    const filename=path.join(opt.output,name), fd=fs.openSync(filename,fs.constants.O_WRONLY|fs.constants.O_CREAT|fs.constants.O_EXCL|fs.constants.O_NOFOLLOW,0o600);
    let count=0;const hash=createHash('sha256');
    try{for await(const bytes of response.body){count+=bytes.length;need(count<=size&&count<=MAX_ASSET,'ASSET_STREAM_LIMIT');hash.update(bytes);
        let offset=0;while(offset<bytes.length)offset+=fs.writeSync(fd,bytes,offset,bytes.length-offset);}
      need(count===size&&hash.digest('hex')===asset.sha256,'ASSET_INTEGRITY');fs.fsyncSync(fd);
    }catch(error){fs.closeSync(fd);fs.unlinkSync(filename);throw error;}
    fs.closeSync(fd);return {filename:name,asset_id:id,sha256:asset.sha256,size_bytes:count,mime_type:mime};
  }
  function prepareIntent(d,state){
    writeNew(path.join(opt.output,d.id+'.intent.json'),{schema_version:'1.0.0',case_id:d.id,plan_sha256:raw.plan_sha256,
      source_head:head,clock_id:boot,claimed_at:now(),capability_id:d.capability,workspace_id:state.account.workspace,
      quote_posts_maximum:1,job_posts_maximum:1,automatic_replay_allowed:false});
    state.intentPrepared=true;
  }
  async function waitForVideoActivity(d){
    const item=rowByID.get(d.id),r=rawByID.get(d.id),peerID=videoForText.get(d.id),peer=rowByID.get(peerID),peerRaw=rawByID.get(peerID),deadline=Math.min(campaignDeadline,now()+600);
    r.activity_gate_wait_started_at=now();let lastReason='VIDEO_NOT_SUBMITTED';
    while(now()<deadline){
      if(peer?.submitted_at!==null&&peer?.admission!=='rejected'&&fs.existsSync(opt.gate)){
        try{activeVideoPeer(peer,peerRaw.canonical_observed_at,now());const evidence=activityGate(strictActivityIdentity(readActivitySnapshot(opt.gate),opt.devices,now()),opt.devices,{now:now(),after:peer.submitted_at});r.pre_create_activity_gate=evidence;r.activity_gate_released_at=now();return;}
        catch(error){lastReason=code(error);if(!retryableGateError(error)&&code(error)!=='VIDEO_PEER_NOT_PROCESSING')throw error;}
      }
      if(peer&&['completed','failed','cancelled','partial','rejected','unknown','timeout'].includes(peer.outcome))throw new Guard('VIDEO_GATE_PEER_NOT_VIABLE');
      await sleep(100);
    }
    r.activity_gate_last_reason=lastReason;throw new Guard('RECENT_GPU4_ACTIVITY_WAIT_EXPIRED');
  }
  async function run(d,state){
    const item=rowByID.get(d.id), r=rawByID.get(d.id);
    try{
      need(state.intentPrepared,'DURABLE_INTENT_REQUIRED');
      state.intent=true;item.offered_at=now();item.admission='unknown';r.phase='offered';save();
      if(d.group==='text')await waitForVideoActivity(d);
      need(now()<campaignDeadline,'CAMPAIGN_DISPATCH_DEADLINE');
      const admissionPromise=state.page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST',{timeout:60000}).catch(()=>null);
      const quotePromise=state.page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST',{timeout:60000}).catch(()=>null);
      await state.page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
      const quoteResponse=await quotePromise;
      if(!quoteResponse)throw new Guard('QUOTE_RESPONSE_UNKNOWN');
      if(item.outcome==='rejected')return;
      const admissionResponse=await admissionPromise;
      if(!admissionResponse||!state.admissionObserved)throw new Guard('ADMISSION_UNKNOWN');
      if(item.admission!=='accepted')return;
      r.phase='admitted';save();
      const deadline=Math.min(campaignDeadline,now()+d.timeout_seconds);let latest=null;
      while(now()<deadline){
        latest=await state.get('/v1/jobs/'+encodeURIComponent(item.job_id));r.canonical=latest;r.canonical_observed_at=now();
        need(latest.id===item.job_id&&latest.workspace_id===state.account.workspace,'CANONICAL_SCOPE');
        item.canonical=null;item.canonical=canonical(latest);save();
        if(TERMINAL.has(latest.state))break;
        await sleep(POLL_MS);
      }
      if(!latest||!TERMINAL.has(latest.state)){item.outcome='timeout';halt=true;return;}
      item.outcome=latest.state;item.usage=usage(latest.result?.usage);
      if(item.usage)r.usage_derivation={input_source:latest.result.usage.input_tokens!==undefined?'input_tokens':'prompt_tokens',
        output_source:latest.result.usage.output_tokens!==undefined?'output_tokens':'completion_tokens',
        total_source:latest.result.usage.total_tokens===undefined?'checked_input_plus_output':'reported_checked_sum'};
      r.terminal_observed_at=now();
      if(item.mode==='research'&&latest.result?.report?.reasoning?.version==='citation-bound-source-selection-v2'){
        const reasoning=latest.result.report.reasoning;
        if(reasoning.status==='completed'){
          const view=state.page.getByRole('region',{name:'Source-quoted answer',exact:true});
          await view.waitFor({state:'visible',timeout:30000});
          const paragraphs=reasoning.value?.sections?.flatMap(section=>section.paragraphs??[]);
          need(Array.isArray(paragraphs)&&paragraphs.length>=1&&paragraphs.length<=4,'RESEARCH_SELECTION_BOUND');
          const displayed=await view.locator('p').allTextContents();
          need(paragraphs.every(paragraph=>typeof paragraph.text==='string'&&displayed.includes(paragraph.text)),
            'RESEARCH_QUOTATIONS_NOT_VISIBLE');
          need(await view.getByRole('button',{name:/^Evidence [0-9]+$/}).count()===paragraphs.length,
            'RESEARCH_CITATION_CONTROLS_MISSING');
          r.research_display={kind:'source_quoted_answer',paragraphs:paragraphs.length,exact_quotations_visible:true,
            citation_controls_visible:true,human_quality_qualified:false};
        }else r.research_display={kind:'extractive_fallback',model_status:reasoning.status,human_quality_qualified:false};
      }
      r.downloads=[];
      const assets=latest.result?.assets??[];
      need(Array.isArray(assets)&&assets.length<=4,'ASSET_COUNT');
      for(const asset of assets)r.downloads.push(await download(d,state,asset));
      if(item.mode!=='text'&&assets.length){item.first_output_at=now();item.first_output_kind='asset_ready';}
      item.mechanical_valid=latest.state==='completed'&&latest.charge_state==='settled'&&
        (item.mode==='text'?!!String(latest.result?.text??latest.output_text??'').trim():
          item.mode==='research'?!!latest.result?.report:r.downloads.length>0);
      // End-to-end includes canonical terminal visibility AND verified downloads.
      item.finished_at=now();r.phase='finished';save();
      // Screenshots are captured only after every case in this batch closes its interval.
    }catch(error){markError(r,error,'execution');
      if(item.offered_at!==null&&item.outcome!=='rejected'){
        item.outcome='unknown';if(item.admission!=='accepted')item.admission='unknown';halt=true;}
    }finally{
      if(item.offered_at!==null&&item.finished_at===null)item.finished_at=now();
      if(item.first_output_at!==null&&item.finished_at!==null)need(item.first_output_at<=item.finished_at,'FIRST_OUTPUT_CLOCK');
      save();
    }
  }
  try{
    const require=createRequire(path.join(ROOT,'apps/web/package.json'));const {chromium}=require('@playwright/test');
    browser=await chromium.launch({headless:true,args:['--disable-gpu']});
    for(const wave of plan.waves){
      need(now()<campaignDeadline,'CAMPAIGN_DEADLINE_BEFORE_NEXT_WAVE');
      for(let offset=0;offset<wave.length&&!halt;offset+=opt.parallel){
        const batch=wave.slice(offset,offset+opt.parallel), prepared=await Promise.all(batch.map(async d=>({d,state:await setup(d)})));
        if(raw.unexpected_origins.length||raw.blocked_mutations.length){halt=true;for(const {state}of prepared)if(state)await state.context.close();break;}
        const ready=prepared.filter(x=>x.state);need(ready.length===2,'COMPLETE_PAIR_REQUIRED_BEFORE_ADMISSION');
        // All full intent fsyncs precede all measured intervals, including concurrent cases.
        for(const {d,state}of ready)prepareIntent(d,state);
        save();snapshots.begin();
        try{
          const outcomes=await Promise.allSettled(ready.map(({d,state})=>run(d,state)));
          for(const outcome of outcomes)if(outcome.status==='rejected'){
            raw.errors.push({stage:'batch_execution',code:code(outcome.reason)});halt=true;}
        }finally{snapshots.end();}
        for(const {d,state}of ready){
          const item=rowByID.get(d.id), r=rawByID.get(d.id);
          try{await state.page.screenshot({path:path.join(opt.output,d.id+'.png'),fullPage:true,timeout:15000});}
          catch(error){markError(r,error,'screenshot');}
          finally{await state.context.close();}
          console.log(JSON.stringify({case_id:d.id,admission:item.admission,outcome:item.outcome,
            elapsed_seconds:item.offered_at===null||item.finished_at===null?null:item.finished_at-item.offered_at,job_id:item.job_id}));
        }
        if(raw.unexpected_origins.length||raw.blocked_mutations.length)halt=true;
      }
      if(halt)break;
    }
  }catch(error){raw.errors.push({stage:'campaign',code:code(error)});}
  finally{
    if(browser)await browser.close();
    try{raw.source_context.local_head_unchanged_at_finish=execFileSync('git',['rev-parse','HEAD'],{cwd:ROOT,encoding:'utf8'}).trim()===head;
      if(!raw.source_context.local_head_unchanged_at_finish)raw.errors.push({stage:'source_finalization',code:'SOURCE_HEAD_CHANGED'});}
    catch{raw.source_context.local_head_unchanged_at_finish=false;raw.errors.push({stage:'source_finalization',code:'SOURCE_IDENTITY_UNAVAILABLE'});}
    raw.dispatch_journal=journal.close();report.finished_monotonic=now();save();
  }
  console.log(JSON.stringify({campaign_id:plan.campaign_id,planned_cases:report.cases.length,
    offered_cases:report.cases.filter(x=>x.offered_at!==null).length,error_count:raw.errors.length,
    unresolved_cases:report.cases.filter(x=>['timeout','unknown'].includes(x.outcome)).length,production_slo_qualified:false}));
  return raw.errors.length||halt?1:0;
}
main().then(value=>{process.exitCode=value;}).catch(error=>{
  console.error(JSON.stringify({status:'FAIL',code:code(error),no_automatic_replay:true}));process.exitCode=1;
});

