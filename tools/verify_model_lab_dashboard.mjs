#!/usr/bin/env node
/** Observe an existing deployed dashboard. No authentication/admission fixtures. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';

const HERE = fileURLToPath(import.meta.url);
const ROOT = path.dirname(path.dirname(HERE));
const ID = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/;
const SHA = /^[a-f0-9]{64}$/;
export const V4_REPORTS = [
  '5946f22ac5dc19a2183cb3a7bf7a62dd8c72c11579780bc43038977ce7de5d8b',
  '8dd827503b1d86a16ddc7ce922d57c4ea5fda91d27ba7fc6f655502ea7f7d1a9',
];
const V4_METHOD = 'kubric-cycle-lk-sift-optical-diagnostic-v4';
const SCOPES = {media:'one_video_request_with_ordinary_moderation_and_cleanup',
  agent:'one_canonical_model_agent_call_with_cleanup'};
const ROLES = new Set(['master','data_developer','training_developer','evaluation_developer',
  'data_verifier','training_verifier','evaluation_verifier']);
const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const validID = v => typeof v === 'string' && ID.test(v);
const text = (v, n) => typeof v === 'string' && v.length > 0 && v.length <= n && !/[\x00-\x1f\x7f]/.test(v);
const hash = data => crypto.createHash('sha256').update(data).digest('hex');
export class VerificationError extends Error { constructor(code) {super(code); this.code = code;} }
function requireThat(ok, code) {if (!ok) throw new VerificationError(code);}
const normalize = value => value.replace(/\s+/g,' ').trim();
export const readable = value => value.replaceAll('_',' ');
export const canonical = value => JSON.stringify(value, (_, v) => object(v)
  ? Object.fromEntries(Object.entries(v).sort(([a],[b]) => a.localeCompare(b))) : v);

export function webOrigin(value) {
  let url; try {url = new URL(value);} catch {throw new VerificationError('INVALID_LOOPBACK_URL');}
  requireThat(['http:','https:'].includes(url.protocol) && ['127.0.0.1','localhost','[::1]'].includes(url.hostname)
    && !url.username && !url.password && url.pathname === '/' && !url.search && !url.hash, 'INVALID_LOOPBACK_URL');
  return url.origin;
}

export function parseArguments(argv) {
  const options = {timeoutSeconds:90, screenshot:false, maxFeedPages:8,
    playwrightPackage:path.join(ROOT,'apps/web/package.json')};
  const fields = {'--session-profile':'sessionProfile','--workspace':'workspace',
    '--experiment':'experiment','--web-url':'webURL','--output':'output',
    '--playwright-package':'playwrightPackage','--timeout-seconds':'timeoutSeconds',
    '--max-feed-pages':'maxFeedPages'};
  const seen = new Set();
  for (let i=0; i<argv.length; i++) {
    const flag=argv[i]; requireThat(!seen.has(flag),'DUPLICATE_OPTION'); seen.add(flag);
    if (flag === '--screenshot') {options.screenshot=true; continue;}
    requireThat(Object.hasOwn(fields,flag) && i+1<argv.length && !argv[i+1].startsWith('--'),'INVALID_ARGUMENT');
    options[fields[flag]]=argv[++i];
  }
  for (const key of ['sessionProfile','workspace','experiment','webURL','output']) requireThat(options[key],'REQUIRED_ARGUMENT');
  requireThat(ID.test(options.workspace) && ID.test(options.experiment),'INVALID_SCOPE_ID');
  options.origin=webOrigin(options.webURL);
  for (const [key, min, max] of [['timeoutSeconds',15,180],['maxFeedPages',1,20]]) {
    requireThat(/^[0-9]+$/.test(String(options[key])),'INVALID_FINITE_LIMIT');
    options[key]=Number(options[key]); requireThat(Number.isSafeInteger(options[key]) && options[key]>=min && options[key]<=max,'INVALID_FINITE_LIMIT');
  }
  return options;
}

export function noLinkAncestors(filename) {
  requireThat(path.isAbsolute(filename) && path.normalize(filename)===filename,'ABSOLUTE_CANONICAL_PATH_REQUIRED');
  for (let current=filename; ; current=path.dirname(current)) {
    const info=fs.lstatSync(current); requireThat(!info.isSymbolicLink(),'SYMLINK_PATH_REJECTED');
    if (current===path.dirname(current)) break;
  }
}

export function readSession(filename, workspace) {
  noLinkAncestors(filename);
  const descriptor=fs.openSync(filename, fs.constants.O_RDONLY|fs.constants.O_NOFOLLOW|fs.constants.O_NONBLOCK);
  let raw;
  try {
    const before=fs.fstatSync(descriptor,{bigint:true});
    requireThat(before.isFile() && before.uid===BigInt(process.getuid()) && before.nlink===1n
      && (before.mode&0o077n)===0n && before.size>0n && before.size<=65536n,'SESSION_PRIVATE_REGULAR_FILE_REQUIRED');
    const buffer=Buffer.alloc(65537); const size=fs.readSync(descriptor,buffer,0,buffer.length,0);
    const after=fs.fstatSync(descriptor,{bigint:true});
    requireThat(['dev','ino','size','mtimeNs','ctimeNs'].every(k=>before[k]===after[k]) && BigInt(size)===before.size,'SESSION_FILE_CHANGED');
    raw=buffer.subarray(0,size);
  } finally {fs.closeSync(descriptor);}
  let value; try {value=JSON.parse(raw.toString('utf8'));} catch {throw new VerificationError('SESSION_JSON_INVALID');}
  requireThat(object(value) && Object.keys(value).sort().join(',')==='csrf_token,token,user,workspaces'
    && text(value.token,4096) && value.token.length>=16 && /^[\x21-\x7e]+$/.test(value.token) && !/[;,\\\s]/.test(value.token)
    && text(value.csrf_token,4096) && object(value.user) && validID(value.user.id)
    && Array.isArray(value.workspaces) && value.workspaces.length>0 && value.workspaces.length<=100
    && value.workspaces.some(v=>object(v) && v.id===workspace),'SESSION_SCOPE_INVALID');
  return {token:value.token,userID:value.user.id};
}

export function createOutput(filename) {
  requireThat(path.isAbsolute(filename) && path.normalize(filename)===filename,'ABSOLUTE_CANONICAL_PATH_REQUIRED');
  const parent=path.dirname(filename); noLinkAncestors(parent);
  const info=fs.statSync(parent);
  requireThat(info.isDirectory() && info.uid===process.getuid() && !(info.mode&0o077),'PRIVATE_OUTPUT_PARENT_REQUIRED');
  fs.mkdirSync(filename,{mode:0o700}); fsyncDirectory(parent);
  return filename;
}
function fsyncDirectory(folder) {const fd=fs.openSync(folder,fs.constants.O_RDONLY|fs.constants.O_DIRECTORY|fs.constants.O_NOFOLLOW);try{fs.fsyncSync(fd);}finally{fs.closeSync(fd);}}
export function writeOnce(folder,name,bytes) {
  requireThat(['verification.json','dashboard.png'].includes(name),'OUTPUT_NAME_INVALID');
  noLinkAncestors(folder); const info=fs.statSync(folder);
  requireThat(info.isDirectory() && info.uid===process.getuid() && !(info.mode&0o077),'PRIVATE_OUTPUT_REQUIRED');
  const fd=fs.openSync(path.join(folder,name),fs.constants.O_WRONLY|fs.constants.O_CREAT|fs.constants.O_EXCL|fs.constants.O_NOFOLLOW,0o600);
  try {fs.writeFileSync(fd,bytes);fs.fsyncSync(fd);} finally {fs.closeSync(fd);}
  fsyncDirectory(folder);
}

/** Media requests are cancelled before network; writes/foreign requests fail. */
export function requestPolicy(origin, method, address, resourceType='other') {
  let url;try{url=new URL(address);}catch{return {allow:false,fatal:true,reason:'INVALID_NETWORK_URL'};}
  if (!['http:','https:'].includes(url.protocol) || url.origin!==origin || url.username || url.password)
    return {allow:false,fatal:true,reason:'FOREIGN_ORIGIN'};
  if (!['GET','HEAD'].includes(method)) return {allow:false,fatal:true,reason:'WRITE_ATTEMPT'};
  let pathname;try{pathname=decodeURIComponent(url.pathname);}catch{return {allow:false,fatal:true,reason:'INVALID_NETWORK_PATH'};}
  if (resourceType==='media' || /^\/v1\/assets(?:\/|$)/.test(pathname)
    || /^\/v1\/model-lab\/.+\/(artifacts|review-packet)(?:\/|$)/.test(pathname)
    || /\/(download-content|download|preview|stream)(?:\/|$)/.test(pathname))
    return {allow:false,fatal:false,reason:'PROTECTED_MEDIA_DISABLED'};
  return {allow:true,fatal:false,reason:null};
}

