/** Actual App, intercepted synthetic HTTP only. No backend, credits or GPU. */
import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {creativeVideoPlanFixture,resignVideoProposal} from '../videoPlanningFixture';
import type {VideoPlan} from '../../src/videoPlanning';
test.skip(process.env.TULSHE_AUTO_SELECTION_UI_REGRESSION!=='1','Use tests/auto-selection.config.ts for the owned UI-only server.');
const original=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
const originalJob=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json',import.meta.url),'utf8'));
const W='workspace_alpha',U='user_alice',P='project_auto_ui',PROMPT='A synthetic blue geometric cube slowly rotates on a cream platform.';
const targets=[
 {group:'text',mode:'text',output:'text',id:'text-qwen35-9b',profile:'qwen35-9b-plain-v1'},
 {group:'music',mode:'song',output:'audio',id:'song-acestep15',profile:'acestep15-song-v1'},
 {group:'image',mode:'image',output:'image',id:'image-flux-klein',profile:'flux-klein-base-v1'},
 {group:'video',mode:'video',output:'video',id:'video-kandinsky-native720',profile:'kandinsky6-native720-v1'},
];
async function studio(page:Page,target=targets[0],{readyInitially=false,changedPrice=false,lostJobAck=false,recovered=false,publishedPresets=false,changedParameter=false,changedPin=false,explicit=false,delayedPreparation=false,lostPreparationAck=false,changedSourcePolicy=false}={}){
 let planned:VideoPlan|null=null;
 let ready=readyInitially,loggedIn=false,finishPreparation=!delayedPreparation;const story=['video-ltx25','video-wan22'].includes(target.id);const counts={prepare:0,quote:0,job:0};const keys:string[]=[],preparationKeys:string[]=[],quoteBodies:any[]=[],bodies:unknown[]=[],unexpected:string[]=[];
 const cap=()=>({...original.capabilities[0],id:target.id,name:'Synthetic UI test model',model_id:'synthetic-ui-model',release_id:'synthetic-ui-release',
  mode:target.mode,route:story?'native-story-video':'native-ui-test',environment_profile:'gpu-staging',available:ready,readiness:ready?'staging_qualified':'blocked',inputs:['text'],outputs:[target.output],
  conditioning:story?{target:target.id==='video-ltx25'?'ltx25-story':'wan22-ti2v',reference_image:'optional',master_audio:'optional',model_conditions_on_audio:target.id==='video-ltx25'&&!(ready&&changedSourcePolicy),performer_consent_required:false}:undefined,
  limits:story?{master_clip_duration_parameter:'duration_seconds',master_max_duration_seconds:120,master_max_offset_ms:120000}:publishedPresets?{max_input_tokens:8000,max_output_tokens:2000}:{},
  parameters:story?{duration_seconds:{type:'integer',minimum:1,maximum:30,default:5,title:'Duration'}}:publishedPresets?{max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:ready&&changedParameter?1024:512,title:'Maximum output tokens'},
   ...(ready?{output_preset:{type:'string',enum:['json-object-v1'],title:'Output format'},tool_preset:{type:'string',enum:['calculator-v1'],title:'Tool'}}:{})}:{},
  output_presets:publishedPresets&&ready?[{preset_id:'json-object-v1',label:'JSON object',schema_sha256:'a'.repeat(64)}]:undefined,
  tool_presets:publishedPresets&&ready?[{preset_id:'calculator-v1',label:'Calculator',tool_name:'calculator'}]:undefined,
  checkpoint_digest:ready&&changedPin?'b'.repeat(64):'a'.repeat(64),
  price_credits:ready&&changedPrice?21:20,auto_eligible:true,supports_reference_images:false,preparation:ready?undefined:{available:true,profile_id:target.profile}});
 const feed=()=>({...original,capabilities:[cap()],routing:{version:'ui-auto-v1',difficulty_levels:original.routing.difficulty_levels,auto_routes:[{
  mode_group:target.group,task_type:target.mode,difficulty:'standard',capability_id:target.id,available:ready,reason:'Synthetic UI Auto policy',limitation:null}]}});
 const preparation=()=>({schema_version:'1.0.0',id:'prepare_'+'a'.repeat(32),workspace_id:W,capability_id:target.id,profile_id:target.profile,state:ready?'ready':'preparing',generation_calls:0,credits_reserved:0,
  created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null});
 const project={id:P,workspace_id:W,name:'Auto UI regression',is_archived:false,created_at:'2026-12-11T00:00:00Z'};
 const session={user:{id:U,name:'Alice',email:'alice-ui@example.test'},csrf_token:'synthetic-ui-csrf',workspaces:[{id:W,name:'Alpha',plan:'creator',role:'owner'}]};
 const job={...originalJob,id:'job_auto_ui',workspace_id:W,project_id:P,capability_id:target.id,model_id:cap().model_id,release_id:cap().release_id,route:cap().route,mode:target.mode};
 await page.addInitScript(({group,recovered,profile,id,prompt,user,workspace,project,explicit})=>{
  if(sessionStorage.getItem('synthetic-preparation-ui-initialized'))return;sessionStorage.clear();sessionStorage.setItem('synthetic-preparation-ui-initialized','1');sessionStorage.setItem(`tulshe:draft:${user}:${workspace}`,JSON.stringify({group,capabilityID:explicit?id:'auto',difficulty:'standard',projectID:project,prompt,parameters:{},attachment_ids:[]}));
  if(recovered)sessionStorage.setItem(`tulshe:model-preparation:${user}:${workspace}`,JSON.stringify({user_id:user,workspace_id:workspace,key:'original-preparation-recovery-key',body:{capability_id:id},profile_id:profile,created_at_ms:Date.now(),id:'prepare_'+'a'.repeat(32),state:'ready',result:{ready_until:new Date(Date.now()+30000).toISOString()}}));
 },{...target,recovered,explicit,prompt:PROMPT,user:U,workspace:W,project:P});
 await page.route('**/v1/**',async route=>{
  const req=route.request(),url=new URL(req.url()),method=req.method(),path=url.pathname;
  if(url.origin!=='http://127.0.0.1:5198'){unexpected.push('foreign request');return route.abort();}
  const reply=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  if(method==='GET'){
   if(path==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(path==='/v1/me')return loggedIn?reply(session):reply({detail:{code:'unauthenticated',message:'Synthetic login required'}},401);
   if(path==='/v1/capabilities')return reply(feed());
   if(path==='/v1/projects')return reply({items:[project],next_cursor:null});
   if(path===`/v1/projects/${P}/assets`||path==='/v1/jobs'||path==='/v1/assets/uploads'||path==='/v1/notifications')return reply({items:[],next_cursor:null});
   if(path==='/v1/billing/credits')return reply({workspace_id:W,available_credits:900,held_credits:0});
   if(path==='/v1/notifications/unread-count')return reply({count:0,unread_count:0});
   if(path==='/v1/jobs/job_auto_ui')return reply(job);
   if(path.startsWith('/v1/model-preparations/')){ready=finishPreparation;return reply(preparation());}
   if(story&&planned&&path==='/v1/video-plans/'+planned.id)return reply(planned);
  }
  if(method==='POST'&&path==='/v1/auth/dev-session'){loggedIn=true;return reply(session);}
  if(story&&method==='POST'&&path==='/v1/video-plans'){
   const body=req.postDataJSON();expect(body.prompt).toBe(PROMPT);expect(body.capability_id).toBe(target.id);expect(req.headers()['idempotency-key']).toBeTruthy();
   const value=creativeVideoPlanFixture(),seconds=body.parameters.duration_seconds,created=new Date().toISOString(),expires=new Date(Date.now()+3600000).toISOString();
   value.project_id=P;value.capability_id=target.id;value.duration_seconds=seconds;value.original_prompt=value.proposal!.original_prompt=PROMPT;value.created_at=created;value.expires_at=expires;
   value.proposal!.context.entities=[];value.proposal!.context.user_constraints=[];value.proposal!.creative_choices=[];
   value.proposal!.scenes=Array.from({length:Math.ceil(seconds/5)},(_,index)=>({index,duration_seconds:Math.min(5,seconds-index*5),description:PROMPT,fact_ids:[],creative_choice_ids:[]}));
   value.proposal!.compiled_prompt=target.id==='video-wan22'?value.proposal!.scenes.map(row=>`Scene ${row.index+1}: ${row.description}`).join('\n'):value.proposal!.scenes.map((row,index)=>index?'The view cuts to '+row.description:row.description).join(' ');
   planned=resignVideoProposal(value);return reply(planned,202);
  }
  if(story&&planned&&method==='POST'&&path==='/v1/video-plans/'+planned.id+'/approve'){
   const body=req.postDataJSON();expect(body.draft_sha256).toBe(planned.draft_sha256);expect(body.prompt).toBe(planned.proposal!.compiled_prompt);
   planned={...planned,state:'approved',approved_prompt:body.prompt,approval_id:'vapproval_'+'2'.repeat(32),approved_at:new Date().toISOString()};return reply(planned);
  }
  if(story&&planned&&method==='POST'&&path==='/v1/video-plans/'+planned.id+'/cancel')return reply({...planned,state:'cancelled'});
  if(method==='POST'&&path==='/v1/video-prompts/analyze'){
   expect(target.mode).toBe('video');expect(req.postDataJSON()).toEqual({prompt:PROMPT,has_reference:false,has_master:false});
   expect(req.headers()['x-workspace-id']).toBe(W);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);
   return reply({schema_version:'video-prompt-guidance-v1',sufficient:true,missing_cues:[],guidelines:['Name the visible subject or setting.','Describe motion or explicitly request a still scene.','Camera, lighting and style are optional.','Review suggested additions before approving them.'],suggested_prompt:PROMPT,added_defaults:[],original_prompt_preserved:true,requires_user_approval:false,selected_sources:{reference:false,master:false},analysis_method:'deterministic-cues-v1',quality_qualified:false});
  }
  if(method==='POST'&&path==='/v1/model-preparations'){
   counts.prepare++;preparationKeys.push(req.headers()['idempotency-key']);expect(req.postDataJSON()).toEqual({capability_id:target.id});expect(req.headers()['idempotency-key']).toMatch(/^[a-f0-9-]{36}$/);
   if(lostPreparationAck&&counts.prepare===1)return route.abort('connectionreset');ready=finishPreparation;return reply(preparation(),202);
  }
  if(method==='POST'&&path==='/v1/quotes'){
   counts.quote++;const body=req.postDataJSON();quoteBodies.push(body);expect(body.capability_id).toBe(explicit?target.id:'auto');expect(body.mode_group).toBe(target.group);expect(body.task_type).toBe(target.mode);expect(body.input).toEqual({prompt:story?planned!.approved_prompt:PROMPT,asset_ids:[]});
   if(story){expect(planned?.state).toBe('approved');expect(body.video_plan_id).toBe(planned!.id);expect(body.video_approval_id).toBe(planned!.approval_id);}
   if(story){expect(body.parameters.duration_seconds).toBeGreaterThanOrEqual(1);expect(body.parameters.duration_seconds).toBeLessThanOrEqual(30);}else expect(body.parameters).toEqual(publishedPresets?{max_output_tokens:512}:{});
   const current=cap();return reply({schema_version:'1.0.0',id:'quote_auto_ui',workspace_id:W,project_id:P,capability_id:target.id,model_id:current.model_id,route:current.route,release_id:current.release_id,mode:target.mode,input:body.input,parameters:body.parameters,
    limits:current.limits,retention_days:current.retention_days,max_credits:current.price_credits,price_version:original.price_version,cancel_terms:current.cancel_terms,partial_terms:current.partial_terms,expires_at:'2030-01-01T00:00:00Z',routing:{...feed().routing.auto_routes[0],version:'ui-auto-v1',selection:explicit?'explicit':'auto'}});
  }
  if(method==='POST'&&path==='/v1/jobs'){
   counts.job++;keys.push(req.headers()['idempotency-key']);bodies.push(req.postDataJSON());
   if(lostJobAck&&counts.job===1)return route.abort('connectionreset');return reply(job,202);
  }
  unexpected.push(method+' '+path);return reply({detail:{code:'unexpected_ui_request',message:'No real backend calls allowed.'}},418);
 });
 await page.goto('http://127.0.0.1:5198');await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue(explicit?target.id:'auto');await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(PROMPT);
 const region=page.getByRole('region',{name:'Creation studio',exact:true});return{region,counts,keys,preparationKeys,quoteBodies,bodies,unexpected,finish:()=>{finishPreparation=true;},approvedPrompt:()=>planned?.approved_prompt??PROMPT,approveStory:async()=>{if(story){const approve=page.getByRole('region',{name:'Video scene proposal',exact:true}).getByRole('button',{name:'Approve and create',exact:true});await expect(approve).toBeEnabled();await approve.click();}}};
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


