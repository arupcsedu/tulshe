import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync,renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_JSON_BROWSER_FIXTURE!,'utf8'));
const checks:{id:string;passed:true;detail?:unknown}[]=[];
function checked(id:string,detail?:unknown){checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));}
function control(mode:string,release:boolean){writeFileSync(fixture.control_file+'.new',JSON.stringify({mode,release}));renameSync(fixture.control_file+'.new',fixture.control_file);}
const headers={'X-Workspace-ID':'workspace_alpha'};
async function evidence(page:Page){return(await page.request.get(fixture.api+'/_fixture/evidence')).json();}
async function job(page:Page,id:string){const response=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers});expect(response.status()).toBe(200);return response.json();}
async function login(page:Page,name:RegExp){await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await page.getByRole('button',{name}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();}
async function format(page:Page){
 await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
 const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();
 await page.getByLabel('Response format',{exact:true}).selectOption('answer-json-v1');
 await expect(page.getByLabel('Response format',{exact:true}).locator('option:checked')).toContainText('synthetic fixture');
}
async function create(page:Page,prompt:string){
 await page.getByRole('button',{name:'Create',exact:true}).first().click();
 await format(page);await page.getByLabel('Prompt',{exact:true}).fill(prompt);
 const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await admitted;expect(response.status(),await response.text()).toBe(202);return response.json();
}

test('fixed JSON creates once, copies safe Unicode, survives history/reload and never exposes cancelled or invalid fragments',async({browser})=>{
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();
 const posts:{key:string|undefined;body:unknown}[]=[];const cancellations:string[]=[];
 page.on('request',request=>{const path=new URL(request.url()).pathname;if(path==='/v1/jobs'&&request.method()==='POST')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});if(/\/v1\/jobs\/[^/]+\/(cancel|stop)$/.test(path))cancellations.push(path);});
 try{
  await login(page,/^Alice /);await format(page);
  await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
  const before=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  await page.getByLabel('Prompt',{exact:true}).fill('Return a bounded JSON answer; keep Unicode and HTML as data.');
  let first=true,firstId='';
  await page.route('**/v1/jobs',async route=>{if(first&&route.request().method()==='POST'){first=false;const response=await route.fetch();expect(response.status()).toBe(202);firstId=(await response.json()).id;await route.abort('failed');}else await route.continue();});
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();
  await page.reload();await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  await expect(page.getByRole('button',{name:'Cancel JSON response',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Stop and save',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  expect(posts).toHaveLength(2);expect(posts[1]).toEqual(posts[0]);expect((await evidence(page)).jobs).toHaveLength(1);
  checked('same-key-json-admission-survives-lost-ack-and-reload',{request_key_sha256:createHash('sha256').update(posts[0].key!).digest('hex')});
  control('valid',true);await expect.poll(async()=>(await job(page,firstId)).state).toBe('completed');
  const response=page.getByRole('region',{name:'JSON response',exact:true});await expect(response).toBeVisible();
  await expect(response).toContainText('Local synthetic fixture · no model inference.');
  expect(JSON.parse(await response.locator('pre').innerText())).toEqual({answer:fixture.answer});
  await expect(response.locator('script')).toHaveCount(0);expect(await page.evaluate(()=>globalThis.__fixedJsonXss)).toBeUndefined();
  await response.getByRole('button',{name:'Copy JSON',exact:true}).click();await expect(response.getByRole('status')).toHaveText('JSON copied.');
  expect(JSON.parse(await page.evaluate(()=>navigator.clipboard.readText()))).toEqual({answer:fixture.answer});
  await page.reload();await expect(response).toBeVisible();expect(JSON.parse(await response.locator('pre').innerText())).toEqual({answer:fixture.answer});
  const completed=await job(page,firstId);expect(completed.charged_credits).toBe(20);expect(completed.output_profile).toEqual(completed.result.structured_output.output_profile);
  checked('complete-canonical-json-copy-history-reload-and-unicode-xss-data');
  await page.unroute('**/v1/jobs');control('valid',false);
  const cancelled=await create(page,'A second JSON response to cancel.');
  await expect.poll(async()=>(await evidence(page)).fixture_calls).toBe(2);
  await page.getByRole('button',{name:'Cancel JSON response',exact:true}).click();
  await expect.poll(async()=>(await job(page,cancelled.id)).state).toBe('cancelled');control('valid',true);
  await expect.poll(async()=>(await evidence(page)).fixture_returns).toBe(2);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  const stopped=await job(page,cancelled.id);expect(stopped.charged_credits).toBe(0);expect(stopped.released_credits).toBe(20);expect(stopped.result).toBeNull();expect(stopped.output_text??'').toBe('');
  expect(cancellations).toEqual(['/v1/jobs/'+cancelled.id+'/cancel']);checked('json-ui-cancel-publishes-no-partial-and-releases-hold');
  control('invalid',false);const failed=await create(page,'A synthetic malformed JSON publication case.');
  await expect.poll(async()=>(await evidence(page)).fixture_calls).toBe(3);control('invalid',true);
  await expect.poll(async()=>(await job(page,failed.id)).state).toBe('failed');
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  expect((await job(page,failed.id)).result).toBeNull();
  await page.goto(fixture.web+'/#/jobs/'+firstId);await expect(response).toBeVisible();
  expect(JSON.parse(await response.locator('pre').innerText())).toEqual({answer:fixture.answer});
  const after=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();expect(before.available_credits-after.available_credits).toBe(20);expect(after.held_credits).toBe(0);
  const canonical=await evidence(page);expect(canonical.jobs).toHaveLength(3);expect(canonical.jobs.map((value:{state:string})=>value.state).sort()).toEqual(['cancelled','completed','failed']);
  expect(canonical.jobs.reduce((sum:number,value:{charged_credits:number})=>sum+value.charged_credits,0)).toBe(20);
  expect(canonical.result_events).toBe(1);expect(canonical.token_events).toBe(0);expect(canonical.held_credits).toBe(0);expect(canonical.native_calls).toBe(0);expect(canonical.external_commands).toBe(0);
  checked('malformed-result-hidden-one-total-charge-no-native-or-command-calls');
  const foreignContext=await browser.newContext(),foreign=await foreignContext.newPage();
  try{
   await login(foreign,/^Bob /);const denied=await foreign.request.get(fixture.api+'/v1/jobs/'+firstId,{headers:{'X-Workspace-ID':'workspace_beta'}});expect(denied.status()).toBe(404);
   await foreign.goto(fixture.web+'/#/jobs/'+firstId);await expect(foreign.getByRole('region',{name:'JSON response',exact:true})).toHaveCount(0);
   expect(await foreign.locator('body').innerText()).not.toContain(fixture.answer);checked('foreign-workspace-cannot-read-json-output');
  }finally{await foreignContext.close();}
 }finally{await context.close();}
});