/** Never follow a redirect, including redirects hidden inside route.continue. */
export async function relayReadOnlyRoute(route,origin,network,violations,remaining,closing=()=>false) {
  const request=route.request(),policy=requestPolicy(origin,request.method(),request.url(),request.resourceType());
  if(!policy.allow) {
    if(policy.fatal){violations.push(policy.reason);if(policy.reason==='WRITE_ATTEMPT')network.write_attempts++;
      if(policy.reason==='FOREIGN_ORIGIN')network.foreign_origin_attempts++;}
    else network.protected_media_requests_cancelled++;
    await route.abort('blockedbyclient').catch(()=>{});return;
  }
  network.allowed_get_head++;
  try {
    // Relay the genuine original response verbatim. No fixture/modified body.
    const response=await route.fetch({maxRedirects:0,maxRetries:0,timeout:remaining()});
    if(response.status()>=300 && response.status()<400 && response.status()!==304) {
      violations.push('REDIRECT_ATTEMPT');network.redirects_blocked++;
      await route.abort('blockedbyclient').catch(()=>{});return;
    }
    await route.fulfill({response});
  } catch {
    // Closing our context may cancel an otherwise allowed in-flight GET.
    if(!closing())violations.push('NETWORK_RELAY_FAILED');
    await route.abort('blockedbyclient').catch(()=>{});
  }
}

