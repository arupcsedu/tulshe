import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync,renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_OUTLINE_BROWSER_FIXTURE!,'utf8'));
const ANSWER='answer-json-v1',OUTLINE='outline-json-v1',headers={'X-Workspace-ID':'workspace_alpha'};
const checks:{id:string;passed:true;detail?:unknown}[]=[];
function checked(id:string,detail?:unknown){checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));}
function control(mode='valid',release=true,withdraw_outline=false){writeFileSync(fixture.control_file+'.new',JSON.stringify({mode,release,withdraw_outline}));renameSync(fixture.control_file+'.new',fixture.control_file);}
async function evidence(page:Page){return(await page.request.get(fixture.api+'/_fixture/evidence')).json();}
async function job(page:Page,id:string){const r=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers});expect(r.status(),await r.text()).toBe(200);return r.json();}
async function terminal(page:Page,id:string,state:string){await expect.poll(async()=>(await job(page,id)).state,{timeout:20000}).toBe(state);return job(page,id);}
async function closed(page:Page,count:number){await expect.poll(async()=>(await evidence(page)).fixture_closed,{timeout:10000}).toBe(count);}
async function login(page:Page,name:RegExp){await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await page.getByRole('button',{name}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();}
async function format(page:Page,preset:string){
 await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
 const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();
 await page.getByLabel('Response format',{exact:true}).selectOption(preset);
}
async function create(page:Page,preset:string,prompt:string){
 await page.getByRole('button',{name:'Create',exact:true}).first().click();await format(page,preset);await page.getByLabel('Prompt',{exact:true}).fill(prompt);
 const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const r=await admitted;expect(r.status(),await r.text()).toBe(202);return r.json();
}
async function noJSON(page:Page,id:string,state:string){
 const value=await terminal(page,id,state);expect(value.result).toBeNull();expect(value.output_text??'').toBe('');
 expect(value.charged_credits).toBe(0);expect(value.released_credits).toBe(20);
 await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);return value;
}
async function copied(page:Page,preset:string){
 const panel=page.getByRole('region',{name:'JSON response',exact:true});await expect(panel).toBeVisible();
 await expect.poll(async()=>JSON.parse(await panel.locator('pre').innerText())).toEqual(fixture.values[preset]);
 await expect(panel.locator('script,img')).toHaveCount(0);expect(await page.evaluate(()=>globalThis.__outlineXss)).toBeUndefined();
 await panel.getByRole('button',{name:'Copy JSON',exact:true}).click();
 expect(JSON.parse(await page.evaluate(()=>navigator.clipboard.readText()))).toEqual(fixture.values[preset]);
}


