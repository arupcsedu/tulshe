/** Legacy guard in actual App with synthetic non-story video policy only.
 * Optional sources and 1–30s controls are UI fixtures, not a native Kandinsky qualification.
 * Current WAN/LTX semantics are exercised in video-grounded-planning.spec.ts. No live resources. */
import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';

test.skip(process.env.TULSHE_AUTO_SELECTION_UI_REGRESSION!=='1','Use the owned5198 UI-only configuration.');
const WEB='http://127.0.0.1:5198',W='workspace_alpha',B='workspace_beta',U='user_alice',P='project_video_guidance';
const CAP='video-kandinsky6-lite',PROFILE='kandinsky6-lite-video-v1',WEAK='Make a beautiful video.';
const GOOD='A blue cube slowly rotates on a cream platform.';
const EDITED='A cobalt cube slowly rotates on a cream platform. Use warm studio light and a static camera.';
const SUBJECT='An original geometric shape is centered in an uncluttered scene.';
const STILL='Keep the scene still with no subject or camera movement.';
const original=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
const originalJob=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json',import.meta.url),'utf8'));

type AnalysisBody={prompt:string;has_reference:boolean;has_master:boolean};
function guidance(body:AnalysisBody){
 const sufficient=[GOOD,EDITED].includes(body.prompt)||body.prompt.includes(STILL)&&body.prompt.includes(SUBJECT);
 const defaults=sufficient?[]:[...(!body.has_reference?[{cue:'subject_scene',text:SUBJECT,label:'Suggested subject/scene default'}]:[]),{cue:'action_motion_or_still',text:STILL,label:'Suggested still-scene default'}];
 return {schema_version:'video-prompt-guidance-v1',sufficient,missing_cues:defaults.map(row=>row.cue),
  guidelines:['Name the visible subject or setting, or select a reference image.','Describe what moves or changes, or explicitly ask for a still scene.','Camera, lighting and art-style details are optional. Keep your original exclusions.','Review or edit the suggestion before creating.'],
  suggested_prompt:sufficient?body.prompt:body.prompt+'\n\n'+defaults.map(row=>row.text).join('\n'),added_defaults:defaults,
  original_prompt_preserved:true,requires_user_approval:!sufficient,selected_sources:{reference:body.has_reference,master:body.has_master},analysis_method:'deterministic-cues-v1',quality_qualified:false};
}

