/** Actual main web, one explicit generation; observation recovery never resubmits. */
import {test,expect} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const api='http://localhost:8000',origin='http://localhost:5173';
const sha=(value:string|Buffer)=>createHash('sha256').update(value).digest('hex');
const stable=(value:unknown):unknown=>Array.isArray(value)?value.map(stable):value&&typeof value==='object'?Object.fromEntries(Object.entries(value).sort(([a],[b])=>a.localeCompare(b)).map(([key,item])=>[key,stable(item)])):value;
function check(value:unknown,message:string):asserts value{if(!value)throw new Error(message);}
test('main explicit upscaled 720p video creates once, plays, downloads and settles',async({browser})=>{
 test.skip(process.env.TULSHE_VIDEO720_MAIN_CANARY!=='1','Explicit single-generation main canary only.');test.setTimeout(1050000);
 const statepath=process.env.TULSHE_VIDEO720_CANARY_STATE!,state=JSON.parse(readFileSync(statepath,'utf8'));
 const input=JSON.parse(readFileSync(state.input_fixture,'utf8'));
 const save=(patch:Record<string,unknown>)=>{Object.assign(state,patch);writeFileSync(statepath,JSON.stringify(state,null,2)+'\n',{mode:0o600});};
 const observe=process.env.TULSHE_VIDEO720_OBSERVE_ONLY==='1';
 check(observe?typeof state.job_id==='string':!state.job_intent,'An existing generation intent must never be resubmitted.');
 const context=await browser.newContext();
 await context.route('**/*',async route=>{const url=new URL(route.request().url());if(['data:','blob:'].includes(url.protocol)||(['localhost','127.0.0.1'].includes(url.hostname)&&['5173','8000'].includes(url.port)))await route.continue();else{save({unexpected_external_request:true});await route.abort('blockedbyclient');}});
 let posts=0;
 try{
  const page=await context.newPage();page.setDefaultTimeout(15000);page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST')posts++;});
  await page.goto(origin);await page.getByRole('button',{name:'Connect account',exact:true}).click();
  const login=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/auth/dev-session'&&r.request().method()==='POST');
  await page.getByRole('button',{name:/^Alice/}).click();check((await login).ok(),'Alice login rejected');await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
  const identity=await(await page.request.get(api+'/v1/me')).json();check(identity.user.id==='user_alice','Wrong owner identity');
  const chooser=page.getByRole('button',{name:'Choose workspace',exact:true});if(await chooser.count()){await chooser.click();await page.getByLabel('Switch workspace').selectOption('workspace_alpha');}
  const headers={'X-Workspace-ID':'workspace_alpha'};
  const feed=await(await page.request.get(api+'/v1/capabilities',{headers})).json();
  const cap=feed.capabilities.find((item:any)=>item.id==='video-kandinsky720');
  check(cap?.available&&cap.qualified===false&&cap.auto_eligible===false&&!cap.external&&cap.paid_only===false,'Exact explicit engineering capability unavailable');
  check(cap.name.toLowerCase().includes('upscaled')&&cap.limitation.includes('768')&&cap.limitation.includes('1280'),'Honest upscaled output description absent');
  check(cap.route==='native-kandinsky-video-720'&&cap.release_id===state.expected_release&&cap.checkpoint_digest===state.expected_checkpoint&&cap.runtime_image_digest===state.expected_image,'Capability pins differ from scheduled startup');
  check(cap.price_credits===225&&feed.price_version==='price_2026_11_v5'&&cap.limits.max_execution_seconds===900&&cap.limits.native_720_generation===false,'Declared price/envelope differs');
  check(!(feed.routing?.auto_routes??[]).some((item:any)=>item.capability_id===cap.id),'Upscaled engineering profile unexpectedly in Auto');
  save({capability:cap,catalog_price_version:feed.price_version});
  const configureFields=async()=>{
   const codec=await page.evaluate(()=>document.createElement('video').canPlayType('video/mp4; codecs="avc1.42E01E,mp4a.40.2"'));
   check(!!codec,'Installed Chromium does not advertise H264/AAC playback');save({browser_h264_aac_support:codec});
   await page.getByLabel('Creation type',{exact:true}).selectOption('video');
   await page.getByLabel('Model',{exact:true}).selectOption(cap.id);await page.getByLabel('Task difficulty',{exact:true}).selectOption('advanced');await expect(page.getByLabel('Model',{exact:true})).toHaveValue(cap.id);
   await page.getByLabel('Prompt',{exact:true}).fill(input.prompt);await page.getByText('Options and details',{exact:true}).click();
   if(state.project_id)await page.getByLabel('Save to project',{exact:true}).selectOption(state.project_id);
   for(const [key,value]of Object.entries(input.parameters)){const parameter=cap.parameters[key];check(parameter,'Declared control absent: '+key);const control=page.getByLabel(String(parameter.title??key.replaceAll('_',' ')),{exact:true});if(Array.isArray(parameter.enum))await control.selectOption(String(value));else await control.fill(String(value));}
   check(await page.getByRole('button',{name:'Attach file',exact:true}).count()===0,'Text-only video incorrectly offers attachments');
   const details=page.getByRole('region',{name:'Creation details'});await expect(details).toContainText('225');await expect(details).toContainText(/upscaled/i);await expect(details).toContainText('15 minutes');
  };
  if(process.env.TULSHE_VIDEO720_SMOKE_ONLY==='1'){
   await configureFields();check(posts===0,'Read-only smoke submitted a job');
   save({read_only_smoke_passed:true,job_post_count:0,control_values_acknowledged:true,no_auto_selection:true,no_attachment_button:true});return;
  }
  if(!observe){
   const before=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();check(before.available_credits>=225&&before.held_credits===0,'Insufficient existing eligible balance or another hold');save({wallet_before:before});
   await page.getByRole('button',{name:'Projects',exact:true}).click();await page.getByLabel('Project name',{exact:true}).fill(state.project_name);
   const projectAck=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/projects'&&r.request().method()==='POST');
   save({project_intent:true});await page.getByRole('button',{name:'New project',exact:true}).click();const project=await(await projectAck).json();check(typeof project.id==='string','Project acknowledgement missing');save({project_id:project.id});
   await page.getByRole('button',{name:'Create',exact:true}).click();await configureFields();
   const quoted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/quotes'&&r.request().method()==='POST');
   const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
   save({job_intent:true,prompt_sha256:sha(input.prompt),prompt_fixture_license:input.license,accepted_parameters:input.parameters,submitted_at:new Date().toISOString()});
   await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
   const quote=await(await quoted).json(),response=await admitted;check(response.ok(),'Main job admission rejected');const job=await response.json();check(typeof job.id==='string','Main job acknowledgement absent');
   save({job_id:job.id,quote:{id:quote.id,route:quote.route,capability_id:quote.capability_id,release_id:quote.release_id,max_credits:quote.max_credits,price_version:quote.price_version,limits:quote.limits,parameters:quote.parameters,funding_source:quote.funding_source,checkpoint_digest:quote.checkpoint_digest,runtime_image_digest:quote.runtime_image_digest,adapter_digest:quote.adapter_digest}});
   check(quote.max_credits===225&&quote.price_version==='price_2026_11_v5'&&quote.route===cap.route&&quote.release_id===cap.release_id,'Accepted quote differs from displayed model/price');
   check(JSON.stringify(stable(quote.limits))===JSON.stringify(stable(cap.limits)),'Accepted limits/component pins differ from displayed terms');
  }else{await page.goto(origin+'/#/jobs/'+state.job_id);save({observation_only:true});}
  let job:any;const deadline=Date.now()+960000;
  do{job=await(await page.request.get(api+'/v1/jobs/'+state.job_id,{headers})).json();if(['completed','partial','failed','cancelled'].includes(job.state))break;await page.waitForTimeout(750);}while(Date.now()<deadline);
  save({terminal_state:job.state,error_code:job.error?.code??null,job_post_count:observe?state.job_post_count:posts,observation_job_posts:observe?posts:0});
  check(job.state==='completed','Upscaled video job did not complete; preserve original attempt, never retry generation');
  check(posts===(observe?0:1),'Unexpected job POST count');check(job.charged_credits===225&&job.released_credits===0&&job.charge_state==='settled','Canonical225-credit settlement failed');
  const asset=job.result?.assets?.[0];check(asset&&job.result.assets.length===1,'Exactly one video output required');
  check(asset.synthetic===false&&asset.qualified===false&&asset.width===1280&&asset.height===720&&asset.frame_count===121&&asset.frame_rate===24,'Output geometry/frame/scope differs');
  check(asset.runtime_image_digest===cap.runtime_image_digest&&asset.checkpoint_digest===cap.checkpoint_digest&&asset.adapter_digest===cap.adapter_digest&&asset.release_id===cap.release_id,'Output component/image/source pins differ');
  check(asset.decode_sandbox?.full_decode===true&&asset.audio_present===true&&asset.sample_rate===44100&&asset.channels===2,'Strict audiovisual decode/provenance absent');
  save({manifest:asset,accounting:{max_credits:job.max_credits,charged_credits:job.charged_credits,released_credits:job.released_credits,charge_state:job.charge_state},completed_at:new Date().toISOString()});
  await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready',{timeout:15000});check(await page.getByRole('button',{name:'Review',exact:true}).count()===0,'Unexpected Review button');
  const video=page.getByLabel('Generated video preview',{exact:true});await expect.poll(()=>video.evaluate((e:HTMLVideoElement)=>e.readyState),{timeout:15000}).toBeGreaterThanOrEqual(1);
  const dimensions=await video.evaluate((e:HTMLVideoElement)=>({width:e.videoWidth,height:e.videoHeight,duration:e.duration}));check(dimensions.width===1280&&dimensions.height===720&&Math.abs(dimensions.duration-asset.duration_ms/1000)<.08,'Browser dimensions/duration differ');
  await video.evaluate(async(e:HTMLVideoElement)=>{e.muted=true;e.playbackRate=1;await e.play();});await expect.poll(()=>video.evaluate((e:HTMLVideoElement)=>e.ended),{timeout:15000}).toBe(true);
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await(await download).path())!);check(sha(bytes)===asset.sha256&&bytes.length===asset.size_bytes,'Browser download differs from canonical checksum');writeFileSync(state.download_path,bytes,{mode:0o600});
  const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();check(wallet.held_credits===0&&wallet.available_credits===state.wallet_before.available_credits-225,'Wallet delta/hold mismatch');
  save({browser_passed:true,full_normal_speed_playback:true,browser_media:dimensions,download_sha256_verified:true,download_size_bytes:bytes.length,wallet_after:wallet,no_review_button:true,finished_at:new Date().toISOString()});
 }finally{await context.close();}
});
