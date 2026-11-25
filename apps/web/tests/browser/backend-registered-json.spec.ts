import {test,expect,type Page} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';

test('server registered nested and classification JSON complete copy history cancel withdrawal and one charge',async({browser})=>{
 if(process.env.TULSHE_REGISTERED_JSON_EXECUTION_RELEASE!=='1')throw new Error('Explicit registered-JSON campaign release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_REGISTERED_JSON_FIXTURE!,'utf8'));
 const ids=Object.keys(fixture.definitions),[action,extraction]=ids;
 const workspace={'X-Workspace-ID':'workspace_alpha'};
 const authority={'X-Registered-Fixture-Key':fixture.control_key};
 const checks:{id:string;passed:true;detail?:unknown}[]=[];
 const checked=(id:string,detail?:unknown)=>{checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2)+'\n');};
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();
 const posts:{key:string|undefined;body:unknown}[]=[];
 page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});});
 const evidence=async()=>{const r=await page.request.get(fixture.api+'/_fixture/evidence',{headers:authority});expect(r.ok(),await r.text()).toBe(true);return r.json();};
 const control=async(mode='valid',release=true,withdraw:string[]=[])=>{
  const r=await page.request.post(fixture.api+'/_fixture/control',{headers:authority,data:{mode,release,withdraw}});
  expect(r.ok(),await r.text()).toBe(true);
 };
 const job=async(id:string)=>{const r=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers:workspace});expect(r.status(),await r.text()).toBe(200);return r.json();};
 const terminal=async(id:string,state:string)=>{await expect.poll(async()=>(await job(id)).state,{timeout:30000}).toBe(state);return job(id);};
 const count=async(kind:string)=>(await evidence()).calls.filter((row:{kind:string})=>row.kind===kind).length;
 const closed=async(n:number)=>{await expect.poll(()=>count('closed'),{timeout:10000}).toBe(n);};
 const login=async(target:Page,name:RegExp)=>{
  await target.goto(fixture.web);await target.getByRole('button',{name:'Connect workspace',exact:true}).first().click();
  await target.getByRole('button',{name}).click();await expect(target.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
 };
 const format=async(id:string)=>{
  await page.getByLabel('Model',{exact:true}).selectOption('text-qwen35-9b');
  const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();
  await page.getByLabel('Response format',{exact:true}).selectOption(id);
 };
 const create=async(id:string,prompt:string)=>{
  await page.getByRole('button',{name:'Create',exact:true}).first().click();await format(id);await page.getByLabel('Prompt',{exact:true}).fill(prompt);
  const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  const response=await admitted;expect(response.status(),await response.text()).toBe(202);return response.json();
 };
 const copied=async(id:string)=>{
  const region=page.getByRole('region',{name:'JSON response',exact:true});await expect(region).toBeVisible();
  await expect.poll(async()=>JSON.parse(await region.locator('pre').innerText())).toEqual(fixture.definitions[id].fixture_value);
  await expect(region.locator('script,img')).toHaveCount(0);expect(await page.evaluate(()=>(globalThis as any).__registeredJSONXss)).toBeUndefined();
  await region.getByRole('button',{name:'Copy JSON',exact:true}).click();
  expect(JSON.parse(await page.evaluate(()=>navigator.clipboard.readText()))).toEqual(fixture.definitions[id].fixture_value);
 };
 const noOutput=async(id:string,state:string)=>{
  const value=await terminal(id,state);expect(value.result).toBeNull();expect(value.output_text??'').toBe('');
  expect(value.charged_credits).toBe(0);expect(value.released_credits).toBe(20);
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
 };
 try{
  await login(page,/^Alice /);await format(action);
  const feed=await(await page.request.get(fixture.api+'/v1/capabilities',{headers:workspace})).json();
  const capability=feed.capabilities.find((row:{id:string})=>row.id==='text-qwen35-9b');
  const descriptors=capability.output_presets.filter((row:{preset_id:string})=>ids.includes(row.preset_id));
  expect(descriptors.map((row:{preset_id:string})=>row.preset_id)).toEqual(ids);
  for(const descriptor of descriptors){
   expect(Object.keys(descriptor).sort()).toEqual(['cancel_terms','label','partial_terms','preset_id','schema_sha256']);
   expect(descriptor.schema_sha256).toBe(fixture.definitions[descriptor.preset_id].schema_sha256);
  }
  await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
  checked('two-server-approved-shapes-appear-in-existing-response-format-dropdown');
  const before=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers:workspace})).json();
  await control();const first=await create(action,'Return only the nested action items document.');
  const firstDone=await terminal(first.id,'completed');await closed(1);await copied(action);
  const profile=firstDone.output_profile;
  expect(profile.version).toBe(2);expect(profile.preset_id).toBe(action);expect(profile.format_sha256).toBe(fixture.definitions[action].format_sha256);
  expect(profile.schema_json).toBe(fixture.definitions[action].schema_json);expect(firstDone.result.structured_output.output_profile).toEqual(profile);
  expect(firstDone.result.structured_output.value.answer).toBeUndefined();
  checked('nested-custom-object-completes-copies-safe-unicode-and-retains-v2-format-schema');

  await control('valid',false);await page.getByRole('button',{name:'Create',exact:true}).first().click();await format(extraction);
  await page.getByLabel('Prompt',{exact:true}).fill('Return the extraction classification document.');
  let firstAck=true,secondID='';
  await page.route('**/v1/jobs',async route=>{
   if(firstAck&&route.request().method()==='POST'){firstAck=false;const r=await route.fetch();expect(r.status()).toBe(202);secondID=(await r.json()).id;await route.abort('failed');}
   else await route.continue();
  });
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();await page.reload();
  await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  await expect(page.getByRole('button',{name:'Cancel JSON response',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Copy JSON',exact:true})).toHaveCount(0);
  expect(posts).toHaveLength(3);expect(posts[2]).toEqual(posts[1]);
  const pending=await job(secondID);expect(pending.result).toBeNull();expect(pending.output_text??'').toBe('');
  checked('custom-lost-ack-reload-reuses-same-job-and-hides-partial-fragments',{key_sha256:createHash('sha256').update(posts[1].key!).digest('hex')});
  await control();const second=await terminal(secondID,'completed');await closed(2);await copied(extraction);
  expect(second.output_profile.format_sha256).toBe(fixture.definitions[extraction].format_sha256);
  expect(second.result.structured_output.value.priority).toBe(3);expect(second.result.structured_output.value.needs_review).toBe(true);
  await page.reload();await copied(extraction);await page.goto(fixture.web+'/#/jobs/'+first.id);await copied(action);
  await page.goto(fixture.web+'/#/jobs/'+secondID);await copied(extraction);await page.unroute('**/v1/jobs');
  checked('classification-numbers-booleans-and-both-history-shapes-survive-reload');

  await control('valid',false);const cancelled=await create(action,'Cancel this custom document before complete delivery.');
  await expect.poll(()=>count('engine')).toBe(3);await page.getByRole('button',{name:'Cancel JSON response',exact:true}).click();
  await control();await noOutput(cancelled.id,'cancelled');await closed(3);
  checked('custom-cancellation-discards-whole-json-and-refunds-once');
  await control('invalid',false);const invalid=await create(action,'Reject the complete document with an extra field.');
  await expect.poll(()=>count('engine')).toBe(4);await control('invalid',true);await noOutput(invalid.id,'failed');await closed(4);
  checked('custom-schema-invalid-completion-publishes-nothing-and-refunds');

  await control('valid',false);const withdrawn=await create(extraction,'Withdraw the selected format while its response is blocked.');
  await expect.poll(()=>count('engine')).toBe(5);await control('valid',true,[extraction]);await noOutput(withdrawn.id,'failed');await closed(5);
  const afterFeed=await(await page.request.get(fixture.api+'/v1/capabilities',{headers:workspace})).json();
  const remaining=afterFeed.capabilities.find((row:{id:string})=>row.id==='text-qwen35-9b').output_presets.map((row:{preset_id:string})=>row.preset_id);
  expect(remaining).toContain(action);expect(remaining).not.toContain(extraction);expect(remaining).toContain('answer-json-v1');expect(remaining).toContain('outline-json-v1');
  await page.goto(fixture.web+'/#/jobs/'+secondID);await copied(extraction);
  checked('midstream-withdrawal-denies-publication-and-new-selection-but-retains-completed-history');
  const stillAvailable=await create(action,'The other registered format remains available.');await terminal(stillAvailable.id,'completed');await closed(6);await copied(action);

  const foreignContext=await browser.newContext();
  try{
   const foreign=await foreignContext.newPage();await login(foreign,/^Bob /);
   const denied=await foreign.request.get(fixture.api+'/v1/jobs/'+secondID,{headers:{'X-Workspace-ID':'workspace_beta'}});
   expect(denied.status()).toBe(404);expect(await denied.text()).not.toContain('schema_json');
  }finally{await foreignContext.close().catch(()=>{});}
  checked('foreign-workspace-cannot-read-custom-object-or-retained-schema');
  const after=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers:workspace})).json();
  expect(before.available_credits-after.available_credits).toBe(60);expect(after.held_credits).toBe(0);
  const result=await evidence();expect(result.jobs).toHaveLength(6);expect(result.attempts).toBe(6);expect(result.settlements).toBe(6);
  expect(result.total_charge).toBe(60);expect(result.total_released).toBe(60);expect(result.held_credits).toBe(0);
  expect(result.events.result).toBe(3);expect(result.events.token??0).toBe(0);
  expect(result.calls.filter((row:{kind:string})=>row.kind==='engine')).toHaveLength(6);
  expect(result.calls.filter((row:{kind:string})=>row.kind.startsWith('forbidden'))).toHaveLength(0);
  expect(result.native_model_starts).toBe(0);expect(result.gpu_calls).toBe(0);
  for(const item of result.jobs){expect(item.charged_credits).toBe(item.state==='completed'?20:0);expect(item.released_credits).toBe(item.state==='completed'?0:20);}
  checked('six-real-api-worker-http-jobs-reconcile-sixty-credits-no-token-events-no-model-retry');
 }finally{await context.close().catch(()=>{});}
});
