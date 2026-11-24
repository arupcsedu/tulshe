import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync,renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_SG_BROWSER_FIXTURE!,'utf8'));
const cap='text-qwen38-27b';
const checks:{id:string;passed:true;detail?:unknown}[]=[];
const headers={'X-Workspace-ID':'workspace_alpha'};
function checked(id:string,detail?:unknown){checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));}
function atomic(path:string,value:unknown){writeFileSync(path+'.new',JSON.stringify(value));renameSync(path+'.new',path);}
function control(mode='valid',release=false,withdraw=false,health=true){
 const cfg=structuredClone(fixture.runtime);cfg.public_text_profile.enabled=!withdraw;
 atomic(fixture.runtime_file,cfg);atomic(fixture.control_file,{mode,release,health});
}
async function evidence(page:Page){return(await page.request.get(fixture.api+'/_fixture/evidence')).json();}
async function job(page:Page,id:string){const r=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers});expect(r.status(),await r.text()).toBe(200);return r.json();}
async function events(page:Page,id:string){const r=await page.request.get(fixture.api+'/v1/jobs/'+id+'/events?follow=false',{headers});expect(r.status()).toBe(200);return(await r.text()).split('\n').filter(line=>line.startsWith('data:')).map(line=>JSON.parse(line.slice(5)));}
async function terminal(page:Page,id:string,state:string){await expect.poll(async()=>(await job(page,id)).state,{timeout:20000}).toBe(state);return job(page,id);}
async function closed(page:Page,count:number){await expect.poll(async()=>(await evidence(page)).engine_closed,{timeout:15000}).toBe(count);}
async function login(page:Page,name:RegExp){await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await page.getByRole('button',{name}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();}
async function format(page:Page,json:boolean){
 await page.getByLabel('Model',{exact:true}).selectOption(cap);
 const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();
 await page.getByLabel('Response format',{exact:true}).selectOption(json?'answer-json-v1':'');
}
async function create(page:Page,prompt:string,json=false){
 await page.getByRole('button',{name:'Create',exact:true}).first().click();await format(page,json);
 await page.getByLabel('Prompt',{exact:true}).fill(prompt);
 const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const r=await admitted;expect(r.status(),await r.text()).toBe(202);return r.json();
}

test('explicit SGLang web jobs use one research engine, recover once, preserve safe history and fence cancellation/withdrawal',async({browser})=>{
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();
 const posts:{key:string|undefined;body:unknown}[]=[];
 page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST')posts.push({key:r.headers()['idempotency-key'],body:r.postDataJSON()});});
 try{
  await login(page,/^Alice /);
  const catalog=await(await page.request.get(fixture.api+'/v1/capabilities',{headers})).json();
  const model=catalog.capabilities.find((row:{id:string})=>row.id===cap);
  expect(model.available).toBe(true);expect(model.auto_eligible).toBe(false);expect(model.limits).toEqual({max_input_tokens:8000,max_output_tokens:2000});
  expect(catalog.routing.auto_routes.some((row:{capability_id:string})=>row.capability_id===cap)).toBe(false);
  await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
  await format(page,false);checked('explicit-sg-text-selection-keeps-auto-and-public-limits');
  const before=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  await page.getByLabel('Prompt',{exact:true}).fill('An original plain SGLang answer; keep Unicode and HTML as data.');
  let first=true,plainId='';
  await page.route('**/v1/jobs',async route=>{if(first&&route.request().method()==='POST'){first=false;const r=await route.fetch();expect(r.status()).toBe(202);plainId=(await r.json()).id;await route.abort('failed');}else await route.continue();});
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();
  await page.reload();await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  await expect(page.getByRole('button',{name:'Stop and save',exact:true})).toBeVisible();
  await expect.poll(async()=>(await evidence(page)).engine_requests,{timeout:15000}).toBe(1);
  expect(posts).toHaveLength(2);expect(posts[1]).toEqual(posts[0]);expect((await evidence(page)).jobs).toHaveLength(1);
  checked('lost-ack-reload-reuses-one-native-intent',{key_sha256:createHash('sha256').update(posts[0].key!).digest('hex')});
  control('valid',true);const plain=await terminal(page,plainId,'completed');await closed(page,1);
  const output=page.locator('.text-output');await expect(output).toContainText(fixture.answer);
  await expect(output.locator('script')).toHaveCount(0);expect(await page.evaluate(()=>globalThis.__sgXss)).toBeUndefined();
  await page.getByRole('button',{name:'Copy text',exact:true}).click();expect(await page.evaluate(()=>navigator.clipboard.readText())).toBe(fixture.answer);
  await page.reload();await expect(output).toContainText(fixture.answer);expect(plain.result.report).toBeUndefined();
  expect(plain.charged_credits).toBe(20);expect(plain.result.provenance.engine).toBe('sglang');expect(plain.text_profile_sha256).toMatch(/^[a-f0-9]{64}$/);
  checked('plain-complete-copy-safe-unicode-reload-one-charge');
  await page.unroute('**/v1/jobs');control('valid',false);
  const json=await create(page,'A fixed-schema SGLang JSON answer.',true);
  await expect(page.getByRole('button',{name:'Cancel JSON response',exact:true})).toBeVisible();
  await expect.poll(async()=>(await evidence(page)).engine_requests,{timeout:15000}).toBe(2);
  expect((await events(page,json.id)).some(row=>row.type==='token')).toBe(false);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  control('valid',true);const fullJSON=await terminal(page,json.id,'completed');await closed(page,2);
  const response=page.getByRole('region',{name:'JSON response',exact:true});await expect(response).toBeVisible();
  expect(JSON.parse(await response.locator('pre').innerText())).toEqual({answer:fixture.answer});
  await expect(response.locator('script')).toHaveCount(0);expect(await page.evaluate(()=>globalThis.__sgXss)).toBeUndefined();
  await response.getByRole('button',{name:'Copy JSON',exact:true}).click();await expect(response.getByRole('status')).toHaveText('JSON copied.');
  expect(JSON.parse(await page.evaluate(()=>navigator.clipboard.readText()))).toEqual({answer:fixture.answer});
  await page.reload();await expect(response).toBeVisible();
  expect(fullJSON.output_profile).toEqual(fullJSON.result.structured_output.output_profile);expect(fullJSON.output_profile.engine).toBe('sglang');
  expect(fullJSON.text_profile_sha256).toBe(plain.text_profile_sha256);expect(fullJSON.result.report).toBeUndefined();
  checked('sg-fixed-json-is-full-only-copy-history-and-dual-profile-pins');
  control('valid',false);const cancelledJSON=await create(page,'Cancel a running SGLang JSON answer.',true);
  await expect.poll(async()=>(await evidence(page)).engine_requests,{timeout:15000}).toBe(3);
  await page.getByRole('button',{name:'Cancel JSON response',exact:true}).click();
  const jc=await terminal(page,cancelledJSON.id,'cancelled');control('valid',true);await closed(page,3);
  expect(jc.result).toBeNull();expect(jc.output_text??'').toBe('');expect(jc.charged_credits).toBe(0);expect(jc.released_credits).toBe(20);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  checked('json-cancel-discards-every-fragment-and-releases-hold');
  control('valid',false);const stopped=await create(page,'Save an eligible native SGLang prefix.');
  await expect.poll(async()=>(await job(page,stopped.id)).output_text,{timeout:15000}).not.toBe('');
  await page.getByRole('button',{name:'Stop and save',exact:true}).click();
  const partial=await terminal(page,stopped.id,'partial');control('valid',true);await closed(page,4);
  expect(partial.charged_credits).toBe(0);expect(partial.released_credits).toBe(20);expect(partial.result.text).toBeTruthy();
  checked('plain-stop-preserves-eligible-prefix-without-terminal-usage-charge');
  control('valid',false);const cancelled=await create(page,'Discard a native SGLang prefix.');
  await expect.poll(async()=>(await job(page,cancelled.id)).output_text,{timeout:15000}).not.toBe('');
  const session=await(await page.request.get(fixture.api+'/v1/me')).json();
  const cancel=await page.request.post(fixture.api+'/v1/jobs/'+cancelled.id+'/cancel',{headers:{...headers,'X-CSRF-Token':session.csrf_token,Origin:fixture.web}});expect(cancel.status()).toBe(200);
  const pc=await terminal(page,cancelled.id,'cancelled');control('valid',true);await closed(page,5);
  expect(pc.result).toBeNull();expect(pc.output_text??'').toBe('');expect(pc.charged_credits).toBe(0);
  await expect(page.getByRole('button',{name:'Copy text',exact:true})).toHaveCount(0);
  expect((await events(page,cancelled.id)).some(row=>['token','result'].includes(row.type))).toBe(false);
  checked('plain-cancel-discards-prefix-and-sse-replay');
  control('valid',false);const withdrawn=await create(page,'An active SGLang profile withdrawal.');
  await expect.poll(async()=>(await job(page,withdrawn.id)).output_text,{timeout:15000}).not.toBe('');
  control('valid',false,true);
  expect((await events(page,withdrawn.id)).some(row=>['token','result'].includes(row.type))).toBe(false);
  const failed=await terminal(page,withdrawn.id,'failed');expect(failed.error.code).toBe('text_profile_withdrawn');
  await expect(page.getByRole('button',{name:'Copy text',exact:true})).toHaveCount(0);
  control('valid',true);await closed(page,6);
  expect((await job(page,withdrawn.id)).output_text??'').toBe('');expect(failed.charged_credits).toBe(0);
  expect((await events(page,withdrawn.id)).some(row=>['token','result'].includes(row.type))).toBe(false);
  checked('active-withdrawal-masks-polling-and-replay-even-after-restoration');
  control('invalid',false);const malformed=await create(page,'Reject extra authority in SGLang JSON.',true);
  await expect.poll(async()=>(await evidence(page)).engine_requests,{timeout:15000}).toBe(7);
  control('invalid',true);const invalid=await terminal(page,malformed.id,'failed');await closed(page,7);
  expect(invalid.result).toBeNull();expect(invalid.output_text??'').toBe('');expect(invalid.charged_credits).toBe(0);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  checked('malformed-sg-json-never-publishes-or-charges');
  for(const [health,withdraw] of [[false,false],[true,true]]){
   control('valid',true,withdraw,health);await page.goto(fixture.web+'/#/jobs/'+plainId);await page.reload();
   await expect(output).toContainText(fixture.answer);expect((await job(page,plainId)).result).toEqual(plain.result);
   expect((await events(page,plainId)).some(row=>row.type==='result')).toBe(true);
  }
  control('valid',true);checked('completed-safe-history-survives-healthloss-and-profilewithdrawal');
  const after=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();expect(before.available_credits-after.available_credits).toBe(40);expect(after.held_credits).toBe(0);
  const canonical=await evidence(page);expect(canonical.jobs).toHaveLength(7);expect(canonical.jobs.map(row=>row.state).sort()).toEqual(['cancelled','cancelled','completed','completed','failed','failed','partial']);
  expect(canonical.total_charge).toBe(40);expect(canonical.held_credits).toBe(0);expect(canonical.inference_attempts).toBe(7);expect(canonical.engine_requests).toBe(7);expect(canonical.json_token_events).toBe(0);
  expect(canonical.research_profile_only).toBe(true);expect(canonical.interactive_requests).toBe(0);expect(canonical.forbidden_http).toBe(0);expect(canonical.external_commands).toBe(0);
  expect(canonical.jobs.every(row=>row.route==='native-sglang-text')).toBe(true);checked('seven-canonical-jobs-one-attempt-each-research-only-no-external-calls');
  const foreignContext=await browser.newContext(),foreign=await foreignContext.newPage();
  try{
   await login(foreign,/^Bob /);const denied=await foreign.request.get(fixture.api+'/v1/jobs/'+plainId,{headers:{'X-Workspace-ID':'workspace_beta'}});expect(denied.status()).toBe(404);
   await foreign.goto(fixture.web+'/#/jobs/'+plainId);await expect(foreign.getByRole('button',{name:'Copy text',exact:true})).toHaveCount(0);
   expect(await foreign.locator('body').innerText()).not.toContain(fixture.answer);checked('foreign-workspace-never-reads-sg-output');
  }finally{await foreignContext.close();}
 }finally{await context.close();}
});