export function phaseSummary(value) {
  requireThat(object(value) && value.schema_version==='tulshe-model-lab-phase-summary-v1'
    && ['recorded','unrecorded'].includes(value.status) && Array.isArray(value.records) && value.records.length<=11
    && ['quality_qualified','gpu_busy_measured','operating_cost_measured'].every(k=>value[k]===false)
    && (value.status==='unrecorded')===(value.records.length===0),'PHASE_SUMMARY_INVALID');
  const rows=value.records.map(row=>{
    requireThat(object(row) && Object.hasOwn(SCOPES,row.phase) && text(row.label,200) && row.scope===SCOPES[row.phase]
      && ['measured','pending','unavailable'].includes(row.status) && row.budget_qualified===false
      && (row.phase==='agent' ? ROLES.has(row.role) && row.variant===null : row.role===null && ['baseline','candidate'].includes(row.variant))
      && (row.status==='measured' ? typeof row.wall_seconds==='number' && Number.isFinite(row.wall_seconds)
        && row.wall_seconds>0 && row.wall_seconds<=7200 : row.wall_seconds===null),'PHASE_ROW_INVALID');
    return Object.fromEntries(['phase','label','role','variant','status','wall_seconds','scope','budget_qualified'].map(k=>[k,row[k]]));
  });
  return {schema_version:value.schema_version,status:value.status,records:rows,quality_qualified:false,gpu_busy_measured:false,operating_cost_measured:false};
}
export function phaseCells(row) {
  const states={measured:'Recorded',pending:'Waiting for confirmation',unavailable:'Unavailable'};
  return [row.label,states[row.status],row.wall_seconds===null?'Not recorded':row.wall_seconds<.01?'<0.01 s':`${row.wall_seconds.toFixed(2)} s`,readable(row.scope)];
}
export function cameraDiagnostics(value, campaignID) {
  requireThat(object(value) && value.campaign_id===campaignID && Number.isSafeInteger(value.head_epoch) && value.head_epoch>=1
    && ['scientific_training_admitted','techniques_completed','quality_qualified','release_qualified'].every(k=>value[k]===false)
    && Array.isArray(value.metric_diagnostics) && value.metric_diagnostics.length<=32,'ENGINEERING_SUMMARY_INVALID');
  const rows=value.metric_diagnostics.map(row=>{
    requireThat(object(row) && SHA.test(row.report_sha256) && SHA.test(row.content_sha256) && text(row.method_id,200)
      && row.scope==='primary-camera-command' && row.qualified===false && Array.isArray(row.blockers) && row.blockers.length>0
      && row.blockers.length<=32 && row.blockers.every(v=>text(v,240)),'NEGATIVE_DIAGNOSTIC_REQUIRED');
    return Object.fromEntries(['report_sha256','content_sha256','method_id','scope','qualified','blockers'].map(k=>[k,row[k]]));
  });
  requireThat(new Set(rows.map(v=>v.report_sha256)).size===rows.length && new Set(rows.map(v=>v.content_sha256)).size===rows.length,'DUPLICATE_DIAGNOSTIC');
  for (const report of V4_REPORTS) requireThat(rows.some(row=>row.report_sha256===report && row.method_id===V4_METHOD),'BOTH_V4_REPORTS_REQUIRED');
  return rows;
}
export function diagnosticText(row) {return normalize(`${row.method_id}: Qualification pending or failed ${row.blockers.map(readable).join(' ')}`);}

