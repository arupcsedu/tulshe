/** Actual main web. One deliberate planning intent and one video admission. */
import {test,expect} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {dirname,join} from 'node:path';

const origin='http://localhost:5173',api='http://localhost:8000';
const sha=(value:string|Buffer)=>createHash('sha256').update(value).digest('hex');
function check(value:unknown,message:string):asserts value{if(!value)throw new Error(message);}
test('actual main LTX720 portrait binds dimensions, completes one circular progress indicator, plays and downloads',async({browser})=>{
 test.skip(process.env.TULSHE_VIDEO_DIMENSIONS_MAIN_CANARY!=='1','Opt-in actual-main single-intent canary only.');
 test.setTimeout(1800000);
 const statepath=process.env.TULSHE_VIDEO_DIMENSIONS_CANARY_STATE!;
 const state=JSON.parse(readFileSync(statepath,'utf8')),input=JSON.parse(readFileSync(state.input_fixture,'utf8'));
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
    method==='POST'&&path==='/v1/quotes'?'quote':method==='POST'&&path==='/v1/jobs'?'job':null;
   if(!kind||smoke&&!['login'].includes(kind)||observe&&!['login','open'].includes(kind)){
    save({blocked_mutation:method+' '+path});return route.abort('blockedbyclient');
   }
   counts[kind]=(counts[kind]??0)+1;save({[observe?'observation_browser_mutations':'browser_mutations']:{...counts}});
   if(counts[kind]>1){save({duplicate_mutation_blocked:kind});return route.abort('blockedbyclient');}
   if(kind==='open'&&path!==`/v1/chats/${state.chat_id}/open`){save({unexpected_chat_open:true});return route.abort('blockedbyclient');}
   if(['chat','turn','plan'].includes(kind)&&!state.planning_intent||['approval','quote','job'].includes(kind)&&!state.generation_intent){
    save({unrecorded_intent_blocked:kind});return route.abort('blockedbyclient');
   }
   if(kind==='plan'||kind==='quote'){
    const body=request.postDataJSON();
    if(!Object.entries(input.parameters).every(([key,value])=>body.parameters?.[key]===value)||body.capability_id!=='video-ltx25'){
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
     const pins={capability_id:'video-ltx25',route:'native-story-video',release_id:state.expected_release,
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
   if(['chat','turn','plan','job'].includes(kind)&&!request.headers()['idempotency-key'])return route.abort('blockedbyclient');
  }
  return route.continue();
 });
 try{
  const page=await context.newPage();page.setDefaultTimeout(20000);
  page.on('response',async response=>{
   const path=new URL(response.url()).pathname,method=response.request().method();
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
  const feed=await read('/v1/capabilities'),cap=feed.capabilities.find((value:any)=>value.id==='video-ltx25');
  check(cap?.available===true&&cap.route==='native-story-video'&&cap.external===false&&cap.qualified===false,'Qualified local engineering LTX capability unavailable.');
  for(const[key,value]of Object.entries({release_id:state.expected_release,runtime_image_digest:state.expected_image,checkpoint_digest:state.expected_checkpoint,adapter_digest:state.expected_adapter}))check(cap[key]===value,'Deployed pin mismatch: '+key);
  check(cap.price_credits===225,'Unexpected video price.');save({capability:cap,price_version:feed.price_version});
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
   save({read_only_formats:seen});check(!counts.chat&&!counts.plan&&!counts.quote&&!counts.job,'Format inspection caused a mutation.');
   if(smoke){save({read_only_smoke_passed:true});return;}
   await page.getByLabel('Video resolution',{exact:true}).selectOption('720p');await page.getByLabel('Video aspect ratio',{exact:true}).selectOption('9:16');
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
   const format=formats.find((value:any)=>value.resolution==='720p'&&value.aspect_ratio==='9:16');
   check(Object.keys(format).every(key=>ready.output_format?.[key]===format[key]),'Frozen proposal format differs.');
   const proposal=page.getByRole('region',{name:'Video scene proposal',exact:true});await expect(proposal).toContainText('720 × 1280');
   const approved=page.waitForResponse(response=>/^\/v1\/video-plans\/[^/]+\/approve$/.test(new URL(response.url()).pathname)&&response.request().method()==='POST');
   const quoted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST');
   const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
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
  const asset=job.result?.assets?.[0];check(asset&&job.result.assets.length===1&&asset.synthetic===false&&asset.width===720&&asset.height===1280&&asset.frame_count===24&&asset.frame_rate===24&&asset.duration_ms===1000,'Exact native output metadata differs.');
  check(asset.resolution==='720p'&&asset.aspect_ratio==='9:16'&&asset.native_width===768&&asset.native_height===1280&&asset.crop_x===24&&asset.crop_y===0&&asset.output_geometry_policy==='native-64-grid-center-crop-no-rescale','Native geometry/crop provenance differs.');
  await expect(ring).toHaveAttribute('aria-valuenow','100',{timeout:30000});
  check(await ring.locator('.video-progress-pulse').count()===0,'Completion circle still has a running pulse.');
  const video=answer.getByLabel('Generated video preview',{exact:true});
  await expect.poll(()=>video.evaluate((element:HTMLVideoElement)=>element.readyState),{timeout:30000}).toBeGreaterThanOrEqual(1);
  const dimensions=await video.evaluate((element:HTMLVideoElement)=>({width:element.videoWidth,height:element.videoHeight,duration:element.duration}));
  check(dimensions.width===720&&dimensions.height===1280&&Math.abs(dimensions.duration-1)<.08,'Browser metadata differs.');
  await video.evaluate(async(element:HTMLVideoElement)=>{element.muted=true;element.playbackRate=1;await element.play();});
  await expect.poll(()=>video.evaluate((element:HTMLVideoElement)=>element.ended),{timeout:15000}).toBe(true);
  await answer.screenshot({path:join(dirname(statepath),'completed-circle-and-video.png')});
  const download=page.waitForEvent('download');await answer.getByRole('button',{name:'Get download',exact:true}).click();
  const bytes=readFileSync((await(await download).path())!);check(sha(bytes)===asset.sha256&&bytes.length===asset.size_bytes,'Downloaded checksum/size differs.');writeFileSync(state.download_path,bytes,{mode:0o600});
  const plan=await read('/v1/video-plans/'+state.plan_id),wallet=await read('/v1/billing/credits');record('settled_plan',plan);
  check(plan.budget.model_calls_used<=6&&plan.budget.charged_credits<=120&&plan.budget.reserved_credits===0,'Final planning budget differs.');
  check(wallet.held_credits===0&&state.wallet_before.available_credits-wallet.available_credits===225+plan.budget.charged_credits,'Wallet delta differs from one video plus bounded planner.');
  check(observe?!counts.job:counts.job===1,'Exactly one original browser job POST is required.');
  check(!state.unexpected_external_request&&!state.blocked_mutation&&!state.duplicate_mutation_blocked&&!state.invalid_request_binding
   &&!state.unrecorded_intent_blocked&&!state.unexpected_source_binding&&!state.receipt_capture_interrupted
   &&!state.quote_terms_rejected&&!state.unverified_quote_admission_blocked&&!state.unexpected_chat_open
   &&state.quote_verified_before_admission===true,'Unexpected or unverifiable request observed.');
  check(await page.getByRole('button',{name:'Review',exact:true}).count()===0,'Unexpected Review button.');
  save({browser_passed:true,browser_media:dimensions,manifest:asset,wallet_after:wallet,normal_speed_full_playback:true,
   'download_sha256_verified':true,'circle_completed_100':true,'canonical_decode_and_ledger_audit_pending':true,finished_at:new Date().toISOString()});
 }finally{await context.close();}
});
