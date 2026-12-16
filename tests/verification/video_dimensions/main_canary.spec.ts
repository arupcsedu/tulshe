/** Actual main web. One deliberate planning intent and one video admission. */
import {test,expect} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname,join} from 'node:path';
import {canPrepare} from '../../../apps/web/src/modelPreparation';

const origin='http://localhost:5173',api='http://localhost:8000';
const sha=(value:string|Buffer)=>createHash('sha256').update(value).digest('hex');
function check(value:unknown,message:string):asserts value{if(!value)throw new Error(message);}
const profiles={
 'video-ltx25':{release:'ltx25-formats-49b093a3-v2',preparation:'ltx25-formats-v2',format:{resolution:'720p',aspect_ratio:'9:16',width:720,height:1280,native_width:768,native_height:1280,crop_x:24,crop_y:0}},
 'video-wan22':{release:'wan22-ti2v-formats-921dbaf3-v2',preparation:'wan22-ti2v-formats-v2',format:{resolution:'1080p',aspect_ratio:'16:9',width:1920,height:1080,native_width:1920,native_height:1088,crop_x:0,crop_y:4}},
}as const;
test('actual main selected native format binds dimensions, completes one circular progress indicator, plays and downloads',async({browser})=>{
 test.skip(process.env.TULSHE_VIDEO_DIMENSIONS_MAIN_CANARY!=='1','Opt-in actual-main single-intent canary only.');
 test.setTimeout(1800000);
 const statepath=process.env.TULSHE_VIDEO_DIMENSIONS_CANARY_STATE!;
 const state=JSON.parse(readFileSync(statepath,'utf8')),input=JSON.parse(readFileSync(state.input_fixture,'utf8'));
 const capabilityID=state.capability_id??'video-ltx25';check(typeof capabilityID==='string'&&Object.hasOwn(profiles,capabilityID),'Only the two reviewed capabilities are accepted.');
 const profile=profiles[capabilityID as keyof typeof profiles],wanted=profile.format;
 check(state.expected_release===profile.release,'The retained release does not match this capability.');
 const inputParameters={duration_seconds:1,resolution:wanted.resolution,aspect_ratio:wanted.aspect_ratio,width:wanted.width,height:wanted.height,seed:42};
 check(input.parameters&&Object.keys(input.parameters).length===6&&Object.entries(inputParameters).every(([key,value])=>input.parameters[key]===value),'Only the exact reviewed per-capability fixture may run.');
 const observe=process.env.TULSHE_VIDEO_DIMENSIONS_OBSERVE_ONLY==='1',smoke=process.env.TULSHE_VIDEO_DIMENSIONS_SMOKE_ONLY==='1';
 const save=(patch:Record<string,unknown>)=>{Object.assign(state,patch);writeFileSync(statepath,JSON.stringify(state,null,2)+'\n',{mode:0o600});};
 check(observe?typeof state.job_id==='string':!state.planning_intent&&!state.generation_intent,'A retained paid intent cannot be repeated.');
 const context=await browser.newContext({reducedMotion:'no-preference'}),counts:Record<string,number>={};
 const record=(key:string,value:unknown)=>save({receipts:{...state.receipts,[key]:value}});
 const allowed=new Set([origin,api]);
 await context.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),method=request.method(),path=url.pathname;
  if(['blob:','data:'].includes(url.protocol))return route.continue();
  if(!allowed.has(url.origin)){save({unexpected_external_request:true});return route.abort('blockedbyclient');}
  if(!['GET','HEAD','OPTIONS'].includes(method)){
   const kind=method==='POST'&&path==='/v1/auth/dev-session'?'login':method==='POST'&&path==='/v1/chats'?'chat':
    method==='POST'&&/^\/v1\/chats\/[^/]+\/turns$/.test(path)?'turn':method==='POST'&&/^\/v1\/chats\/[^/]+\/open$/.test(path)?'open':
    method==='POST'&&path==='/v1/video-plans'?'plan':method==='POST'&&/^\/v1\/video-plans\/[^/]+\/approve$/.test(path)?'approval':
    method==='POST'&&path==='/v1/quotes'?'quote':method==='POST'&&path==='/v1/jobs'?'job':method==='POST'&&path==='/v1/model-preparations'?'preparation':null;
   if(!kind||smoke&&!['login'].includes(kind)||observe&&!['login','open'].includes(kind)){
    save({blocked_mutation:method+' '+path});return route.abort('blockedbyclient');
   }
   counts[kind]=(counts[kind]??0)+1;save({[observe?'observation_browser_mutations':'browser_mutations']:{...counts}});
   if(counts[kind]>1){save({duplicate_mutation_blocked:kind});return route.abort('blockedbyclient');}
   if(kind==='open'&&path!==`/v1/chats/${state.chat_id}/open`){save({unexpected_chat_open:true});return route.abort('blockedbyclient');}
   if(['chat','turn','plan'].includes(kind)&&!state.planning_intent||['approval','quote','job','preparation'].includes(kind)&&!state.generation_intent){
    save({unrecorded_intent_blocked:kind});return route.abort('blockedbyclient');
   }
   if(kind==='plan'||kind==='quote'){
    const body=request.postDataJSON();
    if(!Object.entries(input.parameters).every(([key,value])=>body.parameters?.[key]===value)||body.capability_id!==capabilityID){
     save({invalid_request_binding:kind});return route.abort('blockedbyclient');
    }
    const source=kind==='plan'?body:body.input;
    if(source?.reference_asset_id||source?.master_asset_id||source?.asset_ids?.length||source?.attachment_ids?.length||kind==='plan'&&body.prompt!==input.prompt){
     save({unexpected_source_binding:kind});return route.abort('blockedbyclient');
    }
    if(kind==='quote'){
     if(body.video_plan_id!==state.plan_id||body.chat_id!==state.chat_id){save({invalid_request_binding:'quote owner/plan'});return route.abort('blockedbyclient');}
     // Validate actual quote terms before App receives its response and can
     // automatically submit a job. A rejected quote never reaches admission.
     const upstream=await route.fetch({maxRedirects:0,timeout:30000});
     if(!upstream.ok())return route.fulfill({response:upstream});
     const quote=await upstream.json();record('gated_quote',quote);
     const expected={...input.parameters,num_inference_steps:state.capability.parameters.num_inference_steps.default};
     const pins={capability_id:capabilityID,route:'native-story-video',release_id:state.expected_release,
      runtime_image_digest:state.expected_image,checkpoint_digest:state.expected_checkpoint,adapter_digest:state.expected_adapter};
     if(quote.max_credits!==225||quote.price_version!==state.price_version||!Object.entries(pins).every(([key,value])=>quote[key]===value)
      ||!quote.parameters||Object.keys(quote.parameters).length!==Object.keys(expected).length
      ||!Object.entries(expected).every(([key,value])=>quote.parameters[key]===value)
      ||quote.input?.prompt!==state.receipts.ready_plan.proposal.compiled_prompt||quote.input?.asset_ids?.length
      ||quote.input?.attachment_ids?.length||quote.input?.reference_asset_id||quote.input?.master_asset_id){
      save({quote_terms_rejected:true});return route.abort('blockedbyclient');
     }
     save({quote_verified_before_admission:true,verified_quote_id:quote.id});
     return route.fulfill({response:upstream});
    }
   }
   if(kind==='job'&&(!state.quote_verified_before_admission||request.postDataJSON().quote_id!==state.verified_quote_id)){
    save({unverified_quote_admission_blocked:true});return route.abort('blockedbyclient');
   }
   if(['chat','turn','plan','job','preparation'].includes(kind)&&!request.headers()['idempotency-key'])return route.abort('blockedbyclient');
   if(kind==='approval'){
    const body=request.postDataJSON(),ready=state.receipts.ready_plan;
    if(body.prompt!==ready.proposal.compiled_prompt||body.draft_sha256!==ready.draft_sha256){save({invalid_approval_binding:true});return route.abort('blockedbyclient');}
    const upstream=await route.fetch({maxRedirects:0,timeout:30000});if(!upstream.ok())return route.fulfill({response:upstream});
    const approved=await upstream.json();record('gated_approved_plan',approved);
    if(approved.id!==state.plan_id||approved.capability_id!==capabilityID||approved.state!=='approved'||approved.approved_prompt!==body.prompt
     ||!Object.entries(wanted).every(([key,value])=>approved.output_format?.[key]===value)){
     save({invalid_approval_binding:true});return route.abort('blockedbyclient');
    }
    save({approval_verified_before_preparation:true});return route.fulfill({response:upstream});
   }
   if(kind==='preparation'){
    const body=request.postDataJSON();
    if(!state.initial_can_prepare||!state.approval_verified_before_preparation||Object.keys(body).length!==1||body.capability_id!==capabilityID
     ||state.capability.preparation?.profile_id!==profile.preparation){save({invalid_preparation_binding:true});return route.abort('blockedbyclient');}
    save({preparation_intent:true,preparation_key:request.headers()['idempotency-key'],preparation_intent_at:new Date().toISOString()});
    const upstream=await route.fetch({maxRedirects:0,timeout:30000});if(!upstream.ok())return route.fulfill({response:upstream});
    const receipt=await upstream.json();record('original_preparation',receipt);
    if(receipt.capability_id!==capabilityID||receipt.workspace_id!=='workspace_alpha'||receipt.profile_id!==profile.preparation
     ||receipt.generation_calls!==0||receipt.credits_reserved!==0||!/^prepare_[a-f0-9]{32}$/.test(receipt.id)){
     save({invalid_preparation_binding:true});return route.abort('blockedbyclient');
    }
    save({preparation_id:receipt.id,preparation_acknowledged:true});return route.fulfill({response:upstream});
   }
  }
  return route.continue();
 });
 try{
  const page=await context.newPage();page.setDefaultTimeout(20000);
  page.on('response',async response=>{
   const path=new URL(response.url()).pathname,method=response.request().method();
   if(method==='GET'&&state.preparation_id&&path==='/v1/model-preparations/'+state.preparation_id&&response.ok()){
    try{const receipt=await response.json();record('latest_preparation',receipt);}catch{save({receipt_capture_interrupted:true});}return;
   }
   if(method!=='POST'||!response.ok()||!['/v1/chats','/v1/video-plans','/v1/quotes','/v1/jobs'].includes(path)&&!/^\/v1\/video-plans\/[^/]+\/approve$/.test(path))return;
   try{const body=await response.json();record(path,body);if(path==='/v1/jobs'&&typeof body.id==='string')save({job_id:body.id});
    if(path==='/v1/chats'&&typeof body.id==='string')save({chat_id:body.id,project_id:body.project_id});
    if(path==='/v1/video-plans'&&typeof body.id==='string')save({plan_id:body.id});
   }catch{save({receipt_capture_interrupted:true});}
  });
  await page.goto(origin);
  await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
  const login=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/auth/dev-session'&&response.request().method()==='POST');
  await page.getByRole('button',{name:/^Alice /}).click();check((await login).ok(),'Alice login failed.');
  const identityResponse=await page.request.get(api+'/v1/me',{maxRedirects:0});check(identityResponse.ok(),'Identity read failed.');
  const identity=await identityResponse.json();check(identity.user.id==='user_alice','Unexpected account.');
  await expect(page.getByRole('button',{name:'History',exact:true})).toBeVisible();
  const chooser=page.getByRole('button',{name:'Choose workspace',exact:true});await chooser.click();
  await page.getByLabel('Switch workspace',{exact:true}).selectOption('workspace_alpha');
  const headers={'X-Workspace-ID':'workspace_alpha'};
  const read=async(path:string)=>{const response=await page.request.get(api+path,{headers,maxRedirects:0});check(response.ok(),'Read rejected: '+path);return response.json();};
  const feed=await read('/v1/capabilities'),published=feed.capabilities.find((value:any)=>value.id===capabilityID);
  const cap=observe?state.capability:published;
  check(cap&&(observe||cap.available===true||canPrepare(cap,input.parameters))&&cap.route==='native-story-video'&&cap.external===false&&cap.qualified===false,'The reviewed local engineering capability is neither available nor explicitly preparable.');
  for(const[key,value]of Object.entries({release_id:state.expected_release,runtime_image_digest:state.expected_image,checkpoint_digest:state.expected_checkpoint,adapter_digest:state.expected_adapter}))check(cap[key]===value,'Deployed pin mismatch: '+key);
  check(cap.price_credits===225,'Unexpected video price.');
  if(observe)save({observation_capability:published,observation_price_version:feed.price_version});
  else save({capability:cap,price_version:feed.price_version,initial_can_prepare:canPrepare(cap,input.parameters),initial_available:cap.available===true});
  if(!observe){
   await page.getByRole('button',{name:'New chat',exact:true}).first().click();
   await page.getByRole('button',{name:'Add files and tools',exact:true}).click();await page.getByRole('menuitemradio',{name:'Create video',exact:true}).click();
   await page.getByLabel('Model',{exact:true}).selectOption(cap.id);
   const formats=cap.limits.output_formats;check(Array.isArray(formats)&&formats.length===6,'Six reviewed formats must be published.');
   const seen:string[]=[];
   for(const resolution of['480p','720p','1080p'])for(const aspect of['16:9','9:16']){
    const format=formats.find((value:any)=>value.resolution===resolution&&value.aspect_ratio===aspect);check(format,'Missing published format.');
    await page.getByLabel('Video resolution',{exact:true}).selectOption(resolution);await page.getByLabel('Video aspect ratio',{exact:true}).selectOption(aspect);
    await expect(page.getByRole('region',{name:'Video dimensions',exact:true})).toContainText(`${format.width} × ${format.height}`);seen.push(resolution+' '+aspect);
   }
   save({read_only_formats:seen});check(!counts.chat&&!counts.plan&&!counts.quote&&!counts.job&&!counts.preparation,'Format inspection caused a mutation.');
   if(smoke){
    check(!state.unexpected_external_request&&!state.blocked_mutation&&!state.duplicate_mutation_blocked
     &&!state.unrecorded_intent_blocked&&!state.invalid_request_binding&&!state.unexpected_source_binding
     &&!state.receipt_capture_interrupted&&!state.unexpected_chat_open,'Read-only control inspection attempted an unexpected request.');
    save({read_only_smoke_passed:true});return;
   }
   await page.getByLabel('Video resolution',{exact:true}).selectOption(wanted.resolution);await page.getByLabel('Video aspect ratio',{exact:true}).selectOption(wanted.aspect_ratio);
   await page.getByLabel('Duration (seconds)',{exact:true}).fill('1');await page.getByLabel('Duration (seconds)',{exact:true}).blur();
   await expect(page.getByLabel('Reference image',{exact:true})).toHaveValue('');
   await expect(page.getByLabel('Master audio',{exact:true})).toHaveValue('');
   await page.getByLabel('Prompt',{exact:true}).fill(input.prompt);
   const wallet=await read('/v1/billing/credits');check(wallet.available_credits>=345&&wallet.held_credits===0,'Need345 existing credits and no other hold. Never fund automatically.');save({wallet_before:wallet});
   const planned=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/video-plans'&&response.request().method()==='POST');
   save({planning_intent:true,prompt_sha256:sha(input.prompt),accepted_parameters:input.parameters,submitted_at:new Date().toISOString()});
   await page.getByRole('main').getByRole('button',{name:'Send',exact:true}).click();
   const planningResponse=await planned;check(planningResponse.ok(),'Original planning admission failed. Do not retry.');
   const createdPlan=await planningResponse.json();save({plan_id:createdPlan.id});record('created_plan',createdPlan);
   await expect(page.getByRole('heading',{name:'Your video proposal is ready',exact:true})).toBeVisible({timeout:900000});
   const ready=await read('/v1/video-plans/'+state.plan_id);record('ready_plan',ready);
   check(ready.state==='ready'&&ready.proposal?.context.kind==='creative'&&ready.proposal.sources.length===0&&ready.proposal.verified_facts.length===0,'Canary must remain a fictional, source-free scene.');
   check(ready.budget.max_credits===120&&ready.budget.model_calls_used<=6&&ready.budget.charged_credits+ready.budget.reserved_credits<=120,'Planning budget exceeded.');
   const format=formats.find((value:any)=>value.resolution===wanted.resolution&&value.aspect_ratio===wanted.aspect_ratio);
   check(Object.entries(wanted).every(([key,value])=>format[key]===value),'The reviewed native delivery geometry differs.');
   check(Object.keys(format).every(key=>ready.output_format?.[key]===format[key]),'Frozen proposal format differs.');
   const proposal=page.getByRole('region',{name:'Video scene proposal',exact:true});await expect(proposal).toContainText(`${wanted.width} × ${wanted.height}`);
   const approved=page.waitForResponse(response=>/^\/v1\/video-plans\/[^/]+\/approve$/.test(new URL(response.url()).pathname)&&response.request().method()==='POST');
   const quoted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST',{timeout:1500000});
   const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST',{timeout:1500000});
   save({generation_intent:true,generation_intent_at:new Date().toISOString()});await proposal.getByRole('button',{name:'Approve and create',exact:true}).click();
   const approvalResponse=await approved;check(approvalResponse.ok(),'Original approval rejected. Do not repeat.');record('approved_plan',await approvalResponse.json());
   const quoteResponse=await quoted;check(quoteResponse.ok(),'Original quote rejected.');const quote=await quoteResponse.json();record('accepted_quote',quote);
   check(quote.max_credits===225&&quote.capability_id===cap.id&&quote.release_id===cap.release_id&&quote.route===cap.route,'Quote terms differ.');
   check(Object.entries(input.parameters).every(([key,value])=>quote.parameters[key]===value),'Accepted quote pixels differ.');
   const jobResponse=await admitted;check(jobResponse.ok(),'Original video admission rejected. Never repeat generation.');const job=await jobResponse.json();
   check(typeof job.id==='string'&&job.quote_id===quote.id,'Canonical admission receipt differs.');save({job_id:job.id});record('admitted_job',job);
  }else{
   check(typeof state.chat_id==='string','Original canary chat identity missing.');await page.goto(origin+'/#/create/'+state.chat_id);save({observation_only:true});
  }
  const answer=page.getByRole('article',{name:'Assistant response 1',exact:true}),ring=answer.getByRole('progressbar');
  let job:any;const deadline=Date.now()+1500000;
  do{
   job=await read('/v1/jobs/'+state.job_id);
   if(await ring.count()){
    const circle=await ring.evaluate(element=>{const pulse=element.querySelector('.video-progress-pulse');return{percent:element.getAttribute('aria-valuenow'),circles:element.querySelectorAll('svg circle').length,
     animation:pulse?{name:getComputedStyle(pulse).animationName,state:getComputedStyle(pulse).animationPlayState}:null};});
    if(circle.percent==='100'){const latest=await read('/v1/jobs/'+state.job_id);check(latest.state==='completed','100percent appeared before canonical completion.');}
    else if(!['completed','partial','failed','cancelled'].includes(job.state)){
     check(circle.circles>=2,'Circular SVG progress missing.');
     if(!state.processing_circle_observed){
      const animation=circle.animation;
      check(animation&&animation.name!=='none'&&animation.state==='running','Active circle animation is missing.');
      await answer.screenshot({path:join(dirname(statepath),'processing-circle.png')});save({processing_circle_observed:true,processing_circle_animation:animation});
     }
    }
   }
   if(['completed','partial','failed','cancelled'].includes(job.state))break;
   await page.waitForTimeout(1000);
  }while(Date.now()<deadline);
  record('terminal_job',job);check(job.state==='completed','Original job did not complete; retain original attempt.');
  check(state.processing_circle_observed===true,'Active circular progress was not observed.');
  check(job.charge_state==='settled'&&job.charged_credits===225&&job.released_credits===0,'225credit settlement differs.');
  const asset=job.result?.assets?.[0];check(asset&&job.result.assets.length===1&&asset.synthetic===false&&asset.width===wanted.width&&asset.height===wanted.height&&asset.frame_count===24&&asset.frame_rate===24&&asset.duration_ms===1000,'Exact native output metadata differs.');
  check(Object.entries(wanted).every(([key,value])=>asset[key]===value)&&asset.output_geometry_policy==='native-64-grid-center-crop-no-rescale','Native geometry/crop provenance differs.');
  await expect(ring).toHaveAttribute('aria-valuenow','100',{timeout:30000});
  check(await ring.locator('.video-progress-pulse').count()===0,'Completion circle still has a running pulse.');
  const video=answer.getByLabel('Generated video preview',{exact:true});
  await expect.poll(()=>video.evaluate((element:HTMLVideoElement)=>element.readyState),{timeout:30000}).toBeGreaterThanOrEqual(1);
  const dimensions=await video.evaluate((element:HTMLVideoElement)=>({width:element.videoWidth,height:element.videoHeight,duration:element.duration}));
  check(dimensions.width===wanted.width&&dimensions.height===wanted.height&&Math.abs(dimensions.duration-1)<.08,'Browser metadata differs.');
  await video.evaluate(async(element:HTMLVideoElement)=>{element.muted=true;element.playbackRate=1;await element.play();});
  await expect.poll(()=>video.evaluate((element:HTMLVideoElement)=>element.ended),{timeout:15000}).toBe(true);
  await answer.screenshot({path:join(dirname(statepath),'completed-circle-and-video.png')});
  const download=page.waitForEvent('download');await answer.getByRole('button',{name:'Get download',exact:true}).click();
  const bytes=readFileSync((await(await download).path())!);check(sha(bytes)===asset.sha256&&bytes.length===asset.size_bytes,'Downloaded checksum/size differs.');writeFileSync(state.download_path,bytes,{mode:0o600});
  const plan=await read('/v1/video-plans/'+state.plan_id),wallet=await read('/v1/billing/credits');record('settled_plan',plan);
  check(plan.budget.model_calls_used<=6&&plan.budget.charged_credits<=120&&plan.budget.reserved_credits===0,'Final planning budget differs.');
  check(wallet.held_credits===0&&state.wallet_before.available_credits-wallet.available_credits===225+plan.budget.charged_credits,'Wallet delta differs from one video plus bounded planner.');
  const originalCounts=observe?state.browser_mutations:counts;
  check(['chat','turn','plan','approval','quote','job'].every(kind=>originalCounts[kind]===1),'Exactly one original chat, turn, plan, approval, quote and video POST is required.');
  check((originalCounts.preparation??0)===(state.initial_can_prepare?1:0),'Cold preparation count differs from the published original intent.');
  if(state.initial_can_prepare){
   const receipt=state.receipts.latest_preparation??state.receipts.original_preparation;
   check(state.preparation_acknowledged&&state.preparation_intent&&receipt?.id===state.preparation_id&&receipt.capability_id===capabilityID
    &&receipt.profile_id===profile.preparation&&receipt.state==='ready'&&receipt.generation_calls===0&&receipt.credits_reserved===0,'The one original cold preparation did not become ready.');
  }
  check(!observe||!counts.job&&!counts.plan&&!counts.approval&&!counts.quote&&!counts.preparation,'Observation must never repeat paid or preparation POSTs.');
  check(!state.unexpected_external_request&&!state.blocked_mutation&&!state.duplicate_mutation_blocked&&!state.invalid_request_binding
   &&!state.unrecorded_intent_blocked&&!state.unexpected_source_binding&&!state.receipt_capture_interrupted
   &&!state.quote_terms_rejected&&!state.unverified_quote_admission_blocked&&!state.unexpected_chat_open
   &&!state.invalid_approval_binding&&!state.invalid_preparation_binding&&state.quote_verified_before_admission===true
   &&state.approval_verified_before_preparation===true,'Unexpected or unverifiable request observed.');
  check(await page.getByRole('button',{name:'Review',exact:true}).count()===0,'Unexpected Review button.');
  save({browser_passed:true,browser_media:dimensions,manifest:asset,wallet_after:wallet,normal_speed_full_playback:true,
   'download_sha256_verified':true,'circle_completed_100':true,'canonical_decode_and_ledger_audit_pending':true,finished_at:new Date().toISOString()});
 }finally{await context.close();}
});