async function fetchJSON(page, origin, pathname, workspace, timeout) {
  requireThat(requestPolicy(origin,'GET',new URL(pathname,origin).href).allow,'VERIFIER_API_PATH_FORBIDDEN');
  const result=await page.evaluate(async ({pathname,workspace,timeout})=>{
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);
    try {
      const response=await fetch(pathname,{method:'GET',credentials:'include',redirect:'error',cache:'no-store',
        headers:{'X-Workspace-ID':workspace},signal:controller.signal});
      if(!response.ok) return {ok:false};
      if(!response.headers.get('content-type')?.includes('application/json')) return {ok:false};
      const reader=response.body.getReader(),chunks=[];let size=0;
      try {for(;;){const value=await reader.read();if(value.done)break;size+=value.value.length;
        if(size>4*1024*1024){await reader.cancel();return {ok:false};}chunks.push(value.value);}}
      finally{reader.releaseLock();}
      const raw=new Uint8Array(size);let position=0;for(const chunk of chunks){raw.set(chunk,position);position+=chunk.length;}
      return {ok:true,value:JSON.parse(new TextDecoder().decode(raw))};
    } finally {clearTimeout(timer);}
  },{pathname,workspace,timeout});
  requireThat(result.ok,'LIVE_API_RESPONSE_UNAVAILABLE');return result.value;
}

async function verifyPhaseUI(page, summary) {
  const panel=page.getByRole('region',{name:'Recorded execution time',exact:true});await panel.waitFor({state:'visible'});
  requireThat(await panel.getByText('Wall time includes queueing and CPU work.',{exact:false}).isVisible(),'PHASE_SCOPE_NOTICE_MISSING');
  requireThat(await panel.getByText('Execution timing does not qualify model quality, the campaign budget or a release.',{exact:true}).isVisible(),'PHASE_QUALIFICATION_NOTICE_MISSING');
  if(summary.status==='unrecorded') {
    requireThat(await panel.getByText('No prospective timing was collected for this experiment.',{exact:true}).isVisible()
      && await panel.locator('tbody tr').count()===0,'UNRECORDED_UI_MISMATCH');
  } else {
    const rows=panel.locator('tbody tr');requireThat(await rows.count()===summary.records.length,'PHASE_UI_ROW_COUNT');
    for(let i=0;i<summary.records.length;i++) {
      const actual=(await rows.nth(i).locator('th,td').allTextContents()).map(normalize);
      requireThat(canonical(actual)===canonical(phaseCells(summary.records[i]).map(normalize)),'PHASE_UI_ROW_MISMATCH');
    }
  }
}

async function closeBounded(action, milliseconds=5000) {
  let timer;try{return await Promise.race([Promise.resolve().then(action).then(()=>true,()=>false),new Promise(resolve=>{timer=setTimeout(()=>resolve(false),milliseconds);})]);}
  finally{clearTimeout(timer);}
}
export async function cleanupBrowser(context,browser,server) {
  if(context)await closeBounded(()=>context.close());
  if(browser)await closeBounded(()=>browser.close());
  if(server)await closeBounded(()=>server.close());
  let child;try{child=server?.process();}catch{return false;}
  if(child && child.exitCode===null && child.signalCode===null) {
    try {
      child.kill('SIGTERM');await closeBounded(()=>new Promise(resolve=>child.once('exit',resolve)),3000);
      if(child.exitCode===null && child.signalCode===null){child.kill('SIGKILL');await closeBounded(()=>new Promise(resolve=>child.once('exit',resolve)),3000);}
    }catch{return false;}
  }
  return !child || child.exitCode!==null || child.signalCode!==null;
}

