import {test,expect,type Page,type BrowserContext} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';

test.describe.configure({mode:'serial'});
const sha256=(value:string)=>createHash('sha256').update(value).digest('hex');
async function guardedContext(context:BrowserContext,fixture:any,unexpected:string[]){
 context.setDefaultTimeout(15000);context.setDefaultNavigationTimeout(15000);
 await context.route('**/*',async route=>{const url=new URL(route.request().url());if(!['http:','https:'].includes(url.protocol)||[fixture.api,fixture.web].includes(url.origin))await route.continue();else{unexpected.push(url.origin);await route.abort('blockedbyclient');}});
}

test('server registered nested and classification JSON complete copy history cancel withdrawal and one charge',async({browser})=>{
 if(process.env.TULSHE_REGISTERED_JSON_EXECUTION_RELEASE!=='1')throw new Error('Explicit registered-JSON campaign release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_REGISTERED_JSON_FIXTURE!,'utf8'));
 const ids=Object.keys(fixture.definitions),[action,extraction]=ids;
 const workspace={'X-Workspace-ID':'workspace_alpha'};
 const authority={'X-Registered-Fixture-Key':fixture.control_key};
 const checks:{id:string;passed:true;detail?:unknown}[]=[];
 const checked=(id:string,detail?:unknown)=>{checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2)+'\n');};
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();
 const unexpectedOrigins:string[]=[];await guardedContext(context,fixture,unexpectedOrigins);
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
   const origin=new URL(route.request().url()).origin;if(![fixture.api,fixture.web].includes(origin)){unexpectedOrigins.push(origin);await route.abort('blockedbyclient');return;}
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
   await guardedContext(foreignContext,fixture,unexpectedOrigins);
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
  expect(unexpectedOrigins).toEqual([]);
  checked('six-real-api-worker-http-jobs-reconcile-sixty-credits-no-token-events-no-model-retry');
  writeFileSync(fixture.browser_receipt,JSON.stringify({passed:true,scope:'Original six registered-JSON jobs before the separate ordinary-text batch journey.',checks,job_posts:posts.length,unexpected_origins:unexpectedOrigins,final:result},null,2)+'\n');
 }finally{await context.close().catch(()=>{});}
});

