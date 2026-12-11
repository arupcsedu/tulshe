/** Actual App, intercepted synthetic HTTP only. No backend, credits or GPU. */
import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
test.skip(process.env.TULSHE_AUTO_SELECTION_UI_REGRESSION!=='1','Use tests/auto-selection.config.ts for the owned UI-only server.');
const original=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
const originalJob=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json',import.meta.url),'utf8'));
const W='workspace_alpha',U='user_alice',P='project_auto_ui',PROMPT='A synthetic UI-only creation request.';
const targets=[
 {group:'text',mode:'text',output:'text',id:'text-qwen35-9b',profile:'qwen35-9b-plain-v1'},
 {group:'music',mode:'song',output:'audio',id:'song-acestep15',profile:'acestep15-song-v1'},
 {group:'image',mode:'image',output:'image',id:'image-flux-klein',profile:'flux-klein-base-v1'},
 {group:'video',mode:'video',output:'video',id:'video-kandinsky-native720',profile:'kandinsky6-native720-v1'},
];
async function studio(page:Page,target=targets[0],{readyInitially=false,changedPrice=false,lostJobAck=false,recovered=false,publishedPresets=false,changedParameter=false,changedPin=false}={}){
 let ready=readyInitially,loggedIn=false;const counts={prepare:0,quote:0,job:0};const keys:string[]=[],bodies:unknown[]=[],unexpected:string[]=[];
 const cap=()=>({...original.capabilities[0],id:target.id,name:'Synthetic UI test model',model_id:'synthetic-ui-model',release_id:'synthetic-ui-release',
  mode:target.mode,route:'native-ui-test',environment_profile:'gpu-staging',available:ready,readiness:ready?'staging_qualified':'blocked',inputs:['text'],outputs:[target.output],
  limits:publishedPresets?{max_input_tokens:8000,max_output_tokens:2000}:{},
  parameters:publishedPresets?{max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:ready&&changedParameter?1024:512,title:'Maximum output tokens'},
   ...(ready?{output_preset:{type:'string',enum:['json-object-v1'],title:'Output format'},tool_preset:{type:'string',enum:['calculator-v1'],title:'Tool'}}:{})}:{},
  output_presets:publishedPresets&&ready?[{preset_id:'json-object-v1',label:'JSON object',schema_sha256:'a'.repeat(64)}]:undefined,
  tool_presets:publishedPresets&&ready?[{preset_id:'calculator-v1',label:'Calculator',tool_name:'calculator'}]:undefined,
  checkpoint_digest:ready&&changedPin?'b'.repeat(64):'a'.repeat(64),
  price_credits:ready&&changedPrice?21:20,auto_eligible:true,supports_reference_images:false,preparation:ready?undefined:{available:true,profile_id:target.profile}});
 const feed=()=>({...original,capabilities:[cap()],routing:{version:'ui-auto-v1',difficulty_levels:original.routing.difficulty_levels,auto_routes:[{
  mode_group:target.group,task_type:target.mode,difficulty:'standard',capability_id:target.id,available:ready,reason:'Synthetic UI Auto policy',limitation:null}]}});
 const preparation=()=>({schema_version:'1.0.0',id:'prepare_'+'a'.repeat(32),workspace_id:W,capability_id:target.id,profile_id:target.profile,state:'ready',generation_calls:0,credits_reserved:0,
  created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null});
 const project={id:P,workspace_id:W,name:'Auto UI regression',is_archived:false,created_at:'2026-12-11T00:00:00Z'};
 const session={user:{id:U,name:'Alice',email:'alice-ui@example.test'},csrf_token:'synthetic-ui-csrf',workspaces:[{id:W,name:'Alpha',plan:'creator',role:'owner'}]};
 const job={...originalJob,id:'job_auto_ui',workspace_id:W,project_id:P,capability_id:target.id,model_id:cap().model_id,release_id:cap().release_id,route:cap().route,mode:target.mode};
 await page.addInitScript(({group,recovered,profile,id,prompt,user,workspace,project})=>{
  sessionStorage.clear();sessionStorage.setItem(`tulshe:draft:${user}:${workspace}`,JSON.stringify({group,capabilityID:'auto',difficulty:'standard',projectID:project,prompt,parameters:{},attachment_ids:[]}));
  if(recovered)sessionStorage.setItem(`tulshe:model-preparation:${user}:${workspace}`,JSON.stringify({user_id:user,workspace_id:workspace,key:'original-preparation-recovery-key',body:{capability_id:id},profile_id:profile,created_at_ms:Date.now(),id:'prepare_'+'a'.repeat(32),state:'ready',result:{ready_until:new Date(Date.now()+30000).toISOString()}}));
 },{...target,recovered,prompt:PROMPT,user:U,workspace:W,project:P});
 await page.route('**/v1/**',async route=>{
  const req=route.request(),url=new URL(req.url()),method=req.method(),path=url.pathname;
  if(url.origin!=='http://127.0.0.1:5198'){unexpected.push('foreign request');return route.abort();}
  const reply=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  if(method==='GET'){
   if(path==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(path==='/v1/me')return loggedIn?reply(session):reply({detail:{code:'unauthenticated',message:'Synthetic login required'}},401);
   if(path==='/v1/capabilities')return reply(feed());
   if(path==='/v1/projects')return reply({items:[project],next_cursor:null});
   if(path==='/v1/jobs'||path==='/v1/assets/uploads'||path==='/v1/notifications')return reply({items:[],next_cursor:null});
   if(path==='/v1/billing/credits')return reply({workspace_id:W,available_credits:900,held_credits:0});
   if(path==='/v1/notifications/unread-count')return reply({count:0,unread_count:0});
   if(path==='/v1/jobs/job_auto_ui')return reply(job);
   if(path.startsWith('/v1/model-preparations/')){ready=true;return reply(preparation());}
  }
  if(method==='POST'&&path==='/v1/auth/dev-session'){loggedIn=true;return reply(session);}
  if(method==='POST'&&path==='/v1/model-preparations'){
   counts.prepare++;expect(req.postDataJSON()).toEqual({capability_id:target.id});expect(req.headers()['idempotency-key']).toMatch(/^[a-f0-9-]{36}$/);
   ready=true;return reply(preparation(),202);
  }
  if(method==='POST'&&path==='/v1/quotes'){
   counts.quote++;const body=req.postDataJSON();expect(body.capability_id).toBe('auto');expect(body.mode_group).toBe(target.group);expect(body.task_type).toBe(target.mode);expect(body.input).toEqual({prompt:PROMPT,asset_ids:[]});
   expect(body.parameters).toEqual(publishedPresets?{max_output_tokens:512}:{});
   const current=cap();return reply({schema_version:'1.0.0',id:'quote_auto_ui',workspace_id:W,project_id:P,capability_id:target.id,model_id:current.model_id,route:current.route,release_id:current.release_id,mode:target.mode,input:body.input,parameters:body.parameters,
    limits:current.limits,retention_days:current.retention_days,max_credits:current.price_credits,price_version:original.price_version,cancel_terms:current.cancel_terms,partial_terms:current.partial_terms,expires_at:'2030-01-01T00:00:00Z',routing:{...feed().routing.auto_routes[0],version:'ui-auto-v1',selection:'auto'}});
  }
  if(method==='POST'&&path==='/v1/jobs'){
   counts.job++;keys.push(req.headers()['idempotency-key']);bodies.push(req.postDataJSON());
   if(lostJobAck&&counts.job===1)return route.abort('connectionreset');return reply(job,202);
  }
  unexpected.push(method+' '+path);return reply({detail:{code:'unexpected_ui_request',message:'No real backend calls allowed.'}},418);
 });
 await page.goto('http://127.0.0.1:5198');await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue('auto');await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(PROMPT);
 const region=page.getByRole('region',{name:'Creation studio',exact:true});return{region,counts,keys,bodies,unexpected};
}

