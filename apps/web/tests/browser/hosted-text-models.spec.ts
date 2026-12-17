/** Actual App with intercepted synthetic HTTP only; no credentials or supplier calls. */
import {expect,test,type Page} from '@playwright/test';
import {createHash} from 'node:crypto';
import fixture from '../../../../contracts/fixtures/capabilities.json' with {type:'json'};
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import baseQuote from '../../../../contracts/fixtures/quote.json' with {type:'json'};
import baseJob from '../../../../contracts/fixtures/job.json' with {type:'json'};
test.skip(process.env.TULSHE_HOSTED_TEXT_UI_REGRESSION!=='1','Use the owned5194 hosted-text configuration.');

const W='workspace_alpha',U=session.user.id,P='project_hosted',CHAT='chat_'+'a'.repeat(32),TURN='turn_'+'b'.repeat(32);
const names={openai:'OpenAI',anthropic:'Claude (Anthropic)',google:'Gemini (Google)'};
type Provider=keyof typeof names;
const local={...fixture.capabilities[0],id:'text-local-test',model_id:'synthetic-local',name:'Local test model',mode:'text',route:'native-vllm-text',environment_profile:'gpu-staging',inputs:['text'],outputs:['text'],available:true,readiness:'dev_ready',external:false,parameters:{max_output_tokens:{type:'integer',minimum:1,maximum:512,default:128}}};
const hosted=(provider:Provider)=>({...local,id:'configured-'+provider,name:'Approved '+names[provider],model_id:'synthetic-operator-model-'+provider,route:'live-provider-text-'+(provider==='google'?'gemini':provider),release_id:'reviewed-hosted-v1',environment_profile:'provider-staging',external:true,auto_eligible:false,paid_only:true,provider,provider_profile_id:'reviewed-'+provider,provider_profile_digest:'e'.repeat(64),provider_details:{id:provider,name:names[provider],region:'reviewed-region',policy_version:'reviewed-terms-v1',retention:'Reviewed retention applies.',retention_policy:'Reviewed retention applies.',currency:'USD',max_spend_minor:10},data_handling_terms:'Reviewed retention applies.'});
const consentLabel='Allow this provider to receive this prompt and eligible chat context for this reply.';
async function studio(page:Page,{providers=[],chat=true,loading=false,unavailable=false,mismatch=false,attachment=false,lostACK=false}:{providers?:Provider[];chat?:boolean;loading?:boolean;unavailable?:boolean;mismatch?:boolean;attachment?:boolean;lostACK?:boolean}={}){
 let releaseCatalog=()=>{};const pendingCatalog=new Promise<void>(resolve=>{releaseCatalog=resolve;});
 const now=new Date().toISOString(),counts={chat:0,turn:0,quote:0,job:0,prepare:0},unexpected:string[]=[],quotes:any[]=[];
 const models=providers.map(hosted).map(cap=>unavailable?{...cap,available:false,readiness:'blocked',unavailable_reason:'This workspace needs a paid provider entitlement.'}:cap);
 const catalog={...fixture,deployment_profile:'two-a100',chat:{enabled:chat},capabilities:[...fixture.capabilities.filter(cap=>cap.mode!=='text'),{...local,...(unavailable?{available:false,readiness:'blocked'}:{})},...models],routing:{...fixture.routing,auto_routes:fixture.routing.auto_routes.map(route=>route.mode_group==='text'?{...route,capability_id:local.id,available:!unavailable}:route)}};
 const project={id:P,workspace_id:W,name:'Hosted fixture',created_at:now,updated_at:now,is_archived:false};
 let summary:any=null,turns:any[]=[],completed:any=null;const allJobs:any[]=[];
 const asset={id:'asset_retained',workspace_id:W,project_id:P,state:'ready',mime_type:'text/plain',filename:'retained-private.txt',size_bytes:8,sha256:'f'.repeat(64),expires_at:'2099-01-01T00:00:00Z',technical:{}};
 await page.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname,method=request.method();
  if(['data:','blob:'].includes(url.protocol))return route.continue();
  if(url.origin!==new URL(page.url()==='about:blank'?'http://localhost:5194':page.url()).origin){unexpected.push('foreign request');return route.abort();}
  if(!path.startsWith('/v1/'))return route.continue();
  const reply=(body:unknown,status=200)=>route.fulfill({status,json:body});
  if(method==='GET'){
   if(path==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(path==='/v1/me')return reply(session);
   if(path==='/v1/capabilities'){if(loading)await pendingCatalog;return reply(catalog);}
   if(path==='/v1/projects')return reply({items:attachment||summary?[project]:[],next_cursor:null});
   if(path==='/v1/billing/credits')return reply({workspace_id:W,available_credits:1000,paid_credits:1000,held_credits:0});
   if(path==='/v1/chats')return reply({items:summary?[summary]:[],next_cursor:null,policy:{}});
   if(path==='/v1/chats/'+CHAT)return reply({chat:summary,turns});
   if(path==='/v1/jobs')return reply({items:allJobs,next_cursor:null});
   if(path.startsWith('/v1/jobs/')){const found=allJobs.find(job=>path==='/v1/jobs/'+job.id);if(found)return reply(found);}
   if(path==='/v1/assets/uploads')return reply({items:[],next_cursor:null});
   if(path==='/v1/assets/'+asset.id)return reply(asset);
   if(path===`/v1/projects/${P}/assets`)return reply({items:attachment?[asset]:[],next_cursor:null});
   if(path==='/v1/notifications/unread-count')return reply({count:0});
  }
  if(method==='POST'&&path==='/v1/chats'){
   counts.chat++;summary={id:CHAT,workspace_id:W,user_id:U,project_id:P,title:'New chat',title_source:'automatic',created_at:now,updated_at:now,last_used_at:now,memory_tier:'short_term',turn_count:0,revision:0};return reply(summary,201);
  }
  if(method==='POST'&&path===`/v1/chats/${CHAT}/open`)return reply({chat:summary,turns});
  if(method==='POST'&&path===`/v1/chats/${CHAT}/turns`){
   counts.turn++;const body=request.postDataJSON(),turn={id:counts.turn===1?TURN:'turn_'+counts.turn.toString(16).padStart(32,'0'),ordinal:counts.turn,prompt:body.prompt,mode:body.mode,capability_id:body.capability_id,job_id:null,created_at:now,content_state:'available'};turns=[...turns,turn];summary={...summary,title:summary.turn_count?summary.title:body.prompt,title_source:'automatic',turn_count:counts.turn,revision:counts.turn};return reply({chat:summary,turn});
  }
  if(method==='POST'&&path==='/v1/quotes'){
   counts.quote++;const body=request.postDataJSON();quotes.push(body);const cap=models.find(cap=>cap.id===body.capability_id)!;
   expect(cap).toBeTruthy();expect(body.consent).toMatchObject({accepted:true,provider:cap.provider,region:cap.provider_details.region,policy_version:cap.provider_details.policy_version,retention_policy:cap.provider_details.retention});
   return reply({...baseQuote,...cap,id:'quote_hosted_'+counts.quote,capability_id:cap.id,workspace_id:W,project_id:body.project_id,max_credits:cap.price_credits,funding_source:'paid',price_version:fixture.price_version,parameters:body.parameters,input:body.input,consent:body.consent,expires_at:new Date(Date.now()+300000).toISOString(),...(chat?{chat:{chat_id:CHAT,turn_id:body.chat_turn_id,prompt_sha256:createHash('sha256').update(body.input.prompt).digest('hex')}}:{}),routing:{version:fixture.routing.version,selection:'explicit',mode_group:'text',task_type:'text',difficulty:'standard',capability_id:cap.id,reason:'Fixture hosted selection',limitation:null},...(mismatch?{provider_profile_digest:'d'.repeat(64)}:{})});
  }
  if(method==='POST'&&path==='/v1/jobs'){
   counts.job++;const cap=models[0],q=quotes.at(-1),text=counts.job===1?'Synthetic hosted text reply.':'Synthetic hosted text reply '+counts.job+'.';completed={...baseJob,id:'job_hosted_'+counts.job,workspace_id:W,project_id:P,quote_id:request.postDataJSON().quote_id,mode:'text',state:'completed',capability_id:cap.id,model_id:cap.model_id,release_id:cap.release_id,route:cap.route,output_text:text,result:{text,assets:[]},event_cursor:'job_hosted_'+counts.job+':1',...(chat?{chat_id:CHAT,chat_turn_id:q.chat_turn_id}:{})};allJobs.push(completed);turns=turns.map(turn=>turn.id===q.chat_turn_id?{...turn,job_id:completed.id}:turn);if(lostACK&&counts.job===1){models[0].provider_profile_digest='d'.repeat(64);return route.abort('failed');}return reply(completed,202);
  }
  if(path==='/v1/model-preparations')counts.prepare++;
  unexpected.push(method+' '+path);return reply({detail:{code:'unexpected_fixture_request',message:'No live service calls are permitted.'}},418);
 });
 if(attachment)await page.addInitScript(({u,w,p,id})=>sessionStorage.setItem(`tulshe:draft:${u}:${w}`,JSON.stringify({group:'text',capabilityID:id,projectID:p,prompt:'Keep my draft.',attachment_ids:['asset_retained']})),{u:U,w:W,p:P,id:models[0].id});
 await page.goto('/');return {counts,unexpected,quotes,models,releaseCatalog};
}

