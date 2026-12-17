/** Actual main app, no intercepted success fixtures and no generation retries. */
import {test,expect,type Page} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync,readdirSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname,join} from 'node:path';
import {canPrepare} from '../../../apps/web/src/modelPreparation';
import {emptyConditioning} from '../../../apps/web/src/conditioning';

const origin='http://localhost:5173',api='http://localhost:8000';
const hash=(value:Buffer|string)=>createHash('sha256').update(value).digest('hex');
function check(value:unknown,message:string):asserts value{if(!value)throw new Error(message);}
const prompt='Use this reference image to create a cinematic illustration of the same original golden geometric sculpture. Keep its silhouette and red and cyan corner accents. Add soft morning light and a dark blue background.';
const originalVideoPrompt='Animate this original golden geometric sculpture turning slowly on its pedestal in a blue studio. Keep the red and cyan corner accents. A locked camera shows one continuous30second shot with soft morning light. There are no people or text.';
const revisedVideoPrompt='Animate this original golden geometric sculpture rotating slowly on a pedestal in the same blue studio. Keep the red and cyan corner accents and soft morning light. Use a single locked camera and one uninterrupted 30-second shot with no cuts or scene changes. Treat each 5-second interval as the next timing beat of that same shot; continue the same gentle motion through all six beats. No people or text.';
const videoParameters={duration_seconds:30,resolution:'480p',aspect_ratio:'16:9',width:854,height:480};

