import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_EXECUTION_BROWSER_FIXTURE!,'utf8'));
const checks:{id:string;passed:true;detail?:unknown}[]=[];
const headers={'X-Workspace-ID':'workspace_alpha'};
function checked(id:string,detail?:unknown){checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));}
function ordered(value:unknown):unknown{if(Array.isArray(value))return value.map(ordered);if(value!==null&&typeof value==='object')return Object.fromEntries(Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([key,item])=>[key,ordered(item)]));return value;}
const sha=(value:unknown)=>createHash('sha256').update(JSON.stringify(ordered(value))).digest('hex');
async function evidence(page:Page){return(await page.request.get(fixture.api+'/_fixture/evidence')).json();}
async function login(page:Page,name:RegExp){await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await page.getByRole('button',{name}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();}
async function create(page:Page,index:number){
 await page.getByRole('button',{name:'Create',exact:true}).first().click();
 await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
 await page.getByLabel('Prompt',{exact:true}).fill(`Independent CPU lease ${index}. No native model qualification.`);
 const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await admitted;expect(response.status(),await response.text()).toBe(202);const job=await response.json();
 await expect.poll(async()=>{const current=await page.request.get(fixture.api+'/v1/jobs/'+job.id,{headers});expect(current.status()).toBe(200);return(await current.json()).state;},{timeout:20000}).toBe('completed');
 const completed=await(await page.request.get(fixture.api+'/v1/jobs/'+job.id,{headers})).json();
 expect(completed.charged_credits).toBe(20);expect(completed.result.provenance.synthetic).toBe(true);
 return completed;
}
const reportPath=(id:string)=>'/v1/admin/actions/'+id+'/execution-report';


test('actual CPU leases produce one recoverable frozen staff report with pages, export, authority and unchanged credits',async({browser})=>{
 const ownerContext=await browser.newContext(),owner=await ownerContext.newPage();
 const staffContext=await browser.newContext({acceptDownloads:true}),page=await staffContext.newPage();
 const posts:{key:string|undefined;body:unknown}[]=[],adminResponses:Promise<string>[]=[];
 try{
  await login(owner,/^Alice /);const jobs=[];
  for(let index=1;index<=6;index++)jobs.push(await create(owner,index));
  const before=await(await owner.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  expect(before.held_credits).toBe(0);
  const initial=await evidence(owner);expect(initial.jobs).toBe(6);expect(initial.completed_jobs).toBe(6);
  expect(initial.execution_leases).toBe(6);expect(initial.closed_execution_leases).toBe(6);expect(initial.charged_credits).toBe(120);
  checked('six-real-web-jobs-close-six-cpu-leases-and-settle-once');
  expect((await owner.request.get(fixture.api+'/v1/admin/overview')).status()).toBe(403);
  const ordinarySession=await(await owner.request.get(fixture.api+'/v1/me')).json();
  const ordinaryCapture=await owner.request.post(fixture.api+'/v1/admin/actions',{headers:{'X-CSRF-Token':ordinarySession.csrf_token,'Idempotency-Key':'ordinary-report-denied',Origin:fixture.web},data:{kind:'operations.execution_report',parameters:{lookback_hours:24}}});
  expect(ordinaryCapture.status()).toBe(403);expect((await evidence(owner)).report_actions).toBe(0);
  expect(initial.report_actions).toBe(0);await expect(owner.getByRole('button',{name:'Staff',exact:true})).toHaveCount(0);
  checked('ordinary-owner-cannot-read-staff-report-or-create-report-actions');

  await login(page,/^Local operator /);await page.getByRole('button',{name:'Staff',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Staff workspace',exact:true})).toBeVisible();
  expect((await page.request.get(fixture.api+'/v1/admin/overview')).status()).toBe(403);
  await expect(page.getByRole('region',{name:'Execution allocation',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Verify local staff identity',exact:true}).click();
  const panel=page.getByRole('region',{name:'Execution allocation',exact:true});await expect(panel).toBeVisible();
  await expect(panel).toContainText('Control-plane lease allocation only.');
  checked('staff-panel-requires-fresh-web-step-up');

  let first=true,actionID='';
  page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/admin/actions'&&request.method()==='POST')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});});
  page.on('response',response=>{if(new URL(response.url()).pathname.startsWith('/v1/admin/'))adminResponses.push(response.text().catch(()=>''));});
  await page.route('**/v1/admin/actions',async route=>{
   if(first&&route.request().method()==='POST'){first=false;const response=await route.fetch();expect(response.status()).toBe(202);actionID=(await response.json()).id;await route.abort('failed');}
   else await route.continue();
  });
  await panel.getByRole('button',{name:'Capture execution report',exact:true}).click();
  await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toBeVisible();
  await page.reload();await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Recover same staff action',exact:true}).click();
  await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toHaveCount(0);
  expect(posts).toHaveLength(2);expect(posts[1]).toEqual(posts[0]);
  expect(posts[0].body).toEqual({kind:'operations.execution_report',parameters:{lookback_hours:24}});
  await expect.poll(async()=>{const response=await page.request.get(fixture.api+'/v1/admin/actions/'+actionID);expect(response.status()).toBe(200);return(await response.json()).state;},{timeout:20000}).toBe('completed');
  await page.getByRole('button',{name:'Refresh staff status',exact:true}).click();
  expect((await evidence(page)).report_actions).toBe(1);
  checked('lost-capture-ack-reload-reuses-one-action-key',{key_sha256:sha(posts[0].key)});

  const status=await(await page.request.get(fixture.api+'/v1/admin/actions/'+actionID)).json();
  expect(status.result.row_count).toBe(6);expect(status.result.items).toBeUndefined();
  expect(status.result.summary.completed_job_count).toBe(6);
  for(const job of jobs)expect(JSON.stringify(status)).not.toContain(job.id);
  checked('generic-action-read-is-compact-without-lease-or-job-rows');

  await panel.getByLabel(/^Rows per page/).selectOption('5');
  const opened=page.waitForResponse(response=>new URL(response.url()).pathname===reportPath(actionID));
  await panel.getByRole('button',{name:'Open report',exact:true}).click();
  const firstPage=await(await opened).json();expect(firstPage.items).toHaveLength(5);expect(firstPage.row_count).toBe(6);
  expect(firstPage.summary.completed_job_count).toBe(6);expect(firstPage.summary.cpu_lease_count).toBe(6);
  expect(firstPage.summary.native_kernel_seconds).toBeNull();expect(firstPage.summary.actual_fiat_usd).toBeNull();
  expect(firstPage.summary.estimated_usd).toBeNull();expect(firstPage.summary.estimate_status).toBe('not_applicable');
  await expect(panel).toContainText('Recorded lease rows: 6. Distinct completed jobs: 6.');
  await expect(panel).toContainText('Native kernel time: Unknown');await expect(panel).toContainText('Actual fiat cost: Unknown');
  await expect(panel.getByRole('region',{name:'Recorded execution leases',exact:true}).getByRole('article')).toHaveCount(5);
  checked('first-page-shows-recorded-cpu-time-and-explicit-unknown-gpu-fiat');

  const next=page.waitForResponse(response=>new URL(response.url()).pathname===reportPath(actionID));
  await panel.getByRole('button',{name:'Next page',exact:true}).click();const lastPage=await(await next).json();
  expect(lastPage.items).toHaveLength(1);expect(lastPage.snapshot_id).toBe(firstPage.snapshot_id);expect(lastPage.summary).toEqual(firstPage.summary);
  const ids=[...firstPage.items,...lastPage.items].map(item=>item.id);expect(new Set(ids).size).toBe(6);
  await expect(panel).toContainText('Page 2');await expect(panel.getByRole('button',{name:'Next page',exact:true})).toBeDisabled();
  await panel.getByRole('button',{name:'Previous page',exact:true}).click();await expect(panel).toContainText('Page 1');
  await expect(panel.getByRole('region',{name:'Recorded execution leases',exact:true}).getByRole('article')).toHaveCount(5);
  checked('real-ui-next-and-previous-pages-share-one-frozen-cohort');

  const downloadEvent=page.waitForEvent('download');await panel.getByRole('button',{name:'Download report JSON',exact:true}).click();
  const download=await downloadEvent;expect(download.suggestedFilename()).toBe(`execution-report-${actionID}.json`);
  const exportValue=JSON.parse(readFileSync((await download.path())!,'utf8'));
  expect(exportValue.items).toHaveLength(6);expect(exportValue.snapshot_id).toBe(firstPage.snapshot_id);
  expect(new Set(exportValue.items.map(item=>item.id))).toEqual(new Set(ids));
  const serverExport=await(await page.request.get(fixture.api+reportPath(actionID)+'/export')).json();expect(exportValue).toEqual(serverExport);
  expect(exportValue.items.every(item=>item.lease_token_sha256===undefined&&item.physical_device===null&&item.rate_status==='not_applicable')).toBe(true);
  checked('authenticated-ui-json-download-matches-six-row-server-snapshot');

  const after=await(await owner.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  for(const key of ['available_credits','held_credits','transactions','lots'])expect(after[key]).toEqual(before[key]);
  writeFileSync(fixture.control_file,JSON.stringify({snapshot_id:exportValue.snapshot_id,export_sha256:sha(exportValue),credits_unchanged_by_reporting:true}));
  checked('report-capture-pages-and-export-do-not-change-customer-credits',{before_wallet_sha256:sha(before),after_wallet_sha256:sha(after)});

  await create(owner,7);const frozen=await(await page.request.get(fixture.api+reportPath(actionID)+'/export')).json();
  expect(frozen).toEqual(exportValue);expect((await evidence(page)).execution_leases).toBe(7);
  await page.reload();await expect(panel).toBeVisible();await panel.getByRole('button',{name:'Open report',exact:true}).click();
  await expect(panel).toContainText('Recorded lease rows: 6. Distinct completed jobs: 6.');
  checked('seventh-real-job-and-reload-do-not-change-the-saved-six-row-report');

  const denied=await owner.request.get(fixture.api+reportPath(actionID)+'/export');expect(denied.status()).toBe(403);
  await page.request.post(fixture.api+'/_fixture/expire-stepup');
  expect((await page.request.get(fixture.api+reportPath(actionID))).status()).toBe(403);
  expect((await page.request.get(fixture.api+reportPath(actionID)+'/export')).status()).toBe(403);
  await page.getByRole('button',{name:'Refresh staff status',exact:true}).click();
  await expect(page.getByRole('region',{name:'Execution allocation',exact:true})).toHaveCount(0);
  checked('each-read-and-export-rechecks-role-and-expired-step-up-hides-staff-data');

  const final=await evidence(owner);
  for(const [key,value] of Object.entries({jobs:7,completed_jobs:7,charged_credits:140,held_credits:0,execution_leases:7,closed_execution_leases:7,open_execution_leases:0,report_actions:1,completed_report_actions:1,snapshot_rows:6,external_commands:0,external_http:0,model_starts:0,gpu_calls:0}))expect(final[key],key).toBe(value);
  expect(final.snapshot_unchanged_after_new_job).toBe(true);expect(final.credits_unchanged_by_reporting).toBe(true);
  expect(final.rate_statuses).toEqual(['not_applicable']);expect(final.kernel_gpu_seconds).toBeNull();expect(final.actual_fiat_usd).toBeNull();
  const visible=[await owner.locator('body').innerText(),...(await Promise.all(adminResponses))].join('\n');
  for(const forbidden of ['lease_token_sha256','/var/run/docker.sock','cpu-dev-signing-key-do-not-use-outside-loopback'])expect(visible).not.toContain(forbidden);
  checked('seven-terminal-jobs-seven-leases-no-model-gpu-egress-or-report-charge');
 }finally{await ownerContext.close().catch(()=>{});await staffContext.close().catch(()=>{});}
});