test('three unconfigured providers open read-only setup while preserving the local draft',async({page})=>{
 const f=await studio(page);await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 await page.getByLabel('Prompt',{exact:true}).fill('Keep this local draft.');
 for(const provider of Object.keys(names)as Provider[]){
  await page.getByLabel('Model',{exact:true}).selectOption('setup-provider:'+provider);
  await expect(page.getByRole('dialog')).toBeVisible();await expect(page.getByRole('heading',{name:'Connect '+names[provider],exact:true})).toBeVisible();
  await expect(page.getByLabel('Model',{exact:true})).toHaveValue('auto');await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('Keep this local draft.');
  await expect(page.getByRole('dialog').locator('input')).toHaveCount(0);await page.getByRole('button',{name:'Got it',exact:true}).click();
 }
 expect(f.counts).toEqual({chat:0,turn:0,quote:0,job:0,prepare:0});expect(f.unexpected).toEqual([]);
});
test('provider discovery finishes before setup is shown, then works with no available local model',async({page})=>{
 const f=await studio(page,{loading:true,unavailable:true});await expect(page.getByLabel('Model',{exact:true})).toBeDisabled();
 await expect(page.getByLabel('Model',{exact:true}).locator('option[value^="setup-provider:"]')).toHaveCount(0);
 f.releaseCatalog();await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 await page.getByLabel('Model',{exact:true}).selectOption('setup-provider:openai');await expect(page.getByRole('dialog')).toBeVisible();expect(f.counts.job).toBe(0);
});
for(const provider of Object.keys(names)as Provider[])test(`${names[provider]} requires sharing consent and first Send survives new-chat/project binding`,async({page})=>{
 const f=await studio(page,{providers:[provider]});await page.getByLabel('Model',{exact:true}).selectOption(f.models[0].id);
 await page.getByLabel('Prompt',{exact:true}).fill('Write a short synthetic greeting.');
 const send=page.getByRole('button',{name:'Send',exact:true});await expect(send).toBeDisabled();
 await page.getByLabel('Prompt',{exact:true}).press('Enter');await expect(page.getByRole('alert')).toContainText('Accept the provider handling terms');expect(f.counts).toEqual({chat:0,turn:0,quote:0,job:0,prepare:0});
 await page.getByRole('checkbox',{name:consentLabel,exact:true}).check();await expect(send).toBeEnabled();
 const helpProvider=provider==='openai'?'anthropic':'openai';await page.getByLabel('Model',{exact:true}).selectOption('setup-provider:'+helpProvider);
 await page.getByRole('button',{name:'Got it',exact:true}).click();await expect(page.getByLabel('Model',{exact:true})).toHaveValue(f.models[0].id);
 await expect(page.getByRole('checkbox',{name:consentLabel,exact:true})).toBeChecked();
 await send.click();await expect(page.getByText('Synthetic hosted text reply.',{exact:true})).toBeVisible();
 expect(f.counts).toEqual({chat:1,turn:1,quote:1,job:1,prepare:0});expect(f.quotes[0].capability_id).toBe(f.models[0].id);expect(f.unexpected).toEqual([]);
 await expect(page.getByRole('checkbox',{name:consentLabel,exact:true})).not.toBeChecked();
 if(provider==='openai'){
  await page.getByLabel('Prompt',{exact:true}).fill('Continue with another synthetic greeting.');
  await expect(send).toBeDisabled();expect(f.counts.chat).toBe(1);expect(f.counts.job).toBe(1);
  await page.getByRole('checkbox',{name:consentLabel,exact:true}).check();await send.click();
  await expect(page.getByText('Synthetic hosted text reply 2.',{exact:true})).toBeVisible();
  expect(f.counts).toEqual({chat:1,turn:2,quote:2,job:2,prepare:0});expect(f.quotes.every(q=>q.chat_id===CHAT)).toBe(true);
  await expect(page.getByRole('checkbox',{name:consentLabel,exact:true})).not.toBeChecked();
 }
});
test('hosted text never appears in image, music, video or research pickers',async({page})=>{
 const f=await studio(page,{providers:['openai'],chat:false});await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 for(const mode of ['image','music','video','research']){await page.getByLabel('Creation type',{exact:true}).selectOption(mode);await expect(page.getByLabel('Model',{exact:true}).locator('optgroup[label="Hosted models"]')).toHaveCount(0);await expect(page.getByLabel('Model',{exact:true}).locator('option[value="configured-openai"]')).toHaveCount(0);}
 expect(f.counts.job).toBe(0);expect(f.unexpected).toEqual([]);
});
test('configured unavailable models show their reason without a local preparation action',async({page})=>{
 const f=await studio(page,{providers:['openai'],unavailable:true});const option=page.getByLabel('Model',{exact:true}).locator('option[value="configured-openai"]');
 await expect(option).toBeDisabled();await expect(option).toContainText('paid provider entitlement');await expect(page.getByRole('button',{name:'Prepare model',exact:true})).toHaveCount(0);expect(f.counts.prepare).toBe(0);
});
test('a changed provider profile in the quote cannot dispatch or reuse sharing consent',async({page})=>{
 const f=await studio(page,{providers:['openai'],mismatch:true});await page.getByLabel('Model',{exact:true}).selectOption(f.models[0].id);await page.getByLabel('Prompt',{exact:true}).fill('Keep this prompt.');await page.getByRole('checkbox',{name:consentLabel,exact:true}).check();await page.getByRole('button',{name:'Send',exact:true}).click();
 await expect(page.getByRole('alert')).toContainText('sharing terms changed');await expect(page.getByRole('checkbox',{name:consentLabel,exact:true})).not.toBeChecked();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('Keep this prompt.');expect(f.counts.quote).toBe(1);expect(f.counts.job).toBe(0);expect(f.unexpected).toEqual([]);
});
test('hosted text blocks retained attachments without silently removing them',async({page})=>{
 const f=await studio(page,{providers:['openai'],attachment:true});await expect(page.getByRole('button',{name:'Remove attachment',exact:true})).toBeVisible();await page.getByRole('checkbox',{name:consentLabel,exact:true}).check();
 await expect(page.getByRole('button',{name:'Send',exact:true})).toBeDisabled();await page.getByLabel('Prompt',{exact:true}).press('Enter');await expect(page.getByText(/retained-private.txt/)).toBeVisible();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('Keep my draft.');expect(f.counts).toEqual({chat:0,turn:0,quote:0,job:0,prepare:0});
});

test('an uncertain accepted hosted reply recovers its original job after profile refresh without another dispatch',async({page})=>{
 const f=await studio(page,{providers:['openai'],lostACK:true});await page.getByLabel('Model',{exact:true}).selectOption(f.models[0].id);await page.getByLabel('Prompt',{exact:true}).fill('Recover this original reply.');await page.getByRole('checkbox',{name:consentLabel,exact:true}).check();await page.getByRole('button',{name:'Send',exact:true}).click();
 await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();expect(f.counts.job).toBe(1);
 await page.reload();await expect(page.getByText('Synthetic hosted text reply.',{exact:true})).toBeVisible();
 expect(f.counts).toEqual({chat:1,turn:1,quote:1,job:1,prepare:0});expect(f.unexpected).toEqual([]);
 await expect(page.getByRole('checkbox',{name:consentLabel,exact:true})).not.toBeChecked();
});
