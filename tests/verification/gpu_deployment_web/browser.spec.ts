import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash,randomUUID} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_GPU_BROWSER_FIXTURE!,'utf8'));
const checks:{id:string;passed:true;detail?:unknown}[]=[];
function checked(id:string,detail?:unknown){checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));}
function control(behavior:string,release:boolean){writeFileSync(fixture.control_file,JSON.stringify({behavior,release}));}
const deniedStrings=['qa-secret-must-never-reach-the-browser','qa-private-container-id','qa-private-cell','docker start','/var/run/docker.sock'];
async function login(page:Page,name:RegExp){
 await page.goto(fixture.web);
 await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();
 await page.getByRole('button',{name}).click();
 await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
}
async function evidence(page:Page){return(await page.request.get(fixture.api+'/_fixture/evidence')).json();}
async function status(page:Page,id:string,state:string){
 await expect.poll(async()=>{const response=await page.request.get(fixture.api+'/v1/admin/actions/'+id);expect(response.status()).toBe(200);return(await response.json()).state;},{timeout:20000}).toBe(state);
 await page.getByRole('button',{name:'Refresh staff status',exact:true}).click();
}

test('Staff GPU snapshots require role and step-up, recover one action, and preserve stale observations after failure',async({browser})=>{
 const ordinaryContext=await browser.newContext(),ordinary=await ordinaryContext.newPage();
 await login(ordinary,/^Alice /);
 await expect(ordinary.getByRole('button',{name:'Staff',exact:true})).toHaveCount(0);
 await ordinary.getByRole('button',{name:'Account',exact:true}).click();
 await ordinary.getByRole('button',{name:'Verify local test identity',exact:true}).click();
 await expect(ordinary.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();
 const rejected=await ordinary.request.get(fixture.api+'/v1/admin/overview');expect(rejected.status()).toBe(403);expect((await rejected.json()).error.code).toBe('operator_required');
 const me=await(await ordinary.request.get(fixture.api+'/v1/me')).json();
 const denied=await ordinary.request.post(fixture.api+'/v1/admin/actions',{headers:{'X-CSRF-Token':me.csrf_token,'Idempotency-Key':randomUUID()},data:{kind:'operations.gpu_snapshot',parameters:{}}});
 expect(denied.status()).toBe(403);expect((await denied.json()).error.code).toBe('operator_required');
 await ordinary.goto(fixture.web+'/#/staff');await expect(ordinary.getByRole('heading',{name:'Staff access required',exact:true})).toBeVisible();
 expect((await evidence(ordinary)).actions).toEqual([]);checked('ordinary-user-denied-after-own-step-up');await ordinaryContext.close();

 const context=await browser.newContext(),page=await context.newPage();let generationPosts=0;
 const posts:{key:string|undefined;body:unknown}[]=[],responses:Promise<string>[]=[];
 page.on('request',request=>{const path=new URL(request.url()).pathname;if(request.method()==='POST'&&path==='/v1/jobs')generationPosts++;if(request.method()==='POST'&&path==='/v1/admin/actions')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});});
 page.on('response',response=>{if(new URL(response.url()).pathname.startsWith('/v1/admin/'))responses.push(response.text().catch(()=>''));});
 try{
  await login(page,/^Local operator /);await page.getByRole('button',{name:'Staff',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Staff workspace',exact:true})).toBeVisible();
  const beforeStep=await page.request.get(fixture.api+'/v1/admin/overview');expect(beforeStep.status()).toBe(403);expect((await beforeStep.json()).error.code).toBe('step_up_required');
  await expect(page.getByRole('region',{name:'GPU deployment',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Verify local staff identity',exact:true}).click();
  const panel=page.getByRole('region',{name:'GPU deployment',exact:true});await expect(panel).toBeVisible();
  await expect(panel).toContainText('No saved GPU deployment observation is available.');
  expect((await evidence(page)).collector_calls).toBe(0);checked('staff-requires-web-step-up-and-overview-never-collects');

  let first=true;let firstId='';
  await page.route('**/v1/admin/actions',async route=>{
   if(first&&route.request().method()==='POST'){first=false;const response=await route.fetch();expect(response.status()).toBe(202);firstId=(await response.json()).id;await route.abort('failed');}
   else await route.continue();
  });
  await panel.getByRole('button',{name:'Refresh GPU status',exact:true}).click();
  await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toBeVisible();
  await page.reload();await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Recover same staff action',exact:true}).click();
  await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toHaveCount(0);
  await expect(panel).toContainText(/GPU status refresh is (queued|running)/);
  await expect(panel.getByRole('button',{name:'Refresh GPU status',exact:true})).toBeDisabled();
  expect(posts).toHaveLength(2);expect(posts[1]).toEqual(posts[0]);
  expect(posts[0].body).toEqual({kind:'operations.gpu_snapshot',parameters:{}});
  expect((await evidence(page)).actions).toHaveLength(1);checked('lost-ack-reload-reuses-one-whitelisted-action',{request_key_sha256:createHash('sha256').update(posts[0].key!).digest('hex')});
  control('good',true);await status(page,firstId,'completed');
  await expect(panel).toContainText('Allowed A100 devices: 0 and 4.');
  await expect(panel.locator('time')).toHaveAttribute('datetime',fixture.observed_at);
  await expect(panel).toContainText(/\d+ minutes old/);await expect(panel).toContainText('This observation is stale');
  const zero=panel.getByRole('article',{name:'A100 device 0',exact:true}),four=panel.getByRole('article',{name:'A100 device 4',exact:true});
  await expect(panel.getByRole('article')).toHaveCount(2);
  await expect(zero).toContainText('Cold profiles: '+fixture.groups['0'].join(', '));
  await expect(zero).toContainText('Running profiles at observation: text');
  await expect(zero).toContainText('Maintenance fence present');await expect(zero).toContainText('Foreign workload allocation blocks activation');
  await expect(four).toContainText('Cold profiles: '+fixture.groups['4'].join(', '));
  await expect(four).toContainText('Running profiles at observation: None; stopped');await expect(four).toContainText('Recovery fault fence present');
  const saved=await(await page.request.get(fixture.api+'/v1/admin/overview')).json();
  expect(saved.gpu_deployment.snapshot.model_health_checked).toBe(false);expect(saved.gpu_deployment.snapshot.live_model_qualification).toBe(false);
  expect((await evidence(page)).collector_calls).toBe(1);checked('saved-stale-observation-shows-two-devices-profiles-fences-and-age');

  await page.unroute('**/v1/admin/actions');control('malformed',false);let unavailable=true;
  await page.route('**/v1/admin/actions',async route=>{
   if(unavailable&&route.request().method()==='POST'){unavailable=false;await route.fulfill({status:503,json:{error:{code:'synthetic_status_unavailable',message:'Synthetic refresh acknowledgement unavailable.'}}});}
   else await route.continue();
  });
  await panel.getByRole('button',{name:'Refresh GPU status',exact:true}).click();
  await expect(page.getByRole('button',{name:'Recover same staff action',exact:true})).toBeVisible();
  await expect(panel.locator('time')).toHaveAttribute('datetime',fixture.observed_at);
  expect((await evidence(page)).actions).toHaveLength(1);checked('network-failed-refresh-retains-saved-observation');
  await page.getByRole('button',{name:'Recover same staff action',exact:true}).click();
  expect(posts).toHaveLength(4);expect(posts[3]).toEqual(posts[2]);expect(posts[2].key).not.toBe(posts[0].key);
  await expect(panel).toContainText(/GPU status refresh is (queued|running)/);
  await expect(panel.locator('time')).toHaveAttribute('datetime',fixture.observed_at);
  const pending=await evidence(page);expect(pending.actions).toHaveLength(2);
  const second=pending.actions.find((value:{id:string})=>value.id!==firstId);expect(second.kind).toBe('operations.gpu_snapshot');expect(second.parameters).toEqual({});
  control('malformed',true);await status(page,second.id,'failed');
  await expect(panel.getByRole('alert')).toContainText('The last GPU status refresh failed.');
  await expect(panel.locator('time')).toHaveAttribute('datetime',fixture.observed_at);await expect(panel).toContainText('This observation is stale');
  await expect(panel).toContainText('Model health and output quality are not checked.');
  await expect(panel.getByRole('button',{name:/activate|start model|stop model/i})).toHaveCount(0);
  const after=await(await page.request.get(fixture.api+'/v1/admin/overview')).json();
  expect(after.gpu_deployment.snapshot).toEqual(saved.gpu_deployment.snapshot);expect(after.gpu_deployment.latest_action.error_code).toBe('gpu_snapshot_failed');expect(after.gpu_deployment.latest_action.result).toBeNull();
  checked('invalid-worker-result-fails-closed-and-retains-prior-snapshot');
  const exposed=[await page.locator('body').innerText(),JSON.stringify(after),...(await Promise.all(responses))];
  for(const value of exposed)for(const forbidden of deniedStrings)expect(value).not.toContain(forbidden);
  const canonical=await evidence(page);expect(canonical.actions).toHaveLength(2);expect(canonical.collector_calls).toBe(2);
  expect(canonical.actions.map((value:{state:string})=>value.state).sort()).toEqual(['completed','failed']);
  expect(canonical.jobs).toBe(0);expect(canonical.reservations).toBe(0);expect(canonical.held_credits).toBe(0);
  expect(canonical.external_command_attempts).toBe(0);expect(canonical.api_collector_attempts).toBe(0);expect(generationPosts).toBe(0);
  checked('no-secret-container-command-exposure-or-model-billing-side-effects');
 }finally{await context.close();}
});