async function studio(page:Page,{prompt=WEAK,auto=false,lostJobAck=false,delayAnalysis=false,analysisFailure=false,retainedState=null as 'ready'|'expired'|null,max_input_characters=undefined as number|undefined}={}){
 let loggedIn=false,ready=retainedState!==null,workspace=W,finishAnalysis:()=>void=()=>{};
 const waiting=new Promise<void>(resolve=>{finishAnalysis=resolve;});
 const counts={analyze:0,prepare:0,quote:0,job:0},analysisBodies:AnalysisBody[]=[],quoteBodies:any[]=[],jobKeys:string[]=[],jobBodies:any[]=[],order:string[]=[],unexpected:string[]=[];
 const cap=()=>({...original.capabilities[0],id:CAP,name:'Synthetic legacy video UI test',model_id:'synthetic-wan-ui-model',release_id:'synthetic-wan-ui-release',mode:'video',route:'native-ui-test',environment_profile:'gpu-staging',
  available:ready,readiness:ready?'dev_ready':'blocked',inputs:['text','reference_image','master_audio'],outputs:['video'],price_credits:225,auto_eligible:true,qualified:false,external:false,supports_reference_images:false,
  preparation:ready?undefined:{available:true,profile_id:PROFILE},checkpoint_digest:'a'.repeat(64),runtime_image_digest:'sha256:'+'b'.repeat(64),adapter_digest:'c'.repeat(64),
  // Auto legacy routes are plain text-to-video; optional-source policy is an explicit-only UI fixture.
  conditioning:auto?undefined:{target:'synthetic-legacy-video',reference_image:'optional',master_audio:'optional',model_conditions_on_audio:false,performer_consent_required:false},
  parameters:{duration_seconds:{type:'integer',minimum:1,maximum:30,default:5,title:'Video duration (seconds)'}},
  limits:{max_duration_seconds:30,master_clip_duration_parameter:'duration_seconds',master_max_duration_seconds:120,master_max_offset_ms:120000,...(max_input_characters===undefined?{}:{max_input_characters})}});
 const feed=()=>({...original,deployment_profile:'two-a100',capabilities:[cap()],routing:{version:'ui-video-guidance-v1',difficulty_levels:original.routing.difficulty_levels,auto_routes:[{mode_group:'video',task_type:'video',difficulty:'standard',capability_id:CAP,available:ready,reason:'Synthetic owned UI Auto route',limitation:null}]}});
 const project=()=>({id:P,workspace_id:workspace,name:'Video guidance UI',is_archived:false,created_at:'2026-12-12T00:00:00Z'});
 const assets=()=>[{id:'asset_guidance_image',workspace_id:workspace,project_id:P,filename:'reference.png',mime_type:'image/png',state:'ready',size_bytes:1024,sha256:'d'.repeat(64),expires_at:'2030-01-01T00:00:00Z',technical:{width:256,height:256}},
  {id:'asset_guidance_master',workspace_id:workspace,project_id:P,filename:'master.wav',mime_type:'audio/wav',state:'ready',size_bytes:960044,sha256:'e'.repeat(64),expires_at:'2030-01-01T00:00:00Z',technical:{duration_ms:10000}}];
 const session={user:{id:U,name:'Alice',email:'alice-ui@example.test'},csrf_token:'synthetic-video-ui-csrf',workspaces:[{id:W,name:'Alpha',plan:'creator',role:'owner'},{id:B,name:'Beta',plan:'creator',role:'owner'}]};
 const preparation=()=>({schema_version:'1.0.0',id:'prepare_'+'f'.repeat(32),workspace_id:workspace,capability_id:CAP,profile_id:PROFILE,state:ready?'ready':'preparing',generation_calls:0,credits_reserved:0,created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null});
 const retained=retainedState?{key:'514376be-d325-4afe-a7d9-a4de5e7fc95a',phase:'ready',quote:{schema_version:'1.0.0',id:'quote_retained_video_guidance',workspace_id:W,project_id:P,capability_id:CAP,model_id:cap().model_id,route:cap().route,release_id:cap().release_id,mode:'video',input:{prompt,asset_ids:[]},parameters:{duration_seconds:5},limits:cap().limits,retention_days:cap().retention_days,max_credits:225,price_version:original.price_version,cancel_terms:cap().cancel_terms,partial_terms:cap().partial_terms,expires_at:new Date(Date.now()+(retainedState==='expired'?-60000:600000)).toISOString(),routing:{...feed().routing.auto_routes[0],version:feed().routing.version,selection:auto?'auto':'explicit'}}}:null;
 const job=()=>({...originalJob,id:'job_video_guidance',quote_id:retained?.quote.id??'quote_video_guidance',workspace_id:workspace,project_id:P,capability_id:CAP,model_id:cap().model_id,release_id:cap().release_id,route:'native-ui-test',mode:'video',max_credits:225,charged_credits:225,result:{assets:[],provenance:{environment_profile:'cpu-dev',synthetic:true}},output_text:''});
 await page.addInitScript(({user,first,second,project,prompt,choice,retained})=>{
  sessionStorage.clear();for(const workspace of[first,second])sessionStorage.setItem(`tulshe:draft:${user}:${workspace}`,JSON.stringify({group:'video',capabilityID:choice,difficulty:'standard',projectID:project,prompt,parameters:{},attachment_ids:[]}));
  if(retained)sessionStorage.setItem(`tulshe:submission:${user}:${first}`,JSON.stringify(retained));
 },{user:U,first:W,second:B,project:P,prompt,choice:auto?'auto':CAP,retained});
 // Guard every HTTP origin, including static requests. No request can fall
 // through to the live5173/8000 app or any real provider.
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),method=req.method(),pathname=url.pathname;
  if(!['http:','https:'].includes(url.protocol))return route.continue();
  if(url.origin!==WEB){unexpected.push('foreign origin');return route.abort('blockedbyclient');}
  if(!pathname.startsWith('/v1/'))return route.continue();
  if(req.headers()['x-workspace-id'])workspace=req.headers()['x-workspace-id'];
  const reply=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  if(method==='GET'){
   if(pathname==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(pathname==='/v1/me')return loggedIn?reply(session):reply({detail:{code:'unauthenticated',message:'Synthetic login required'}},401);
   if(pathname==='/v1/capabilities')return reply(feed());
   if(pathname==='/v1/projects')return reply({items:[project()],next_cursor:null});
   if(pathname===`/v1/projects/${P}/assets`)return reply({items:assets(),next_cursor:null});
   const asset=assets().find(row=>pathname==='/v1/assets/'+row.id);if(asset)return reply(asset);
   if(['/v1/jobs','/v1/assets/uploads','/v1/notifications'].includes(pathname))return reply({items:[],next_cursor:null});
   if(pathname==='/v1/billing/credits')return reply({workspace_id:workspace,available_credits:900,held_credits:0});
   if(pathname==='/v1/notifications/unread-count')return reply({count:0,unread_count:0});
   if(pathname==='/v1/jobs/job_video_guidance')return reply(job());
   if(pathname.startsWith('/v1/model-preparations/')){ready=true;return reply(preparation());}
  }
  if(method==='POST'&&pathname==='/v1/auth/dev-session'){loggedIn=true;return reply(session);}
  if(method==='POST'){
   expect(req.headers()['x-workspace-id']).toBe(W);expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);
   if(pathname==='/v1/video-prompts/analyze'){
    counts.analyze++;order.push('analyze');const body=req.postDataJSON();expect(Object.keys(body).sort()).toEqual(['has_master','has_reference','prompt']);expect(typeof body.has_reference).toBe('boolean');expect(typeof body.has_master).toBe('boolean');analysisBodies.push(body);
    if(delayAnalysis&&counts.analyze===1)await waiting;
    return analysisFailure?reply({detail:{code:'guidance_unavailable',message:'Synthetic analysis unavailable'}},503):reply(guidance(body));
   }
   if(pathname==='/v1/model-preparations'){counts.prepare++;order.push('prepare');expect(req.postDataJSON()).toEqual({capability_id:CAP});ready=true;return reply(preparation(),202);}
   if(pathname==='/v1/quotes'){
    counts.quote++;order.push('quote');const body=req.postDataJSON();quoteBodies.push(body);expect(body.capability_id).toBe(auto?'auto':CAP);expect(body.parameters.duration_seconds).toBeGreaterThanOrEqual(1);expect(body.parameters.duration_seconds).toBeLessThanOrEqual(30);
    const current=cap();return reply({schema_version:'1.0.0',id:'quote_video_guidance',workspace_id:workspace,project_id:P,capability_id:CAP,model_id:current.model_id,route:current.route,release_id:current.release_id,mode:'video',input:body.input,parameters:body.parameters,limits:current.limits,retention_days:current.retention_days,max_credits:225,price_version:original.price_version,cancel_terms:current.cancel_terms,partial_terms:current.partial_terms,expires_at:'2030-01-01T00:00:00Z',routing:{...feed().routing.auto_routes[0],version:feed().routing.version,selection:auto?'auto':'explicit'}});
   }
   if(pathname==='/v1/jobs'){counts.job++;order.push('job');jobKeys.push(req.headers()['idempotency-key']);jobBodies.push(req.postDataJSON());if(lostJobAck&&counts.job===1)return route.abort('connectionreset');return reply(job(),202);}
  }
  unexpected.push(method+' '+pathname);return reply({detail:{code:'unexpected_ui_request',message:'No real backend calls allowed'}},418);
 });
 await page.goto(WEB);await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue(auto?'auto':CAP);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(prompt);
 const region=page.getByRole('region',{name:'Creation studio',exact:true}),panel=page.getByRole('region',{name:'Video prompt guidance',exact:true}),create=region.getByRole('button',{name:'Create',exact:true});
 return{region,panel,create,counts,analysisBodies,quoteBodies,jobKeys,jobBodies,order,unexpected,finishAnalysis,retained};
}
const noDispatch=(api:Awaited<ReturnType<typeof studio>>)=>{expect(api.counts.prepare).toBe(0);expect(api.counts.quote).toBe(0);expect(api.counts.job).toBe(0);expect(api.unexpected).toEqual([]);};

