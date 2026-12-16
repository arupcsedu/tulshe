/** Actual composer + owned intercepted responses. Never a live API/model/GPU call. */
import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {originalVideoRequest,resignVideoProposal,videoPlanFixture} from '../videoPlanningFixture';
import type {VideoPlan} from '../../src/videoPlanning';

test.skip(process.env.TULSHE_GROUNDED_PLANNING_UI_REGRESSION!=='1','Use tests/video-grounded-planning.config.ts to own5199.');
const WEB='http://127.0.0.1:5199',W='workspace_alpha',B='workspace_beta',U='user_alice',P='project_video_grounding',CAP='video-wan22';
const feedFixture=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
const jobFixture=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json',import.meta.url),'utf8'));
const EDITED='A World War II reenactment at Omaha Beach, Normandy, on June 6, 1944. American infantry in period clothing moves from a landing craft through shallow surf toward the beach under defensive fire. Follow one small group from water level. No text.';

function freshPlan():VideoPlan{
 const plan=videoPlanFixture(),created=new Date(Date.now()-1000).toISOString(),expiry=new Date(Date.now()+3600000).toISOString();
 plan.created_at=created;plan.expires_at=expiry;for(const source of plan.proposal!.sources){source.captured_at=created;source.expires_at=expiry;}
 return resignVideoProposal(plan);
}
async function studio(page:Page,{cold=false,editedCritic=false,blocked=false,uncertain=false,delayed=false,retainedQuote=false,viewer=false,capability=CAP,auto=false,duration=5,expiredTombstone=false,repairChangedFacts=false}={}){
 let loggedIn=false,workspace=W,warm=!cold,plan=freshPlan(),planGets=0,approvedEdit:string|null=null;
 plan.capability_id=capability;plan.duration_seconds=duration;
 plan.proposal!.scenes=Array.from({length:Math.ceil(duration/5)},(_,index)=>({...plan.proposal!.scenes[0],index,duration_seconds:Math.min(5,duration-index*5)}));
 plan.proposal!.compiled_prompt=capability==='video-wan22'?plan.proposal!.scenes.map(scene=>`Scene ${scene.index+1}: ${scene.description}`).join('\n')+'\nNo text.':plan.proposal!.scenes.map((scene,index)=>index?'The view cuts to '+scene.description:scene.description).join(' ')+'\n\nNo text.';
 resignVideoProposal(plan);
 const previousPlan:VideoPlan=structuredClone(plan);
 if(repairChangedFacts){
  previousPlan.state='repairing';previousPlan.proposal!.verified_facts.push({...previousPlan.proposal!.verified_facts[0],id:'fact_previous_scene'});previousPlan.proposal!.scenes[0].fact_ids.push('fact_previous_scene');
  previousPlan.critic={verdict:'revise',issues:[{code:'scene_intent',message:'Revise the proposed scene while retaining supported action.'}],checked_fact_ids:['fact_date','fact_previous_scene']};resignVideoProposal(previousPlan);
 }
 let release:()=>void=()=>{};const waiting=new Promise<void>(resolve=>{release=resolve;});
 const counts={plan:0,planGet:0,approve:0,cancel:0,prepare:0,quote:0,job:0},planBodies:any[]=[],approvalBodies:any[]=[],quoteBodies:any[]=[],jobBodies:any[]=[],jobKeys:string[]=[],unexpected:string[]=[],order:string[]=[];
 const session={user:{id:U,name:'Alice',email:'synthetic-video-plan@example.test'},csrf_token:'synthetic-grounded-video-csrf',workspaces:[{id:W,name:'Alpha',plan:'creator',role:viewer?'viewer':'owner'},{id:B,name:'Beta',plan:'creator',role:'owner'}]};
 const cap=()=>({...feedFixture.capabilities[0],id:capability,name:'Synthetic grounded '+(capability==='video-ltx25'?'LTX':'Wan'),model_id:'synthetic-grounded-wan-model',release_id:'synthetic-grounded-wan-release',mode:'video',route:'native-story-video',environment_profile:'gpu-staging',qualified:false,external:false,available:warm,readiness:warm?'dev_ready':'blocked',price_credits:225,auto_eligible:true,supports_reference_images:false,
  inputs:['text','reference_image','master_audio'],outputs:['video'],checkpoint_digest:'c'.repeat(64),runtime_image_digest:'sha256:'+'d'.repeat(64),adapter_digest:'e'.repeat(64),preparation:warm?undefined:{available:true,profile_id:capability==='video-ltx25'?'ltx25-formats-v2':'wan22-ti2v-formats-v2'},
  conditioning:{target:capability==='video-ltx25'?'ltx25-story':'wan22-ti2v',reference_image:'optional',master_audio:'optional',model_conditions_on_audio:capability==='video-ltx25',performer_consent_required:false},parameters:{duration_seconds:{type:'integer',minimum:1,maximum:30,default:5,title:'Video duration (seconds)'}},
  limits:{max_input_characters:2000,max_duration_seconds:30,min_duration_seconds:1,max_execution_seconds:10800,master_clip_duration_parameter:'duration_seconds',master_max_duration_seconds:120,master_max_offset_ms:120000}});
 const feed=()=>({...feedFixture,deployment_profile:'two-a100',capabilities:[cap()],routing:{version:'synthetic-grounded-video-v1',difficulty_levels:feedFixture.routing.difficulty_levels,auto_routes:[{mode_group:'video',task_type:'video',difficulty:'standard',capability_id:capability,available:warm,reason:'Owned synthetic route',limitation:null}]}});
 const project=()=>({id:P,workspace_id:workspace,name:'Grounded video UI fixture',is_archived:false,created_at:'2026-12-12T00:00:00Z'});
 const makeQuote=(body:any,id='quote_grounded_video')=>({schema_version:'1.0.0',id,workspace_id:workspace,project_id:P,capability_id:capability,model_id:cap().model_id,release_id:cap().release_id,mode:'video',route:'native-story-video',input:body.input,parameters:body.parameters,limits:cap().limits,retention_days:cap().retention_days,max_credits:225,price_version:feedFixture.price_version,cancel_terms:cap().cancel_terms,partial_terms:cap().partial_terms,expires_at:new Date(Date.now()+600000).toISOString(),routing:{...feed().routing.auto_routes[0],version:feed().routing.version,selection:auto?'auto':'explicit'},...(body.video_plan_id?{video_plan_id:body.video_plan_id,video_approval_id:body.video_approval_id}:{})});
 const oldQuote=retainedQuote?makeQuote({input:{prompt:originalVideoRequest,asset_ids:[]},parameters:{duration_seconds:5}},'quote_legacy_grounded_video'):null;
 const job=()=>({...jobFixture,id:'job_grounded_video',quote_id:oldQuote?.id??'quote_grounded_video',workspace_id:workspace,project_id:P,capability_id:capability,model_id:cap().model_id,release_id:cap().release_id,route:'native-story-video',mode:'video',result:{assets:[],provenance:{environment_profile:'cpu-dev',synthetic:true}},output_text:''});
 const preparation=()=>({schema_version:'1.0.0',id:'prepare_'+'f'.repeat(32),workspace_id:workspace,capability_id:capability,profile_id:capability==='video-ltx25'?'ltx25-formats-v2':'wan22-ti2v-formats-v2',state:'ready',generation_calls:0,credits_reserved:0,created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null});
 await page.addInitScript(({user,first,second,project,prompt,capability,oldQuote})=>{
  if(sessionStorage.getItem('synthetic-grounded-video-initialized'))return;sessionStorage.clear();sessionStorage.setItem('synthetic-grounded-video-initialized','1');for(const workspace of[first,second])sessionStorage.setItem(`tulshe:draft:${user}:${workspace}`,JSON.stringify({group:'video',capabilityID:capability,difficulty:'standard',projectID:project,prompt,parameters:{},attachment_ids:[]}));
  if(oldQuote)sessionStorage.setItem(`tulshe:submission:${user}:${first}`,JSON.stringify({quote:oldQuote,key:'2a00dd20-5d98-49fe-9fb4-40a409644f8f',phase:'ready'}));
 },{user:U,first:W,second:B,project:P,prompt:originalVideoRequest,capability:auto?'auto':capability,oldQuote});
 await page.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),method=request.method(),pathname=url.pathname;
  if(!['http:','https:'].includes(url.protocol))return route.continue();
  if(url.origin!==WEB){unexpected.push('foreign origin');return route.abort('blockedbyclient');}
  if(!pathname.startsWith('/v1/'))return route.continue();
  if(request.headers()['x-workspace-id'])workspace=request.headers()['x-workspace-id'];
  const reply=(body:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(body)});
  if(method==='GET'){
   if(pathname==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(pathname==='/v1/me')return loggedIn?reply(session):reply({detail:{code:'unauthenticated',message:'Synthetic login required'}},401);
   if(pathname==='/v1/capabilities')return reply(feed());
   if(pathname==='/v1/projects')return reply({items:[project()],next_cursor:null});
   if(pathname===`/v1/projects/${P}/assets`)return reply({items:[],next_cursor:null});
   if(['/v1/jobs','/v1/assets/uploads','/v1/notifications'].includes(pathname))return reply({items:[],next_cursor:null});
   if(pathname==='/v1/billing/credits')return reply({workspace_id:workspace,available_credits:900,held_credits:0});
   if(pathname==='/v1/notifications/unread-count')return reply({count:0,unread_count:0});
   if(pathname==='/v1/jobs/job_grounded_video')return reply(job());
   if(pathname.startsWith('/v1/model-preparations/'))return reply(preparation());
   if(pathname==='/v1/video-plans/'+plan.id){
    counts.planGet++;planGets++;
    if(delayed)await waiting;
    if(approvedEdit){plan={...plan,state:'approved',approved_prompt:approvedEdit,approval_id:'vapproval_'+'2'.repeat(32),approved_at:new Date().toISOString(),budget:{...plan.budget,model_calls_used:4,charged_credits:80},stages:[...plan.stages.filter(s=>s.id!=='approval-critic'),{id:'approval-critic',agent:'Scene critic',label:'Review edited prompt',status:'completed',summary:'Checked the exact edited prompt.'}]};return reply(plan);}
    if(expiredTombstone)return reply({...plan,state:'expired',original_prompt:'[Expired video draft]',proposal:null,critic:null,stages:[],expires_at:new Date(Date.now()-50).toISOString(),error:{code:'video_plan_expired',message:'This plan expired and its retained evidence was removed.'}});
    if(uncertain){plan={...plan,state:'uncertain',proposal:null,critic:null,error:{code:'stage_uncertain',message:'The original planning stage needs reconciliation.'}};return reply(plan);}
    if(blocked){plan={...plan,state:'blocked',critic:{verdict:'block',issues:[{code:'source_missing',message:'No approved source passage supports a requested historical detail.'}],checked_fact_ids:['fact_date']},error:{code:'evidence_unavailable',message:'Edit your request before creating a video.'}};return reply(plan);}
    if(repairChangedFacts&&planGets===1)return reply(previousPlan);
    if(repairChangedFacts&&planGets===2)return reply({...plan,state:'critiquing',critic:null,stages:[...plan.stages,{id:'finalcritic',agent:'Scene critic',label:'Check the revised plan',status:'running',summary:'Checking the revised scene and its current captured facts.'}]});
    if(planGets===1)return reply({...plan,state:'researching',proposal:null,critic:null,stages:plan.stages.map((s,i)=>({...s,status:i===0?'completed':i===1?'running':'pending'}))});
    return reply(plan);
   }
  }
  if(method==='POST'&&pathname==='/v1/auth/dev-session'){loggedIn=true;return reply(session);}
  if(method==='POST'){
   expect(request.headers()['x-csrf-token']).toBe(session.csrf_token);
   if(pathname==='/v1/video-plans'){
    counts.plan++;order.push('plan');const body=request.postDataJSON();planBodies.push(body);expect(request.headers()['idempotency-key']).toBeTruthy();
    expect(body.prompt).toBe(originalVideoRequest);expect(body.capability_id).toBe(capability);expect(body.parameters.duration_seconds).toBe(duration);expect(body.project_id).toBe(P);
    return reply({...plan,state:'queued',proposal:null,critic:null,stages:plan.stages.map(s=>({...s,status:'pending'})),budget:{...plan.budget,model_calls_used:0,charged_credits:0}},202);
   }
   if(pathname==='/v1/video-plans/'+plan.id+'/approve'){
    counts.approve++;order.push('approve');const body=request.postDataJSON();approvalBodies.push(body);expect(body.draft_sha256).toBe(plan.draft_sha256);expect(Object.keys(body).sort()).toEqual(['draft_sha256','prompt']);
    if(editedCritic){approvedEdit=body.prompt;return reply({...plan,state:'critiquing',stages:[...plan.stages,{id:'approval-critic',agent:'Scene critic',label:'Review edited prompt',status:'running',summary:'Checking the exact edit before generation.'}]},202);}
    plan={...plan,state:'approved',approved_prompt:body.prompt,approval_id:'vapproval_'+'2'.repeat(32),approved_at:new Date().toISOString()};return reply(plan);
   }
   if(pathname==='/v1/video-plans/'+plan.id+'/cancel'){counts.cancel++;return reply({...plan,state:'cancelled'});}
   if(pathname==='/v1/model-preparations'){counts.prepare++;order.push('prepare');warm=true;expect(counts.approve).toBe(1);return reply(preparation(),202);}
   if(pathname==='/v1/quotes'){
    counts.quote++;order.push('quote');const body=request.postDataJSON();quoteBodies.push(body);expect(counts.approve).toBe(1);expect(plan.state).toBe('approved');
    expect(body.capability_id).toBe(auto?'auto':capability);expect(body.video_plan_id).toBe(plan.id);expect(body.video_approval_id).toBe(plan.approval_id);expect(body.input.prompt).toBe(plan.approved_prompt);return reply(makeQuote(body),201);
   }
   if(pathname==='/v1/jobs'){counts.job++;order.push('job');jobBodies.push(request.postDataJSON());jobKeys.push(request.headers()['idempotency-key']);return reply(job(),202);}
  }
  unexpected.push(method+' '+pathname);return reply({detail:{code:'unexpected_fixture_request',message:'No live backend requests allowed'}},418);
 });
 await page.goto(WEB);await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue(auto?'auto':capability);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(originalVideoRequest);
 const region=page.getByRole('region',{name:'Creation studio',exact:true}),panel=page.getByRole('region',{name:'Video scene proposal',exact:true}),create=region.getByRole('button',{name:'Create',exact:true});
 return{region,panel,create,counts,planBodies,approvalBodies,quoteBodies,jobBodies,jobKeys,unexpected,order,release,plan:()=>plan,forceServerApproved:()=>{plan={...plan,state:'approved',approved_prompt:plan.proposal!.compiled_prompt,approval_id:'vapproval_'+'2'.repeat(32),approved_at:new Date().toISOString()};}};
}
const noVideo=(api:Awaited<ReturnType<typeof studio>>)=>{expect(api.counts.prepare).toBe(0);expect(api.counts.quote).toBe(0);expect(api.counts.job).toBe(0);expect(api.unexpected).toEqual([]);};

