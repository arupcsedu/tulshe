import {test,expect,type Page} from '@playwright/test';
import {readFileSync,writeFileSync,renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_MCP_SESSIONS_FIXTURE!,'utf8'));
const headers={'X-Workspace-ID':'workspace_alpha'};
const checks:{id:string;passed:true}[]=[];
function checked(id:string){checks.push({id,passed:true});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));}
function control(values:Record<string,unknown>){const value={...JSON.parse(readFileSync(fixture.control_file,'utf8')),...values};writeFileSync(fixture.control_file+'.new',JSON.stringify(value));renameSync(fixture.control_file+'.new',fixture.control_file);}
async function evidence(page:Page){const r=await page.request.get(fixture.api+'/_fixture/evidence');expect(r.status(),await r.text()).toBe(200);return r.json();}
async function job(page:Page,id:string){const r=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers});expect(r.status(),await r.text()).toBe(200);return r.json();}
async function terminal(page:Page,id:string,state:string){await expect.poll(async()=>(await job(page,id)).state,{timeout:60000}).toBe(state);return job(page,id);}
async function login(page:Page,name:RegExp){await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await page.getByRole('button',{name}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();}
async function composer(page:Page){
 await page.getByRole('button',{name:'Create',exact:true}).first().click();await page.getByLabel('Creation type',{exact:true}).selectOption('video');
 await page.getByLabel('Model',{exact:true}).selectOption(fixture.capability_id);
 const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();
 await page.getByLabel('Duration (seconds)',{exact:true}).fill('2');
}
async function admit(page:Page,prompt:string){
 await page.getByLabel('Prompt',{exact:true}).fill(prompt);
 await page.getByRole('checkbox',{name:'Allow this provider to receive the prompt and approved assets for this job.'}).check();
 const waiting=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const r=await waiting;expect(r.status(),await r.text()).toBe(202);return r.json();
}
async function expired(page:Page,id:string){
 await expect.poll(async()=>{const e=await evidence(page);return e.client_losses.some((x:{job_id:string;expired_status?:number})=>x.job_id===id&&x.expired_status===404);},{timeout:15000}).toBe(true);
}
test('real HTTP MCP session loss preserves original supplier operations and one canonical settlement',async({browser})=>{
 const context=await browser.newContext(),page=await context.newPage();let admissions=0;
 page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST')admissions++;});
 try{
  await login(page,/^Alice /);await composer(page);await page.getByLabel('Prompt',{exact:true}).fill('A synthetic blue observatory under a clear sky.');
  const button=page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true});await expect(button).toBeDisabled();
  await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);checked('private-provider-profile-and-explicit-consent');
  const before=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  control({mode:'known',gate_submit:true,release_vendor:false,complete:false,drop_submit_reply:true});
  const first=await admit(page,'An original synthetic two-second blue observatory.');
  await expect.poll(async()=>{const e=await evidence(page);return e.inference_intents;}).toBe(1);
  expect((await job(page,first.id)).max_credits).toBe(124);expect((await evidence(page)).held_credits).toBe(124);checked('first-admission-holds-once');
  await expect.poll(async()=>{const e=await evidence(page);return e.mcp.logical_active>0&&e.mcp.http_active===0&&e.mcp.active_age_seconds>=e.mcp.policy.idle_timeout_seconds;},{timeout:15000}).toBe(true);
  expect((await evidence(page)).mcp.closing).toBe(0);checked('disconnected-active-post-is-protected');
  control({release_vendor:true});
  await expect.poll(async()=>{const value=await job(page,first.id);return value.reconciling&&value.charge_state==='reserved';},{timeout:15000}).toBe(true);
  let firstPending=await job(page,first.id);expect(firstPending.result).toBeNull();expect(firstPending.charged_credits).toBe(0);
  await expect(page.getByRole('region',{name:'Job result'})).toContainText('Checking with the provider');checked('lost-mcp-reply-preserves-reconciling-hold');
  await expired(page,first.id);expect((await evidence(page)).mock_vendor_submit_calls).toBe(1);expect((await evidence(page)).mock_vendor_cancel_calls).toBe(0);checked('idle-session-expires-without-provider-effects');
  await page.reload();firstPending=await job(page,first.id);expect(firstPending.id).toBe(first.id);expect(firstPending.quote_id).toBe(first.quote_id);expect(admissions).toBe(1);checked('reload-keeps-original-job-and-reservation');
  control({complete:true});
  await expect.poll(async()=>{const e=await evidence(page);return e.operations.some((op:{job_id:string;recovered_remote_id:string})=>op.job_id===first.id&&!!op.recovered_remote_id);},{timeout:20000}).toBe(true);
  const recovered=(await evidence(page)).operations.find((op:{job_id:string})=>op.job_id===first.id);expect(recovered.recovered_remote_id).toBe(recovered.original_remote_id);expect(recovered.mock_vendor_submit_calls).toBe(1);checked('new-session-recovers-original-supplier-operation');
  const done=await terminal(page,first.id,'completed');const asset=done.result.assets[0];expect(done.charged_credits).toBe(124);expect(asset.synthetic).toBe(true);expect(asset.decode_sandbox.full_decode).toBe(true);expect(asset.amount_minor).toBeNull();
  await expect(page.locator('video[aria-label="Generated video preview"]')).toBeVisible();
  const manifest=await page.request.get(fixture.api+'/v1/assets/'+asset.asset_id,{headers});expect(manifest.status(),await manifest.text()).toBe(200);checked('complete-output-is-decoded-and-published-once');
  await page.reload();const player=page.locator('video[aria-label="Generated video preview"]');await expect.poll(()=>player.evaluate((el:HTMLMediaElement)=>el.readyState)).toBeGreaterThanOrEqual(1);
  await player.evaluate(async(el:HTMLMediaElement)=>{el.muted=true;await el.play();});await expect.poll(()=>player.evaluate((el:HTMLMediaElement)=>el.ended),{timeout:10000}).toBe(true);
  const link=await page.request.get(fixture.api+'/v1/assets/'+asset.asset_id+'/download',{headers});expect(link.status(),await link.text()).toBe(200);
  const bytes=await page.request.get((await link.json()).url);expect(bytes.status()).toBe(200);expect(createHash('sha256').update(await bytes.body()).digest('hex')).toBe(asset.sha256);expect((await evidence(page)).mock_vendor_submit_calls).toBe(1);checked('completed-history-and-media-custody-stay-stable');
  control({mode:'known',gate_submit:false,release_vendor:true,complete:false,drop_submit_reply:true});await composer(page);const cancelled=await admit(page,'An original synthetic operation that will be cancelled after session loss.');
  await expect.poll(async()=>{const value=await job(page,cancelled.id);return value.reconciling&&value.charge_state==='reserved';},{timeout:15000}).toBe(true);await expired(page,cancelled.id);
  expect((await evidence(page)).mock_vendor_submit_calls).toBe(2);checked('second-admission-retains-one-original-operation');
  await page.getByRole('button',{name:'Cancel job',exact:true}).click();
  await expect.poll(async()=>(await evidence(page)).mock_vendor_cancel_calls,{timeout:20000}).toBe(1);
  const op=(await evidence(page)).operations.find((x:{job_id:string})=>x.job_id===cancelled.id);expect(op.cancel_remote_id).toBe(op.original_remote_id);checked('cancel-reconnect-targets-original-operation');
  const closed=await terminal(page,cancelled.id,'cancelled');expect(closed.result).toBeNull();expect(closed.charged_credits).toBe(0);expect(closed.released_credits).toBe(124);await expect(page.locator('video')).toHaveCount(0);checked('cancelled-job-refunds-once-without-output');
  const other=await browser.newContext(),bob=await other.newPage();
  try{await login(bob,/^Bob /);for(const path of ['/v1/jobs/'+first.id,'/v1/assets/'+asset.asset_id,'/v1/assets/'+asset.asset_id+'/download']){const denied=await bob.request.get(fixture.api+path,{headers:{'X-Workspace-ID':'workspace_beta'}});expect(denied.status()).toBe(404);}}
  finally{await other.close().catch(()=>{});}checked('foreign-workspace-cannot-read-job-or-media');
  const end=await evidence(page);expect(end.jobs).toHaveLength(2);expect(end.jobs.map((x:{state:string})=>x.state).sort()).toEqual(['cancelled','completed']);
  for(const [key,value] of Object.entries({total_charge:124,total_released:124,held_credits:0,inference_intents:2,settlements:2,result_events:1,token_events:0,output_assets:1,mock_vendor_submit_calls:2,real_vendor_http_calls:0,paid_calls:0,model_starts:0,gpu_calls:0,temporal_calls:0}))expect(end[key],key).toBe(value);
  const after=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();expect(before.paid_credits-after.paid_credits).toBe(124);expect(after.held_credits).toBe(0);checked('canonical-ledger-and-transport-reconcile');
 }finally{await context.close().catch(()=>{});}
});
