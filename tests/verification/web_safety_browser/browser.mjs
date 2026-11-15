// Explicit synthetic-policy UI acceptance, isolated from the shared API/policy.
import {createRequire} from 'node:module';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {createHash,randomUUID} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
process.umask(0o077);
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium,firefox,webkit,expect}=require('@playwright/test');
const engine=process.env.TULSHE_BROWSER??'chromium';
if(!['chromium','firefox','webkit'].includes(engine))throw new Error('Unknown browser engine.');
const fixture=JSON.parse(readFileSync(path.join(root,'.data/web-safety-fixture/actors.json'),'utf8'));
if(fixture.synthetic_fixture!==true||fixture.api_url!=='http://localhost:8022')throw new Error('An explicitly isolated synthetic fixture is required.');
const runID=randomUUID().slice(0,8),reviewName=`synthetic-review-${runID}.png`,rejectedName=`malformed-synthetic-${runID}.png`;
const api=fixture.api_url,base='http://localhost:5174',privateDir=path.join(root,'.data/web-safety-fixture/browser',engine+'-'+runID);
mkdirSync(privateDir,{recursive:true,mode:0o700});
const browser=await ({chromium,firefox,webkit}[engine]).launch({headless:true,...(process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH?{executablePath:process.env.TULSHE_PLAYWRIGHT_EXECUTABLE_PATH}:{})});
const context=await browser.newContext({baseURL:base}),staffContext=await browser.newContext({baseURL:base}),page=await context.newPage(),staff=await staffContext.newPage();
await context.tracing.start({screenshots:true,snapshots:true});
const started=Date.now(),cases=[];
let jobID,projectID,initialStatus;
const status=async()=>{const response=await page.request.get(api+'/__fixture__/status');expect(response.ok()).toBe(true);return response.json();};
const job=async()=>{const response=await page.request.get(api+`/v1/jobs/${jobID}`,{headers:{'X-Workspace-ID':fixture.owner.workspace}});expect(response.ok()).toBe(true);return response.json();};
async function step(title,fn){const started=Date.now();try{await fn();cases.push({title,status:'passed',duration_ms:Date.now()-started});console.log('PASS '+title);}catch(error){cases.push({title,status:'failed',duration_ms:Date.now()-started,error_class:error.name});throw error;}}
async function login(target,actor){const response=await target.request.post(api+'/v1/auth/dev-session',{data:{user_id:actor.user}});expect(response.ok()).toBe(true);await target.goto('/');await expect(target.getByLabel('Model',{exact:true})).toBeEnabled();await target.getByLabel('Model',{exact:true}).selectOption('text-standard');}
async function approve(caseID){await staff.getByRole('button',{name:'Refresh staff status',exact:true}).click();await staff.getByLabel('Safety case ID',{exact:true}).fill(caseID);await staff.getByRole('combobox',{name:'Decision',exact:true}).selectOption('allow');await staff.getByLabel('Review evidence ID',{exact:true}).fill('synthetic-browser-'+caseID);await staff.getByLabel('Decision reason',{exact:true}).fill('Explicit synthetic fixture decision for browser protocol acceptance, not human safety qualification.');const acknowledged=staff.waitForResponse(response=>new URL(response.url()).pathname===`/v1/admin/safety/${caseID}/resolve`&&response.request().method()==='POST');await staff.getByRole('button',{name:'Record safety decision',exact:true}).click();expect((await acknowledged).ok()).toBe(true);await expect(staff.getByRole('status').filter({hasText:'Safety decision recorded'})).toBeVisible();}
try{
 await login(page,fixture.owner);await login(staff,fixture.staff);initialStatus=await status();
 await staff.getByRole('button',{name:'Staff',exact:true}).click();await staff.getByRole('button',{name:'Verify local staff identity',exact:true}).click();await expect(staff.getByRole('heading',{name:'Readiness',exact:true})).toBeVisible();
 await step('held output stays private, appeal and staff allow publish the same buffered generation',async()=>{
  let posts=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')posts++;});
  await page.getByText('Options and details',{exact:true}).click();await page.getByLabel('Save to project',{exact:true}).selectOption('');
  await page.getByLabel('Prompt',{exact:true}).fill('A public synthetic sentence for isolated review and appeal acceptance '+runID+'.');
  const admission=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();const response=await admission;expect(response.ok()).toBe(true);const admitted=await response.json();jobID=admitted.id;projectID=admitted.project_id;
  await expect.poll(async()=>(await job()).state,{timeout:30000}).toBe('validating');const held=await job();expect(held.result).toBeNull();expect(held.output_text).toBe('');expect(held.charged_credits).toBe(0);
  const caseID=held.error.details.case_id,review=page.getByRole('region',{name:'Safety review'});await expect(review).toBeVisible();await expect(page.locator('.text-output')).toHaveCount(0);
  await review.getByLabel('Reason for appeal',{exact:true}).fill('This explicitly synthetic fixture is used only to check safe review and publication.');await review.getByRole('button',{name:'Submit appeal',exact:true}).click();await expect(review).toContainText('Your appeal is pending');
  const before=await status(),buffered=before.jobs.find(value=>value.id===jobID);expect(buffered.generation_count).toBe(1);expect(buffered.output_text_present).toBe(false);expect(buffered.result_present).toBe(false);expect(buffered.buffered_text_sha256).toMatch(/^[0-9a-f]{64}$/);
  await approve(caseID);await expect.poll(async()=>(await job()).state,{timeout:30000}).toBe('completed');await expect(page.locator('.text-output')).toBeVisible();
  const published=await status(),proof=published.jobs.find(value=>value.id===jobID);expect(proof.generation_count).toBe(1);expect(proof.published_text_sha256).toBe(buffered.buffered_text_sha256);expect(published.generation_count-initialStatus.generation_count).toBe(1);expect(posts).toBe(1);
  const completed=await job();expect(completed.charged_credits).toBe(20);expect(completed.charge_state).toBe('settled');
  await page.getByText('Report this result',{exact:true}).click();await page.getByLabel('Describe the issue',{exact:true}).fill('Synthetic result report used to verify the protected reporting surface.');await page.getByRole('button',{name:'Send report',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Report received'})).toBeVisible();
 });
 await step('quarantined upload metadata remains visible without bytes until a separate allowed decision',async()=>{
  await page.reload();await page.goto(`/#/projects/${projectID}`);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
  const bytes=readFileSync(path.join(root,'apps/web/tests/fixtures/synthetic-mannequin.png'));await page.getByLabel('Upload project source',{exact:true}).setInputFiles({name:reviewName,mimeType:'image/png',buffer:bytes});
  const row=page.locator('.asset-shelf article').filter({hasText:reviewName});await expect(row).toContainText(/scanning|review/);await expect(row.getByRole('button',{name:'Preview / download',exact:true})).toBeDisabled();await expect(row.getByRole('button',{name:'Add to timeline',exact:true})).toBeDisabled();
  const response=await page.request.get(api+`/v1/projects/${projectID}/assets?include_unready=true`,{headers:{'X-Workspace-ID':fixture.owner.workspace}});expect(response.ok()).toBe(true);const source=(await response.json()).items.find(value=>value.filename===reviewName);expect(source.safety_case_id).toBeTruthy();expect((await page.request.get(api+`/v1/assets/${source.id}/download`,{headers:{'X-Workspace-ID':fixture.owner.workspace}})).ok()).toBe(false);
  await row.getByRole('button',{name:'View safety review',exact:true}).click();await expect(page.getByRole('region',{name:'Safety review'})).toBeVisible();await approve(source.safety_case_id);
  await page.getByRole('button',{name:'Refresh project assets',exact:true}).click();await expect(page.getByRole('region',{name:'Safety review'})).toContainText('Status: released');await expect(row.getByRole('button',{name:'Preview / download',exact:true})).toBeEnabled();await row.getByRole('button',{name:'Preview / download',exact:true}).click();const image=page.getByRole('img',{name:'Project asset preview',exact:true});await expect.poll(()=>image.evaluate(element=>element.naturalWidth)).toBe(1024);
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();expect(createHash('sha256').update(readFileSync(await(await download).path())).digest('hex')).toBe(createHash('sha256').update(bytes).digest('hex'));
 });
 await step('malformed image rejection is listed with disabled preview and can be deleted without generation',async()=>{
  await page.getByLabel('Upload project source',{exact:true}).setInputFiles({name:rejectedName,mimeType:'image/png',buffer:Buffer.from([137,80,78,71,13,10,26,10,1,2,3])});await expect(page.getByRole('status').filter({hasText:'Upload rejected'})).toBeVisible();await page.getByRole('button',{name:'Refresh project assets',exact:true}).click();
  const row=page.locator('.asset-shelf article').filter({hasText:rejectedName});await expect(row).toContainText('rejected');await expect(row.getByRole('button',{name:'Preview / download',exact:true})).toBeDisabled();await expect(row.getByRole('button',{name:'Add to timeline',exact:true})).toBeDisabled();await row.getByRole('button',{name:'Delete asset',exact:true}).click();await row.getByRole('button',{name:'Confirm asset deletion',exact:true}).click();await expect(row).toHaveCount(0);
  const final=await status();expect(final.generation_count-initialStatus.generation_count).toBe(1);expect(final.upload_scans-initialStatus.upload_scans).toBe(1);
 });
}catch(error){await page.screenshot({path:path.join(privateDir,'failure.png'),fullPage:true});writeFileSync(path.join(privateDir,'failure.txt'),String(error.stack??error)+'\n',{mode:0o600});console.error(error.name+': '+String(error.message).split('\n')[0]);process.exitCode=1;
}finally{
 const record={engine,source_sha:execFileSync('git',['rev-parse','HEAD'],{cwd:root,encoding:'utf8'}).trim(),scope:'Explicit synthetic scanner and CPU fixture in disposable PostgreSQL schema; no shared policy or native runtime change, no moderation/human safety qualification.',cases,duration_ms:Date.now()-started,job_id:jobID};
 const output=path.join(root,'artifacts/verification/web-backend/safety-web.json');let evidence={schema_version:'1.0.0',engines:{}};try{evidence=JSON.parse(readFileSync(output,'utf8'));}catch{}evidence.engines[engine]=record;writeFileSync(output,JSON.stringify(evidence,null,2)+'\n');
 await context.tracing.stop({path:path.join(privateDir,'trace.zip')});await staffContext.close();await context.close();await browser.close();
}