const explicitVideoTargets=[targets[3],
 {group:'video',mode:'video',output:'video',id:'video-kandinsky6-lite',profile:'kandinsky6-lite-video-v1'},
 {group:'video',mode:'video',output:'video',id:'video-wan22-performer',profile:'wan22-performer-v1'},
 {group:'video',mode:'video',output:'video',id:'video-ltx25-audio',profile:'ltx25-audio-v1'},
 {group:'video',mode:'video',output:'video',id:'video-ltx25',profile:'ltx25-formats-v2'},
 {group:'video',mode:'video',output:'video',id:'video-wan22',profile:'wan22-ti2v-formats-v2'},
];
for(const target of explicitVideoTargets)test('explicit '+target.id+' Create prepares then admits exactly once',async({page})=>{
 const api=await studio(page,target,{explicit:true}),{region,counts,unexpected}=api;
 await expect(region.getByRole('button',{name:'Prepare model',exact:true})).toHaveCount(0);
 await region.getByRole('button',{name:'Create',exact:true}).click();await api.approveStory();await expect.poll(()=>counts.job).toBe(1);
 expect(counts).toEqual({prepare:1,quote:1,job:1});expect(unexpected).toEqual([]);
});
test('explicit video with an empty prompt never prepares or admits',async({page})=>{
 const {region,counts,unexpected}=await studio(page,targets[3],{explicit:true});await page.getByLabel('Prompt',{exact:true}).fill('');
 await expect(region.getByRole('button',{name:'Create',exact:true})).toBeDisabled();expect(counts).toEqual({prepare:0,quote:0,job:0});expect(unexpected).toEqual([]);
});
test('queued explicit video prepares once and automatically continues only after ready',async({page})=>{
 const api=await studio(page,targets[3],{explicit:true,delayedPreparation:true});await api.region.getByRole('button',{name:'Create',exact:true}).click();
 await expect(api.region.getByRole('button',{name:'Preparing…',exact:true})).toBeDisabled();expect(api.counts).toEqual({prepare:1,quote:0,job:0});
 api.finish();await expect.poll(()=>api.counts.job).toBe(1);expect(api.counts).toEqual({prepare:1,quote:1,job:1});expect(api.unexpected).toEqual([]);
});
test('lost video preparation ACK retries the original key and continues once',async({page})=>{
 const api=await studio(page,targets[3],{explicit:true,lostPreparationAck:true});await api.region.getByRole('button',{name:'Create',exact:true}).click();
 await api.region.getByRole('button',{name:'Retry creation',exact:true}).click();await expect.poll(()=>api.counts.job).toBe(1);
 expect(api.counts).toEqual({prepare:2,quote:1,job:1});expect(api.preparationKeys[0]).toBe(api.preparationKeys[1]);expect(api.unexpected).toEqual([]);
});
test('reload resumes original video readiness without restoring automatic admission permission',async({page})=>{
 const api=await studio(page,targets[3],{explicit:true,delayedPreparation:true});await api.region.getByRole('button',{name:'Create',exact:true}).click();
 await expect(api.region.getByRole('button',{name:'Preparing…',exact:true})).toBeDisabled();await page.reload();api.finish();
 await expect(api.region.getByRole('button',{name:'Create',exact:true})).toBeEnabled();expect(api.counts).toEqual({prepare:1,quote:0,job:0});
 await api.region.getByRole('button',{name:'Create',exact:true}).click();await expect.poll(()=>api.counts.job).toBe(1);expect(api.counts).toEqual({prepare:1,quote:1,job:1});expect(api.unexpected).toEqual([]);
});
test('changed explicit video pricing stops automatic admission until another Create',async({page})=>{
 const api=await studio(page,targets[3],{explicit:true,changedPrice:true});await api.region.getByRole('button',{name:'Create',exact:true}).click();
 await expect(page.getByText('Your draft or model details changed while loading. Click Create to use the current details.')).toBeVisible();expect(api.counts).toEqual({prepare:1,quote:0,job:0});
 await api.region.getByRole('button',{name:'Create',exact:true}).click();await expect.poll(()=>api.counts.job).toBe(1);expect(api.counts).toEqual({prepare:1,quote:1,job:1});expect(api.unexpected).toEqual([]);
});