test('weak video brief offers labelled editable defaults without preparing, quoting or changing the original',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel).toBeVisible();
 await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(WEAK);await expect(api.panel.getByLabel('Suggested video prompt',{exact:true})).toHaveValue(WEAK+'\n\n'+SUBJECT+'\n'+STILL);
 await expect(api.panel).toContainText('Suggested subject/scene default');await expect(api.panel).toContainText('Suggested still-scene default');await expect(api.panel).toContainText('Camera, lighting and art-style details are optional.');
 await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeEnabled();expect(api.analysisBodies).toEqual([{prompt:WEAK,has_reference:false,has_master:false}]);noDispatch(api);
});

test('only explicit approval of the exact edited suggestion can cold-load and admit a video',async({page})=>{
 const api=await studio(page);await api.create.click();const suggested=api.panel.getByLabel('Suggested video prompt',{exact:true});await expect(suggested).toBeVisible();await suggested.fill(EDITED);noDispatch(api);
 await api.panel.getByRole('button',{name:'Approve and create',exact:true}).click();await expect.poll(()=>api.counts.job).toBe(1);
 expect(api.analysisBodies.map(body=>body.prompt)).toEqual([WEAK,EDITED]);expect(api.quoteBodies).toHaveLength(1);expect(api.quoteBodies[0].input).toEqual({prompt:EDITED,asset_ids:[]});
 expect(api.counts).toEqual({analyze:2,prepare:1,quote:1,job:1});expect(api.order).toEqual(['analyze','analyze','prepare','quote','job']);expect(api.unexpected).toEqual([]);
});