export async function verify(options) {
  const session=readSession(options.sessionProfile,options.workspace),folder=createOutput(options.output);
  const result={schema_version:'tulshe-readonly-dashboard-verification-v1',at_utc:new Date().toISOString(),
    passed:false,read_only:true,actual_http_backend:true,http_fixtures:false,local_existing_session:true,
    authentic_identity_qualification_claimed:false,workspace_id:options.workspace,existing_experiment_id:options.experiment,
    web_origin:options.origin,verifier_sha256:hash(fs.readFileSync(HERE)),application_source_commit_verified:false,
    quality_qualified:false,release_qualified:false,network:{allowed_get_head:0,write_attempts:0,foreign_origin_attempts:0,
    protected_media_requests_cancelled:0,local_websockets_disabled:0,redirects_blocked:0},browser_cleanup_confirmed:false};
  const violations=[];let context,browser,server,stage='launch',closing=false;const deadline=performance.now()+options.timeoutSeconds*1000;
  const remaining=()=>{requireThat(performance.now()<deadline,'VERIFICATION_DEADLINE');return Math.min(15000,deadline-performance.now());};
  const guard=()=>{requireThat(violations.length===0,'READ_ONLY_NETWORK_GUARD_FAILED');remaining();};
  try {
    const {chromium}=createRequire(path.resolve(options.playwrightPackage))('@playwright/test');
    server=await chromium.launchServer({headless:true,host:'127.0.0.1',port:0,timeout:remaining(),args:['--disable-gpu','--disable-dev-shm-usage']});
    browser=await chromium.connect(server.wsEndpoint(),{timeout:remaining()});
    context=await browser.newContext({viewport:{width:1440,height:1050},serviceWorkers:'block',acceptDownloads:false});
    context.setDefaultTimeout(remaining());context.setDefaultNavigationTimeout(remaining());
    await context.route('**/*',route=>relayReadOnlyRoute(route,options.origin,result.network,violations,remaining,()=>closing));
    requireThat(typeof context.routeWebSocket==='function','BROWSER_WEBSOCKET_GUARD_REQUIRED');
    await context.routeWebSocket('**/*',async socket=>{
      const url=new URL(socket.url()),protocol=url.protocol==='wss:'?'https:':'http:';
      if(!['ws:','wss:'].includes(url.protocol) || url.username || url.password || protocol+'//'+url.host!==options.origin){violations.push('FOREIGN_ORIGIN');result.network.foreign_origin_attempts++;}
      else result.network.local_websockets_disabled++;
      await socket.close({code:1000,reason:'Read-only observer disables websocket transport'});
    });
    await context.addCookies([{name:'tulshe_session',value:session.token,url:options.origin,httpOnly:true,
      secure:options.origin.startsWith('https:'),sameSite:'Lax'}]);
    await context.addInitScript(({workspace,user})=>sessionStorage.setItem(`tulshe:workspace:${user}`,workspace),
      {workspace:options.workspace,user:session.userID});
    const page=await context.newPage();page.on('download',download=>{violations.push('DOWNLOAD_ATTEMPT');void download.cancel();});
    stage='navigation';await page.goto(options.origin+'/#/model-lab',{waitUntil:'domcontentloaded',timeout:remaining()});
    await page.getByRole('heading',{name:'Model lab',exact:true}).waitFor({state:'visible',timeout:remaining()});guard();
    stage='live_api';
    const me=await fetchJSON(page,options.origin,'/v1/me',options.workspace,remaining());
    requireThat(me.user?.id===session.userID && me.workspaces?.some(v=>v.id===options.workspace),'LIVE_SESSION_SCOPE_CHANGED');
    const detailPath='/v1/model-lab/experiments/'+encodeURIComponent(options.experiment);
    const detail=await fetchJSON(page,options.origin,detailPath,options.workspace,remaining());
    requireThat(detail.id===options.experiment,'LIVE_EXPERIMENT_SCOPE_CHANGED');
    const summary=phaseSummary(detail.phase_timings);
    const curriculum=await fetchJSON(page,options.origin,'/v1/model-lab/curriculum',options.workspace,remaining());
    const campaign=curriculum.stages?.find(v=>v.id==='kubric5d-tiny-v1')?.campaign;
    requireThat(campaign && validID(campaign.id),'CURRENT_CAMERA_CAMPAIGN_REQUIRED');
    const engineeringPath='/v1/model-lab/curriculum/campaigns/'+encodeURIComponent(campaign.id)+'/engineering';
    const engineering=await fetchJSON(page,options.origin,engineeringPath,options.workspace,remaining());
    const diagnostics=cameraDiagnostics(engineering,campaign.id);guard();
    stage='selected_experiment';
    // The container is a labelled div, so select the literal aria label.
    const container=page.locator('[aria-label="Recorded experiments"]');
    await container.waitFor({state:'visible',timeout:remaining()});
    let button=container.getByRole('button').filter({has:page.getByText(options.experiment,{exact:true})});
    for(let count=1;await button.count()===0 && count<options.maxFeedPages;count++) {
      const more=page.getByRole('button',{name:'Load more experiments',exact:true});requireThat(await more.count()===1,'EXPERIMENT_NOT_IN_BOUNDED_FEED');
      const loaded=page.waitForResponse(response=>response.url().startsWith(options.origin+'/v1/model-lab/experiments?')&&response.request().method()==='GET',{timeout:remaining()});
      await more.click();await loaded;await page.waitForTimeout(50);guard();
    }
    requireThat(await button.count()===1,'EXPERIMENT_NOT_IN_BOUNDED_FEED');await button.click();
    await page.getByRole('heading',{name:'Experiment '+options.experiment,exact:true}).waitFor({state:'visible',timeout:remaining()});
    await verifyPhaseUI(page,summary);guard();
    stage='camera_panel';
    const cameraSummary=page.locator('summary').filter({hasText:/^Recorded engineering verification$/});
    await cameraSummary.waitFor({state:'visible',timeout:remaining()});
    requireThat(await cameraSummary.count()===1,'CAMERA_PANEL_AMBIGUOUS');
    const details=cameraSummary.locator('..');
    if(!await details.evaluate(node=>node.open))await details.locator('summary').click();
    const list=details.getByRole('heading',{name:'Camera diagnostics',exact:true}).locator('xpath=following-sibling::ul[1]');
    await list.waitFor({state:'visible',timeout:remaining()});
    const rows=list.locator(':scope > li');requireThat(await rows.count()===diagnostics.length,'CAMERA_UI_ROW_COUNT');
    for(let i=0;i<diagnostics.length;i++)requireThat(normalize(await rows.nth(i).innerText())===diagnosticText(diagnostics[i]),'CAMERA_UI_ROW_MISMATCH');
    stage='stability';
    const after=await fetchJSON(page,options.origin,detailPath,options.workspace,remaining());
    const afterEngineering=await fetchJSON(page,options.origin,engineeringPath,options.workspace,remaining());
    requireThat(canonical(phaseSummary(after.phase_timings))===canonical(summary),'PHASE_CHANGED_DURING_OBSERVATION');
    requireThat(canonical(cameraDiagnostics(afterEngineering,campaign.id))===canonical(diagnostics),'CAMERA_CHANGED_DURING_OBSERVATION');guard();
    result.existing_experiment_status=detail.status;result.campaign_id=campaign.id;result.phase_timings=summary;
    result.phase_panel_matches_live_api=true;result.camera_diagnostics=diagnostics;result.camera_ui_rows_match_live_api=true;
    result.both_exact_v4_report_ids_verified_in_api=true;result.report_hashes_displayed_in_ui=false;
    result.camera_identity_display_scope='Distinct report hashes verified in API; ordered method/negative-status/blocker rows matched in UI.';
    if(options.screenshot){const png=await page.screenshot({fullPage:true,timeout:remaining()});requireThat(png.length<=20*1024*1024,'SCREENSHOT_TOO_LARGE');
      writeOnce(folder,'dashboard.png',png);result.screenshot_sha256=hash(png);}
    guard();result.passed=true;
  } catch(error) {result.error_code=error instanceof VerificationError?error.code:'BROWSER_OBSERVATION_FAILED';result.failure_stage=stage;}
  finally {closing=true;result.browser_cleanup_confirmed=await cleanupBrowser(context,browser,server);
    if(!result.browser_cleanup_confirmed){result.passed=false;result.error_code='BROWSER_CLEANUP_UNCONFIRMED';}
    if(violations.length){result.passed=false;result.error_code='READ_ONLY_NETWORK_GUARD_FAILED';}
    result.blocked_violations=[...new Set(violations)];result.completed_at_utc=new Date().toISOString();
    writeOnce(folder,'verification.json',Buffer.from(JSON.stringify(result,null,2)+'\n'));}
  return result;
}

if(process.argv[1] && path.resolve(process.argv[1])===HERE) {
  try {
    const result=await verify(parseArguments(process.argv.slice(2)));
    // No credential/header/body/console dump, including on failure.
    console.log(JSON.stringify({passed:result.passed,error_code:result.error_code??null,
      browser_cleanup_confirmed:result.browser_cleanup_confirmed}));
    if(!result.passed)process.exitCode=1;
  } catch(error) {console.error(JSON.stringify({passed:false,error_code:error instanceof VerificationError?error.code:'VERIFIER_SETUP_FAILED'}));process.exitCode=1;}
}
