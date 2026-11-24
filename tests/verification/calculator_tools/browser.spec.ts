import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync,renameSync} from 'node:fs';
import {createHash} from 'node:crypto';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_CALCULATOR_BROWSER_FIXTURE!,'utf8'));
const PRESET='calculator-v1',CALL='calculator.call.v1',FINAL='calculator.final.v1',headers={'X-Workspace-ID':'workspace_alpha'};
const checks:{id:string;passed:true;detail?:unknown}[]=[];
const diagnostics:{id:string;at:string;detail?:unknown}[]=[];let currentStep='initialization';
function observed(id:string,detail?:unknown){
 currentStep=id;diagnostics.push({id,at:new Date().toISOString(),detail});
 writeFileSync(fixture.diagnostics_file+'.new',JSON.stringify({schema_version:'1.0.0',current_step:currentStep,events:diagnostics.slice(-512)},null,2));renameSync(fixture.diagnostics_file+'.new',fixture.diagnostics_file);
}
function checked(id:string,detail?:unknown){checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2));observed('milestone',{id});}
function control(mode='success',release_after_call=true,withdraw=false){writeFileSync(fixture.control_file+'.new',JSON.stringify({mode,release_after_call,withdraw}));renameSync(fixture.control_file+'.new',fixture.control_file);observed('control',{mode,release_after_call,withdraw});}
async function evidence(page:Page){return(await page.request.get(fixture.api+'/_fixture/evidence')).json();}
async function job(page:Page,id:string){const r=await page.request.get(fixture.api+'/v1/jobs/'+id,{headers});expect(r.status(),await r.text()).toBe(200);return r.json();}
async function terminal(page:Page,id:string,state:string){let previous='';observed('terminal-wait',{id,expected:state});await expect.poll(async()=>{const value=await job(page,id);if(value.state!==previous){previous=value.state;observed('terminal-state',{id,expected:state,actual:value.state,charged_credits:value.charged_credits,released_credits:value.released_credits});}return value.state;},{timeout:20000}).toBe(state);return job(page,id);}
async function callSaved(page:Page,id:string){
 observed('call-checkpoint-wait',{id});
 await expect.poll(async()=>{const e=await evidence(page);return e.phase_receipts.find((r:{job_id:string;stage_id:string})=>r.job_id===id&&r.stage_id===CALL)?.state;},{timeout:15000}).toBe('completed');
 observed('call-checkpoint-saved',{id});
}
async function login(page:Page,name:RegExp){await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();await page.getByRole('button',{name}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();}
async function selectCalculator(page:Page){
 await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
 const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();
 await page.getByLabel('Calculator',{exact:true}).selectOption(PRESET);
}
async function create(page:Page,prompt:string){
 observed('create-begin');
 await page.getByRole('button',{name:'Create',exact:true}).first().click();await selectCalculator(page);
 await page.getByLabel('Prompt',{exact:true}).fill(prompt);
 const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const r=await admitted;expect(r.status(),await r.text()).toBe(202);const value=await r.json();observed('create-admitted',{id:value.id,status:r.status()});return value;
}
async function noOutput(page:Page,id:string,state:string){
 const value=await terminal(page,id,state);expect(value.result).toBeNull();expect(value.output_text??'').toBe('');expect(value.charged_credits).toBe(0);expect(value.released_credits).toBe(20);
 await expect(page.getByRole('button',{name:'Copy calculator result',exact:true})).toHaveCount(0);return value;
}
async function copied(page:Page,id:string,large=false){
 const panel=page.getByRole('region',{name:'Calculator response',exact:true});await expect(panel).toBeVisible();
 const expected=large?fixture.large_result:fixture.result,args=large?fixture.large_arguments:fixture.arguments;
 await expect(panel).toContainText(expected.numerator);await expect(panel).toContainText('Local synthetic fixture');
 await expect(panel.locator('script,img')).toHaveCount(0);expect(await page.evaluate(()=>globalThis.__calculatorXss)).toBeUndefined();
 await panel.getByRole('button',{name:'Copy calculator result',exact:true}).click();
 const value=JSON.parse(await page.evaluate(()=>navigator.clipboard.readText()));expect(value.answer).toBe(fixture.answer);
 expect(value.tool_result.arguments).toEqual(args);expect(value.tool_result.result).toEqual(expected);
 const canonical=await job(page,id);expect(value.tool_result).toEqual(canonical.result.tool_result);
 expect(value.tool_result.tool_profile_sha256).toBe(canonical.tool_profile_sha256);
}


test('durable calculator checkpoints survive reload/reclaim while cancellation and invalid phases never publish or charge',async({browser})=>{
 const context=await browser.newContext({permissions:['clipboard-read','clipboard-write']}),page=await context.newPage();
 const posts:{key:string|undefined;body:unknown}[]=[];
 page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST')posts.push({key:r.headers()['idempotency-key'],body:r.postDataJSON()});});
 page.on('pageerror',error=>observed('page-error',{name:error.name,message:error.message,stack:error.stack}));
 try{
  await login(page,/^Alice /);await selectCalculator(page);
  await page.getByLabel('Response format',{exact:true}).selectOption('answer-json-v1');
  await expect(page.getByLabel('Calculator',{exact:true})).toHaveValue('');
  await page.getByLabel('Calculator',{exact:true}).selectOption(PRESET);
  await expect(page.getByLabel('Response format',{exact:true})).toHaveValue('');
  await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
  checked('calculator-and-json-are-mutually-exclusive-in-one-create-composer');
  const before=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();
  control('success',false);await page.getByLabel('Prompt',{exact:true}).fill('Compute an exact reduced fraction with Unicode and markup kept as data.');
  let first=true,firstID='';
  await page.route('**/v1/jobs',async route=>{if(first&&route.request().method()==='POST'){first=false;const r=await route.fetch();expect(r.status()).toBe(202);firstID=(await r.json()).id;await route.abort('failed');}else await route.continue();});
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();await page.reload();
  await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  await expect(page.getByRole('button',{name:'Cancel calculator',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Stop and save',exact:true})).toHaveCount(0);
  expect(posts).toHaveLength(2);expect(posts[1]).toEqual(posts[0]);
  checked('lost-admission-ack-reuses-one-key-and-never-promises-partial-save',{key_sha256:createHash('sha256').update(posts[0].key!).digest('hex')});
  await callSaved(page,firstID);let pending=await job(page,firstID);expect(pending.result).toBeNull();expect(pending.output_text??'').toBe('');
  await expect(page.getByRole('button',{name:'Copy calculator result',exact:true})).toHaveCount(0);
  expect((await evidence(page)).fixture_model_calls).toBe(1);
  checked('real-call-checkpoint-is-private-before-the-final-model-phase');
  control();await terminal(page,firstID,'completed');await copied(page,firstID);
  expect((await evidence(page)).fixture_model_calls).toBe(2);checked('two-model-fixtures-and-pure-math-deliver-one-exact-fraction-receipt');
  const originalOrigin=(await evidence(page)).origins.find((r:{job_id:string})=>r.job_id===firstID).created_at;
  await page.reload();await copied(page,firstID);
  expect((await evidence(page)).origins.find((r:{job_id:string})=>r.job_id===firstID).created_at).toBe(originalOrigin);
  expect((await evidence(page)).fixture_model_calls).toBe(2);checked('history-and-copy-after-reload-do-not-repeat-either-model-phase');
  await page.unroute('**/v1/jobs');

  control('cancel',false);const cancelled=await create(page,'Cancel after the first calculator checkpoint.');
  await callSaved(page,cancelled.id);await expect(page.getByRole('button',{name:'Stop and save',exact:true})).toHaveCount(0);
  observed('cancel-click',{id:cancelled.id});await page.getByRole('button',{name:'Cancel calculator',exact:true}).click();observed('cancel-click-finished',{id:cancelled.id});await noOutput(page,cancelled.id,'cancelled');observed('cancel-terminal-verified',{id:cancelled.id});control('cancel',true);
  checked('authoritative-cancel-after-checkpoint-refunds-without-starting-final');
  control('invalid_args');const invalid=await create(page,'An invalid boolean argument is not an integer.');await noOutput(page,invalid.id,'failed');
  checked('invalid-call-arguments-create-no-valid-checkpoint-or-final-answer');
  control('divide_zero');const zero=await create(page,'Division by zero must fail without a fabricated result.');await noOutput(page,zero.id,'failed');
  checked('division-by-zero-is-an-explicit-refunded-tool-failure');
  control('invalid_final');const finalBad=await create(page,'An empty final answer is not a deliverable.');await noOutput(page,finalBad.id,'failed');
  checked('completed-call-plus-invalid-final-never-publishes-the-tool-receipt');

  control('withdraw',false);const withdrawn=await create(page,'Withdraw only calculator authority after its call checkpoint.');await callSaved(page,withdrawn.id);
  control('withdraw',true,true);await noOutput(page,withdrawn.id,'failed');
  const capabilities=await(await page.request.get(fixture.api+'/v1/capabilities',{headers})).json();
  const cap=capabilities.capabilities.find((r:{id:string})=>r.id==='text-standard');expect(cap.available).toBe(true);expect(cap.tool_presets??[]).toHaveLength(0);expect(cap.output_presets.length).toBe(2);
  checked('profile-withdrawal-after-checkpoint-blocks-final-and-preserves-other-text-formats');
  await page.goto(fixture.web+'/#/jobs/'+firstID);await copied(page,firstID);
  checked('previously-completed-calculator-history-remains-verifiable-after-withdrawal');

  control('replay',true,false);
  let releaseOld!:()=>void,oldReady!:()=>void;
  const oldGate=new Promise<void>(resolve=>releaseOld=resolve),oldStarted=new Promise<void>(resolve=>oldReady=resolve);
  await page.route('**/v1/jobs/'+firstID,async route=>{const response=await route.fetch();oldReady();await oldGate;await route.fulfill({response});});
  await page.reload();await oldStarted;
  await page.getByRole('button',{name:'Create',exact:true}).first().click();await expect(page.getByLabel('Model',{exact:true})).toBeVisible();
  const oldDelivered=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs/'+firstID);releaseOld();await oldDelivered;
  await page.evaluate(()=>new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
  await expect(page.getByRole('region',{name:'Creation studio'})).toBeVisible();await expect(page.getByLabel('Model',{exact:true})).toBeVisible();
  await page.unroute('**/v1/jobs/'+firstID);checked('a-late-history-detail-response-cannot-navigate-away-from-create');
  const replay=await create(page,'Replay only the completed call checkpoint and compute a large exact product.');
  await callSaved(page,replay.id);
  const atCheckpoint=await evidence(page),origin=atCheckpoint.origins.find((r:{job_id:string})=>r.job_id===replay.id).created_at;
  expect(atCheckpoint.phase_receipts.filter((r:{job_id:string})=>r.job_id===replay.id).map((r:{stage_id:string})=>r.stage_id)).toEqual([CALL]);
  const released=await page.request.post(fixture.api+'/_fixture/reclaim',{data:{id:replay.id}});expect(released.status(),await released.text()).toBe(200);
  await terminal(page,replay.id,'completed');const replayed=await evidence(page);
  expect(replayed.origins.find((r:{job_id:string})=>r.job_id===replay.id).created_at).toBe(origin);
  expect(replayed.fixture_model_calls).toBe(10);expect(replayed.inference_intents).toBe(7);
  checked('reclaim-reuses-completed-call-and-original-deadline-without-an-extra-model-call');
  await copied(page,replay.id,true);checked('large-integer-product-stays-exact-through-rendering-and-json-copy');
  await page.reload();await copied(page,replay.id,true);expect((await evidence(page)).fixture_model_calls).toBe(10);
  checked('reclaimed-result-history-is-stable-and-never-generates-again');

  const foreignContext=await browser.newContext(),foreign=await foreignContext.newPage();
  try{await login(foreign,/^Bob /);const r=await foreign.request.get(fixture.api+'/v1/jobs/'+replay.id,{headers:{'X-Workspace-ID':'workspace_beta'}});expect(r.status()).toBe(404);expect(await r.text()).not.toContain(fixture.large_result.numerator);}
  finally{await foreignContext.close().catch(()=>{});}checked('foreign-workspace-cannot-read-the-verified-receipt');
  const after=await(await page.request.get(fixture.api+'/v1/billing/credits',{headers})).json();expect(before.available_credits-after.available_credits).toBe(40);expect(after.held_credits).toBe(0);
  const result=await evidence(page);expect(result.jobs).toHaveLength(7);
  expect(result.jobs.map((r:{state:string})=>r.state).sort()).toEqual(['cancelled','completed','completed','failed','failed','failed','failed']);
  for(const [key,value] of Object.entries({total_charge:40,total_released:100,held_credits:0,result_events:2,token_events:0,inference_intents:7,settlements:7,fixture_model_calls:10,model_phase_rows:10,native_calls:0,provider_calls:0,external_http:0,external_commands:0,gpu_calls:0,model_starts:0}))expect(result[key],key).toBe(value);
  for(const item of result.jobs){expect(item.preset_id).toBe(PRESET);expect(item.charged_credits).toBe(item.state==='completed'?20:0);expect(item.released_credits).toBe(item.state==='completed'?0:20);if(item.state!=='completed'){expect(item.result).toBeNull();expect(item.output_text).toBe('');}}
  checked('seven-workflows-reconcile-one-intent-each-forty-credits-and-no-public-fragments');
 }catch(error){
  const failedStep=currentStep;
  observed('browser-failure',{after:failedStep,name:error instanceof Error?error.name:typeof error,message:error instanceof Error?error.message:String(error),stack:error instanceof Error?error.stack:undefined});
  try{const response=await page.request.get(fixture.api+'/_fixture/evidence',{timeout:3000});const value=await response.json();observed('failure-evidence',{status:response.status(),jobs:value.jobs?.map((j:{id:string;state:string;charged_credits:number;released_credits:number})=>({id:j.id,state:j.state,charged_credits:j.charged_credits,released_credits:j.released_credits})),outbox:value.outbox,phase_receipts:value.phase_receipts,fixture_model_calls:value.fixture_model_calls});}
  catch(diagnosticError){observed('failure-evidence-error',{message:String(diagnosticError)});}
  throw error;
 }finally{await context.close().catch(()=>{});}
});