for(const target of targets)test('Auto '+target.group+' loads the exact cold model then quotes and submits once',async({page})=>{
 const {region,counts,unexpected}=await studio(page,target);const create=region.getByRole('button',{name:'Create',exact:true});await expect(create).toBeEnabled();await create.click();
 await expect.poll(()=>counts.job).toBe(1);expect(counts).toEqual({prepare:1,quote:1,job:1});expect(unexpected).toEqual([]);
});
test('ready native720 creates immediately without preparing a different SD model',async({page})=>{
 const {region,counts,unexpected}=await studio(page,targets[3],{readyInitially:true});await region.getByRole('button',{name:'Create',exact:true}).click();await expect.poll(()=>counts.job).toBe(1);
 expect(counts).toEqual({prepare:0,quote:1,job:1});expect(unexpected).toEqual([]);
});
test('changed credit terms during loading require another explicit Create',async({page})=>{
 const {region,counts,unexpected}=await studio(page,targets[0],{changedPrice:true});await region.getByRole('button',{name:'Create',exact:true}).click();
 await expect(page.getByText('Your draft or model details changed while loading. Click Create to use the current details.')).toBeVisible();expect(counts).toEqual({prepare:1,quote:0,job:0});expect(unexpected).toEqual([]);
});
test('plain cold Qwen continues once when ready capabilities add unused JSON and tool presets',async({page})=>{
 const {region,counts,unexpected}=await studio(page,targets[0],{publishedPresets:true});await region.getByRole('button',{name:'Create',exact:true}).click();
 await expect.poll(()=>counts.job).toBe(1);expect(counts).toEqual({prepare:1,quote:1,job:1});expect(unexpected).toEqual([]);
});
for(const change of ['changedParameter','changedPin'] as const)test(change+' during loading still requires another explicit Create',async({page})=>{
 const {region,counts,unexpected}=await studio(page,targets[0],{publishedPresets:true,[change]:true});await region.getByRole('button',{name:'Create',exact:true}).click();
 await expect(page.getByText('Your draft or model details changed while loading. Click Create to use the current details.')).toBeVisible();expect(counts).toEqual({prepare:1,quote:0,job:0});expect(unexpected).toEqual([]);
});
test('recovered ready receipt alone never authorizes automatic generation',async({page})=>{
 const {region,counts,unexpected}=await studio(page,targets[0],{readyInitially:true,recovered:true});await expect(region.getByRole('button',{name:'Create',exact:true})).toBeEnabled();
 await expect(region.getByRole('status').filter({hasText:'Preparation finished'})).toBeVisible();expect(counts).toEqual({prepare:0,quote:0,job:0});expect(unexpected).toEqual([]);
});
test('lost job ACK after Auto loading recovers the original quote and admission key',async({page})=>{
 const {region,counts,keys,bodies,unexpected}=await studio(page,targets[0],{lostJobAck:true});await region.getByRole('button',{name:'Create',exact:true}).click();
 const retry=region.getByRole('button',{name:'Retry creation',exact:true});await expect(retry).toBeEnabled();await retry.click();await expect.poll(()=>counts.job).toBe(2);
 expect(counts).toEqual({prepare:1,quote:1,job:2});expect(keys[0]).toBe(keys[1]);expect(bodies).toEqual([{quote_id:'quote_auto_ui'},{quote_id:'quote_auto_ui'}]);expect(unexpected).toEqual([]);
});
