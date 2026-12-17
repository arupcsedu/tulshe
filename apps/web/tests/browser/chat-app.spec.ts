/** Actual App with explicit synthetic chat/API receipts. No real service calls. */
import {expect,test,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import type {ChatSummary,ChatTurn} from '../../src/chat/types';
import {creativeVideoPlanFixture,resignVideoProposal} from '../videoPlanningFixture';
import {videoFormatFixture,formatParameters} from '../videoFormatsFixture';
import type {VideoPlan} from '../../src/videoPlanning';
test.skip(process.env.TULSHE_CHAT_UI_REGRESSION!=='1','Use the owned5196 chat configuration.');
const WEB='http://127.0.0.1:5196',U='user_alice',W='workspace_alpha',B='workspace_beta';
const baseFeed=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
const baseJob=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/job.json',import.meta.url),'utf8'));
const sha=(value:string)=>createHash('sha256').update(value).digest('hex');
const stable=(value:any):any=>Array.isArray(value)?value.map(stable):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,stable(value[key])])):value;
const hash=(value:unknown)=>sha(JSON.stringify(stable(value)));
const id=(n:number)=>'chat_'+n.toString(16).padStart(32,'0');
const first=(prompt:string)=>prompt.trim().match(/^[\s\S]*?(?:[.!?।](?=\s|$)|$)/u)?.[0].trim().slice(0,160)||'New chat';
type FixtureOptions={formats?:boolean;formatReceiptMismatch?:boolean;backgroundVideo?:boolean;ltx?:boolean;referencePortrait?:boolean;referenceWithinBounds?:boolean;copyFailure?:boolean;delayPreview?:boolean;referenceImage?:boolean;copyState?:'ready'|'scanning'|'rejected';delayCopy?:boolean;count?:number;delayOpen?:boolean;longTerm?:boolean;video?:boolean;activity?:boolean;startHash?:string;initiallySignedIn?:boolean;omitProject?:boolean;delayProjects?:boolean;delayCreate?:boolean;blankCount?:number;uncertainJob?:boolean;namedBlank?:boolean;delayJob?:boolean};
async function chatApp(page:Page,{formats=false,formatReceiptMismatch=false,backgroundVideo=false,ltx=false,referencePortrait=false,referenceWithinBounds=false,copyFailure=false,delayPreview=false,referenceImage=false,copyState='ready',delayCopy=false,count=9,delayOpen=false,longTerm=false,video=false,activity=false,startHash='',initiallySignedIn=false,omitProject=false,delayProjects=false,delayCreate=false,blankCount=0,uncertainJob=false,namedBlank=false,delayJob=false}:FixtureOptions={}){
 const now=Date.now();let loggedIn=initiallySignedIn,workspace=W,next=count+blankCount+1,quoteNumber=0,jobNumber=0,releaseOpen=()=>{},releaseProjects=()=>{},releaseCreate=()=>{},releaseJob=()=>{},jobAborted=false;
 const waiting=new Promise<void>(resolve=>{releaseOpen=resolve;}),waitingProjects=new Promise<void>(resolve=>{releaseProjects=resolve;}),waitingCreate=new Promise<void>(resolve=>{releaseCreate=resolve;}),waitingJob=new Promise<void>(resolve=>{releaseJob=resolve;});
 let releaseCopy=()=>{};const waitingCopy=new Promise<void>(resolve=>{releaseCopy=resolve;});
 let releasePreview=()=>{};const waitingPreview=new Promise<void>(resolve=>{releasePreview=resolve;});const previews={links:0,images:0};
 const originalReference={id:'asset_original_reference',workspace_id:W,project_id:'project_chat_1',filename:referencePortrait?'portrait.png':'original.jpg',mime_type:referencePortrait?'image/png':'image/jpeg',size_bytes:8421930,sha256:'d'.repeat(64),state:'ready',technical:referencePortrait?{width:1536,height:2048}:referenceWithinBounds?{width:1200,height:800}:{width:4032,height:3024},expires_at:new Date(now+3600000).toISOString(),manifest:null,reference_copy_eligible:true};
 const copiedReference={...originalReference,id:'asset_compatible_reference',filename:'compatible.png',mime_type:'image/png',size_bytes:1024,sha256:'e'.repeat(64),technical:referencePortrait?{width:1536,height:2048}:referenceWithinBounds?{width:1200,height:800}:{width:2048,height:1536},state:copyState,rejection_reason:copyState==='rejected'?'Synthetic safety rejection':null,reference_copy_eligible:false,reference_copy:{purpose:'video-reference-copy-v1',policy_version:'video-reference-copy-v1',original_sources_unchanged:true,no_crop:true,source_assets:[{asset_id:originalReference.id,workspace_id:W,project_id:originalReference.project_id,sha256:originalReference.sha256,mime_type:originalReference.mime_type,size_bytes:originalReference.size_bytes}]}};let copyCreated=false,copyFailed=false;const copyKeys:string[]=[];const background={jobID:'',reads:0};
 const counts={create:0,open:0,get:0,rename:0,turn:0,quote:0,job:0,plan:0,approval:0,copy:0,prepare:0};const unexpected:string[]=[],opened:string[]=[],quoteBodies:any[]=[],created:string[]=[],turnRecords:{key:string;value:string}[]=[];let plan:VideoPlan|null=null;
 const chats:ChatSummary[]=Array.from({length:count},(_,index)=>({id:id(index+1),workspace_id:W,user_id:U,project_id:'project_chat_'+(index+1),title:`Private Alpha conversation ${index+1}.`,title_source:'automatic',created_at:new Date(now-40*86400000).toISOString(),updated_at:new Date(now-index*86400000).toISOString(),last_used_at:new Date(now-index*86400000).toISOString(),memory_tier:longTerm&&index===0?'long_term':index>7?'intermediate':'short_term',turn_count:1,revision:0}));
 for(let index=0;index<blankCount;index++)chats.push({id:id(count+index+1),workspace_id:W,user_id:U,project_id:'project_chat_'+(count+index+1),title:namedBlank&&index===0?'My named empty chat':'New chat',title_source:namedBlank&&index===0?'custom':'automatic',created_at:new Date(now+index+1).toISOString(),updated_at:new Date(now+index+1).toISOString(),last_used_at:new Date(now+index+1).toISOString(),memory_tier:'short_term',turn_count:0,revision:0});
 const turns=new Map<string,ChatTurn[]>(),jobs=new Map<string,any>(),quotes=new Map<string,any>(),keys=new Map<string,string>();
 const cap={...baseFeed.capabilities[0],id:video?(ltx?'video-ltx25':'video-wan22'):'text-qwen35-9b',name:video?'Synthetic chat video model':'Synthetic chat text model',model_id:'synthetic-chat-model',release_id:'synthetic-chat-release',mode:video?'video':'text',route:video?'native-story-video':'native-ui-test',environment_profile:'gpu-staging',available:true,readiness:'dev_ready',inputs:video?['text','reference_image','master_audio']:['text'],outputs:[video?'video':'text'],price_credits:video?225:20,auto_eligible:true,qualified:false,
  ...(video?{checkpoint_digest:'a'.repeat(64),runtime_image_digest:'sha256:'+'b'.repeat(64),adapter_digest:'c'.repeat(64),conditioning:{target:ltx?'ltx25-story':'wan22-ti2v',reference_image:'optional',master_audio:'optional',model_conditions_on_audio:ltx,performer_consent_required:false}}:{}),
  parameters:video?{duration_seconds:{type:'integer',minimum:1,maximum:30,default:1,title:'Video duration (seconds)'}}:{max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:512,title:'Maximum output tokens'}},limits:video?{...(ltx?{width:768,height:512}:{}),max_input_characters:2000,max_duration_seconds:30,min_duration_seconds:1,master_clip_duration_parameter:'duration_seconds',master_max_duration_seconds:120,master_max_offset_ms:120000}:{max_input_tokens:8000,max_output_tokens:2000}};
 if(formats&&video){Object.assign(cap.parameters,formatParameters);Object.assign(cap.limits,{width:854,height:480,output_formats:videoFormatFixture});}
 const feed={...baseFeed,chat:{enabled:true,version:'chat-v1'},deployment_profile:'two-a100',capabilities:[cap],routing:{version:'synthetic-chat-ui-v1',difficulty_levels:baseFeed.routing.difficulty_levels,auto_routes:[{mode_group:video?'video':'text',task_type:video?'video':'text',difficulty:'standard',capability_id:cap.id,available:true,reason:'Owned synthetic chat route',limitation:null}]}};
 const session={user:{id:U,name:'Alice',email:'chat-fixture@example.test'},csrf_token:'synthetic-chat-csrf',workspaces:[{id:W,name:'Alpha',plan:'creator',role:'owner'},{id:B,name:'Beta',plan:'creator',role:'owner'}]};
 const makeJob=(chat:ChatSummary,turn:ChatTurn,quoteID:string,answer:string)=>({...baseJob,id:'job_chat_'+(++jobNumber),quote_id:quoteID,workspace_id:chat.workspace_id,project_id:chat.project_id,chat_id:chat.id,chat_turn_id:turn.id,capability_id:cap.id,model_id:cap.model_id,release_id:cap.release_id,route:cap.route,mode:cap.mode,state:'completed',output_text:answer,result:{text:answer,assets:[],provenance:{environment_profile:'cpu-dev',synthetic:true}},agent_activity:activity?[{id:'synthetic-text-generation',sequence:1,agent:'Synthetic text generator',label:'Generate a synthetic response',status:'completed',summary:'Synthetic activity details are available on request.'}]:[],created_at:new Date().toISOString(),updated_at:new Date().toISOString(),event_cursor:''});
 for(const chat of chats){if(chat.turn_count===0){turns.set(chat.id,[]);continue;}const turn:ChatTurn={id:'turn_seed_'+chat.id,ordinal:1,prompt:chat.title+' Private second sentence.',mode:'text',capability_id:cap.id,job_id:null,created_at:chat.created_at,content_state:'available'};const job=makeJob(chat,turn,'quote_seed_'+chat.id,'Synthetic historical answer '+chat.id);if(backgroundVideo&&!background.jobID){background.jobID=job.id;turn.mode='video';Object.assign(job,{mode:'video',capability_id:'video-ltx25',route:'native-story-video',state:'processing',output_text:'',result:null,progress:null});}turn.job_id=job.id;turns.set(chat.id,[turn]);jobs.set(job.id,job);}
 const own=(chatID:string)=>chats.find(chat=>chat.id===chatID&&chat.workspace_id===workspace);
 const detail=(chat:ChatSummary)=>({chat,turns:turns.get(chat.id)??[]});
 const ordered=()=>chats.filter(chat=>chat.workspace_id===workspace).slice().sort((a,b)=>Date.parse(b.last_used_at)-Date.parse(a.last_used_at)||b.id.localeCompare(a.id));
 // Each test has a fresh browser context. Preserve session storage across reload
 // so recovery/idempotency regressions exercise the actual browser lifecycle.
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),method=req.method(),path=url.pathname;
  if(!['http:','https:'].includes(url.protocol))return route.continue();
  if(url.origin!==WEB){unexpected.push(method+' foreign origin');return route.abort('blockedbyclient');}
  if(path==='/__fixture/reference.png'){previews.images++;return route.fulfill({status:200,contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGOQs4kCAAEwALVkUZVDAAAAAElFTkSuQmCC','base64')});}
  if(!path.startsWith('/v1/'))return route.continue();
  if(req.headers()['x-workspace-id'])workspace=req.headers()['x-workspace-id'];
  const reply=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  const missing=()=>reply({detail:{code:'chat_not_found',message:'This conversation is unavailable.'}},404);
  if(method==='GET'){
   if(path==='/v1/auth/config')return reply({fixture_login_enabled:true});
   if(path==='/v1/me')return loggedIn?reply(session):reply({detail:{code:'unauthenticated',message:'Synthetic login required'}},401);
   if(path==='/v1/capabilities')return reply(feed);
   if(path==='/v1/projects'){if(delayProjects)await waitingProjects;return reply({items:chats.filter(chat=>chat.workspace_id===workspace&&(!omitProject||chat.id!==id(1))).map(chat=>({id:chat.project_id,workspace_id:workspace,name:chat.title,is_archived:false,created_at:chat.created_at})),next_cursor:null});}
   if(/^\/v1\/projects\/[^/]+\/assets$/.test(path)||['/v1/assets/uploads','/v1/notifications'].includes(path))return reply({items:referenceImage&&workspace===W&&path===`/v1/projects/${originalReference.project_id}/assets`?[originalReference,...(copyCreated?[copiedReference]:[])]:[],next_cursor:null});
   if(referenceImage&&path==='/v1/assets/'+originalReference.id+'/download'){previews.links++;if(delayPreview)await waitingPreview;return reply({url:WEB+'/__fixture/reference.png',expires_at:new Date(Date.now()+600000).toISOString()});}
   if(referenceImage&&copyCreated&&path==='/v1/assets/'+copiedReference.id+'/download'){previews.links++;if(delayPreview)await waitingPreview;return reply({url:WEB+'/__fixture/reference.png',expires_at:new Date(Date.now()+600000).toISOString()});}
   if(referenceImage&&path==='/v1/assets/'+originalReference.id)return reply(originalReference);
   if(referenceImage&&copyCreated&&path==='/v1/assets/'+copiedReference.id)return reply(copiedReference);
   if(path==='/v1/notifications/unread-count')return reply({count:0,unread_count:0});
   if(path==='/v1/billing/credits')return reply({workspace_id:workspace,available_credits:50000,held_credits:0});
   if(path==='/v1/jobs')return reply({items:[...jobs.values()].filter(job=>job.workspace_id===workspace),next_cursor:null});
   if(backgroundVideo&&path===`/v1/jobs/${background.jobID}/events`)return route.fulfill({status:200,contentType:'text/event-stream',body:': synthetic idle stream\n\n'});
   if(path.startsWith('/v1/jobs/')){if(backgroundVideo&&path===`/v1/jobs/${background.jobID}`)background.reads++;if(delayJob&&path==='/v1/jobs/job_chat_1')await waitingJob;const job=jobs.get(path.slice('/v1/jobs/'.length));if(job&&job.workspace_id===workspace)return reply(job);return missing();}
   if(path==='/v1/chats'){const limit=Number(url.searchParams.get('limit')??30),offset=Number(url.searchParams.get('cursor')?.replace('offset_','')??0),items=ordered();return reply({items:items.slice(offset,offset+limit),next_cursor:offset+limit<items.length?'offset_'+(offset+limit):null,policy:{short_term_idle_days:7,long_term_idle_days:15}});}
   if(plan&&path==='/v1/video-plans/'+plan.id)return reply(plan);
   if(path.startsWith('/v1/chats/')){counts.get++;const chat=own(path.slice('/v1/chats/'.length));return chat?reply(detail(chat)):missing();}
  }
  if(method==='POST'&&path==='/v1/auth/dev-session'){loggedIn=true;return reply(session);}
  if(referenceImage&&method==='POST'&&path===`/v1/assets/${originalReference.id}/reference-copy`){counts.copy++;copyKeys.push(req.headers()['idempotency-key']);expect(req.headers()['idempotency-key']).toBeTruthy();expect(req.headers()['x-csrf-token']).toBe(session.csrf_token);expect(req.postDataJSON()).toEqual({});if(delayCopy)await waitingCopy;if(copyFailure&&!copyFailed){copyFailed=true;return route.abort('failed');}copyCreated=true;return reply(copiedReference);}
  if(method==='POST'&&path==='/v1/model-preparations'){counts.prepare++;unexpected.push('unexpected model preparation');return reply({detail:{code:'unexpected_fixture_request',message:'No live preparation'}},418);}
  if(video&&method==='POST'&&path==='/v1/video-plans'){
   counts.plan++;const body=req.postDataJSON(),chat=own(body.chat_id);expect(chat).toBeTruthy();expect(turns.get(chat!.id)?.find(turn=>turn.id===body.chat_turn_id)?.prompt).toBe(body.prompt);
   const value=creativeVideoPlanFixture();value.workspace_id=workspace;value.project_id=chat!.project_id;value.capability_id=cap.id;value.duration_seconds=body.parameters.duration_seconds;if(formats)value.output_format={...videoFormatFixture.find(format=>format.resolution===body.parameters.resolution&&format.aspect_ratio===body.parameters.aspect_ratio)!};if(formatReceiptMismatch&&value.output_format)value.output_format={...videoFormatFixture[0]};value.original_prompt=value.proposal!.original_prompt=body.prompt;value.created_at=new Date().toISOString();value.expires_at=new Date(Date.now()+1800000).toISOString();value.proposal!.context.user_constraints=[body.prompt];value.proposal!.creative_choices=[];value.proposal!.scenes=Array.from({length:Math.ceil(value.duration_seconds/5)},(_,index)=>({index,duration_seconds:Math.min(5,value.duration_seconds-index*5),description:body.prompt,fact_ids:[],creative_choice_ids:[]}));value.proposal!.compiled_prompt=value.proposal!.scenes.map(scene=>'Scene '+(scene.index+1)+': '+scene.description).join(' ');plan=resignVideoProposal(value);return reply(plan,202);
  }
  if(video&&plan&&method==='POST'&&path==='/v1/video-plans/'+plan.id+'/approve'){
   counts.approval++;const body=req.postDataJSON();expect(body.prompt).toBe(plan.proposal!.compiled_prompt);expect(body.draft_sha256).toBe(plan.draft_sha256);plan={...plan,state:'approved',approved_prompt:body.prompt,approval_id:'vapproval_'+'7'.repeat(32),approved_at:new Date().toISOString()};return reply(plan);
  }
  if(video&&plan&&method==='POST'&&path==='/v1/video-plans/'+plan.id+'/cancel')return reply({...plan,state:'cancelled'});
  if(method==='POST'&&path==='/v1/chats'){
   counts.create++;if(delayCreate)await waitingCreate;const key=req.headers()['idempotency-key'];expect(key).toBeTruthy();const previous=keys.get('create:'+key);if(previous){const saved=own(previous);return saved?reply(saved):missing();}
   const n=next++,chat:ChatSummary={id:id(n),workspace_id:workspace,user_id:U,project_id:'project_chat_'+n,title:'New chat',title_source:'automatic',created_at:new Date().toISOString(),updated_at:new Date().toISOString(),last_used_at:new Date().toISOString(),memory_tier:'short_term',turn_count:0,revision:0};chats.push(chat);turns.set(chat.id,[]);keys.set('create:'+key,chat.id);created.push(chat.id);return reply(chat,201);
  }
  const match=path.match(/^\/v1\/chats\/([^/]+)(?:\/(open|turns))?$/);
  if(match){const chat=own(match[1]);if(!chat)return missing();
   if(method==='POST'&&match[2]==='open'){counts.open++;opened.push(chat.id);if(delayOpen&&chat.id===id(1))await waiting;chat.last_used_at=new Date().toISOString();chat.memory_tier='short_term';return reply(detail(chat));}
   if(method==='PATCH'&&!match[2]){counts.rename++;chat.title=req.postDataJSON().title;chat.title_source='custom';chat.updated_at=new Date().toISOString();chat.revision++;return reply(chat);}
   if(method==='DELETE'&&!match[2]){chats.splice(chats.indexOf(chat),1);return reply({deleted:true,id:chat.id});}
   if(method==='POST'&&match[2]==='turns'){
    counts.turn++;const records=await page.evaluate(chatID=>Object.entries(sessionStorage).filter(([key])=>key.startsWith('tulshe:chat-turn:')&&key.includes(chatID)).map(([key,value])=>({key,value})),chat.id);turnRecords.push(...records);const body=req.postDataJSON(),key=req.headers()['idempotency-key'];expect(key).toBeTruthy();const existing=keys.get('turn:'+chat.id+':'+key);if(existing)return reply({chat,turn:(turns.get(chat.id)??[]).find(turn=>turn.id===existing)});
    const list=turns.get(chat.id)??[],turn:ChatTurn={id:'turn_chat_'+chat.id+'_'+(list.length+1),ordinal:list.length+1,prompt:body.prompt,mode:body.mode,capability_id:body.capability_id??null,job_id:null,created_at:new Date().toISOString(),content_state:'available'};list.push(turn);turns.set(chat.id,list);chat.turn_count=list.length;chat.last_used_at=new Date().toISOString();chat.memory_tier='short_term';chat.revision++;if(chat.title_source==='automatic'&&list.length===1)chat.title=first(body.prompt);keys.set('turn:'+chat.id+':'+key,turn.id);return reply({chat,turn},201);
   }
  }
  if(method==='POST'&&path==='/v1/quotes'){
   counts.quote++;const body=req.postDataJSON();quoteBodies.push(body);const chat=own(body.chat_id);expect(chat).toBeTruthy();expect(body.project_id).toBe(chat!.project_id);const turn=turns.get(chat!.id)?.find(turn=>turn.id===body.chat_turn_id);expect(turn).toBeTruthy();if(video){expect(plan?.state).toBe('approved');expect(body.input.prompt).toBe(plan!.approved_prompt);expect(turn!.prompt).toBe(plan!.original_prompt);expect(body.video_plan_id).toBe(plan!.id);}else expect(body.input.prompt).toBe(turn!.prompt);
   const prior=(turns.get(chat!.id)??[]).filter(value=>value.ordinal<turn!.ordinal),compiled=video?body.input.prompt:prior.length?'Prior conversation: '+prior.map(value=>value.prompt+' '+jobs.get(value.job_id!)?.output_text).join('\n')+'\nCurrent request: '+turn!.prompt:turn!.prompt;
   const quote={schema_version:'1.0.0',id:'quote_chat_'+(++quoteNumber),workspace_id:workspace,project_id:chat!.project_id,capability_id:cap.id,model_id:cap.model_id,release_id:cap.release_id,route:cap.route,mode:cap.mode,input:{...body.input,prompt:compiled},parameters:body.parameters,limits:cap.limits,retention_days:30,max_credits:cap.price_credits,price_version:baseFeed.price_version,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,expires_at:new Date(Date.now()+600000).toISOString(),routing:{...feed.routing.auto_routes[0],selection:body.selection??'auto',version:feed.routing.version},chat:{chat_id:chat!.id,turn_id:turn!.id,prompt_sha256:sha(turn!.prompt),request_sha256:hash(body)}};quotes.set(quote.id,quote);return reply(quote);
  }
  if(method==='POST'&&path==='/v1/jobs'){
   counts.job++;const quote=quotes.get(req.postDataJSON().quote_id);expect(quote).toBeTruthy();const prior=[...jobs.values()].find(job=>job.quote_id===quote.id);if(prior)return reply(prior,202);const chat=own(quote.chat.chat_id)!;const turn=turns.get(chat.id)!.find(turn=>turn.id===quote.chat.turn_id)!;const job=makeJob(chat,turn,quote.id,'Synthetic response '+turn.ordinal+' for '+turn.prompt);turn.job_id=job.id;jobs.set(job.id,job);if(uncertainJob&&!jobAborted){jobAborted=true;return route.abort('connectionfailed');}return reply(job,202);
  }
  unexpected.push(method+' '+path);return reply({detail:{code:'unexpected_fixture_request',message:'No real API calls are allowed.'}},418);
 });
 await page.goto(WEB+startHash);if(!initiallySignedIn){await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();}
 if(!delayProjects){await expect(page.getByRole('button',{name:'History',exact:true})).toBeVisible();await expect(page.getByLabel('Prompt',{exact:true})).toBeEnabled();if(!video&&!backgroundVideo)await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();expect(created).toHaveLength(0);}
 return {counts,previews,copyKeys,finishScan:()=>{copiedReference.state='ready';},finishPreview:releasePreview,background,finishBackgroundVideo:()=>{const job=jobs.get(background.jobID);if(job)jobs.set(job.id,{...job,state:'completed',error:null,output_text:'Synthetic completed background video',result:{text:'Synthetic completed background video',assets:[],provenance:{environment_profile:'cpu-dev',synthetic:true}},updated_at:new Date().toISOString()});},unexpected,opened,quoteBodies,created,chats,turns,turnRecords,jobs,originalReference,copiedReference,finishCopy:releaseCopy,finishOpen:releaseOpen,finishProjects:releaseProjects,finishCreate:releaseCreate,finishJob:releaseJob};
}