test('batch retained terms and lost acknowledgement preserve real quote identity across reload',async({browser})=>{
 if(process.env.TULSHE_REGISTERED_JSON_EXECUTION_RELEASE!=='1')throw new Error('Explicit registered-JSON campaign release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_REGISTERED_JSON_FIXTURE!,'utf8'));
 const original=JSON.parse(readFileSync(fixture.browser_receipt,'utf8'));expect(original.passed).toBe(true);expect(original.checks).toHaveLength(9);expect(original.final.jobs).toHaveLength(6);
 const proof:any={passed:false,scope:'Real Account policy change, retained quote and ordinary deterministic CPU text batch; no additional private tokenizer/completion/model calls.',checks:[],unexpected_origins:[],policy_job_posts:0,policy_quote_posts:0};
 const save=()=>writeFileSync(fixture.batch_availability_receipt,JSON.stringify(proof,null,2)+'\n');
 const checked=(id:string)=>{proof.checks.push({id,passed:true});save();};
 const context=await browser.newContext(),policyContext=await browser.newContext();
 await guardedContext(context,fixture,proof.unexpected_origins);await guardedContext(policyContext,fixture,proof.unexpected_origins);
 const page=await context.newPage(),policy=await policyContext.newPage();
 const workspace={'X-Workspace-ID':'workspace_alpha'},authority={'X-Registered-Fixture-Key':fixture.control_key};
 const posts:{key:string|undefined;body:any}[]=[],quotes:any[]=[],acceptedIDs:string[]=[];
 page.on('request',request=>{const name=new URL(request.url()).pathname;if(request.method()==='POST'&&name==='/v1/jobs')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});});
 page.on('response',async response=>{if(response.request().method()==='POST'&&new URL(response.url()).pathname==='/v1/quotes'&&response.ok()){quotes.push(await response.json());}});
 policy.on('request',request=>{if(request.method()==='POST'){const name=new URL(request.url()).pathname;if(name==='/v1/jobs')proof.policy_job_posts++;if(name==='/v1/quotes')proof.policy_quote_posts++;}});
 const evidence=async()=>{const r=await page.request.get(fixture.api+'/_fixture/evidence',{headers:authority});expect(r.status(),await r.text()).toBe(200);return r.json();};
 const login=async(target:Page)=>{await target.goto(fixture.web);await target.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await target.getByRole('button',{name:/^Alice /}).click();await expect(target.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();};
 const getJob=async(id:string)=>{const r=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers:workspace});expect(r.status(),await r.text()).toBe(200);return r.json();};
 const projectID=original.final.jobs[0].project_id;
 const stored=()=>page.evaluate(project=>{for(let i=0;i<sessionStorage.length;i++){const name=sessionStorage.key(i)!;if(name.startsWith('tulshe:batch:')&&name.endsWith(':workspace_alpha:'+project))return JSON.parse(sessionStorage.getItem(name)!);}return null;},projectID);
 const openBatch=async()=>{await page.getByText('Batch creation',{exact:true}).click();return page.locator('details').filter({has:page.getByText('Batch creation',{exact:true})});};
 const promptOne='Public original batch fixture: a short greeting for the first saved draft.';
 const promptTwo='Public original batch fixture: a short farewell for the second saved draft.';
 try{
  await login(page);await page.goto(fixture.web+'/#/projects/'+projectID);await expect(page.getByRole('region',{name:'Project details',exact:true})).toBeVisible();
  let batch=await openBatch();await page.getByLabel('Batch model',{exact:true}).selectOption('text-standard');
  await page.getByLabel('Batch prompt 1',{exact:true}).fill(promptOne);await page.getByRole('button',{name:'Add batch item',exact:true}).click();await page.getByLabel('Batch prompt 2',{exact:true}).fill(promptTwo);
  const item=()=>batch.getByRole('group',{name:'Batch item 1',exact:true});
  await expect(batch).toContainText('40 cumulative credits maximum');await expect(item().getByRole('note',{name:'Content availability',exact:true})).toContainText('Hosted content: up to 30 days.');await expect(item().locator('.generation-limit')).toHaveCount(0);
  const before=await evidence();expect(before.jobs).toHaveLength(6);expect(before.held_credits).toBe(0);expect(before.workspace_retention_days).toBeNull();expect(before.calls).toEqual(original.final.calls);
  proof.original_receipt_sha256=sha256(readFileSync(fixture.browser_receipt,'utf8'));proof.original_snapshot={jobs:6,attempts:before.attempts,settlements:before.settlements,total_charge:before.total_charge,total_released:before.total_released,held_credits:before.held_credits,quote_count:before.quote_count,private_calls_sha256:sha256(JSON.stringify(before.calls))};
  checked('two-twenty-credit-drafts-show-catalog-thirty-day-retention-without-inventing-time-budget');

  await login(policy);await policy.getByRole('button',{name:'Account',exact:true}).click();await policy.getByRole('button',{name:'Verify local test identity',exact:true}).click();await expect(policy.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();
  await policy.getByLabel('Retention days',{exact:true}).fill('1');const changed=policy.waitForResponse(response=>new URL(response.url()).pathname==='/v1/workspaces/workspace_alpha/settings'&&response.request().method()==='PATCH');await policy.getByRole('button',{name:'Save workspace policies',exact:true}).click();const settings=await changed;expect(settings.status(),await settings.text()).toBe(200);expect((await settings.json()).retention_days).toBe(1);await expect(policy.getByRole('status').filter({hasText:'Workspace settings saved'})).toBeVisible();
  await expect(item().getByRole('note',{name:'Content availability',exact:true})).toContainText('Hosted content: up to 30 days.');
  const fresh=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST');await batch.getByRole('button',{name:'Create batch',exact:true}).click();const quoteResponse=await fresh;expect(quoteResponse.status(),await quoteResponse.text()).toBe(201);const retained=await quoteResponse.json();
  expect(retained.retention_days).toBe(1);expect(retained.capability_id).toBe('text-standard');expect(retained.model_id).toBe('text-standard');expect(retained.route).toBe('fixture-vllm');expect(retained.environment_profile).toBe('cpu-dev');expect(retained.max_credits).toBe(20);expect(retained.limits).toEqual({max_input_tokens:8000,max_output_tokens:2000});
  await expect(batch.getByRole('status')).toContainText('availability terms changed');await expect(item().getByRole('note',{name:'Content availability',exact:true})).toContainText('Hosted content: up to 1 day.');await expect(item().locator('.generation-limit')).toHaveCount(0);
  const terms=item().getByRole('group',{name:'Creation terms',exact:true});await expect(terms).toContainText('Model: text-standard');await expect(terms).toContainText(retained.cancel_terms);await expect(terms).toContainText(retained.partial_terms);if(retained.data_handling_terms)await expect(terms).toContainText(retained.data_handling_terms);
  const funding=({allowance:'Included credits',paid:'Purchased credits',mixed:'Included and purchased credits'} as Record<string,string>)[retained.funding_source];expect(funding).toBeTruthy();await expect(terms).toContainText('Funding: '+funding+'.');await expect(terms.locator('time')).toHaveAttribute('datetime',retained.expires_at);
  const saved=await stored();expect(saved.units[0].prepared.phase).toBe('ready');expect(saved.units[0].prepared.quote).toEqual(retained);expect(saved.units[1].prepared).toBeUndefined();expect(posts).toHaveLength(0);
  const held=await evidence();expect(held.jobs).toHaveLength(6);expect(held.quote_count).toBe(before.quote_count+1);expect(held.held_credits).toBe(0);expect(held.settlements).toBe(before.settlements);expect(held.total_charge).toBe(before.total_charge);expect(held.total_released).toBe(before.total_released);expect(held.calls).toEqual(before.calls);
  proof.retained_quote={id:retained.id,retention_days:retained.retention_days,limits:retained.limits,max_credits:retained.max_credits,model_id:retained.model_id,route:retained.route,price_expires_at:retained.expires_at,funding_source:retained.funding_source,key_sha256:sha256(saved.units[0].prepared.key),first_click_job_posts:0,first_click_new_quotes:1,first_click_held_credits:0};
  checked('real-second-context-policy-change-retains-one-day-quote-and-shows-actual-terms-before-any-hold');

  let loseFirst=true;
  await page.route('**/v1/jobs',async route=>{const origin=new URL(route.request().url()).origin;if(![fixture.api,fixture.web].includes(origin)){proof.unexpected_origins.push(origin);save();await route.abort('blockedbyclient');return;}if(route.request().method()!=='POST')return route.continue();const response=await route.fetch();expect(response.status(),await response.text()).toBe(202);const job=await response.json();acceptedIDs.push(job.id);if(loseFirst){loseFirst=false;await route.abort('failed');}else await route.fulfill({response,json:job});});
  await batch.getByRole('button',{name:'Create batch',exact:true}).click();await expect(batch.getByRole('button',{name:'Retry same batch attempts',exact:true})).toBeVisible();expect(posts).toHaveLength(1);expect(posts[0].body.quote_id).toBe(retained.id);expect(posts[0].key).toBe(saved.units[0].prepared.key);await expect.poll(()=>quotes.length).toBe(1);
  await expect.poll(async()=>(await stored())?.units[0]?.prepared?.phase).toBe('uncertain');await expect(batch.getByRole('button',{name:'Retry same batch attempts',exact:true})).toBeEnabled();const uncertain=await stored();expect(uncertain.units[0].prepared.phase).toBe('uncertain');expect(uncertain.units[0].prepared.key).toBe(saved.units[0].prepared.key);expect(uncertain.units[1].prepared).toBeUndefined();expect(uncertain.units[1].job).toBeUndefined();await expect(page.getByLabel('Batch model',{exact:true})).toBeDisabled();
  checked('lost-real-acceptance-ack-keeps-same-quote-key-and-leaves-next-item-unsubmitted');
  await page.reload();batch=await openBatch();await expect(batch.getByRole('button',{name:'Retry same batch attempts',exact:true})).toBeVisible();await expect(batch.getByRole('group',{name:'Batch item 2',exact:true}).getByRole('note',{name:'Content availability',exact:true})).toContainText('Hosted content: up to 1 day.');await batch.getByRole('button',{name:'Retry same batch attempts',exact:true}).click();await expect(batch.getByRole('button').filter({hasText:'open job'})).toHaveCount(2);
  expect(posts).toHaveLength(3);expect(posts[1]).toEqual(posts[0]);expect(posts[2].key).not.toBe(posts[0].key);expect(posts[2].body.quote_id).not.toBe(retained.id);expect(acceptedIDs).toHaveLength(3);expect(acceptedIDs[0]).toBe(acceptedIDs[1]);expect(acceptedIDs[2]).not.toBe(acceptedIDs[0]);await expect.poll(()=>quotes.length).toBe(2);expect(quotes[0].id).toBe(retained.id);expect(quotes[1].id).toBe(posts[2].body.quote_id);expect(quotes[1].retention_days).toBe(1);
  const completed:any[]=[];for(const [index,id] of [acceptedIDs[0],acceptedIDs[2]].entries()){await expect.poll(async()=>(await getJob(id)).state,{timeout:30000}).toBe('completed');const done=await getJob(id);expect(done.project_id).toBe(projectID);expect(done.charged_credits).toBe(20);expect(done.released_credits).toBe(0);expect(done.result.text).toContain(index===0?promptOne:promptTwo);expect(done.result.provenance.engine).toBe('fixture-vllm');expect(done.result.provenance.environment_profile).toBe('cpu-dev');expect(done.result.provenance.synthetic).toBe(true);completed.push(done);await page.goto(fixture.web+'/#/jobs/'+id);const history=page.getByRole('region',{name:'Job result',exact:true});await expect(history.locator('.text-output')).toContainText(done.result.text);await page.reload();await expect(page.getByRole('region',{name:'Job result',exact:true}).locator('.text-output')).toContainText(done.result.text);}
  checked('reload-replays-one-identity-and-admits-second-item-with-distinct-quote-key-and-readable-history');
  const final=await evidence();expect(final.jobs).toHaveLength(8);expect(final.attempts).toBe(6);expect(final.settlements).toBe(8);expect(final.total_charge).toBe(100);expect(final.total_released).toBe(60);expect(final.held_credits).toBe(0);expect(final.quote_count).toBe(before.quote_count+2);expect(final.calls).toEqual(before.calls);expect(final.events).toEqual(before.events);expect(final.native_model_starts).toBe(0);expect(final.gpu_calls).toBe(0);
  const originalIDs=new Set(before.jobs.map((row:any)=>row.id));expect(final.jobs.filter((row:any)=>originalIDs.has(row.id))).toEqual(before.jobs);const added=final.jobs.filter((row:any)=>!originalIDs.has(row.id));expect(added).toHaveLength(2);for(const row of added){expect(row.preset_id).toBe('plain');expect(row.retention_days).toBe(1);expect(row.route).toBe('fixture-vllm');expect(row.charged_credits).toBe(20);expect(row.released_credits).toBe(0);}
  expect(proof.policy_job_posts).toBe(0);expect(proof.policy_quote_posts).toBe(0);expect(proof.unexpected_origins).toEqual([]);
  proof.job_posts=posts.length;proof.new_quotes=quotes.length;proof.replayed_same_quote_key_job=true;proof.distinct_second_quote_key=true;proof.private_calls_unchanged=true;proof.new_job_ids=completed.map(row=>row.id);proof.job_key_sha256=posts.map(row=>sha256(row.key!));proof.final=final;proof.passed=true;checked('eight-jobs-reconcile-one-hundred-charged-sixty-released-zero-held-without-new-private-runtime-calls');
 }catch(error){proof.failure_class=error instanceof Error?error.name:'Unknown';save();throw error;}
 finally{await policyContext.close().catch(()=>{});await context.close().catch(()=>{});}
});