test('factual Create gathers source evidence and shows an editable correction without starting video',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel).toBeVisible();await expect(api.panel).toContainText('Source researcher');await expect(api.panel.getByLabel('Proposed video prompt',{exact:true})).toBeEnabled({timeout:20000});
 for(const text of ['Source-backed facts','Context corrections to approve','1945','June 6, 1944','Proposed creative choices','up to 120 credits'])await expect(api.panel).toContainText(text);
 await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(originalVideoRequest);await expect(api.panel.getByRole('link',{name:'Synthetic historical UI fixture',exact:true})).toHaveAttribute('href',/^https:\/\/www\.army\.mil\//);
 expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(0);noVideo(api);
});
test('only explicit unchanged approval creates one quote and video bound to the accepted plan',async({page})=>{
 const api=await studio(page);await api.create.click();const approve=api.panel.getByRole('button',{name:'Approve and create',exact:true});await expect(approve).toBeEnabled({timeout:20000});await approve.click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);
 expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(1);expect(api.counts.quote).toBe(1);expect(api.jobBodies).toEqual([{quote_id:'quote_grounded_video'}]);expect(api.quoteBodies[0].input.prompt).toContain('1944');expect(api.order).toEqual(['plan','approve','quote','job']);expect(api.unexpected).toEqual([]);
});
test('editing the proposal requires the exact edited-prompt critic result before video admission',async({page})=>{
 const api=await studio(page,{editedCritic:true});await api.create.click();const proposed=api.panel.getByLabel('Proposed video prompt',{exact:true});await expect(proposed).toBeEnabled({timeout:20000});await proposed.fill(EDITED);noVideo(api);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(originalVideoRequest);
 await api.panel.getByRole('button',{name:'Approve and create',exact:true}).click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);expect(api.approvalBodies).toEqual([{prompt:EDITED,draft_sha256:'b'.repeat(64)}]);expect(api.quoteBodies[0].input.prompt).toBe(EDITED);expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(1);expect(api.unexpected).toEqual([]);
});
test('a repaired proposal with changed facts waits for a fresh critic and then approves without a stale receipt error',async({page})=>{
 const api=await studio(page,{repairChangedFacts:true,editedCritic:true});await api.create.click();
 await expect(api.panel).toContainText('Revise the proposed scene',{timeout:20000});noVideo(api);
 await expect(api.panel).toContainText('Checking the revised scene and its current captured facts.',{timeout:20000});await expect(page.getByRole('alert')).toHaveCount(0);noVideo(api);
 const approve=api.panel.getByRole('button',{name:'Approve and create',exact:true});await expect(approve).toBeEnabled({timeout:20000});await expect(page.getByRole('alert')).toHaveCount(0);
 await api.panel.getByLabel('Proposed video prompt',{exact:true}).fill(EDITED);await approve.click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);
 expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(1);expect(api.counts.quote).toBe(1);expect(api.quoteBodies[0].input.prompt).toBe(EDITED);await expect(page.getByRole('alert')).toHaveCount(0);expect(api.unexpected).toEqual([]);
});
test('a cold video model is prepared only after the explicit approved proposal',async({page})=>{
 const api=await studio(page,{cold:true});await api.create.click();await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled({timeout:20000});noVideo(api);
 await api.panel.getByRole('button',{name:'Approve and create',exact:true}).click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);expect(api.order).toEqual(['plan','approve','prepare','quote','job']);expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(1);expect(api.unexpected).toEqual([]);
});
test('a blank or over-limit edited proposal stays visible and cannot approve',async({page})=>{
 const api=await studio(page);await api.create.click();const proposed=api.panel.getByLabel('Proposed video prompt',{exact:true}),approve=api.panel.getByRole('button',{name:'Approve and create',exact:true});await expect(proposed).toBeEnabled({timeout:20000});
 for(const value of ['', 'x'.repeat(2001)]){await proposed.fill(value);await expect(proposed).toHaveValue(value);await expect(approve).toBeDisabled();await expect(proposed).toHaveAttribute('aria-invalid','true');noVideo(api);expect(api.counts.approve).toBe(0);}
});
test('a changed original request invalidates the proposal without approving or generating',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled({timeout:20000});await page.getByLabel('Prompt',{exact:true}).fill('A different historical scene.');
 await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toHaveCount(0);expect(api.counts.approve).toBe(0);noVideo(api);
});
test('a stale earlier workspace planning response cannot enable approval or generation',async({page})=>{
 const api=await studio(page,{delayed:true});await api.create.click();await expect.poll(()=>api.counts.planGet).toBeGreaterThan(0);await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(B);api.release();
 await expect(page.getByRole('button',{name:'Choose workspace',exact:true})).toContainText('Beta');await expect(api.panel).toHaveCount(0);expect(api.counts.approve).toBe(0);noVideo(api);
});
test('missing evidence and a failed critic never become a generation fallback',async({page})=>{
 const api=await studio(page,{blocked:true});await api.create.click();await expect(api.panel).toContainText('no approved source passage',{ignoreCase:true,timeout:20000});await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeDisabled();expect(api.counts.approve).toBe(0);noVideo(api);
});
test('an uncertain planning stage requires reconciliation and is never submitted again automatically',async({page})=>{
 const api=await studio(page,{uncertain:true});await api.create.click();await expect(api.panel).toContainText('reconciliation',{timeout:20000});await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toHaveCount(0);expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(0);noVideo(api);
});
test('the original ready accepted quote keeps its admission key and bypasses new planning',async({page})=>{
 const api=await studio(page,{retainedQuote:true});await api.create.click();await expect.poll(()=>api.counts.job).toBe(1);expect(api.counts.plan).toBe(0);expect(api.counts.approve).toBe(0);expect(api.counts.prepare).toBe(0);expect(api.counts.quote).toBe(0);expect(api.jobBodies).toEqual([{quote_id:'quote_legacy_grounded_video'}]);expect(api.jobKeys).toEqual(['2a00dd20-5d98-49fe-9fb4-40a409644f8f']);expect(api.unexpected).toEqual([]);
});