test('automatic 30-second reference framing and simple one-reference image creation',async({browser})=>{
 test.skip(process.env.TULSHE_COMPOSER_REFERENCE_CANARY!=='1','Opt-in bounded actual-main checks only.');
 const path=process.env.TULSHE_COMPOSER_REFERENCE_STATE!;
 const state=JSON.parse(readFileSync(path,'utf8'));
 const videoPrompt=state.prompt_revision==='continuous-shot-timing-beats-v2'?revisedVideoPrompt:originalVideoPrompt;
 if(state.intent_variant==='after-compiler-fix-v1')check(state.prompt_revision==='continuous-shot-timing-beats-v2'
  &&state.prior_blocked_plan_id&&state.compiler_source_sha256&&state.campaign_credit_cap===495
  &&state.campaign_previous_charged_credits===120&&state.campaign_maximum_total===465,'The single revised compiler-fix case is unbound.');
 const resuming=process.env.TULSHE_COMPOSER_REFERENCE_RESUME_UNSUBMITTED==='1';
 const attestation=resuming?JSON.parse(readFileSync(process.env.TULSHE_COMPOSER_REFERENCE_RESUME_ATTESTATION!,'utf8')):null;
 check(['alice','bob'].includes(state.account),'Only the two existing fixture accounts are supported.');
 const workspace=state.account==='bob'?'workspace_beta':'workspace_alpha',user='user_'+state.account;
 const observe=process.env.TULSHE_COMPOSER_REFERENCE_OBSERVE==='1',smoke=state.mode==='smoke',video=state.mode.startsWith('video-'),videoRun=state.mode==='video-run';
 check(['smoke','video-controls','video-run','image-run'].includes(state.mode),'Unknown case.');
 check(resuming?videoRun&&state.unsubmitted_resume_intent&&state.blocked_request==='video plan binding differs'&&!state.job_id&&!state.plan_id&&!state.generation_intent:
  observe?state.mode==='video-controls'?!!state.chat_id&&!!state.asset_id&&!!state.copy_id&&!state.job_id&&!state.planning_intent&&!state.generation_intent:
  ['image-run','video-run'].includes(state.mode)&&typeof state.job_id==='string':!state.mutation_intent,'Original intents cannot be repeated.');
 const save=(patch:Record<string,unknown>)=>{Object.assign(state,patch);writeFileSync(path,JSON.stringify(state,null,2)+'\n',{mode:0o600});};
 const record=(key:string,value:unknown)=>save({receipts:{...state.receipts,[key]:value}});
 const counts:Record<string,number>={};
 const context=await browser.newContext();
 const block=(reason:string)=>{save({[state.unsubmitted_resume_intent?'resume_blocked_request':'blocked_request']:reason});};
 const blocked=()=>state.unsubmitted_resume_intent?state.resume_blocked_request:state.blocked_request;
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),method=request.method(),name=url.pathname;
  if(['blob:','data:'].includes(url.protocol))return route.continue();
  if(![origin,api].includes(url.origin)){block('foreign origin');return route.abort('blockedbyclient');}
  if(['GET','HEAD','OPTIONS'].includes(method))return route.continue();
  const kind=method==='POST'&&name==='/v1/auth/dev-session'?'login':
   method==='POST'&&name==='/v1/chats'?'chat':
   method==='POST'&&/^\/v1\/chats\/[^/]+\/open$/.test(name)?'open':
   method==='POST'&&/^\/v1\/chats\/[^/]+\/turns$/.test(name)?'turn':
   method==='POST'&&name==='/v1/assets/uploads'?'upload':
   method==='POST'&&/^\/v1\/assets\/[^/]+\/parts\/1\/url$/.test(name)?'part-url':
   method==='PUT'&&!!state.asset_id&&name.startsWith(`/v1/assets/${state.asset_id}/parts/1/`)?'part-put':
   method==='POST'&&/^\/v1\/assets\/[^/]+\/complete$/.test(name)?'complete':
   method==='POST'&&/^\/v1\/assets\/[^/]+\/(?:image-)?reference-copy$/.test(name)?'copy':
   method==='POST'&&name==='/v1/video-plans'?'plan':
   method==='POST'&&/^\/v1\/video-plans\/[^/]+\/approve$/.test(name)?'approval':
   method==='POST'&&name==='/v1/model-preparations'?'preparation':
   method==='POST'&&name==='/v1/quotes'?'quote':method==='POST'&&name==='/v1/jobs'?'job':null;
  const allowed=resuming?['login','open','turn','plan','approval','quote','job','preparation']:observe?['login','open']:smoke?['login']:state.mode==='video-controls'?['login','chat','upload','part-url','part-put','complete','copy']:
   ['login','chat','upload','part-url','part-put','complete','copy','turn','quote','job','preparation',...(videoRun?['plan','approval']:[])];
  if(!kind||!allowed.includes(kind)){block(method+' '+name);return route.abort('blockedbyclient');}
  counts[kind]=(counts[kind]??0)+1;save({[resuming?'resume_browser_mutations':observe?'observation_mutations':'browser_mutations']:{...counts}});
  if(counts[kind]>1){block('duplicate '+kind);return route.abort('blockedbyclient');}
  if(kind!=='login'&&kind!=='open'&&!state.mutation_intent){block('unrecorded intent');return route.abort('blockedbyclient');}
  if(kind==='plan'&&!state.planning_intent||['quote','job','preparation','approval'].includes(kind)&&!state.generation_intent
    ||kind==='turn'&&!state.planning_intent&&!state.generation_intent){
   block('unrecorded paid intent');return route.abort('blockedbyclient');
  }
  if(kind==='open'&&name!==`/v1/chats/${state.chat_id}/open`){block('foreign chat');return route.abort('blockedbyclient');}
  const body=kind==='part-put'?null:request.postDataJSON();
  if(['plan','turn'].includes(kind))record(kind+'_request',{body,idempotency_key:request.headers()['idempotency-key'],captured_at:new Date().toISOString()});
  if(resuming&&kind==='turn'&&(request.headers()['idempotency-key']!==attestation.turn_idempotency_key
    ||body.prompt!==videoPrompt||body.mode!=='video'||body.capability_id!=='video-ltx25')){
   block('original turn replay differs');return route.abort('blockedbyclient');
  }
  if(kind==='login'&&body.user_id!==user){block('foreign login');return route.abort('blockedbyclient');}
  if(kind==='upload'&&(body.sha256!==state.fixture_sha256||body.size_bytes!==state.fixture_size||body.project_id!==state.project_id||body.multipart!==true)){
   block('upload source differs');return route.abort('blockedbyclient');
  }
  if(['part-url','complete','copy'].includes(kind)&&!name.startsWith(`/v1/assets/${state.asset_id}/`)){
   block('foreign asset');return route.abort('blockedbyclient');
  }
  if(kind==='part-put'&&(hash(request.postDataBuffer()!)!==state.fixture_sha256||request.postDataBuffer()?.length!==state.fixture_size)){
   block('upload bytes differ');return route.abort('blockedbyclient');
  }
  if(kind==='quote'&&!videoRun&&(!['auto','image-flux-klein-edit'].includes(body.capability_id)||body.input?.prompt!==prompt||body.input.reference_asset_id!==state.copy_id
    ||body.input.asset_ids?.length||body.input.master_asset_id||body.chat_id!==state.chat_id||body.project_id!==state.project_id)){
   block('single-reference quote binding differs');return route.abort('blockedbyclient');
  }
  if(kind==='job'&&(!state.quote_verified||body.quote_id!==state.quote_id)){
   block('unverified admission');return route.abort('blockedbyclient');
  }
  if(['chat','turn','copy','job','plan','preparation'].includes(kind)&&!request.headers()['idempotency-key']){
   block('missing idempotency key');return route.abort('blockedbyclient');
  }
  if(kind==='copy'&&name!==`/v1/assets/${state.asset_id}/${video?'reference-copy':'image-reference-copy'}`){
   block('wrong copy policy');return route.abort('blockedbyclient');
  }
  if(kind==='plan'&&(body.capability_id!=='video-ltx25'||body.prompt!==videoPrompt||body.reference_asset_id!==state.copy_id
    ||body.master_asset_id||body.asset_ids?.length||body.chat_id!==state.chat_id
    ||!Object.entries(videoParameters).every(([key,value])=>body.parameters?.[key]===value))){
   block('video plan binding differs');return route.abort('blockedbyclient');
  }
  if(kind==='approval'&&(!state.generation_intent||name!==`/v1/video-plans/${state.plan_id}/approve`
    ||body.prompt!==state.receipts.ready_plan.proposal.compiled_prompt||body.draft_sha256!==state.receipts.ready_plan.draft_sha256)){
   block('video approval binding differs');return route.abort('blockedbyclient');
  }
  if(kind==='preparation'&&(!state.generation_intent||!state.initial_can_prepare||body.capability_id!==(videoRun?'video-ltx25':'image-flux-klein-edit')
    ||Object.keys(body).length!==1||videoRun&&!state.approval_verified)){
   block('unexpected preparation');return route.abort('blockedbyclient');
  }
  if(kind==='quote'&&videoRun&&(body.capability_id!=='video-ltx25'||body.input?.reference_asset_id!==state.copy_id
    ||body.input.master_asset_id||body.input.asset_ids?.length||body.video_plan_id!==state.plan_id||body.chat_id!==state.chat_id
    ||!Object.entries(videoParameters).every(([key,value])=>body.parameters?.[key]===value))){
   block('video quote source or parameters differ');return route.abort('blockedbyclient');
  }
  // Capture original acknowledgements before the UI can proceed to the next
  // admission step. A failed/uncertain request never triggers a second POST.
  const upstream=await route.fetch({maxRedirects:0,timeout:kind==='copy'?240000:30000});
  if(upstream.ok()&&kind!=='part-put'){
   const receipt=await upstream.json();record(kind,receipt);
   if(kind==='chat')save({chat_id:receipt.id,project_id:receipt.project_id});
   if(resuming&&kind==='turn'){
    if(receipt.turn?.id!==attestation.turn_id||receipt.chat?.id!==state.chat_id||receipt.chat?.turn_count!==1||receipt.turn?.job_id){
     block('turn replay did not return original unsubmitted turn');return route.abort('blockedbyclient');
    }
    save({original_turn_replayed:true});
   }
   if(kind==='upload')save({asset_id:receipt.asset?.id});
   if(kind==='complete')save({original_completed:receipt});
   if(kind==='copy')save({copy_id:receipt.id});
   if(kind==='plan')save({plan_id:receipt.id});
   if(kind==='preparation'){
    if(receipt.capability_id!==(videoRun?'video-ltx25':'image-flux-klein-edit')||receipt.workspace_id!==workspace
      ||receipt.profile_id!==(videoRun?'ltx25-formats-v2':'flux-klein-reference-v1')
      ||receipt.generation_calls!==0||receipt.credits_reserved!==0){block('preparation receipt differs');return route.abort('blockedbyclient');}
    save({preparation_id:receipt.id});
   }
   if(kind==='approval'){
    if(receipt.id!==state.plan_id||receipt.capability_id!=='video-ltx25'||receipt.state!=='approved'||receipt.approved_prompt!==body.prompt){
     block('approval receipt differs');return route.abort('blockedbyclient');
    }
    save({approval_verified:true});
   }
   if(kind==='quote'){
    const cap=state.capability,expected={capability_id:videoRun?'video-ltx25':'image-flux-klein-edit',route:videoRun?'native-story-video':'native-diffusers-image',
     release_id:state.expected_release,runtime_image_digest:state.expected_image,checkpoint_digest:state.expected_checkpoint,
     [videoRun?'adapter_digest':'conditioning_adapter_digest']:state.expected_adapter};
    const ref=receipt.conditioning_refs?.reference,source=state.normalized_copy;
    const actualPrompt=videoRun?state.receipts.ready_plan.proposal.compiled_prompt:prompt;
    if(!Object.entries(expected).every(([key,value])=>receipt[key]===value)||receipt.max_credits!==state.price_credits
      ||receipt.price_version!==state.price_version||receipt.model_id!==cap.model_id||receipt.input.reference_asset_id!==state.copy_id
      ||receipt.input.asset_ids?.length||!ref||Object.keys(receipt.conditioning_refs).length!==(videoRun?3:1)
      ||ref.asset_id!==state.copy_id||ref.sha256!==source.sha256||ref.workspace_id!==workspace||ref.project_id!==state.project_id
      ||!videoRun&&(ref.width!==(source.technical?.width??source.manifest?.width)||ref.height!==(source.technical?.height??source.manifest?.height))
      ||ref.size_bytes!==source.size_bytes||ref.mime_type!=='image/png'||receipt.input.prompt!==actualPrompt||source?.state!=='ready'){
     block('quote terms or frozen source differs');return route.abort('blockedbyclient');
    }
    if(videoRun&&(receipt.conditioning_refs.duration_ms!==30000||receipt.conditioning_refs.master_offset_ms!==0
      ||!Object.entries(videoParameters).every(([key,value])=>receipt.parameters?.[key]===value))){
     block('video quote duration differs');return route.abort('blockedbyclient');
    }
    save({quote_verified:true,quote_id:receipt.id,accepted_parameters:receipt.parameters});
   }
   if(kind==='job')save({job_id:receipt.id});
  }
  return route.fulfill({response:upstream});
 });
 try{
  const page=await context.newPage();page.setDefaultTimeout(30000);
  await page.goto(origin);await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
  const logged=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/auth/dev-session'&&response.request().method()==='POST');
  await page.getByRole('button',{name:state.account==='bob'?/^Bob /:/^Alice /}).click();check((await logged).ok(),'Original login failed.');
  await expect(page.getByRole('button',{name:'History',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Choose workspace',exact:true}).click();await page.getByLabel('Switch workspace',{exact:true}).selectOption(workspace);
  const read=async(endpoint:string)=>{const response=await page.request.get(api+endpoint,{headers:{'X-Workspace-ID':workspace},maxRedirects:0});check(response.ok(),'GET rejected: '+endpoint);return response.json();};
  // The two paid cases may overlap only within this retained campaign. Global
  // wallet holds/deltas include the other one original pinned job, so account
  // for its canonical reserved/settled value rather than demanding held=0
  // while the other GPU is busy. The coordinator audits both ledger journals.
  const siblingBalance=async()=>{
   const siblingMode=videoRun?'image-run':'video-run',campaign=dirname(dirname(path));
   const siblings=readdirSync(campaign,{withFileTypes:true}).filter(item=>item.isDirectory()).flatMap(item=>{
    try{const value=JSON.parse(readFileSync(join(campaign,item.name,'state.json'),'utf8'));
     return value.mode===siblingMode&&value.account===state.account&&value.generation_intent?[value]:[];
    }catch{return[];}
   });
   check(siblings.length<=1,'More than one sibling paid intent exists.');
   if(!siblings.length)return{hold:0,consumed:0,job_id:null};
   const sibling=siblings[0];check(sibling.job_id&&sibling.quote_verified&&sibling.price_credits>0
    &&sibling.price_credits<=(siblingMode==='video-run'?225:150),'Sibling admission must be canonically acknowledged before overlapping cases.');
   const job=await read('/v1/jobs/'+sibling.job_id),terminal=['completed','partial','failed','cancelled'].includes(job.state);
   check(job.quote_id===sibling.quote_id&&(!job.workspace_id||job.workspace_id===workspace),'Sibling canonical quote differs.');
   return{hold:terminal?0:sibling.price_credits,consumed:terminal?job.charged_credits:sibling.price_credits,job_id:sibling.job_id};
  };
  check((await read('/v1/me')).user.id===user,'Unexpected user.');
  const feed=await read('/v1/capabilities');
  const chooseTask=async(name:string)=>{await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name,exact:true}).click();};
  const send=page.getByRole('main').getByRole('button',{name:'Send',exact:true});
  const verifyCopy=(original:any,copy:any)=>{
   const lineage=copy.reference_copy,policy=video?'video-reference-copy-v1':'image-reference-copy-v1',parent=lineage?.source_assets?.[0];
   check(original.id===state.asset_id&&original.sha256===state.fixture_sha256&&original.size_bytes===state.fixture_size
    &&original.workspace_id===workspace&&original.project_id===state.project_id&&original.mime_type==='image/jpeg'&&original.state==='ready','Original JPEG identity or bytes changed.');
   check(copy.id===state.copy_id&&copy.id!==original.id&&copy.workspace_id===workspace&&copy.project_id===state.project_id&&copy.state==='ready'
    &&copy.manifest===null&&lineage?.purpose===policy&&lineage.policy_version===policy&&lineage.no_crop===video
    &&lineage.original_sources_unchanged===true&&lineage.source_assets?.length===1&&parent?.asset_id===original.id
    &&parent.sha256===original.sha256&&parent.workspace_id===workspace&&parent.project_id===state.project_id
    &&parent.mime_type===original.mime_type&&parent.size_bytes===original.size_bytes
    &&Date.parse(copy.expires_at)>Date.now()&&Date.parse(copy.expires_at)<=Date.parse(original.expires_at),'Canonical reference_copy lineage differs.');
   const width=copy.technical?.width,height=copy.technical?.height;
   check(copy.mime_type==='image/png'&&Number.isSafeInteger(width)&&Number.isSafeInteger(height)&&width>height
    &&width<=(video?2048:1024)&&height>=32&&(video||width%32===0&&height%32===0),'Reference must automatically become an upright bounded PNG.');
  };
  const verifyVideoFormats=async()=>{
   await page.getByLabel('Prompt',{exact:true}).fill(videoPrompt);
   for(const id of['video-ltx25','video-wan22']){
    await page.getByLabel('Model',{exact:true}).selectOption(id);
    await page.getByLabel('Reference image',{exact:true}).selectOption(state.copy_id);
    for(const resolution of['480p','720p','1080p'])for(const aspect of['16:9','9:16']){
     await page.getByLabel('Video resolution',{exact:true}).selectOption(resolution);
     await page.getByLabel('Video aspect ratio',{exact:true}).selectOption(aspect);
     await page.getByLabel('Duration (seconds)',{exact:true}).fill('30');await page.getByLabel('Duration (seconds)',{exact:true}).blur();
     await expect(send).toBeEnabled();
     await expect(page.getByRole('checkbox',{name:/accept the crop/i})).toHaveCount(0);
     await expect(page.getByRole('button',{name:'Create compatible copy',exact:true})).toHaveCount(0);
    }
   }
  };
  const runOriginalVideoPlan=async()=>{
   await page.getByLabel('Model',{exact:true}).selectOption('video-ltx25');
   await page.getByLabel('Reference image',{exact:true}).selectOption(state.copy_id);
   // Ensure an actual format change establishes the raw parameter key order
   // before restoring the App's version2 chat intent for an idempotent replay.
   await page.getByLabel('Video resolution',{exact:true}).selectOption('720p');
   await page.getByLabel('Video resolution',{exact:true}).selectOption('480p');
   await page.getByLabel('Video aspect ratio',{exact:true}).selectOption('16:9');
   // Selecting the model resets its raw parameters. Reapply and assert the
   // intended30seconds after the final model/format choices, before Send.
   await page.getByLabel('Duration (seconds)',{exact:true}).fill('30');await page.getByLabel('Duration (seconds)',{exact:true}).blur();
   await expect(page.getByLabel('Duration (seconds)',{exact:true})).toHaveValue('30');
   await page.getByLabel('Prompt',{exact:true}).fill(videoPrompt);
   if(resuming){
    const parameters={resolution:'480p',aspect_ratio:'16:9',width:854,height:480,duration_seconds:30};
    const key=JSON.stringify({chatID:state.chat_id,prompt:videoPrompt,group:'video',capabilityID:'video-ltx25',difficulty:'standard',
     parameters,lyrics:'',style:'',conditioning:{...emptyConditioning(),reference:state.copy_id},assets:[]});
    await page.evaluate(({user,workspace,chatID,key,idempotency,turnID})=>{
     sessionStorage.setItem(`tulshe:chat-turn:${user}:${workspace}:${chatID}`,JSON.stringify({version:2,key,idempotency,turnID}));
    },{user,workspace,chatID:state.chat_id,key,idempotency:attestation.turn_idempotency_key,turnID:attestation.turn_id});
    save({restored_original_turn_intent_sha256:hash(key)});
   }
   const planned=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/video-plans'&&response.request().method()==='POST');
   save({planning_intent:true,planning_intent_at:new Date().toISOString(),prompt_sha256:hash(videoPrompt)});
   await expect(send).toBeEnabled();await send.click();check((await planned).ok(),'Original video plan failed; do not repeat.');
   const planningDeadline=Date.now()+900000;let ready:any;
   do{
    ready=await read('/v1/video-plans/'+state.plan_id);record('latest_plan',ready);
    if(ready.state==='ready')break;
    if(['blocked','failed','uncertain','cancelled','expired'].includes(ready.state)){
     record('terminal_plan',ready);save({planning_terminal_without_generation:true});
     throw new Error('The original video proposal is terminal '+ready.state+'. Retain its budget/critic evidence; do not approve, retry or submit a replacement.');
    }
    await page.waitForTimeout(2000);
   }while(Date.now()<planningDeadline);
   record('ready_plan',ready);
   await expect(page.getByRole('heading',{name:'Your video proposal is ready',exact:true})).toBeVisible({timeout:30000});
   check(ready.state==='ready'&&ready.proposal?.context.kind==='creative'&&ready.proposal.sources.length===0&&ready.proposal.verified_facts.length===0
     &&ready.budget.max_credits===120&&ready.budget.model_calls_used<=6&&ready.budget.charged_credits+ready.budget.reserved_credits<=120,
     'Creative proposal or bounded planning budget differs.');
   if(state.intent_variant==='after-compiler-fix-v1')check(!ready.proposal.compiled_prompt.includes('The view cuts to '),
    'The corrected continuous-shot compiler reintroduced the known camera cut.');
   check(ready.output_format?.width===854&&ready.output_format?.height===480&&ready.output_format?.resolution==='480p'
     &&ready.proposal.scenes.reduce((total:number,scene:any)=>total+scene.duration_seconds,0)===30,'Planned format/duration differs.');
   const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST',{timeout:900000});
   save({generation_intent:true,generation_intent_at:new Date().toISOString()});
   await page.getByRole('region',{name:'Video scene proposal',exact:true}).getByRole('button',{name:'Approve and create',exact:true}).click();
   check((await admitted).ok(),'Original video admission failed; recover without repeating.');
  };
  if(!observe&&!resuming){
   await page.getByRole('button',{name:'New chat',exact:true}).first().click();
   if(smoke||video){
    await chooseTask('Create video');
    const published=feed.capabilities.filter((item:any)=>['video-ltx25','video-wan22'].includes(item.id));
    check(published.length===2,'Both reviewed video models must be published.');
    for(const cap of published){
     check(cap.route==='native-story-video'&&cap.external===false&&(cap.available||canPrepare(cap)),'Video model is neither available nor preparable.');
     await page.getByLabel('Model',{exact:true}).selectOption(cap.id);
     await page.getByLabel('Duration (seconds)',{exact:true}).fill('30');await page.getByLabel('Duration (seconds)',{exact:true}).blur();
     await page.getByLabel('Prompt',{exact:true}).fill(videoPrompt);
     await expect(send).toBeEnabled();
     await expect(page.getByLabel('Duration (seconds)',{exact:true})).toHaveValue('30');
    }
    save({prompt_only_30_second_controls_verified:published.map((item:any)=>item.id)});
    if(smoke){check(!state.blocked_request&&Object.keys(counts).every(key=>key==='login'),'Read-only smoke attempted mutation.');save({browser_passed:true});return;}
    await page.getByLabel('Model',{exact:true}).selectOption('video-ltx25');
    if(videoRun){
     const cap=published.find((item:any)=>item.id==='video-ltx25');
     for(const[key,value]of Object.entries({release_id:state.expected_release,runtime_image_digest:state.expected_image,
       checkpoint_digest:state.expected_checkpoint,adapter_digest:state.expected_adapter}))check(cap[key]===value,'Video pin differs: '+key);
     check(cap.price_credits===225,'Only the225credit LTX profile is authorized.');
     const sibling=await siblingBalance(),wallet=await read('/v1/billing/credits');check(wallet.held_credits===sibling.hold&&wallet.available_credits>=345,'Need345 existing credits and only the acknowledged sibling hold.');
     save({capability:cap,price_version:feed.price_version,wallet_before:wallet,sibling_before:sibling,price_credits:225,initial_can_prepare:canPrepare(cap)});
    }
   }else{
    await chooseTask('Create image');
    await expect(page.getByLabel('Model',{exact:true})).toHaveValue('auto');
    const cap=feed.capabilities.find((item:any)=>item.id==='image-flux-klein-edit');
    check(cap&&(cap.available===true||canPrepare(cap))&&cap.route==='native-diffusers-image'&&cap.external===false,'The pinned native one-reference model must be ready or explicitly preparable.');
    for(const[key,value]of Object.entries({release_id:state.expected_release,runtime_image_digest:state.expected_image,
      checkpoint_digest:state.expected_checkpoint,conditioning_adapter_digest:state.expected_adapter}))check(cap[key]===value,'Image pin differs: '+key);
    check(Number.isSafeInteger(cap.price_credits)&&cap.price_credits>0&&cap.price_credits<=150,'The image price must be positive and within150credits.');
    const sibling=await siblingBalance(),wallet=await read('/v1/billing/credits');check(wallet.held_credits===sibling.hold&&wallet.available_credits>=150,'Need150 existing credits and only the acknowledged sibling hold.');
    save({capability:cap,price_version:feed.price_version,wallet_before:wallet,sibling_before:sibling,price_credits:cap.price_credits,initial_can_prepare:canPrepare(cap)});
   }
   const fixture=readFileSync(state.input_fixture);
   check(fixture.length<5*1024**2,'One bounded upload part is required.');
   save({mutation_intent:true,mutation_intent_at:new Date().toISOString(),fixture_sha256:hash(fixture),fixture_size:fixture.length});
   const completed=page.waitForResponse(response=>/^\/v1\/assets\/[^/]+\/complete$/.test(new URL(response.url()).pathname)&&response.request().method()==='POST');
   await page.getByLabel('Attach a file',{exact:true}).setInputFiles(state.input_fixture);
   check((await completed).ok(),'Original source upload failed; do not repeat.');
   await expect.poll(async()=>state.asset_id?(await read('/v1/assets/'+state.asset_id)).state:null,{timeout:90000}).toBe('ready');
   const original=await read('/v1/assets/'+state.asset_id);record('original_source',original);
   check(original.sha256===state.fixture_sha256&&original.size_bytes===state.fixture_size,'Original source changed.');
   await expect.poll(()=>state.copy_id??null,{timeout:120000}).not.toBeNull();
   await expect.poll(async()=>(await read('/v1/assets/'+state.copy_id)).state,{timeout:120000}).toBe('ready');
   const copy=await read('/v1/assets/'+state.copy_id);record('normalized_copy',copy);save({normalized_copy:copy});
   verifyCopy(original,copy);
   if(video){
    await verifyVideoFormats();
    const unchanged=await read('/v1/assets/'+state.asset_id);check(unchanged.sha256===original.sha256&&unchanged.mime_type==='image/jpeg','Normalization modified the original.');
    check(counts.copy===1&&!counts.quote&&!counts.job&&!counts.turn&&!state.blocked_request,'Copy or submission count differs.');
    await page.screenshot({path:join(dirname(path),'automatic-video-framing.png')});
    save({automatic_copy_verified:true,reference_30_second_controls_verified:true,tested_format_count:12});
    if(!videoRun){save({browser_passed:true,native_30_second_inference_exercised:false});return;}
    await runOriginalVideoPlan();
   }else{
   // Attaching one image while Auto is selected must resolve the editing model
   // without asking the user to find a separate model or a second reference.
   await expect(page.getByLabel('Reference image',{exact:true})).toHaveValue(state.copy_id);
   await expect(page.getByLabel('Model',{exact:true})).toHaveValue('auto');
   await page.getByLabel('Prompt',{exact:true}).fill(prompt);await expect(send).toBeEnabled();
   const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST',{timeout:120000});
   save({generation_intent:true,prompt_sha256:hash(prompt)});await send.click();
   check((await admitted).ok(),'Original image admission failed; recover it without repeating.');
   }
  }else{
   await page.goto(origin+'/#/create/'+state.chat_id);save({[resuming?'resuming_original_unsubmitted_case':'observation_only']:true});
   if(resuming){
    await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
    const detail=await read('/v1/chats/'+state.chat_id);
    check(detail.turns?.length===1&&detail.turns[0].id===attestation.turn_id&&detail.turns[0].prompt===videoPrompt&&!detail.turns[0].job_id,'The original unsubmitted turn changed.');
    const original=await read('/v1/assets/'+state.asset_id),copy=await read('/v1/assets/'+state.copy_id);verifyCopy(original,copy);
    record('resume_original_source',original);record('resume_normalized_copy',copy);
    const cap=feed.capabilities.find((value:any)=>value.id==='video-ltx25');
    check(cap&&(cap.available||canPrepare(cap))&&cap.price_credits===225,'The original native LTX profile is unavailable.');
    for(const[key,value]of Object.entries({release_id:state.expected_release,runtime_image_digest:state.expected_image,
      checkpoint_digest:state.expected_checkpoint,adapter_digest:state.expected_adapter}))check(cap[key]===value,'Resumed native pin differs: '+key);
    const sibling=await siblingBalance(),wallet=await read('/v1/billing/credits');
    check(wallet.held_credits===sibling.hold&&wallet.available_credits>=345,'Need the original345credit budget with only acknowledged sibling holds.');
    save({capability:cap,price_version:feed.price_version,wallet_before:wallet,sibling_before:sibling,initial_can_prepare:canPrepare(cap),normalized_copy:copy});
    await runOriginalVideoPlan();
   }
   if(state.mode==='video-controls'){
    await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
    await chooseTask('Create video');await page.getByLabel('Model',{exact:true}).selectOption('video-ltx25');
    const original=await read('/v1/assets/'+state.asset_id),copy=await read('/v1/assets/'+state.copy_id);
    verifyCopy(original,copy);record('observed_original_source',original);record('observed_normalized_copy',copy);
    await verifyVideoFormats();
    const unchanged=await read('/v1/assets/'+state.asset_id);check(unchanged.sha256===state.fixture_sha256,'Original upload changed after controls inspection.');
    check(Object.keys(counts).every(kind=>['login','open'].includes(kind))&&counts.login===1&&counts.open===1
      &&state.browser_mutations.copy===1&&!state.browser_mutations.quote&&!state.browser_mutations.job&&!state.browser_mutations.plan
      &&!state.blocked_request,'Observation repeated or attempted a source/paid mutation.');
    await page.screenshot({path:join(process.env.TULSHE_COMPOSER_REFERENCE_REPORT_DIRECTORY??dirname(path),'automatic-video-framing.png')});
    save({browser_passed:true,automatic_copy_verified:true,reference_30_second_controls_verified:true,tested_format_count:12,
      native_30_second_inference_exercised:false,controls_observation_passed:true,controls_observed_at:new Date().toISOString()});return;
   }
  }
  const answer=page.getByRole('article',{name:'Assistant response 1',exact:true}),ring=answer.getByRole('progressbar');
  const deadline=Date.now()+(videoRun?6000000:1500000);let job:any;
  do{
   job=await read('/v1/jobs/'+state.job_id);
   if(videoRun&&await ring.count()){
    const circular=await ring.evaluate(element=>{const pulse=element.querySelector('.video-progress-pulse');return{percent:element.getAttribute('aria-valuenow'),
     circles:element.querySelectorAll('svg circle').length,animation:pulse?{name:getComputedStyle(pulse).animationName,state:getComputedStyle(pulse).animationPlayState}:null};});
    if(circular.percent==='100')check((await read('/v1/jobs/'+state.job_id)).state==='completed','Progress100appeared before canonical completion.');
    else if(!['completed','partial','failed','cancelled'].includes(job.state)&&!state.processing_circle_observed){
     check(circular.circles>=2&&circular.animation?.name!=='none'&&circular.animation?.state==='running','Active circular progress is missing.');
     save({processing_circle_observed:true,circle_animation:circular.animation});
    }
   }
   if(['completed','partial','failed','cancelled'].includes(job.state))break;
   await page.waitForTimeout(1000);
  }while(Date.now()<deadline);
  record('terminal_job',job);check(job.state==='completed','Original generation did not complete; retain original attempt.');
  check(job.quote_id===state.quote_id&&job.charge_state==='settled'&&job.charged_credits===state.price_credits&&job.released_credits===0,'Settlement differs.');
  const asset=job.result?.assets?.[0],source=state.normalized_copy;
  check(asset&&job.result.assets.length===1&&asset.synthetic===false,'One original native output is required.');
  if(videoRun){
   const reference=asset.source_assets?.find((item:any)=>item.role==='reference');
   check(asset.mime_type==='video/mp4'&&asset.capability_id==='video-ltx25'&&asset.width===854&&asset.height===480
    &&asset.frame_count===720&&asset.frame_rate===24&&asset.duration_ms===30000&&asset.original_sources_unchanged===true
    &&reference?.asset_id===state.copy_id&&reference.sha256===source.sha256
    &&asset.conditioning_refs?.duration_ms===30000&&asset.conditioning_refs.reference?.asset_id===state.copy_id
    &&asset.output_geometry_policy==='native-64-grid-center-crop-no-rescale','Native30second video provenance differs.');
   check(state.processing_circle_observed===true,'Active circular progress was not observed.');
   await expect(ring).toHaveAttribute('aria-valuenow','100',{timeout:30000});
   check(await ring.locator('.video-progress-pulse').count()===0,'Completion circle is still spinning.');
   const preview=answer.getByLabel('Generated video preview',{exact:true});
   await expect.poll(()=>preview.evaluate((element:HTMLVideoElement)=>element.readyState),{timeout:30000}).toBeGreaterThanOrEqual(1);
   const metadata=await preview.evaluate((element:HTMLVideoElement)=>({width:element.videoWidth,height:element.videoHeight,duration:element.duration}));
   check(metadata.width===854&&metadata.height===480&&Math.abs(metadata.duration-30)<.08,'Browser video dimensions or duration differ.');
   await preview.evaluate(async(element:HTMLVideoElement)=>{element.muted=true;element.playbackRate=1;await element.play();});
   await expect.poll(()=>preview.evaluate((element:HTMLVideoElement)=>element.ended),{timeout:45000}).toBe(true);
   const downloaded=page.waitForEvent('download');await answer.getByRole('button',{name:'Get download',exact:true}).click();
   const bytes=readFileSync((await(await downloaded).path())!);check(hash(bytes)===asset.sha256&&bytes.length===asset.size_bytes,'Video download differs.');
   writeFileSync(join(dirname(path),'download.mp4'),bytes,{mode:0o600});
   const plan=await read('/v1/video-plans/'+state.plan_id),wallet=await read('/v1/billing/credits');record('settled_plan',plan);
   check(plan.budget.model_calls_used<=6&&plan.budget.reserved_credits===0&&plan.budget.charged_credits<=120,'Final planning budget differs.');
   const sibling=await siblingBalance();
   check(wallet.held_credits===sibling.hold&&state.wallet_before.available_credits-wallet.available_credits===225+plan.budget.charged_credits+sibling.consumed-state.sibling_before.consumed,'Video wallet delta differs.');
   const original=await read('/v1/assets/'+state.asset_id);check(original.sha256===state.fixture_sha256,'OriginalJPEGchanged.');
   const expectedCounts=observe?(state.unsubmitted_resume_intent?state.resume_browser_mutations:state.browser_mutations):counts;
   const requiredKinds=state.unsubmitted_resume_intent?['login','open','turn','plan','approval','quote','job']:
    ['login','chat','upload','part-url','part-put','complete','copy','turn','plan','approval','quote','job'];
   check(requiredKinds.every(kind=>expectedCounts[kind]===1)
     &&(!state.unsubmitted_resume_intent||state.original_turn_replayed===true)
     &&(expectedCounts.preparation??0)===(state.initial_can_prepare?1:0)&&!blocked()&&state.quote_verified&&state.approval_verified,
     'Original video request counts differ.');
   if(state.preparation_id){const prep=await read('/v1/model-preparations/'+state.preparation_id);record('settled_preparation',prep);check(prep.state==='ready'&&prep.generation_calls===0&&prep.credits_reserved===0,'Preparation differs.');}
   await answer.screenshot({path:join(dirname(path),'completed-30-second-reference-video.png')});
   save({browser_passed:true,native_30_second_inference_exercised:true,browser_media:metadata,manifest:asset,wallet_after:wallet,sibling_after:sibling,
     normal_speed_full_playback:true,download_sha256_verified:true,circle_completed_100:true,canonical_decode_and_ledger_audit_pending:true,finished_at:new Date().toISOString()});return;
  }
  check(asset.mime_type==='image/png'&&asset.capability_id==='image-flux-klein-edit'&&asset.reference_asset_id===state.copy_id&&asset.reference_source_sha256===source.sha256
   &&asset.reference_width===(source.technical?.width??source.manifest?.width)&&asset.reference_height===(source.technical?.height??source.manifest?.height),'Native single-reference output provenance differs.');
  const image=page.getByRole('img',{name:'Generated image result',exact:true});
  await expect(image).toBeVisible({timeout:30000});
  await expect.poll(()=>image.evaluate((element:HTMLImageElement)=>element.complete&&element.naturalWidth>0),{timeout:30000}).toBe(true);
  const rendered=await image.evaluate((element:HTMLImageElement)=>({width:element.naturalWidth,height:element.naturalHeight}));
  check(rendered.width===asset.width&&rendered.height===asset.height,'Browser decoded dimensions differ.');
  const downloaded=page.waitForEvent('download');await answer.getByRole('button',{name:'Get download',exact:true}).click();
  const bytes=readFileSync((await(await downloaded).path())!);check(hash(bytes)===asset.sha256&&bytes.length===asset.size_bytes,'Download integrity differs.');
  writeFileSync(join(dirname(path),'download.png'),bytes,{mode:0o600});
  const sibling=await siblingBalance(),wallet=await read('/v1/billing/credits');check(wallet.held_credits===sibling.hold&&state.wallet_before.available_credits-wallet.available_credits===state.price_credits+sibling.consumed-state.sibling_before.consumed,'Wallet delta differs.');
  const original=await read('/v1/assets/'+state.asset_id);check(original.sha256===state.fixture_sha256,'Source mutated.');
  const originalCounts=observe?state.browser_mutations:counts;
  check(['login','chat','upload','part-url','part-put','complete','copy','turn','quote','job'].every(kind=>originalCounts[kind]===1)
   &&(originalCounts.preparation??0)===(state.initial_can_prepare?1:0)
   &&!state.blocked_request&&state.quote_verified,'Original finite request counts differ.');
  if(state.preparation_id){const prep=await read('/v1/model-preparations/'+state.preparation_id);record('settled_preparation',prep);check(prep.state==='ready'&&prep.generation_calls===0&&prep.credits_reserved===0,'Preparation differs.');}
  check(!observe||Object.keys(counts).every(key=>['login','open'].includes(key)),'Observation repeated a mutation.');
  await answer.screenshot({path:join(dirname(path),'single-reference-image.png')});
  save({browser_passed:true,wallet_after:wallet,sibling_after:sibling,manifest:asset,browser_image:rendered,download_sha256_verified:true,
   canonical_decode_and_ledger_audit_pending:true,finished_at:new Date().toISOString()});
 }finally{await context.close();}
});