test('two explicit JSON formats preserve answer compatibility, outline copy/history and independent withdrawal without partial charges',async({browser})=>{
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();
 const posts:{key:string|undefined;body:unknown}[]=[];
 page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST')posts.push({key:r.headers()['idempotency-key'],body:r.postDataJSON()});});
 try{
  await login(page,/^Alice /);await format(page,ANSWER);
  const catalog=await(await page.request.get(fixture.api+'/v1/capabilities',{headers})).json();
  const capability=catalog.capabilities.find((row:{id:string})=>row.id==='text-standard');
  expect(capability.output_presets.map((row:{preset_id:string})=>row.preset_id)).toEqual([ANSWER,OUTLINE]);
  expect(Object.fromEntries(capability.output_presets.map((row:{preset_id:string;schema_sha256:string})=>[row.preset_id,row.schema_sha256]))).toEqual(fixture.schema_hashes);
  await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
  checked('two-registered-formats-use-existing-one-create-composer');
  const before=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  control();const answer=await create(page,ANSWER,'Retain the original answer JSON object and identity.');
  await terminal(page,answer.id,'completed');await closed(page,1);await copied(page,ANSWER);
  checked('legacy-answer-shape-schema-copy-and-one-charge-remain-valid');

  control('valid',false);await page.getByRole('button',{name:'Create',exact:true}).first().click();await format(page,OUTLINE);
  await page.getByLabel('Prompt',{exact:true}).fill('A bounded title and bullets; keep Unicode and markup as data.');
  let first=true,outlineID='';
  await page.route('**/v1/jobs',async route=>{if(first&&route.request().method()==='POST'){first=false;const r=await route.fetch();expect(r.status()).toBe(202);outlineID=(await r.json()).id;await route.abort('failed');}else await route.continue();});
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();await page.reload();
  await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  await expect(page.getByRole('button',{name:'Cancel JSON response',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Stop and save',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  expect(posts).toHaveLength(3);expect(posts[2]).toEqual(posts[1]);
  checked('outline-lost-ack-reload-recovers-same-admission',{key_sha256:createHash('sha256').update(posts[1].key!).digest('hex')});
  const pending=await job(page,outlineID);expect(pending.result).toBeNull();expect(pending.output_text??'').toBe('');
  checked('pending-outline-has-no-partial-text-or-copy-action');
  control();const outline=await terminal(page,outlineID,'completed');await closed(page,2);await copied(page,OUTLINE);
  expect(outline.output_profile).toEqual(outline.result.structured_output.output_profile);
  expect(outline.output_profile.preset_id).toBe(OUTLINE);expect(outline.output_profile.schema_sha256).toBe(fixture.schema_hashes[OUTLINE]);
  expect(outline.result.structured_output.value).toEqual(fixture.values[OUTLINE]);
  checked('complete-outline-renders-and-copies-all-three-fields-as-safe-unicode-data');
  await page.reload();await copied(page,OUTLINE);
  await page.goto(fixture.web+'/#/jobs/'+answer.id);await copied(page,ANSWER);
  await page.goto(fixture.web+'/#/jobs/'+outlineID);await copied(page,OUTLINE);
  checked('answer-and-outline-history-survive-reload-with-their-own-shapes');
  await page.unroute('**/v1/jobs');

  control('valid',false);const cancelled=await create(page,OUTLINE,'Cancel a running outline without any delivered fragment.');
  await expect.poll(async()=>(await evidence(page)).fixture_calls).toBe(3);
  await page.getByRole('button',{name:'Cancel JSON response',exact:true}).click();await noJSON(page,cancelled.id,'cancelled');
  control();await closed(page,3);checked('outline-cancel-refunds-and-publishes-no-fragments');
  control('invalid',false);const invalid=await create(page,OUTLINE,'An extra field must invalidate the whole outline result.');
  await expect.poll(async()=>(await evidence(page)).fixture_calls).toBe(4);control('invalid',true);
  await noJSON(page,invalid.id,'failed');await closed(page,4);checked('extra-outline-field-fails-whole-result-and-releases-hold');

  control('valid',false);const withdrawn=await create(page,OUTLINE,'Withdraw only this outline preset while it is running.');
  await expect.poll(async()=>(await evidence(page)).fixture_calls).toBe(5);control('valid',true,true);
  await noJSON(page,withdrawn.id,'failed');await closed(page,5);
  const current=await(await page.request.get(fixture.api+'/v1/capabilities',{headers})).json();
  expect(current.capabilities.find((row:{id:string})=>row.id==='text-standard').output_presets.map((row:{preset_id:string})=>row.preset_id)).toEqual([ANSWER]);
  checked('outline-only-withdrawal-removes-new-selection-and-rejects-pending-publication');
  const afterAnswer=await create(page,ANSWER,'Answer JSON remains available after outline-only withdrawal.');
  await terminal(page,afterAnswer.id,'completed');await closed(page,6);await copied(page,ANSWER);
  const plain=await create(page,'','Plain text remains available after outline-only withdrawal.');
  await terminal(page,plain.id,'completed');await expect(page.getByRole('button',{name:'Copy text',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  checked('outline-withdrawal-preserves-new-answer-and-plain-execution');
  await page.goto(fixture.web+'/#/jobs/'+outlineID);await copied(page,OUTLINE);
  checked('completed-outline-history-stays-readable-after-outline-withdrawal');

  const foreignContext=await browser.newContext(),foreign=await foreignContext.newPage();
  try{await login(foreign,/^Bob /);const r=await foreign.request.get(fixture.api+'/v1/jobs/'+outlineID,{headers:{'X-Workspace-ID':'workspace_beta'}});expect(r.status()).toBe(404);expect(await r.text()).not.toContain(fixture.values[OUTLINE].title);}
  finally{await foreignContext.close().catch(()=>{});}
  checked('foreign-workspace-cannot-read-outline-fields');
  const after=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  expect(before.available_credits-after.available_credits).toBe(80);expect(after.held_credits).toBe(0);
  const result=await evidence(page);expect(result.jobs).toHaveLength(7);
  expect(result.jobs.map((row:{state:string})=>row.state).sort()).toEqual(['cancelled','completed','completed','completed','completed','failed','failed']);
  expect(result.total_charge).toBe(80);expect(result.total_released).toBe(60);expect(result.held_credits).toBe(0);
  expect(result.structured_result_events).toBe(3);expect(result.result_events).toBe(4);expect(result.structured_token_events).toBe(0);
  for(const key of ['native_calls','provider_calls','external_http','external_commands','gpu_calls','model_starts'])expect(result[key],key).toBe(0);
  for(const item of result.jobs){expect(item.charged_credits).toBe(item.state==='completed'?20:0);expect(item.released_credits).toBe(item.state==='completed'?0:20);if(item.state!=='completed'){expect(item.result).toBeNull();expect(item.output_text).toBe('');}}
  checked('seven-jobs-reconcile-eighty-credits-with-no-native-egress-or-json-token-events');
 }finally{await context.close().catch(()=>{});}
});
