// Independent direct-create acceptance against the live app and local API.
// Controlled401/402/409 and lost-ack responses are explicitly labeled fixtures.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {mkdirSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const playwright=require('@playwright/test');
const {expect}=playwright;
const engine=process.env.TULSHE_BROWSER??'chromium';
assert.ok(['chromium','firefox','webkit'].includes(engine),'TULSHE_BROWSER must name an installed Playwright engine');
const AxeBuilder=require('@axe-core/playwright').default;
const base=process.env.TULSHE_WEB_URL??'http://127.0.0.1:5173';
const filter=process.env.TULSHE_Q9_FILTER??'';
const out=path.join(root,'artifacts/verification/q9',engine);
mkdirSync(out,{recursive:true});
const sha=execFileSync('git',['rev-parse','HEAD'],{cwd:root,encoding:'utf8'}).trim();
const sourceChanges=execFileSync('git',['status','--porcelain','--','.',':!artifacts/verification'],{cwd:root,encoding:'utf8'}).trim().split('\n').filter(Boolean);
const dirty=sourceChanges.length>0;
let browser;
try{browser=await playwright[engine].launch({headless:true,...(process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH?{executablePath:process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH}:{})});}
catch(error){
 const report={packet:'Q9 browser launch',candidate_sha:sha,dirty_source:dirty,source_changes:sourceChanges,browser:engine,status:'BLOCKED',error:String(error).slice(0,16000)};
 writeFileSync(path.join(out,'launch.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));process.exit(2);
}
const results=[];
const prompt=page=>page.getByLabel('Prompt',{exact:true});
const details=page=>page.getByRole('region',{name:'Creation details',exact:true});
const create=page=>page.getByRole('region',{name:'Creation studio',exact:true}).getByRole('button',{name:/^(Create|Retry creation)$/,exact:true});
const isPost=(request,endpoint)=>request.method()==='POST'&&new URL(request.url()).pathname===endpoint;
const sleep=milliseconds=>new Promise(resolve=>setTimeout(resolve,milliseconds));

async function connect(page,user='Alice Owner · Alpha'){
  await page.goto(base);
  await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
  await page.getByRole('button',{name:user,exact:true}).click();
  await expect(page.getByLabel('Model',{exact:true})).toHaveValue('auto');
  await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
}
async function readyText(page,value='Q9 direct-create synthetic text fixture.',fixture=true){
  if(fixture)await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
  await prompt(page).fill(value);
  await expect(details(page)).toContainText('20 credits',{timeout:10000});
  await expect(create(page)).toBeEnabled({timeout:10000});
}
async function run(name,fn){
  if(filter&&!name.includes(filter))return;
  const context=await browser.newContext({viewport:{width:1280,height:900}});
  const page=await context.newPage();
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  try{await fn(page);assert.deepEqual(errors,[]);results.push({name,status:'PASS'});}
  catch(error){results.push({name,status:'FAIL',error:String(error)});await page.screenshot({path:path.join(out,`${name}-failure.png`),fullPage:true});}
  finally{await context.close();}
}

try{
 await run('dropdown-auto-default-and-inline-price',async page=>{
   await connect(page);
   const modes=page.getByLabel('Creation type',{exact:true});
   assert.deepEqual(await modes.locator('option').allTextContents(),['Texts','Music','Images','Videos','Research']);
   assert.deepEqual(await page.getByLabel('Task difficulty',{exact:true}).locator('option').allTextContents(),['Simple','Standard','Advanced']);
   await expect(page.getByLabel('Task difficulty',{exact:true})).toHaveValue('standard');
   await expect(page.getByRole('button',{name:/^Review/})).toHaveCount(0);
   await expect(page.getByRole('dialog')).toHaveCount(0);
   await readyText(page,'Q9 direct-create synthetic text fixture.',false);
   await expect(details(page)).toContainText(/Qwen|text/i);
   await expect(details(page)).toContainText(/fixture|development|CPU|unqualified/i);
   await page.screenshot({path:path.join(out,'direct-create-desktop.png'),fullPage:true});
 });
 await run('difficulty-and-explicit-override-follow-server-route',async page=>{
   await connect(page);
   await page.getByLabel('Creation type',{exact:true}).selectOption('video');
   await page.getByLabel('Task difficulty',{exact:true}).selectOption('advanced');
   await prompt(page).fill('An independent synthetic audiovisual scene.');
   const feedResponse=await page.request.get(base+'/v1/capabilities',{headers:{'X-Workspace-ID':'workspace_alpha'}});
   assert.equal(feedResponse.status(),200);const feed=await feedResponse.json();
   const preview=feed.routing.auto_routes.find(row=>row.mode_group==='video'&&row.task_type==='video'&&row.difficulty==='advanced');
   const cap=feed.capabilities.find(row=>row.id===preview.capability_id);assert.ok(cap&&!cap.external);
   await expect(details(page)).toContainText(`${cap.price_credits} credits`,{timeout:10000});
   await expect(details(page)).toContainText(cap.name);
   await page.getByLabel('Model',{exact:true}).selectOption('video-draft');
   await expect(details(page)).toContainText('225 credits',{timeout:10000});
   await expect(details(page)).toContainText(/Draft video/i);
   await expect(page.getByLabel('Model',{exact:true})).toHaveValue('video-draft');
 });
 await run('explicit-music-subtask-is-not-replaced-by-song-default',async page=>{
   await connect(page);
   await page.getByLabel('Creation type',{exact:true}).selectOption('music');
   await page.getByLabel('Model',{exact:true}).selectOption('speech-standard');
   await prompt(page).fill('A short independent synthetic narration fixture.');
   await expect(details(page)).toContainText('60 credits',{timeout:10000});
   await expect(details(page)).toContainText(/Speech/i);
   await expect(create(page)).toBeEnabled({timeout:10000});
   await expect(page.getByLabel('Model',{exact:true})).toHaveValue('speech-standard');
 });
 await run('explicit-model-identity-drift-cannot-admit-under-old-selection',async page=>{
   await connect(page);
   await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
   await readyText(page,'Q9 explicit model identity must remain pinned.');
   let admissions=0;
   await page.route('**/v1/quotes',async route=>{
     const response=await route.fetch(),value=await response.json();
     await route.fulfill({response,json:{...value,model_id:'unexpected-model-for-selected-capability'}});
   });
   await page.route('**/v1/jobs',async route=>{
     if(!isPost(route.request(),'/v1/jobs'))return route.continue();
     admissions++;await route.fulfill({status:422,json:{error:{code:'test_guard',message:'Independent fixture blocked an unexpected model admission.'}}});
   });
   await create(page).click();
   await expect(prompt(page)).toBeEnabled({timeout:10000});
   await expect(create(page)).toBeEnabled({timeout:10000});
   await create(page).click();
   await expect(prompt(page)).toBeEnabled({timeout:10000});
   assert.equal(admissions,0,'A second Create admitted a changed model_id while the dropdown still named the old model');
   await expect(page.getByLabel('Model',{exact:true})).toHaveValue('text-standard');
 });
 await run('changed-terms-pause-admission-and-edit-invalidates-quote',async page=>{
   await connect(page);await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
   let release,requested;const requestedGate=new Promise(resolve=>requested=resolve);
   const held=new Promise(resolve=>release=resolve);let admissionCalls=0;const quoteBodies=[];
   page.on('request',request=>{if(isPost(request,'/v1/jobs'))admissionCalls++;});
   await page.route('**/v1/quotes',async route=>{
     quoteBodies.push(route.request().postDataJSON());
     if(route.request().postDataJSON().input.prompt==='Q9 original draft held quote'){
       const response=await route.fetch();const value=await response.json();requested();await held;
       try{await route.fulfill({response,json:{...value,max_credits:777}});}catch{};
     }else await route.continue();
   });
   await prompt(page).fill('Q9 original draft held quote');
   await create(page).click();
   await Promise.race([requestedGate,sleep(10000).then(()=>{throw Error('No internal quote requested');})]);
   await expect(prompt(page)).toBeDisabled();
   release();
   await expect(details(page)).toContainText('777 credits',{timeout:10000});
   assert.equal(admissionCalls,0,'Changed quote terms were admitted without an updated visible maximum');
   await prompt(page).fill('Q9 replacement draft must own the quote');
   await expect(details(page)).toContainText('20 credits',{timeout:10000});
   await expect(create(page)).toBeEnabled({timeout:10000});
   await expect(details(page)).not.toContainText('777');
   await expect(prompt(page)).toHaveValue('Q9 replacement draft must own the quote');
   await expect(page.getByRole('dialog')).toHaveCount(0);
   await create(page).click();
   await expect(page.getByRole('region',{name:'Job result',exact:true})).toBeVisible({timeout:15000});
   assert.equal(quoteBodies.length,2);
   assert.equal(quoteBodies[1].input.prompt,'Q9 replacement draft must own the quote');
   assert.equal(admissionCalls,1);
 });
 await run('one-action-and-rapid-repeat-admit-one-job',async page=>{
   await connect(page);await readyText(page,'Q9 rapid direct creation fixture.');
   const attempts=[];let observedJob;
   await page.route('**/v1/jobs',async route=>{
     if(!isPost(route.request(),'/v1/jobs'))return route.continue();
     attempts.push({body:route.request().postDataJSON(),key:route.request().headers()['idempotency-key']});
     const response=await route.fetch();observedJob=await response.json();await route.fulfill({response});
   });
   await create(page).evaluate(button=>{button.click();button.click();});
   await expect(page.getByRole('region',{name:'Job result',exact:true})).toBeVisible({timeout:15000});
   assert.ok(attempts.length>=1);
   assert.equal(new Set(attempts.map(a=>JSON.stringify(a))).size,1,'Rapid retries changed quote or idempotency key');
   assert.ok(attempts[0].key&&attempts[0].body.quote_id&&observedJob.id);
   await expect(page.getByRole('dialog')).toHaveCount(0);
 });
 await run('lost-admission-ack-retries-original-quote-and-key',async page=>{
   await connect(page);await readyText(page,'Q9 accepted submission loses its transport acknowledgement.');
   const attempts=[],jobs=[];
   await page.route('**/v1/jobs',async route=>{
     if(!isPost(route.request(),'/v1/jobs'))return route.continue();
     attempts.push({body:route.request().postDataJSON(),key:route.request().headers()['idempotency-key']});
     const response=await route.fetch();jobs.push(await response.json());
     if(attempts.length===1)return route.abort('timedout');
     await route.fulfill({response});
   });
   await create(page).click();
   await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeEnabled({timeout:10000});
   await expect(prompt(page)).toHaveValue('Q9 accepted submission loses its transport acknowledgement.');
   await page.getByRole('button',{name:'Retry creation',exact:true}).click();
   await expect(page.getByRole('region',{name:'Job result',exact:true})).toBeVisible({timeout:15000});
   assert.equal(attempts.length,2);
   assert.deepEqual(attempts[0],attempts[1]);
   assert.equal(jobs[0].id,jobs[1].id);
 });
 await run('stale-quote-preserves-draft-and-requires-fresh-inline-cost',async page=>{
   await connect(page);const value='Q9 stale quote keeps this private draft.';await readyText(page,value);
   let attempts=0;
   await page.route('**/v1/jobs',async route=>{
     if(!isPost(route.request(),'/v1/jobs'))return route.continue();
     attempts++;
     await route.fulfill({status:409,json:{error:{code:'stale_quote',message:'The inline quote expired; refresh its cost.'}}});
   });
   await create(page).click();await expect(page.getByRole('alert')).toBeVisible();
   await expect(prompt(page)).toHaveValue(value);await sleep(700);
   assert.equal(attempts,1,'Stale quote caused an unrequested admission retry');
   await expect(page.getByRole('dialog')).toHaveCount(0);
 });
 await run('insufficient-credit-error-keeps-editable-draft',async page=>{
   await connect(page);const value='Q9 shared wallet raced with another device.';await readyText(page,value);
   await page.route('**/v1/jobs',async route=>{
     if(!isPost(route.request(),'/v1/jobs'))return route.continue();
     await route.fulfill({status:402,json:{error:{code:'insufficient_credits',message:'Your eligible balance cannot fund this quote.'}}});
   });
   await create(page).click();await expect(page.getByRole('alert')).toContainText('balance');
   await expect(prompt(page)).toHaveValue(value);await expect(prompt(page)).toBeEnabled();
   await expect(page.getByRole('dialog')).toHaveCount(0);
 });
 await run('expired-session-masks-and-restores-scoped-draft',async page=>{
   await connect(page);const value='Q9 masked private draft restored only after account verification.';
   await page.route('**/v1/quotes',route=>route.fulfill({status:401,json:{error:{code:'unauthenticated',message:'Synthetic session expired'}}}));
   await prompt(page).fill(value);
   await create(page).click();
   await expect(page.getByRole('button',{name:'Connect workspace',exact:true})).toBeVisible({timeout:10000});
   await expect(prompt(page)).toHaveValue('');
   await page.unroute('**/v1/quotes');
   await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
   await page.getByRole('button',{name:'Alice Owner · Alpha',exact:true}).click();
   await expect(prompt(page)).toHaveValue(value);
 });
 await run('keyboard-mobile-reflow-and-accessibility',async page=>{
   await connect(page);await readyText(page);
   await page.setViewportSize({width:390,height:844});
   assert.ok(await page.locator('body').evaluate(body=>body.scrollWidth)<=390);
   await page.getByLabel('Creation type',{exact:true}).focus();
   await page.keyboard.press('ArrowDown');await page.keyboard.press('Enter');
   await expect(page.getByLabel('Creation type',{exact:true})).toHaveValue('music');
   await expect(details(page)).toContainText('50 credits',{timeout:10000});
   await expect(create(page)).toBeEnabled({timeout:10000});
   const scan=await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();
   assert.deepEqual(scan.violations,[]);
   await page.screenshot({path:path.join(out,'direct-create-mobile.png'),fullPage:true});
 });
}finally{await browser.close();}

const report={packet:'Q9 browser',candidate_sha:sha,dirty_source:dirty,source_changes:sourceChanges,source_commit_end:execFileSync('git',['rev-parse','HEAD'],{cwd:root,encoding:'utf8'}).trim(),operator_reported_api_source:process.env.TULSHE_API_RUNTIME_SHA??null,suite_filter:filter||null,timestamp_utc:new Date().toISOString(),browser:engine,base_url:base,profile:'Server-owned Auto metadata; explicit PostgreSQL-backed CPU fixtures for submission/recovery; injected transport/error responses',results,live_model_quality:'NOT QUALIFIED',native_device:'NOT RUN'};
writeFileSync(path.join(out,filter?`browser-${filter.replace(/[^a-z0-9-]/gi,'')}.json`:'browser.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify(report,null,2));
process.exitCode=results.some(result=>result.status==='FAIL')?1:0;