test('explicit LTX uses the same grounded approval boundary before one video admission',async({page})=>{
 const api=await studio(page,{capability:'video-ltx25'});await api.create.click();await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled({timeout:20000});noVideo(api);
 await api.panel.getByRole('button',{name:'Approve and create',exact:true}).click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);expect(api.planBodies[0].capability_id).toBe('video-ltx25');expect(api.quoteBodies[0].capability_id).toBe('video-ltx25');expect(api.counts.approve).toBe(1);expect(api.unexpected).toEqual([]);
});
test('Auto30seconds binds the resolved model and all six planned scenes after approval',async({page})=>{
 const api=await studio(page,{auto:true,duration:30});await page.getByLabel('Duration (seconds)',{exact:true}).fill('30');await api.create.click();await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled({timeout:20000});noVideo(api);
 await expect(api.panel.getByRole('listitem').filter({hasText:'5 seconds:'})).toHaveCount(6);await api.panel.getByRole('button',{name:'Approve and create',exact:true}).click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);
 expect(api.planBodies[0].capability_id).toBe(CAP);expect(api.quoteBodies[0].capability_id).toBe('auto');expect(api.quoteBodies[0].parameters.duration_seconds).toBe(30);expect(api.quoteBodies[0].input.prompt).toContain('Scene 6:');expect(api.unexpected).toEqual([]);
});
test('reload of an approved plan requires an explicit Continue creation without new planning',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled({timeout:20000});api.forceServerApproved();await page.reload();
 const continuing=api.panel.getByRole('button',{name:'Continue creation',exact:true});await expect(continuing).toBeEnabled({timeout:20000});expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(0);noVideo(api);
 await continuing.click();await expect.poll(()=>api.counts.job,{timeout:20000}).toBe(1);expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(1);expect(api.quoteBodies[0].input.prompt).toBe(api.plan().approved_prompt);expect(api.unexpected).toEqual([]);
});
test('changing duration invalidates an existing proposal before any video work',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled({timeout:20000});await page.getByLabel('Duration (seconds)',{exact:true}).fill('7');
 await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toHaveCount(0);expect(api.counts.approve).toBe(0);noVideo(api);
});
test('a viewer cannot start planning or admit video work',async({page})=>{
 const api=await studio(page,{viewer:true});await expect(api.create).toBeDisabled();expect(api.counts.plan).toBe(0);expect(api.counts.approve).toBe(0);noVideo(api);
});


test('an expired redacted plan shows its expiry message without planning again or enabling approval',async({page})=>{
 const api=await studio(page,{expiredTombstone:true});await api.create.click();await expect(api.panel).toContainText('retained evidence was removed',{timeout:20000});await expect(api.panel).toContainText('This proposal has expired');
 await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toHaveCount(0);expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(0);noVideo(api);
});
test('editing an in-flight request cancels its original plan and starts no replacement or video automatically',async({page})=>{
 const api=await studio(page,{delayed:true});await api.create.click();await expect.poll(()=>api.counts.planGet).toBeGreaterThan(0);await page.getByLabel('Prompt',{exact:true}).fill('An updated historical request.');await expect.poll(()=>api.counts.cancel).toBe(1);
 const oldResponse=page.waitForResponse(response=>response.request().method()==='GET'&&new URL(response.url()).pathname==='/v1/video-plans/'+api.plan().id);api.release();await oldResponse;
 await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('An updated historical request.');await expect(api.panel).toHaveCount(0);expect(api.counts.plan).toBe(1);expect(api.counts.approve).toBe(0);noVideo(api);
});