test('an edited suggestion that is still weak is analyzed again and dispatches no video work',async({page})=>{
 const api=await studio(page);await api.create.click();await api.panel.getByLabel('Suggested video prompt',{exact:true}).fill('still');await api.panel.getByRole('button',{name:'Approve and create',exact:true}).click();
 await expect.poll(()=>api.counts.analyze).toBe(2);await expect(api.panel).toBeVisible();expect(api.analysisBodies[1].prompt).toBe('still');noDispatch(api);
});

test('an empty suggested prompt cannot be approved or fall back to the previous suggestion',async({page})=>{
 const api=await studio(page);await api.create.click();await api.panel.getByLabel('Suggested video prompt',{exact:true}).fill('');await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeDisabled();expect(api.counts.analyze).toBe(1);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(WEAK);noDispatch(api);
});

test('a proposal exceeding the published model character limit stays editable but cannot be approved',async({page})=>{
 const api=await studio(page,{max_input_characters:2000});await api.create.click();const suggestion=api.panel.getByLabel('Suggested video prompt',{exact:true}),overlong='x'.repeat(2001);await suggestion.fill(overlong);
 await expect(suggestion).toHaveValue(overlong);await expect(suggestion).toHaveAttribute('aria-invalid','true');await expect(api.panel.getByRole('alert')).toContainText(/2,?000/);await expect(api.panel.getByRole('button',{name:'Approve and create',exact:true})).toBeDisabled();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(WEAK);expect(api.analysisBodies).toEqual([{prompt:WEAK,has_reference:false,has_master:false}]);expect(api.counts.analyze).toBe(1);noDispatch(api);
});

test('Edit original prompt returns keyboard focus and never creates work',async({page})=>{
 const api=await studio(page);await api.create.click();await api.panel.getByRole('button',{name:'Edit original prompt',exact:true}).click();await expect(page.getByLabel('Prompt',{exact:true})).toBeFocused();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(WEAK);noDispatch(api);
});

for(const auto of[false,true])test((auto?'Auto':'Explicit')+' sufficient video keeps one Create with analysis before automatic cold loading',async({page})=>{
 const api=await studio(page,{prompt:GOOD,auto});await expect(api.region.getByRole('button',{name:'Prepare model',exact:true})).toHaveCount(0);await api.create.click();await expect.poll(()=>api.counts.job).toBe(1);
 expect(api.counts).toEqual({analyze:1,prepare:1,quote:1,job:1});expect(api.order).toEqual(['analyze','prepare','quote','job']);expect(api.quoteBodies[0].input).toEqual({prompt:GOOD,asset_ids:[]});await expect(api.panel).toHaveCount(0);expect(api.unexpected).toEqual([]);
});