test('actual App creates separate chats and preserves two user turns and canonical responses',async({page})=>{
 const f=await chatApp(page,{count:0});const main=page.getByRole('main');
 await page.getByLabel('Prompt',{exact:true}).fill('Explain the blue sky. Add an example.');await main.getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(1);const original=f.created[0];
 await expect(page.getByRole('article',{name:'Your message 1',exact:true})).toContainText('Explain the blue sky. Add an example.');await expect(page.getByRole('article',{name:'Assistant response 1',exact:true})).toContainText('Synthetic response 1');
 await page.getByLabel('Prompt',{exact:true}).fill('How does that change at sunset?');await main.getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(2);
 await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText('How does that change at sunset?');await expect(page.getByRole('article',{name:'Assistant response 2',exact:true})).toContainText('Synthetic response 2');
 await page.evaluate(()=>window.scrollTo(0,0));const composer=page.locator('.chat-workspace .simple-studio');await expect(composer).toHaveCSS('position','relative');
 await expect.poll(async()=>{const [reply,box]=await Promise.all([page.getByRole('article',{name:'Assistant response 2',exact:true}).boundingBox(),composer.boundingBox()]);if(!reply||!box)throw new Error('Reply and composer must have layout boxes');return reply.y+reply.height-box.y;}).toBeLessThanOrEqual(1);
 await page.screenshot({path:test.info().outputPath('two-turns-normal-flow.png'),fullPage:true});
 expect(f.quoteBodies.map(body=>body.chat_id)).toEqual([original,original]);expect(new Set(f.quoteBodies.map(body=>body.chat_turn_id)).size).toBe(2);await expect(page).toHaveURL(new RegExp('#/create/'+original+'$'));
 await page.getByRole('navigation').locator('button[aria-label="New chat"]').click();expect(f.created).toHaveLength(1);await expect(main).not.toContainText('Synthetic response 1');await page.getByLabel('Prompt',{exact:true}).fill('A separate topic for a separate conversation.');await main.getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.created.length).toBe(2);expect(f.created[1]).not.toBe(original);await expect(page.getByRole('complementary',{name:'Primary navigation'}).getByRole('button',{name:'Jobs',exact:true})).toHaveCount(0);expect(f.unexpected).toEqual([]);
});
test('actual App keeps completed agent activity collapsed after the response until requested',async({page})=>{
 const f=await chatApp(page,{count:0,activity:true});await page.getByLabel('Prompt',{exact:true}).fill('Explain the blue sky.');await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(1);
 const assistant=page.getByRole('article',{name:'Assistant response 1',exact:true});await expect(assistant).toContainText('Synthetic response 1');
 const summary=assistant.locator('summary').filter({hasText:/^Agent activity$/}),details=summary.locator('..');await expect(summary).toBeVisible();await expect(details).not.toHaveAttribute('open','');await expect(assistant.getByText('Synthetic activity details are available on request.',{exact:true})).toBeHidden();
 const [responseBox,summaryBox]=await Promise.all([assistant.locator('.chat-assistant-text').boundingBox(),summary.boundingBox()]);if(!responseBox||!summaryBox)throw new Error('Response and activity disclosure must have layout boxes');expect(responseBox.y+responseBox.height).toBeLessThanOrEqual(summaryBox.y+1);
 await summary.click();await expect(details).toHaveAttribute('open','');await expect(assistant.getByRole('region',{name:'Agent activity',exact:true})).toBeVisible();await expect(assistant.getByText('Synthetic activity details are available on request.',{exact:true})).toBeVisible();await summary.click();await expect(assistant.getByText('Synthetic activity details are available on request.',{exact:true})).toBeHidden();expect(f.counts.job).toBe(1);expect(f.unexpected).toEqual([]);
});
test('actual App sends with Enter and preserves Shift+Enter as a newline',async({page})=>{
 const f=await chatApp(page,{count:0}),prompt=page.getByLabel('Prompt',{exact:true});
 await prompt.fill('Explain a rainbow.');await prompt.press('Shift+Enter');await prompt.press('A');
 await expect(prompt).toHaveValue('Explain a rainbow.\nA');expect(f.counts.turn).toBe(0);expect(f.counts.job).toBe(0);
 await prompt.press('Enter');await expect.poll(()=>f.counts.job).toBe(1);
 await expect(page.getByRole('article',{name:'Your message 1',exact:true})).toContainText('Explain a rainbow.');
 expect(f.quoteBodies[0].input.prompt).toBe('Explain a rainbow.\nA');expect(f.counts.turn).toBe(1);expect(f.unexpected).toEqual([]);
});
test('actual App History lists all chat IDs, shows seven recent titles and renames without an LRU open',async({page})=>{
 const f=await chatApp(page);const recent=page.getByRole('list',{name:'Recent chats'});await expect(recent.getByRole('button')).toHaveCount(7);
 await page.getByRole('button',{name:'History',exact:true}).click();const all=page.getByRole('list',{name:'All chats'});await expect(all.getByRole('listitem')).toHaveCount(9);await expect(all).toContainText(id(9));
 const row=all.getByRole('listitem').filter({hasText:id(9)});const oldUsed=f.chats.find(chat=>chat.id===id(9))!.last_used_at;const opens=f.counts.open;
 await row.getByRole('button',{name:'Rename Private Alpha conversation 9.',exact:true}).click();await row.getByLabel('Chat title',{exact:true}).fill('Renamed history title');await row.getByRole('button',{name:'Save title',exact:true}).click();await expect(row).toContainText('Renamed history title');expect(f.chats.find(chat=>chat.id===id(9))!.last_used_at).toBe(oldUsed);expect(f.counts.open).toBe(opens);
 await row.getByRole('button',{name:/^Renamed history title/}).click();await expect(page.getByRole('heading',{name:'Renamed history title',exact:true})).toBeVisible();await expect(recent.getByRole('button',{name:'Renamed history title',exact:true})).toBeVisible();expect(f.opened).toContain(id(9));expect(f.unexpected).toEqual([]);
});
test('actual App rehydrates an archived chat only on explicit open',async({page})=>{
 const f=await chatApp(page,{longTerm:true});await expect(page.getByRole('list',{name:'Recent chats'})).toBeVisible();expect(f.counts.open).toBe(0);
 await page.getByRole('list',{name:'Recent chats'}).getByRole('button',{name:'Private Alpha conversation 1.',exact:true}).click();await expect(page.getByRole('article',{name:'Your message 1',exact:true})).toContainText('Private Alpha conversation 1.');await expect.poll(()=>f.counts.open).toBe(1);expect(f.chats[0].memory_tier).toBe('short_term');expect(f.unexpected).toEqual([]);
});
test('actual App paginates all chat IDs beyond the seven-item sidebar',async({page})=>{
 const f=await chatApp(page,{count:31});await page.getByRole('button',{name:'History',exact:true}).click();const all=page.getByRole('list',{name:'All chats'});await expect(all.getByRole('listitem')).toHaveCount(30);await page.getByRole('button',{name:'Load more chats',exact:true}).click();await expect(all.getByRole('listitem')).toHaveCount(31);await expect(all).toContainText(id(31));await expect(page.getByRole('list',{name:'Recent chats'}).getByRole('button')).toHaveCount(7);expect(f.unexpected).toEqual([]);
});
test('actual App ignores a delayed Alpha chat after workspace changes',async({page})=>{
 const f=await chatApp(page,{delayOpen:true});await page.getByRole('list',{name:'Recent chats'}).getByRole('button',{name:'Private Alpha conversation 1.',exact:true}).click();await expect.poll(()=>f.counts.open).toBe(1);
 await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(B);f.finishOpen();
 await expect(page.getByRole('button',{name:'Choose workspace',exact:true})).toContainText('Beta');await expect(page.getByRole('main')).not.toContainText('Private Alpha');await expect(page.getByRole('list',{name:'Recent chats'})).toHaveCount(0);expect(f.unexpected).toEqual([]);
});
test('actual App preserves one original chat turn through a transformed video proposal and approval',async({page})=>{
 const f=await chatApp(page,{count:0,video:true}),main=page.getByRole('main'),prompt='A blue cube slowly rotates on a plain studio floor.';
 expect(f.created).toHaveLength(0);await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();await page.getByLabel('Prompt',{exact:true}).fill(prompt);await main.getByRole('button',{name:'Send',exact:true}).click();
 const proposal=page.getByRole('region',{name:'Video scene proposal',exact:true});await expect(proposal).toBeVisible();expect(f.counts.turn).toBe(1);expect(f.counts.quote).toBe(0);expect(f.counts.job).toBe(0);
 await proposal.getByRole('button',{name:'Approve and create',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(1);expect(f.counts).toMatchObject({turn:1,plan:1,approval:1,quote:1,job:1});
 await expect(page.getByRole('article',{name:'Your message 1',exact:true})).toContainText(prompt);expect(f.quoteBodies[0].input.prompt).toBe('Scene 1: '+prompt);expect(f.quoteBodies[0].chat_turn_id).toBe(f.turns.get(f.created[0])![0].id);expect(f.unexpected).toEqual([]);
 await expect(main.getByRole('region',{name:'Video generation progress',exact:true}).getByRole('progressbar')).toHaveAttribute('aria-valuenow','100');
});
test('actual App keeps History accessible and chat IDs within a narrow viewport',async({page})=>{
 await page.setViewportSize({width:375,height:812});const f=await chatApp(page,{count:3});await page.getByRole('button',{name:'History',exact:true}).click();await expect(page.getByRole('heading',{name:'History',exact:true})).toBeVisible();await expect(page.getByRole('list',{name:'All chats'}).getByRole('listitem')).toHaveCount(3);
 expect(await page.getByRole('main').evaluate(element=>element.scrollWidth<=element.clientWidth+2)).toBe(true);expect(f.unexpected).toEqual([]);
 await page.screenshot({path:test.info().outputPath('history-mobile.png'),fullPage:true});
});
test('actual App continues an existing History chat without creating a new chat',async({page})=>{
 const f=await chatApp(page,{count:1});
 await page.getByRole('button',{name:'History',exact:true}).click();
 await page.getByRole('list',{name:'All chats'}).getByRole('button',{name:/^Private Alpha conversation 1\./}).click();
 await expect(page.getByRole('heading',{name:'Private Alpha conversation 1.',exact:true})).toBeVisible();
 await expect(page.getByLabel('Prompt',{exact:true})).toBeEnabled();
 await page.getByLabel('Prompt',{exact:true}).fill('Continue the earlier answer with an example.');
 await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect.poll(()=>f.counts.job).toBe(1);
 expect(f.quoteBodies[0].chat_id).toBe(id(1));
 await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText('Continue the earlier answer');
 expect(f.created).toHaveLength(0);
});

test('actual App creates no blank history on login, reload, repeated New chat or History navigation',async({page})=>{
 const f=await chatApp(page,{count:0});
 const newChat=page.getByRole('navigation').locator('button[aria-label="New chat"]');
 await newChat.click();await newChat.click();await newChat.click();
 await page.getByRole('button',{name:'History',exact:true}).click();
 await expect(page.getByRole('heading',{name:'History',exact:true})).toBeVisible();
 await newChat.click();await page.reload();
 await expect(page.getByLabel('Prompt',{exact:true})).toBeEnabled();await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 expect(f.counts).toMatchObject({create:0,turn:0,quote:0,job:0});expect(f.chats).toHaveLength(0);expect(f.unexpected).toEqual([]);
});
test('actual App hides old automatic blank chats while preserving meaningful History',async({page})=>{
 const f=await chatApp(page,{count:3,blankCount:2});
 const recent=page.getByRole('list',{name:'Recent chats'});await expect(recent).not.toContainText('New chat');
 await page.getByRole('button',{name:'History',exact:true}).click();const all=page.getByRole('list',{name:'All chats'});
 await expect(all.getByRole('listitem')).toHaveCount(3);await expect(all).not.toContainText('New chat');
 expect(f.chats.filter(chat=>chat.turn_count===0)).toHaveLength(2);expect(f.counts.create).toBe(0);expect(f.unexpected).toEqual([]);
});
test('actual App repeats the same prompt as a new turn after History open and reload',async({page})=>{
 const f=await chatApp(page,{count:0});const prompt=page.getByLabel('Prompt',{exact:true}),send=page.getByRole('main').getByRole('button',{name:'Send',exact:true});
 await prompt.fill('Hello.');await send.click();await expect.poll(()=>f.counts.job).toBe(1);const chatID=f.created[0];
 await page.getByRole('button',{name:'History',exact:true}).click();await page.getByRole('list',{name:'All chats'}).getByRole('button',{name:/^Hello\./}).click();
 await expect(page.getByRole('article',{name:'Your message 1',exact:true})).toContainText('Hello.');
 await prompt.fill('Hello.');await send.click();await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText('Hello.');await expect.poll(()=>f.counts.job).toBe(2);
 await page.reload();await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText('Hello.');
 await prompt.fill('Hello.');await send.click();await expect(page.getByRole('article',{name:'Your message 3',exact:true})).toContainText('Hello.');await expect.poll(()=>f.counts.job).toBe(3);
 expect(f.created).toEqual([chatID]);expect(f.quoteBodies.map(body=>body.chat_id)).toEqual([chatID,chatID,chatID]);expect(new Set(f.quoteBodies.map(body=>body.chat_turn_id)).size).toBe(3);expect(f.unexpected).toEqual([]);
});
test('actual App resumes a signed-in direct chat link whose project is outside the project page',async({page})=>{
 const f=await chatApp(page,{count:2,startHash:'#/create/'+id(1),initiallySignedIn:true,omitProject:true});
 await expect(page.getByRole('heading',{name:'Private Alpha conversation 1.',exact:true})).toBeVisible();
 await page.getByLabel('Prompt',{exact:true}).fill('Continue this conversation with a concrete next step.');await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText('Continue this conversation');await expect.poll(()=>f.counts.job).toBe(1);
 expect(f.created).toHaveLength(0);expect(f.quoteBodies[0]).toMatchObject({chat_id:id(1),project_id:'project_chat_1'});expect(f.unexpected).toEqual([]);
});
test('actual App keeps the direct chat project when the initial project list is delayed',async({page})=>{
 const f=await chatApp(page,{count:2,startHash:'#/create/'+id(1),initiallySignedIn:true,omitProject:true,delayProjects:true});
 f.finishProjects();await expect(page.getByRole('heading',{name:'Private Alpha conversation 1.',exact:true})).toBeVisible();await expect(page.getByLabel('Prompt',{exact:true})).toBeEnabled();
 await page.getByLabel('Prompt',{exact:true}).fill('Give another example.');await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(1);
 expect(f.quoteBodies[0]).toMatchObject({chat_id:id(1),project_id:'project_chat_1'});expect(f.created).toHaveLength(0);expect(f.unexpected).toEqual([]);
});
test('actual App starts only one chat when the first Send is slow and New chat is clicked twice',async({page})=>{
 const f=await chatApp(page,{count:0,delayCreate:true}),newChat=page.getByRole('navigation').locator('button[aria-label="New chat"]');
 await newChat.click();await newChat.click();await page.getByLabel('Prompt',{exact:true}).fill('One first message.');await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect.poll(()=>f.counts.create).toBe(1);await page.keyboard.press('Enter');f.finishCreate();await expect.poll(()=>f.counts.job).toBe(1);
 expect(f.counts).toMatchObject({create:1,turn:1,quote:1,job:1});expect(f.created).toHaveLength(1);expect(f.unexpected).toEqual([]);
});
test('actual App continues the selected chat after browser back and forward navigation',async({page})=>{
 const f=await chatApp(page,{count:2}),recent=page.getByRole('list',{name:'Recent chats'});
 await recent.getByRole('button',{name:'Private Alpha conversation 1.',exact:true}).click();await expect(page.getByRole('heading',{name:'Private Alpha conversation 1.',exact:true})).toBeVisible();
 await recent.getByRole('button',{name:'Private Alpha conversation 2.',exact:true}).click();await expect(page.getByRole('heading',{name:'Private Alpha conversation 2.',exact:true})).toBeVisible();
 await page.goBack();await expect(page.getByRole('heading',{name:'Private Alpha conversation 1.',exact:true})).toBeVisible();await page.goForward();await expect(page.getByRole('heading',{name:'Private Alpha conversation 2.',exact:true})).toBeVisible();
 await page.getByLabel('Prompt',{exact:true}).fill('Continue the second selected chat.');await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(1);
 expect(f.quoteBodies[0].chat_id).toBe(id(2));expect(f.created).toHaveLength(0);expect(f.unexpected).toEqual([]);
});

test('actual App preserves a named empty chat while hiding automatic blank chats',async({page})=>{
 const f=await chatApp(page,{count:2,blankCount:2,namedBlank:true});await page.getByRole('button',{name:'History',exact:true}).click();const all=page.getByRole('list',{name:'All chats'});
 await expect(all.getByRole('listitem')).toHaveCount(3);await expect(all).toContainText('My named empty chat');await expect(all).not.toContainText('New chat');expect(f.chats).toHaveLength(4);expect(f.counts.create).toBe(0);
});
test('actual App ignores a completed legacy turn key when the same prompt is sent after reload',async({page})=>{
 const f=await chatApp(page,{count:0}),prompt=page.getByLabel('Prompt',{exact:true}),send=page.getByRole('main').getByRole('button',{name:'Send',exact:true});
 await prompt.fill('Hello again.');await send.click();await expect.poll(()=>f.counts.job).toBe(1);await expect(page.getByRole('article',{name:'Assistant response 1',exact:true})).toContainText('Synthetic response 1');
 expect(f.turnRecords).toHaveLength(1);const pending=JSON.parse(f.turnRecords[0].value);expect(typeof pending.key).toBe('string');expect(typeof pending.idempotency).toBe('string');const storageKey='tulshe:chat-turn:'+U+':'+W+':'+f.created[0];
 await page.evaluate(({key,value})=>sessionStorage.setItem(key,value),{key:storageKey,value:JSON.stringify({key:pending.key,idempotency:pending.idempotency})});await page.reload();await expect(page.getByRole('article',{name:'Your message 1',exact:true})).toContainText('Hello again.');
 await prompt.fill('Hello again.');await send.click();await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText('Hello again.');await expect.poll(()=>f.counts.job).toBe(2);expect(f.created).toHaveLength(1);expect(new Set(f.quoteBodies.map(body=>body.chat_turn_id)).size).toBe(2);expect(f.unexpected).toEqual([]);
});
for(const expired of [false,true])test('actual App reconciles an accepted lost acknowledgement after reload'+(expired?' after its quote expires':''),async({page})=>{
 const f=await chatApp(page,{count:0,uncertainJob:true});const original='One accepted request with a lost acknowledgement.';await page.getByLabel('Prompt',{exact:true}).fill(original);await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();expect(f.counts).toMatchObject({create:1,turn:1,quote:1,job:1});const chatID=f.created[0];
 if(expired)await page.clock.setFixedTime(new Date(Date.now()+20*60*1000));
 await page.reload();await expect(page).toHaveURL(new RegExp('#/create/'+chatID+'$'));await expect(page.getByRole('article',{name:'Assistant response 1',exact:true})).toContainText('Synthetic response 1');await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toHaveCount(0);
 expect(f.jobs.size).toBe(1);expect(f.counts).toMatchObject({create:1,turn:1,quote:1,job:1});expect(f.created).toEqual([chatID]);expect(f.turns.get(chatID)).toHaveLength(1);
 if(expired)await page.clock.setFixedTime(new Date());
 await page.getByLabel('Prompt',{exact:true}).fill(original);await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();await expect(page.getByRole('article',{name:'Your message 2',exact:true})).toContainText(original);await expect.poll(()=>f.counts.job).toBe(2);expect(f.counts).toMatchObject({create:1,turn:2,quote:2,job:2});expect(f.created).toEqual([chatID]);expect(f.jobs.size).toBe(2);expect(f.unexpected).toEqual([]);
});
test('actual App fills seven recent entries past several pages of legacy blank chats',async({page})=>{
 const f=await chatApp(page,{count:9,blankCount:10});const recent=page.getByRole('list',{name:'Recent chats'});await expect(recent.getByRole('button')).toHaveCount(7);await expect(recent).not.toContainText('New chat');
 expect(f.counts).toMatchObject({create:0,turn:0,quote:0,job:0});expect(f.chats).toHaveLength(19);expect(f.unexpected).toEqual([]);
});
test('actual App enables continuation before old reply hydration and ignores its late result after another chat opens',async({page})=>{
 const f=await chatApp(page,{count:2,delayJob:true}),recent=page.getByRole('list',{name:'Recent chats'});
 await recent.getByRole('button',{name:'Private Alpha conversation 1.',exact:true}).click();await expect(page.getByRole('heading',{name:'Private Alpha conversation 1.',exact:true})).toBeVisible();await expect(page.getByLabel('Prompt',{exact:true})).toBeEnabled();
 await recent.getByRole('button',{name:'Private Alpha conversation 2.',exact:true}).click();await expect(page.getByRole('heading',{name:'Private Alpha conversation 2.',exact:true})).toBeVisible();f.finishJob();
 await page.getByLabel('Prompt',{exact:true}).fill('Continue the current chat after slow history hydration.');await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();await expect.poll(()=>f.counts.job).toBe(1);
 expect(f.quoteBodies[0].chat_id).toBe(id(2));expect(f.counts.create).toBe(0);await expect(page.getByRole('main')).not.toContainText('Private Alpha conversation 1. Private second sentence.');expect(f.unexpected).toEqual([]);
});

async function referenceChat(page:Page,options:FixtureOptions={}){
 const f=await chatApp(page,{count:1,video:true,referenceImage:true,initiallySignedIn:true,startHash:'#/create/'+id(1),...options});
 await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
 await page.getByLabel('Prompt',{exact:true}).fill('A fictional armored explorer slowly raises a blue gauntlet.');
 const reference=page.getByLabel('Reference image',{exact:true});await expect(reference.locator('option[value="'+f.originalReference.id+'"]')).toHaveCount(1);await reference.selectOption(f.originalReference.id);
 return {...f,reference,send:page.getByRole('region',{name:'Creation studio',exact:true}).getByRole('button',{name:'Send',exact:true})};
}
test('an oversized video reference is prepared automatically without a crop or model-preparation button',async({page})=>{
 const f=await referenceChat(page,{delayCopy:true});await expect.poll(()=>f.counts.copy).toBe(1);
 await expect(page.getByRole('region',{name:'Creation studio',exact:true}).getByRole('button',{name:'Preparing image…',exact:true})).toBeDisabled();await expect(page.getByRole('button',{name:'Create compatible copy',exact:true})).toHaveCount(0);
 await expect(page.getByRole('region',{name:'Video reference compatibility',exact:true})).toContainText('Preparing your reference image automatically');
 expect(f.counts).toMatchObject({create:0,turn:0,plan:0,prepare:0,quote:0,job:0,copy:1});
 f.finishCopy();await expect(f.reference).toHaveValue(f.copiedReference.id);await expect(f.send).toBeEnabled();
 expect(f.originalReference.sha256).toBe('d'.repeat(64));expect(f.counts.copy).toBe(1);expect(f.unexpected).toEqual([]);
});
test('automatic normalization sends once, preserves the original and waits for Send to plan',async({page})=>{
 const f=await referenceChat(page);await expect(f.reference).toHaveValue(f.copiedReference.id);await expect(f.send).toBeEnabled();
 await expect(page.getByRole('region',{name:'Video reference compatibility',exact:true})).toContainText('2048 × 1536');
 expect(f.originalReference.sha256).toBe('d'.repeat(64));expect(f.counts.copy).toBe(1);expect(f.counts.plan).toBe(0);
 await f.reference.selectOption('');await f.reference.selectOption(f.originalReference.id);await expect(f.reference).toHaveValue(f.copiedReference.id);await expect(f.send).toBeEnabled();expect(f.counts.copy).toBe(1);
 await f.send.click();await expect.poll(()=>f.counts.plan).toBe(1);expect(f.counts.turn).toBe(1);expect(f.counts).toMatchObject({prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
test('an in-bounds JPEG is normalized automatically so EXIF orientation cannot change the native crop',async({page})=>{
 const f=await referenceChat(page,{referenceWithinBounds:true});await expect(f.reference).toHaveValue(f.copiedReference.id);await expect(f.send).toBeEnabled();
 expect(f.counts).toMatchObject({copy:1,turn:0,plan:0,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
test('a normalization response from a previous workspace cannot select or reveal that source',async({page})=>{
 const f=await referenceChat(page,{delayCopy:true});await expect.poll(()=>f.counts.copy).toBe(1);await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(B);f.finishCopy();
 await expect(page.getByRole('button',{name:'Choose workspace',exact:true})).toContainText('Beta');await expect(page.getByRole('region',{name:'Video reference compatibility',exact:true})).toHaveCount(0);expect(f.counts).toMatchObject({turn:0,plan:0,prepare:0,quote:0,job:0,copy:1});expect(f.unexpected).toEqual([]);
});
test('a scanning reference is selected automatically when its original copy finishes safety checks',async({page})=>{
 const f=await referenceChat(page,{copyState:'scanning'});await expect.poll(()=>f.counts.copy).toBe(1);await expect(page.getByRole('region',{name:'Video reference compatibility',exact:true})).toContainText('being checked automatically');await expect(f.reference).toHaveValue(f.originalReference.id);await expect(f.send).toBeDisabled();
 f.finishScan();await expect(f.reference).toHaveValue(f.copiedReference.id,{timeout:8000});await expect(f.send).toBeEnabled();expect(f.counts).toMatchObject({copy:1,turn:0,plan:0,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
test('a rejected automatic reference never submits a video or selects an unsafe copy',async({page})=>{
 const f=await referenceChat(page,{copyState:'rejected'});await expect.poll(()=>f.counts.copy).toBe(1);await expect(page.getByRole('region',{name:'Video reference compatibility',exact:true})).toContainText('did not pass safety checks');await expect(f.reference).toHaveValue(f.originalReference.id);await expect(f.send).toBeDisabled();expect(f.counts).toMatchObject({copy:1,turn:0,plan:0,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
test('a failed automatic preparation can recover through the original idempotency key',async({page})=>{
 const f=await referenceChat(page,{copyFailure:true});const retry=page.getByRole('button',{name:'Retry image preparation',exact:true});await expect(retry).toBeEnabled();await expect(f.send).toBeDisabled();await retry.click();await expect(f.reference).toHaveValue(f.copiedReference.id);await expect(f.send).toBeEnabled();expect(f.copyKeys).toHaveLength(2);expect(f.copyKeys[0]).toBe(f.copyKeys[1]);expect(f.counts).toMatchObject({copy:2,turn:0,plan:0,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
async function portraitLTXChat(page:Page,options:FixtureOptions={}){
 const f=await referenceChat(page,{ltx:true,referencePortrait:true,...options});
 await page.getByLabel('Duration (seconds)',{exact:true}).fill('30');await page.getByLabel('Duration (seconds)',{exact:true}).blur();
 return {...f,preview:page.getByRole('button',{name:'Preview opening frame',exact:true})};
}
test('a 30-second portrait LTX request is enabled and automatically framed without crop acceptance',async({page})=>{
 const f=await portraitLTXChat(page);await expect(page.getByRole('region',{name:'Video reference quality',exact:true})).toContainText('50%');
 await expect(f.send).toBeEnabled();await expect(page.getByRole('checkbox',{name:/accept the crop/})).toHaveCount(0);expect(f.previews).toEqual({links:0,images:0});
 await f.send.click();await expect.poll(()=>f.counts.plan).toBe(1);await expect(page.getByRole('heading',{name:'Your video proposal is ready',exact:true})).toBeVisible();expect(f.counts).toMatchObject({copy:0,turn:1,plan:1,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
for(const ltx of[true,false])test(`a 30-second ${ltx?'LTX':'WAN'} prompt-only request needs no reference or manual preparation`,async({page})=>{
 const f=await chatApp(page,{count:1,video:true,ltx,initiallySignedIn:true,startHash:'#/create/'+id(1)});
 await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
 await page.getByLabel('Duration (seconds)',{exact:true}).fill('30');await page.getByLabel('Duration (seconds)',{exact:true}).blur();
 await page.getByLabel('Prompt',{exact:true}).fill('A blue cube slowly rotates on a plain studio floor.');
 const send=page.getByRole('region',{name:'Creation studio',exact:true}).getByRole('button',{name:'Send',exact:true});await expect(send).toBeEnabled();await send.click();
 await expect.poll(()=>f.counts.plan).toBe(1);expect(f.counts).toMatchObject({copy:0,turn:1,plan:1,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
test('an optional opening-frame preview never gates a 30-second LTX request',async({page})=>{
 const f=await portraitLTXChat(page);await expect(f.send).toBeEnabled();await f.preview.click();await expect.poll(()=>f.previews.images).toBe(1);await expect(f.send).toBeEnabled();expect(f.previews).toEqual({links:1,images:1});expect(f.counts).toMatchObject({turn:0,plan:0,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
test('a delayed optional preview from an old workspace cannot reveal the old source',async({page})=>{
 const f=await portraitLTXChat(page,{delayPreview:true});await f.preview.click();await expect.poll(()=>f.previews.links).toBe(1);
 await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(B);f.finishPreview();
 await expect(page.getByRole('button',{name:'Choose workspace',exact:true})).toContainText('Beta');await expect(page.getByRole('region',{name:'Video reference quality',exact:true})).toHaveCount(0);expect(f.previews.images).toBe(0);expect(f.counts).toMatchObject({create:0,turn:0,plan:0,prepare:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});

test('a background video reaches its 100-percent circle after a newer text reply without reloading or resubmitting',async({page})=>{
 const f=await chatApp(page,{count:1,backgroundVideo:true,initiallySignedIn:true,startHash:'#/create/'+id(1)});
 const video=page.getByRole('article',{name:'Assistant response 1',exact:true});
 await expect(video.getByRole('progressbar')).not.toHaveAttribute('aria-valuenow','100');
 await page.getByRole('button',{name:'Add files and tools',exact:true}).click();
 await page.getByRole('menuitemradio',{name:'Text',exact:true}).click();
 await page.getByLabel('Prompt',{exact:true}).fill('Add a short text reply while the video continues.');
 await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect.poll(()=>f.counts.job).toBe(1);
 await expect(page.getByRole('article',{name:'Assistant response 2',exact:true})).toContainText('Synthetic response 2');
 const reads=f.background.reads;f.finishBackgroundVideo();
 await expect(video.getByRole('progressbar')).toHaveAttribute('aria-valuenow','100',{timeout:12000});
 expect(f.background.reads).toBeGreaterThan(reads);
 expect(f.counts).toMatchObject({create:0,open:1,turn:1,quote:1,job:1,plan:0,prepare:0});
 expect(f.unexpected).toEqual([]);
});


for(const format of videoFormatFixture){
 test(`video dimensions ${format.resolution} ${format.aspect_ratio} bind the proposal and quote`,async({page})=>{
  const f=await chatApp(page,{count:0,video:true,formats:true});
  await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
  await page.getByLabel('Video resolution',{exact:true}).selectOption(format.resolution);
  await page.getByLabel('Video aspect ratio',{exact:true}).selectOption(format.aspect_ratio);
  await expect(page.getByRole('region',{name:'Video dimensions',exact:true})).toContainText(`${format.width} × ${format.height}`);
  await page.getByLabel('Prompt',{exact:true}).fill('A blue cube slowly rotates on a plain studio floor.');
  await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
  const proposal=page.getByRole('region',{name:'Video scene proposal',exact:true});await expect(proposal).toContainText(`${format.width} × ${format.height}`);
  await proposal.getByRole('button',{name:'Approve and create',exact:true}).click();
  await expect.poll(()=>f.counts.job).toBe(1);
  expect(f.quoteBodies[0].parameters).toMatchObject({resolution:format.resolution,aspect_ratio:format.aspect_ratio,width:format.width,height:format.height});
  expect(f.counts).toMatchObject({create:1,turn:1,plan:1,approval:1,quote:1,job:1});expect(f.unexpected).toEqual([]);
 });
}

test('changing video aspect invalidates the old proposal before another generation',async({page})=>{
 const f=await chatApp(page,{count:0,video:true,formats:true});
 await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
 await page.getByLabel('Video resolution',{exact:true}).selectOption('720p');
 await page.getByLabel('Prompt',{exact:true}).fill('A blue cube slowly rotates on a plain studio floor.');
 await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect(page.getByRole('region',{name:'Video scene proposal',exact:true})).toContainText('1280 × 720');
 await page.getByLabel('Video aspect ratio',{exact:true}).selectOption('9:16');
 await expect(page.getByRole('region',{name:'Video scene proposal',exact:true})).toHaveCount(0);
 await expect(page.getByRole('region',{name:'Video dimensions',exact:true})).toContainText('720 × 1280');
 expect(f.counts).toMatchObject({plan:1,approval:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});

test('a proposal with another output format cannot be approved or submitted',async({page})=>{
 const f=await chatApp(page,{count:0,video:true,formats:true,formatReceiptMismatch:true});
 await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
 await page.getByLabel('Video resolution',{exact:true}).selectOption('1080p');await page.getByLabel('Video aspect ratio',{exact:true}).selectOption('9:16');
 await page.getByLabel('Prompt',{exact:true}).fill('A blue cube slowly rotates on a plain studio floor.');
 await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
 await expect(page.getByRole('alert')).toContainText('approved video format differs');
 await expect(page.getByRole('region',{name:'Video scene proposal',exact:true})).toHaveCount(0);
 expect(f.counts).toMatchObject({plan:1,approval:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});

test('changing the video format automatically updates framing without a new crop approval',async({page})=>{
 const f=await portraitLTXChat(page,{formats:true});await expect(f.send).toBeEnabled();
 await f.preview.click();await expect(page.getByRole('img',{name:'Reference image cropped to the video opening-frame shape',exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'Video reference quality',exact:true})).toContainText('854 × 480');
 await page.getByLabel('Video resolution',{exact:true}).selectOption('1080p');await expect(f.send).toBeEnabled();
 await expect(page.getByRole('region',{name:'Video reference quality',exact:true})).toContainText('1920 × 1080');
 await expect(page.getByRole('img',{name:'Reference image cropped to the video opening-frame shape',exact:true})).toHaveCount(0);
 await expect(page.getByRole('checkbox',{name:/accept the crop/})).toHaveCount(0);
 await page.getByLabel('Video aspect ratio',{exact:true}).selectOption('9:16');await expect(f.send).toBeEnabled();
 await expect(page.getByRole('region',{name:'Video reference quality',exact:true})).toContainText('1080 × 1920');
 expect(f.previews.links).toBe(1);expect(f.counts).toMatchObject({turn:0,plan:0,quote:0,job:0,copy:0});expect(f.unexpected).toEqual([]);
});

test('video dimensions remain visible and usable on a narrow mobile screen',async({page})=>{
 await page.setViewportSize({width:390,height:844});
 const f=await chatApp(page,{count:0,video:true,formats:true});
 await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
 await page.getByLabel('Video resolution',{exact:true}).selectOption('720p');await page.getByLabel('Video aspect ratio',{exact:true}).selectOption('9:16');
 const control=page.getByRole('region',{name:'Video dimensions',exact:true});await expect(control).toContainText('720 × 1280');
 const rectangle=await control.boundingBox();expect(rectangle).not.toBeNull();expect(rectangle!.x).toBeGreaterThanOrEqual(0);expect(rectangle!.x+rectangle!.width).toBeLessThanOrEqual(391);
 for(const label of['Video resolution','Video aspect ratio']){const box=await page.getByLabel(label,{exact:true}).boundingBox();expect(box!.height).toBeGreaterThanOrEqual(44);expect(box!.width).toBeGreaterThan(80);}
 expect(f.counts).toMatchObject({create:0,turn:0,plan:0,quote:0,job:0});expect(f.unexpected).toEqual([]);
});