test('new admission rejects a genuinely stale longer retention quote and keeps the draft for explicit fresh terms',async({browser})=>{
 if(process.env.TULSHE_REGISTERED_JSON_EXECUTION_RELEASE!=='1')throw new Error('Explicit registered-JSON campaign release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_REGISTERED_JSON_FIXTURE!,'utf8'));
 const previous=JSON.parse(readFileSync(fixture.batch_availability_receipt,'utf8'));expect(previous.passed).toBe(true);expect(previous.final.jobs).toHaveLength(8);
 const proof:any={passed:false,scope:'Actual unchanged quote response delayed across public workspace policy save, real stale admission rejection and one ordinary CPU text job.',checks:[],unexpected_origins:[],policy_job_posts:0,policy_quote_posts:0};
 const save=()=>writeFileSync(fixture.admission_retention_receipt,JSON.stringify(proof,null,2)+'\n');
 const checked=(id:string)=>{proof.checks.push({id,passed:true});save();};
 const context=await browser.newContext(),policyContext=await browser.newContext();await guardedContext(context,fixture,proof.unexpected_origins);await guardedContext(policyContext,fixture,proof.unexpected_origins);
 const page=await context.newPage(),policy=await policyContext.newPage();
 const workspace={'X-Workspace-ID':'workspace_alpha'},authority={'X-Registered-Fixture-Key':fixture.control_key};
 const posts:{key:string|undefined;body:any}[]=[];
 page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/v1/jobs')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});});
 policy.on('request',request=>{if(request.method()==='POST'){const name=new URL(request.url()).pathname;if(name==='/v1/jobs')proof.policy_job_posts++;if(name==='/v1/quotes')proof.policy_quote_posts++;}});
 const login=async(target:Page)=>{await target.goto(fixture.web);await target.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await target.getByRole('button',{name:/^Alice /}).click();await expect(target.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();};
 const evidence=async()=>{const r=await page.request.get(fixture.api+'/_fixture/evidence',{headers:authority});expect(r.status(),await r.text()).toBe(200);return r.json();};
 const savePolicy=async(days:number)=>{await policy.getByLabel('Retention days',{exact:true}).fill(String(days));const waiting=policy.waitForResponse(response=>new URL(response.url()).pathname==='/v1/workspaces/workspace_alpha/settings'&&response.request().method()==='PATCH');await policy.getByRole('button',{name:'Save workspace policies',exact:true}).click();const response=await waiting;expect(response.status(),await response.text()).toBe(200);expect((await response.json()).retention_days).toBe(days);await expect(policy.getByRole('status').filter({hasText:'Workspace settings saved'})).toBeVisible();};
 const stored=()=>page.evaluate(()=>{for(let i=0;i<sessionStorage.length;i++){const key=sessionStorage.key(i)!;if(key.startsWith('tulshe:submission:')&&key.endsWith(':workspace_alpha'))return JSON.parse(sessionStorage.getItem(key)!);}return null;});
 let releaseQuote!:()=>void;const release=new Promise<void>(resolve=>{releaseQuote=resolve;});let captured:any=null,oldBody='';
 try{
  // F8 intentionally ended at1 day. Relax through the public UI before the
  // primary page loads its genuine30-day catalog; accepted job rows stay intact.
  await login(policy);await policy.getByRole('button',{name:'Account',exact:true}).click();await policy.getByRole('button',{name:'Verify local test identity',exact:true}).click();await expect(policy.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();await savePolicy(30);
  await login(page);await page.getByLabel('Model',{exact:true}).selectOption('text-standard');const composer=page.getByRole('region',{name:'Creation studio',exact:true});const prompt='Original stale-retention admission fixture; preserve this complete draft.';await page.getByLabel('Prompt',{exact:true}).fill(prompt);await expect(composer.getByRole('note',{name:'Content availability',exact:true})).toContainText('Hosted content: up to 30 days.');
  const before=await evidence();expect(before.jobs).toEqual(previous.final.jobs);expect(before.calls).toEqual(previous.final.calls);expect(before.held_credits).toBe(0);proof.previous_batch_receipt_sha256=sha256(readFileSync(fixture.batch_availability_receipt,'utf8'));
  let holdFirst=true;
  await page.route('**/v1/quotes',async route=>{const origin=new URL(route.request().url()).origin;if(![fixture.api,fixture.web].includes(origin)){proof.unexpected_origins.push(origin);save();await route.abort('blockedbyclient');return;}if(route.request().method()!=='POST'||!holdFirst)return route.continue();holdFirst=false;const response=await route.fetch();expect(response.status(),await response.text()).toBe(201);oldBody=(await response.body()).toString('utf8');captured=JSON.parse(oldBody);await release;await route.fulfill({response});});
  const originalResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST');await composer.getByRole('button',{name:'Create',exact:true}).click();await expect.poll(()=>captured!==null).toBe(true);expect(captured.retention_days).toBe(30);expect(captured.capability_id).toBe('text-standard');expect(posts).toHaveLength(0);checked('real-thirty-day-quote-captured-with-original-response-and-no-admission');
  await savePolicy(1);const rejectedResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');releaseQuote();const delivered=await originalResponse;expect(sha256((await delivered.body()).toString('utf8'))).toBe(sha256(oldBody));const rejected=await rejectedResponse;expect(rejected.status(),await rejected.text()).toBe(409);expect((await rejected.json()).error.code).toBe('stale_quote');
  await expect(page.getByRole('alert').filter({hasText:'Workspace or model availability terms changed.'})).toBeVisible();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(prompt);await expect.poll(stored).toBeNull();await expect(composer.getByRole('button',{name:'Create',exact:true})).toBeEnabled();expect(posts).toHaveLength(1);expect(posts[0].body.quote_id).toBe(captured.id);
  const denied=await evidence();expect(denied.jobs).toEqual(before.jobs);expect(denied.quote_count).toBe(before.quote_count+1);expect(denied.held_credits).toBe(0);expect(denied.admission_effects).toEqual(before.admission_effects);expect(denied.calls).toEqual(before.calls);expect(denied.total_charge).toBe(before.total_charge);expect(denied.total_released).toBe(before.total_released);proof.stale_rejection={status:409,code:'stale_quote',unchanged_delivered_quote_body_sha256:sha256(oldBody),quoted_retention_days:30,current_policy_days:1,added_jobs:0,held_credits:0,admission_effect_counts_unchanged:true,draft_preserved:true};checked('public-tightening-rejects-first-admission-before-any-financial-or-queue-effects');
  const freshResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST');await composer.getByRole('button',{name:'Create',exact:true}).click();const fresh=await freshResponse;expect(fresh.status(),await fresh.text()).toBe(201);const q=await fresh.json();expect(q.retention_days).toBe(1);expect(q.id).not.toBe(captured.id);await expect(composer.locator('.composer-message')).toContainText('availability terms changed');await expect(composer.getByRole('note',{name:'Content availability',exact:true})).toContainText('Hosted content: up to 1 day.');expect(posts).toHaveLength(1);const ready=await stored();expect(ready.phase).toBe('ready');expect(ready.quote).toEqual(q);
  const freshPaused=await evidence();expect(freshPaused.jobs).toEqual(before.jobs);expect(freshPaused.held_credits).toBe(0);expect(freshPaused.quote_count).toBe(before.quote_count+2);expect(freshPaused.admission_effects).toEqual(before.admission_effects);
  const admittedResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');await composer.getByRole('button',{name:'Create',exact:true}).click();const admitted=await admittedResponse;expect(admitted.status(),await admitted.text()).toBe(202);const job=await admitted.json();expect(posts).toHaveLength(2);expect(posts[1].body.quote_id).toBe(q.id);expect(posts[1].key).toBe(ready.key);expect(posts[1].key).not.toBe(posts[0].key);proof.fresh_admission={retention_days:1,quote_id:q.id,job_id:job.id,same_retained_quote_and_key:true,key_sha256:sha256(ready.key)};checked('fresh-one-day-terms-pause-before-same-quote-key-admits-on-explicit-create');
  const getJob=async()=>{const response=await page.request.get(fixture.api+'/v1/jobs/'+job.id,{headers:workspace});expect(response.status()).toBe(200);return response.json();};await expect.poll(async()=>(await getJob()).state,{timeout:30000}).toBe('completed');const done=await getJob();expect(done.charged_credits).toBe(20);expect(done.released_credits).toBe(0);expect(done.result.text).toContain(prompt);expect(done.result.provenance.engine).toBe('fixture-vllm');await page.reload();await expect(page.getByRole('region',{name:'Job result',exact:true}).locator('.text-output')).toContainText(done.result.text);
  const final=await evidence();expect(final.jobs).toHaveLength(9);expect(final.attempts).toBe(6);expect(final.settlements).toBe(9);expect(final.total_charge).toBe(120);expect(final.total_released).toBe(60);expect(final.held_credits).toBe(0);expect(final.quote_count).toBe(before.quote_count+2);expect(final.calls).toEqual(before.calls);expect(final.events).toEqual(before.events);const previousIDs=new Set(before.jobs.map((row:any)=>row.id));expect(final.jobs.filter((row:any)=>previousIDs.has(row.id))).toEqual(before.jobs);const added=final.jobs.filter((row:any)=>!previousIDs.has(row.id));expect(added).toHaveLength(1);expect(added[0].id).toBe(job.id);expect(added[0].retention_days).toBe(1);expect(added[0].route).toBe('fixture-vllm');expect(final.native_model_starts).toBe(0);expect(final.gpu_calls).toBe(0);expect(proof.unexpected_origins).toEqual([]);expect(proof.policy_job_posts).toBe(0);expect(proof.policy_quote_posts).toBe(0);proof.job_posts=posts.length;proof.new_quotes=2;proof.previous_eight_jobs_and_private_calls_unchanged=true;proof.final=final;proof.passed=true;checked('nine-jobs-reconcile-one-hundred-twenty-charged-sixty-released-zero-held-without-new-private-calls');
 }catch(error){proof.failure_class=error instanceof Error?error.name:'Unknown';save();throw error;}
 finally{releaseQuote();await policyContext.close().catch(()=>{});await context.close().catch(()=>{});}
});