test('changing the original draft invalidates the offered suggestion without authorizing dispatch',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel).toBeVisible();await page.getByLabel('Prompt',{exact:true}).fill('Make another beautiful video.');await expect(api.panel).toHaveCount(0);noDispatch(api);
 await api.create.click();await expect(api.panel).toBeVisible();expect(api.analysisBodies.map(body=>body.prompt)).toEqual([WEAK,'Make another beautiful video.']);noDispatch(api);
});

test('changing explicit selection to Auto invalidates the offered approval',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel).toBeVisible();await page.getByLabel('Model',{exact:true}).selectOption('auto');await expect(api.panel).toHaveCount(0);expect(api.counts.analyze).toBe(1);noDispatch(api);
});

test('duration edits require fresh analysis and selected-source changes invalidate offered guidance',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel).toBeVisible();await page.getByLabel('Duration (seconds)',{exact:true}).fill('7');await expect(api.panel).toBeVisible();noDispatch(api);
 await api.create.click();await expect.poll(()=>api.counts.analyze).toBe(2);await expect(api.panel).toBeVisible();await page.getByLabel('Reference image',{exact:true}).selectOption('asset_guidance_image');await expect(api.panel).toHaveCount(0);
 await page.getByLabel('Master audio',{exact:true}).selectOption('asset_guidance_master');await api.create.click();await expect(api.panel).toBeVisible();
 expect(api.analysisBodies.at(-1)).toEqual({prompt:WEAK,has_reference:true,has_master:true});noDispatch(api);
});

test('invalid duration blocks an offered approval, and repaired duration binds the newly analyzed suggestion',async({page})=>{
 const api=await studio(page);await api.create.click();const seconds=page.getByLabel('Duration (seconds)',{exact:true}),approve=api.panel.getByRole('button',{name:'Approve and create',exact:true});await expect(approve).toBeEnabled();await seconds.fill('');await expect(api.panel).toBeVisible();await expect(approve).toBeDisabled();await expect(api.create).toBeDisabled();expect(api.counts.analyze).toBe(1);noDispatch(api);
 await seconds.fill('7');await expect(approve).toBeEnabled();const approved=await api.panel.getByLabel('Suggested video prompt',{exact:true}).inputValue();await approve.click();await expect.poll(()=>api.counts.job).toBe(1);
 expect(api.analysisBodies.map(body=>body.prompt)).toEqual([WEAK,approved]);expect(api.quoteBodies[0].input).toEqual({prompt:approved,asset_ids:[]});expect(api.quoteBodies[0].parameters.duration_seconds).toBe(7);expect(api.counts).toEqual({analyze:2,prepare:1,quote:1,job:1});expect(api.unexpected).toEqual([]);
});

test('switching workspace invalidates visible analysis and never admits its suggestion',async({page})=>{
 const api=await studio(page);await api.create.click();await expect(api.panel).toBeVisible();await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(B);await expect(api.panel).toHaveCount(0);await expect(page.getByRole('button',{name:'Choose workspace',exact:true})).toContainText('Beta');noDispatch(api);
});

test('an analysis response from an earlier workspace cannot authorize later work',async({page})=>{
 const api=await studio(page,{delayAnalysis:true});await api.create.click();await expect.poll(()=>api.counts.analyze).toBe(1);
 await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(B);await expect(page.getByRole('button',{name:'Choose workspace',exact:true})).toContainText('Beta');api.finishAnalysis();
 await expect(api.create).toBeEnabled();await expect(api.panel).toHaveCount(0);noDispatch(api);
});

test('analysis failure leaves the draft intact and never starts preparation',async({page})=>{
 const api=await studio(page,{prompt:GOOD,analysisFailure:true});await api.create.click();await expect(page.getByRole('alert').filter({hasText:'Synthetic analysis unavailable'})).toBeVisible();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(GOOD);noDispatch(api);
});