for(const target of explicitVideoTargets.slice(-2))test(target.id+' offers 1..30 seconds prominently and creates from text without sources',async({page})=>{
 const api=await studio(page,target,{explicit:true});const duration=api.region.getByLabel('Duration (seconds)',{exact:true});
 await expect(duration).toBeVisible();await expect(duration).toHaveAttribute('inputmode','numeric');await expect(duration).toHaveValue('5');
 await expect(api.region.getByRole('slider',{name:'Video duration',exact:true})).toHaveAttribute('max','29');
 await expect(api.region.getByLabel('Reference image',{exact:true})).toHaveValue('');await expect(api.region.getByLabel('Master audio',{exact:true})).toHaveValue('');
 await expect(api.region.getByText('Performer identity or permission record subject')).toHaveCount(0);await duration.fill('30');
 await api.region.getByRole('button',{name:'Create',exact:true}).click();await api.approveStory();await expect.poll(()=>api.counts.job).toBe(1);
 expect(api.quoteBodies[0].parameters).toEqual({duration_seconds:30});expect(api.quoteBodies[0].input).toEqual({prompt:api.approvedPrompt(),asset_ids:[]});expect(api.counts).toEqual({prepare:1,quote:1,job:1});expect(api.unexpected).toEqual([]);
});


for(const target of targets.slice(0,2))test('explicit '+target.group+' keeps its existing separate preparation behavior',async({page})=>{
 const api=await studio(page,target,{explicit:true});await api.region.getByRole('button',{name:'Prepare model',exact:true}).click();
 await expect(api.region.getByRole('button',{name:'Create',exact:true})).toBeEnabled();expect(api.counts).toEqual({prepare:1,quote:0,job:0});expect(api.unexpected).toEqual([]);
});
test('changed conditioning policy during video warm-up requires a fresh explicit Create',async({page})=>{
 const api=await studio(page,explicitVideoTargets[4],{explicit:true,changedSourcePolicy:true});await api.region.getByRole('button',{name:'Create',exact:true}).click();await api.approveStory();
 await expect(page.getByText('Your draft or model details changed while loading. Click Create to use the current details.')).toBeVisible();expect(api.counts).toEqual({prepare:1,quote:0,job:0});expect(api.unexpected).toEqual([]);
});


for(const target of explicitVideoTargets.slice(-2))test('Auto can create30second '+target.id+' from a prompt with optional sources empty',async({page})=>{
 const api=await studio(page,target);await api.region.getByLabel('Duration (seconds)',{exact:true}).fill('30');
 await api.region.getByRole('button',{name:'Create',exact:true}).click();await api.approveStory();await expect.poll(()=>api.counts.job).toBe(1);
 expect(api.quoteBodies[0].capability_id).toBe('auto');expect(api.quoteBodies[0].parameters).toEqual({duration_seconds:30});expect(api.counts).toEqual({prepare:1,quote:1,job:1});expect(api.unexpected).toEqual([]);
});
