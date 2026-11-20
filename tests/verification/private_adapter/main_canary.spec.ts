/** Opt-in real main-server canary. No fixtures, funding, withdrawal or retries. */
import {test,expect} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const api='http://localhost:8000',origin='http://localhost:5173';
const hash=(value:string)=>createHash('sha256').update(value).digest('hex');
function check(value:unknown,message:string):asserts value {if(!value)throw new Error(message);}
test('one explicit main private CPU canary leaves Alice deployment usable',async({browser})=>{
 test.skip(process.env.TULSHE_PRIVATE_MAIN_CANARY!=='1','Requires explicit main-server canary authorization.');
 test.setTimeout(180000);
 const path=process.env.TULSHE_PRIVATE_MAIN_CANARY_STATE!;
 const state=JSON.parse(readFileSync(path,'utf8'));
 const save=(fields:Record<string,unknown>)=>{Object.assign(state,fields);writeFileSync(path,JSON.stringify(state,null,2)+'\n',{mode:0o600});};
 check(!state.qualification_intent&&!state.job_intent,'Existing execution intent must be audited; never automatically retry.');
 const operator=await browser.newContext(),alice=await browser.newContext();
 const restricted=async(context:any)=>context.route('**/*',async(route:any)=>{
  const url=new URL(route.request().url());
  if(['data:','blob:'].includes(url.protocol)||(['localhost','127.0.0.1'].includes(url.hostname)&&['5173','8000'].includes(url.port)))await route.continue();
  else {save({unexpected_external_request:true});await route.abort('blockedbyclient');}
 });
 await restricted(operator);await restricted(alice);
 try{
  const staff=await operator.newPage();staff.setDefaultTimeout(15000);
  await staff.goto(origin);await staff.getByRole('button',{name:'Connect account',exact:true}).click();
  await staff.getByRole('button',{name:/^Local operator/}).click();
  await staff.getByRole('button',{name:'Staff',exact:true}).click();
  await staff.getByRole('button',{name:'Verify local staff identity',exact:true}).click();
  await staff.getByRole('heading',{name:'Private adapter deployment',exact:true}).waitFor();
  const me=await(await staff.request.get(api+'/v1/me')).json();check(me.user.id==='user_operator','Wrong staff identity');
  const overview=await(await staff.request.get(api+'/v1/admin/overview')).json();
  check(overview.training.private_registry.enabled,'Main private deployment fixture disabled');
  let action:any;
  if(state.existing_action_id){
   action=await(await staff.request.get(api+'/v1/admin/actions/'+state.existing_action_id)).json();
   check(action.state==='completed','Existing action is not completed');save({qualification_reused:true});
  }else{
   await staff.getByLabel('Private deployment source release').selectOption(state.source_release_id);
   await staff.getByLabel('Private deployment workspace').fill('workspace_alpha');
   const response=staff.waitForResponse(r=>new URL(r.url()).pathname==='/v1/admin/actions'&&r.request().method()==='POST');
   save({qualification_intent:true});
   await staff.getByRole('button',{name:'Verify private text model',exact:true}).click();
   const recorded=await(await response).json();check(typeof recorded.id==='string','Staff action acknowledgement missing');
   save({admin_action_id:recorded.id});
   const until=Date.now()+90000;
   do{action=await(await staff.request.get(api+'/v1/admin/actions/'+recorded.id)).json();
    if(['completed','failed','cancelled'].includes(action.state))break;
    await staff.waitForTimeout(300);
   }while(Date.now()<until);
  }
  check(action.state==='completed'&&action.kind==='private.verify_fixture','Private qualification did not complete');
  check(action.parameters.workspace_id==='workspace_alpha'&&action.parameters.source_release_id===state.source_release_id,'Qualification namespace/source mismatch');
  check(action.result.actual_cpu_output===true&&action.result.foreign_namespace_denied===true&&action.result.purge_acknowledged===true,'Incomplete actual CPU qualification');
  check(action.result.private_training_performed===false&&action.result.production_eligible===false,'Incorrect qualification scope');
  save({admin_action_id:action.id,qualification_receipt:action.result,qualification_completed:true});
  const page=await alice.newPage();page.setDefaultTimeout(15000);
  await page.goto(origin);await page.getByRole('button',{name:'Connect account',exact:true}).click();
  const loggedIn=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/auth/dev-session'&&r.request().method()==='POST');
  await page.getByRole('button',{name:/^Alice/}).click();check((await loggedIn).ok(),'Alice local login rejected');
  await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
  const identity=await(await page.request.get(api+'/v1/me')).json();check(identity.user.id==='user_alice','Wrong canary owner identity');
  const chooser=page.getByRole('button',{name:'Choose workspace',exact:true});
  if(await chooser.count()){await chooser.click();await page.getByLabel('Switch workspace').selectOption('workspace_alpha');}
  const headers={'X-Workspace-ID':'workspace_alpha'};
  const feed=await(await page.request.get(api+'/v1/capabilities',{headers})).json();
  const capability=feed.capabilities.find((item:any)=>item.id==='text-private-smollm');
  check(capability?.available&&capability.workspace_namespace==='workspace_alpha'&&capability.release_id===action.result.release_id,'Alice private capability unavailable or mismatched');
  check(capability.checkpoint_digest===action.result.checkpoint_digest,'Capability not bound to durable approval checkpoint');
  check(capability.qualified===false,'Engineering fixture must remain unqualified');
  const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();save({capability,wallet_before:wallet});
  if(wallet.available_credits<20){save({generation_skipped:'insufficient_existing_credits',browser_passed:true});return;}
  await page.getByRole('button',{name:'Projects',exact:true}).click();
  await page.getByLabel('Project name',{exact:true}).fill(state.project_name);
  const projectResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/projects'&&r.request().method()==='POST');
  save({project_intent:true});await page.getByRole('button',{name:'New project',exact:true}).click();
  const project=await(await projectResponse).json();check(typeof project.id==='string','Project acknowledgement missing');save({project_id:project.id});
  await page.getByRole('button',{name:'Create',exact:true}).click();
  await page.getByLabel('Model',{exact:true}).selectOption('text-private-smollm');await page.getByLabel('Prompt',{exact:true}).fill('hello tulshe');
  await page.getByText('Options and details',{exact:true}).click();await page.getByLabel('Maximum output tokens',{exact:true}).fill('6');
  await page.getByLabel('Save to project',{exact:true}).selectOption(project.id);
  let creates=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')creates++;});
  const quoted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/quotes'&&r.request().method()==='POST');
  const created=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
  save({job_intent:true});await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  const quote=await(await quoted).json(),job=await(await created).json();check(typeof job.id==='string','Job acknowledgement missing');save({job_id:job.id,quote});
  check(quote.workspace_namespace==='workspace_alpha'&&quote.release_id===action.result.release_id&&quote.route==='trained-private-smollm-cpu','Quote route/namespace mismatch');
  check(quote.checkpoint_digest===capability.checkpoint_digest&&quote.runtime_image_digest===capability.runtime_image_digest,'Quote component pin mismatch');
  let canonical:any;const deadline=Date.now()+45000;
  do{canonical=await(await page.request.get(api+'/v1/jobs/'+job.id,{headers})).json();
   if(['completed','failed','partial','cancelled'].includes(canonical.state))break;
   await page.waitForTimeout(300);
  }while(Date.now()<deadline);
  check(canonical.state==='completed'&&canonical.result?.text?.trim().length>0,'Main private generation did not complete');
  check(canonical.result.usage.output_tokens===6&&canonical.charged_credits===20&&creates===1,'Output ceiling/charge/Create count mismatch');
  check(canonical.result.provenance.workspace_namespace==='workspace_alpha'&&canonical.result.provenance.engine==='transformers-cpu-private-lora','Canonical result provenance mismatch');
  const result=page.getByRole('region',{name:'Job result'});await result.waitFor();
  check((await result.innerText()).includes(canonical.result.text.trim()),'Output not displayed in main web result');
  check(await page.getByRole('button',{name:'Review',exact:true}).count()===0,'Unexpected Review button');
  const after=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();
  check(after.available_credits===wallet.available_credits-20&&after.held_credits===0,'Canonical wallet settlement mismatch');
  const finalFeed=await(await page.request.get(api+'/v1/capabilities',{headers})).json();
  check(finalFeed.capabilities.some((item:any)=>item.id==='text-private-smollm'&&item.available&&item.release_id===capability.release_id),'Private model not retained usable');
  save({browser_passed:true,job_post_count:creates,no_review_button:true,job:{id:job.id,state:canonical.state,charged_credits:canonical.charged_credits,released_credits:canonical.released_credits,usage:canonical.result.usage,provenance:canonical.result.provenance,output_sha256:hash(canonical.result.text)},wallet_after:after,private_model_retained:true});
 }finally{await operator.close();await alice.close();}
});