test('slider, buttons and typed seconds stay synchronized at both inclusive duration bounds',async({page})=>{
 const api=await studio(page,{prompt:GOOD}),seconds=page.getByLabel('Duration (seconds)',{exact:true}),slider=page.getByRole('slider',{name:'Video duration',exact:true}),minus=page.getByRole('button',{name:'Decrease video duration',exact:true}),plus=page.getByRole('button',{name:'Increase video duration',exact:true});
 await expect(seconds).toHaveValue('5');await expect(slider).toHaveValue('4');await slider.fill('29');await expect(seconds).toHaveValue('30');await expect(slider).toHaveAttribute('aria-valuetext','30 seconds');await expect(plus).toBeDisabled();await minus.click();await expect(seconds).toHaveValue('29');await expect(slider).toHaveValue('28');
 await seconds.fill('1');await expect(slider).toHaveValue('0');await expect(minus).toBeDisabled();await plus.click();await expect(seconds).toHaveValue('2');await slider.focus();await page.keyboard.press('End');await expect(seconds).toHaveValue('30');await page.keyboard.press('Home');await expect(seconds).toHaveValue('1');
 await seconds.fill('12');await expect(slider).toHaveValue('11');noDispatch(api);await api.create.click();await expect.poll(()=>api.counts.job).toBe(1);expect(api.quoteBodies[0].parameters.duration_seconds).toBe(12);expect(api.unexpected).toEqual([]);
});

for(const invalid of['','0','31','1.5','abc'])test('invalid duration '+JSON.stringify(invalid)+' cannot analyze, prepare or quote the previous duration',async({page})=>{
 const api=await studio(page,{prompt:GOOD}),seconds=page.getByLabel('Duration (seconds)',{exact:true});await seconds.fill(invalid);await expect(seconds).toHaveValue(invalid);await expect(seconds).toHaveAttribute('aria-invalid','true');await expect(api.create).toBeDisabled();expect(api.counts.analyze).toBe(0);noDispatch(api);
 await seconds.fill('3');await expect(seconds).not.toHaveAttribute('aria-invalid','true');await expect(api.create).toBeEnabled();await api.create.click();await expect.poll(()=>api.counts.job).toBe(1);expect(api.quoteBodies[0].parameters.duration_seconds).toBe(3);expect(api.unexpected).toEqual([]);
});

test('a lost video admission ACK recovers its original quote/key without repeating analysis or preparation',async({page})=>{
 const api=await studio(page,{prompt:GOOD,lostJobAck:true});await api.create.click();const retry=api.region.getByRole('button',{name:'Retry creation',exact:true});await expect(retry).toBeEnabled();await retry.click();await expect.poll(()=>api.counts.job).toBe(2);
 expect(api.counts).toEqual({analyze:1,prepare:1,quote:1,job:2});expect(api.jobKeys[0]).toBe(api.jobKeys[1]);expect(api.jobBodies).toEqual([{quote_id:'quote_video_guidance'},{quote_id:'quote_video_guidance'}]);expect(api.unexpected).toEqual([]);
});

test('an unexpired accepted ready quote submits its original weak input and key without new prompt analysis',async({page})=>{
 const api=await studio(page,{prompt:WEAK,retainedState:'ready'});await expect(api.create).toBeEnabled();
 const original=await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)??'null'),`tulshe:submission:${U}:${W}`);expect(original).toEqual(api.retained);expect(original.quote.input).toEqual({prompt:WEAK,asset_ids:[]});
 await api.create.click();await expect.poll(()=>api.counts.job).toBe(1);expect(api.counts).toEqual({analyze:0,prepare:0,quote:0,job:1});expect(api.order).toEqual(['job']);expect(api.jobBodies).toEqual([{quote_id:original.quote.id}]);expect(api.jobKeys).toEqual([original.key]);expect(api.analysisBodies).toEqual([]);await expect(api.panel).toHaveCount(0);expect(api.unexpected).toEqual([]);
});

test('an expired accepted ready quote rechecks its weak prompt before replacement or admission',async({page})=>{
 const api=await studio(page,{prompt:WEAK,retainedState:'expired'});await expect(api.create).toBeEnabled();await api.create.click();await expect(api.panel).toBeVisible();
 expect(api.analysisBodies).toEqual([{prompt:WEAK,has_reference:false,has_master:false}]);expect(api.counts).toEqual({analyze:1,prepare:0,quote:0,job:0});expect(api.order).toEqual(['analyze']);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(WEAK);
 expect(await page.evaluate(key=>JSON.parse(sessionStorage.getItem(key)??'null'),`tulshe:submission:${U}:${W}`)).toEqual(api.retained);noDispatch(api);
});
