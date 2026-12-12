/** Actual App with wholly intercepted HTTP. No backend, DB or native calls. */
import {test,expect,type Page} from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
test.skip(process.env.TULSHE_AGENT_ACTIVITY_UI_REGRESSION!=='1','Use tests/agent-activity.config.ts for the owned UI server.');
const WEB='http://127.0.0.1:5199',W='workspace_alpha',P='project_activity_ui',ID='job_activity_ui';
const baseFeed=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
const baseJob=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json',import.meta.url),'utf8'));
const row=(sequence=2,extra={})=>({id:'source-retrieval',sequence,agent:'Research agent',label:'Retrieve sources',status:'running',summary:'Querying the configured source collection.',tool_name:'Wikipedia retrieval',...extra});
const passage='A captured source passage for a synthetic UI test.';
const source={id:'source_one',title:'Captured source',url:'https://example.test/source',passage,digest:createHash('sha256').update(passage).digest('hex')};
async function studio(page:Page,{create=false,oldChoice=false,held=false}={}){
 let loggedIn=false,complete=false,hidden=false,sse=0,gets=0;const unexpected:string[]=[],posts:string[]=[],cursors:string[]=[];
 const native=(id:string,extra={})=>({...baseFeed.capabilities[0],id,name:id,model_id:id,environment_profile:'gpu-staging',route:'native-vllm-text',inputs:['text'],outputs:['text'],...extra});
 const cold=(id:string,profile:string,extra={})=>native(id,{available:false,readiness:'blocked',preparation:{available:true,profile_id:profile,estimated_wait_seconds:600,max_wait_seconds:900},...extra});
 const caps=[baseFeed.capabilities[0],native('text-trained-smollm',{route:'trained-smollm-cpu'}),native('retired-model',{available:false,readiness:'blocked'}),cold('text-qwen35-9b','qwen35-9b-plain-v1'),cold('text-qwen38-27b-64k-bf16','qwen38-27b-64k-bf16-v1',{auto_eligible:false}),
  native('video-kandinsky-native720',{mode:'video',route:'native-kandinsky-video-hd',outputs:['video']}),cold('video-wan22-performer','wan22-performer-v1',{mode:'video',route:'native-conditioned-video',outputs:['video'],auto_eligible:false,conditioning:{target:'wan22-performer',profile_id:'wan22-performer-v1',reference_image:'required',master_audio:'required',performer_consent_required:true,model_conditions_on_audio:true}}),native('video-ltx',{mode:'video',outputs:['video'],available:false,readiness:'blocked'})];
 const feed={...baseFeed,deployment_profile:'two-a100',capabilities:caps,routing:{...baseFeed.routing,auto_routes:baseFeed.routing.auto_routes.map((r:any)=>r.mode_group==='text'?{...r,capability_id:'text-qwen35-9b',available:false}:r)}};
 const snapshot=()=>({...baseJob,id:ID,workspace_id:W,project_id:P,quote_id:'quote_activity_ui',mode:'research_brief',capability_id:'research-live-brief',route:'wikipedia-readonly',state:complete?'completed':held?'validating':'processing',event_cursor:`${ID}:${complete?4:2}`,output_text:'',
  error:hidden?{code:'result_withdrawn',message:'This source is unavailable.'}:held&&!complete?{code:'safety_review_required',message:'Held for review.'}:null,
  agent_activity:hidden||held&&!complete?[]:[row(complete?4:2,complete?{status:'completed',source_ids:[source.id],decision_summary:'Use the captured source passage.'}:{})],
  result:complete&&!hidden?{report:{title:'Synthetic report',summary:'Source-backed fixture',coverage:'bounded',claims:[],sources:[source],unresolved_questions:[]}}:null});
 const session={user:{id:'user_alice',name:'Alice',email:'alice-ui@example.test'},csrf_token:'synthetic-ui-csrf',workspaces:[{id:W,name:'Alpha',plan:'creator',role:'owner'}]};
 await page.addInitScript(({workspace,project,oldChoice})=>{sessionStorage.clear();sessionStorage.setItem(`tulshe:draft:user_alice:${workspace}`,JSON.stringify({group:'text',projectID:project,capabilityID:oldChoice?'text-standard':'auto',difficulty:'standard',prompt:'A synthetic current draft.',parameters:{},attachment_ids:[]}));},{workspace:W,project:P,oldChoice});
 await page.route('**/v1/**',async route=>{
  const req=route.request(),url=new URL(req.url()),method=req.method(),path=url.pathname;
  if(url.origin!==WEB){unexpected.push('foreign request');return route.abort();}
  const reply=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  if(method==='GET'){
   if(path==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(path==='/v1/me')return loggedIn?reply(session):reply({detail:{code:'unauthenticated',message:'Synthetic login required'}},401);
   if(path==='/v1/capabilities')return reply(feed);
   if(path==='/v1/projects')return reply({items:[{id:P,workspace_id:W,name:'Activity UI',created_at:'2026-12-11T00:00:00Z'}],next_cursor:null});
   if(path===`/v1/projects/${P}/assets`||path==='/v1/assets/uploads'||path==='/v1/notifications')return reply({items:[],next_cursor:null});
   if(path==='/v1/jobs')return reply({items:create?[]:[snapshot()],next_cursor:null});
   if(path==='/v1/billing/credits')return reply({available_credits:900,held_credits:0});
   if(path==='/v1/notifications/unread-count')return reply({count:0,unread_count:0});
   if(path===`/v1/jobs/${ID}`){gets++;return reply(snapshot());}
   if(path===`/v1/jobs/${ID}/events`){
    sse++;cursors.push(req.headers()['last-event-id']??'');
    if(sse===1)return reply({error:{code:'replay_gap',message:'Recover the canonical snapshot.'}},410);
    return route.fulfill({status:200,contentType:'text/event-stream',body:`id: ${ID}:3\nevent: activity\ndata: ${JSON.stringify({activity:row(3,{status:'completed',decision_summary:'Selected the captured evidence.'})})}\n\nid: ${ID}:4\nevent: reasoning\ndata: {"reasoning":"PRIVATE_REASONING_MUST_NOT_RENDER"}\n\n`});
   }
  }
  if(method==='POST'&&path==='/v1/auth/dev-session'){loggedIn=true;return reply(session);}
  if(method==='POST')posts.push(path);
  unexpected.push(method+' '+path);return reply({error:{code:'unexpected',message:'No real backend calls are allowed.'}},418);
 });
 await page.goto(WEB+(create?'':`/#/jobs/${ID}`));await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();
 return {posts,unexpected,cursors,gets:()=>gets,sse:()=>sse,finish:()=>{complete=true;},withdraw:()=>{hidden=true;}};
}

test('recorded agent activity survives stream gap, stale polling and reload, and opens actual captured evidence',async({page})=>{
 const api=await studio(page),panel=page.getByRole('region',{name:'Agent activity',exact:true});await expect(panel).toContainText('Research agent');
 await expect.poll(api.sse).toBeGreaterThan(1);await expect(panel).toContainText('Selected the captured evidence.');expect(api.cursors[0]).toBe(`${ID}:2`);
 // The canonical endpoint is deliberately still older than the stream.
 await expect.poll(api.gets).toBeGreaterThan(2);await expect(panel).toContainText('Selected the captured evidence.');await expect(page.getByText('PRIVATE_REASONING_MUST_NOT_RENDER')).toHaveCount(0);
 api.finish();await expect(panel.getByRole('button',{name:'Captured source',exact:true})).toBeVisible();await page.reload();await expect(panel).toContainText('Use the captured source passage.');
 const sourceButton=panel.getByRole('button',{name:'Captured source',exact:true});await sourceButton.focus();await page.keyboard.press('Enter');const dialog=page.getByRole('dialog',{name:'Follow the evidence.'});await expect(dialog).toContainText(passage);await page.keyboard.press('Escape');await expect(sourceButton).toBeFocused();
 expect((await new AxeBuilder({page}).include('.agent-activity').analyze()).violations).toEqual([]);expect(api.posts).toEqual([]);expect(api.unexpected).toEqual([]);
 api.withdraw();await page.goto(WEB+`/#/jobs/${ID}`);await page.reload();await expect(page.getByText('This source is unavailable.')).toBeVisible();await expect(panel).toHaveCount(0);expect(api.posts).toEqual([]);
});

test('native picker shows ready and approved cold specialized models without fixtures or unsupported duplicates',async({page})=>{
 const api=await studio(page,{create:true}),model=page.getByLabel('Model',{exact:true});await expect(model).toHaveValue('auto');
 expect(await model.locator('option').evaluateAll(options=>options.map(o=>(o as HTMLOptionElement).value))).toEqual(['auto','text-qwen35-9b','text-qwen38-27b-64k-bf16']);
 await model.selectOption('text-qwen38-27b-64k-bf16');await expect(page.getByRole('button',{name:'Prepare model',exact:true})).toBeEnabled();
 await page.getByLabel('Creation type',{exact:true}).selectOption('video');expect(await model.locator('option').evaluateAll(options=>options.map(o=>(o as HTMLOptionElement).value))).toEqual(['auto','video-kandinsky-native720','video-wan22-performer']);
 await model.selectOption('video-wan22-performer');await expect(page.getByLabel('Reference image',{exact:true})).toBeVisible();await expect(page.getByLabel('Master audio',{exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'Prepare model',exact:true})).toHaveCount(0);await expect(page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true})).toBeDisabled();expect(api.posts).toEqual([]);expect(api.unexpected).toEqual([]);
});

test('a previous hidden fixture selection is preserved for recovery and cannot silently start fresh native work',async({page})=>{
 const api=await studio(page,{create:true,oldChoice:true});await expect(page.getByLabel('Model',{exact:true})).toHaveValue('text-standard');
 await expect(page.getByText('Choose Auto or an available model to create. Your previous selection is preserved.')).toBeVisible();await expect(page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true})).toBeDisabled();expect(api.posts).toEqual([]);
});
test('required-safety release hydrates the published result after hidden SSE reaches its canonical cursor',async({page})=>{
 const api=await studio(page,{held:true});await expect(page.getByText('Held for review.')).toBeVisible();await expect.poll(api.sse).toBeGreaterThan(1);
 await expect(page.getByRole('region',{name:'Agent activity',exact:true})).toHaveCount(0);api.finish();
 await expect(page.getByRole('region',{name:'Agent activity',exact:true})).toContainText('Use the captured source passage.');await expect(page.getByRole('article',{name:'Research report',exact:true})).toBeVisible();expect(api.posts).toEqual([]);expect(api.unexpected).toEqual([]);
});
