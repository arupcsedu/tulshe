/** CPU-only existing-project export; never creates or uploads a model source. */
import {test,expect} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const api='http://localhost:8000',origin='http://localhost:5173';
const sha=(bytes:Buffer)=>createHash('sha256').update(bytes).digest('hex');
function check(value:unknown,message:string):asserts value{if(!value)throw new Error(message);}
test('existing main upscaled video trims to one two-second CPU MP4 without generation or upload',async({browser})=>{
 test.skip(process.env.TULSHE_VIDEO720_EDITOR!=='1','Authorized existing-source five-credit editor proof only.');test.setTimeout(180000);
 const statepath=process.env.TULSHE_VIDEO720_EDITOR_STATE!,state=JSON.parse(readFileSync(statepath,'utf8'));
 const save=(patch:Record<string,unknown>)=>{Object.assign(state,patch);writeFileSync(statepath,JSON.stringify(state,null,2)+'\n',{mode:0o600});};
 const observe=process.env.TULSHE_VIDEO720_EDITOR_OBSERVE==='1';
 check(observe?typeof state.job_id==='string':!state.export_intent,'An uncertain export may not be submitted again.');
 const context=await browser.newContext();let jobPosts=0,uploads=0;
 await context.route('**/*',async route=>{const url=new URL(route.request().url());if(['data:','blob:'].includes(url.protocol)||(['localhost','127.0.0.1'].includes(url.hostname)&&['5173','8000'].includes(url.port)))await route.continue();else{save({unexpected_external_request:true});await route.abort('blockedbyclient');}});
 try{
  const page=await context.newPage();page.setDefaultTimeout(15000);page.on('request',r=>{const path=new URL(r.url()).pathname;if(r.method()==='POST'&&path==='/v1/jobs')jobPosts++;if(r.method()==='POST'&&path.startsWith('/v1/assets/'))uploads++;});
  await page.goto(origin);await page.getByRole('button',{name:'Connect account',exact:true}).click();
  const login=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/auth/dev-session'&&r.request().method()==='POST');await page.getByRole('button',{name:/^Alice/}).click();check((await login).ok(),'Alice login rejected');await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
  const identity=await(await page.request.get(api+'/v1/me')).json();check(identity.user.id==='user_alice','Wrong owner identity');
  const chooser=page.getByRole('button',{name:'Choose workspace',exact:true});if(await chooser.count()){await chooser.click();await page.getByLabel('Switch workspace').selectOption('workspace_alpha');}
  const headers={'X-Workspace-ID':'workspace_alpha'};
  async function originalBytes(){const permission=await(await page.request.get(api+'/v1/assets/'+state.source_asset_id+'/download',{headers})).json();const response=await page.request.get(permission.url);check(response.ok(),'Original scoped download failed');const bytes=await response.body();check(bytes.length===state.source_size_bytes&&sha(bytes)===state.source_sha256,'Original generated source bytes changed');return sha(bytes);}
  check(await originalBytes()===state.source_sha256,'Source hash mismatch before editing');
  if(!observe){
   const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();check(wallet.available_credits>=5&&wallet.held_credits===0,'Existing five-credit balance required');save({wallet_before:wallet});
   await page.goto(origin+'/#/projects/'+state.project_id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
   const source=page.locator('.asset-shelf article').filter({hasText:state.source_filename});await source.getByRole('button',{name:'Add to timeline',exact:true}).click();
   await page.getByLabel('Clip 1 trim start',{exact:true}).fill('1');await page.getByLabel('Clip 1 duration',{exact:true}).fill('2');
   await page.getByRole('combobox',{name:/^Canvas/}).selectOption('1280x720');await page.getByRole('combobox',{name:/^Master audio/}).selectOption('');await page.getByRole('combobox',{name:/^Export format/}).selectOption('mp4');
   const quoted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/projects/'+state.project_id+'/exports/quote'&&r.request().method()==='POST');
   save({timeline_save_intent:true});await page.getByRole('button',{name:'Save timeline',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Saved timeline revision'})).toBeVisible();
   const quote=await(await quoted).json();save({export_quote:{id:quote.id,capability_id:quote.capability_id,route:quote.route,max_credits:quote.max_credits,price_version:quote.price_version,limits:quote.limits,input:quote.input}});
   check(quote.max_credits===5&&quote.route==='editor-export'&&quote.capability_id==='export-mp4','Unexpected export profile/price; stop before submission');
   const clip=quote.input.timeline.clips;check(clip.length===1&&clip[0].asset_id===state.source_asset_id&&clip[0].offset_ms===1000&&clip[0].duration_ms===2000,'Saved trim differs from the exact two-second source window');
   await expect(page.locator('.export-controls')).toContainText('5 credits maximum');
   const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');save({export_intent:true,submitted_at:new Date().toISOString()});
   await page.getByRole('button',{name:'Export',exact:true}).click();const response=await admitted;check(response.ok(),'Export admission rejected');const job=await response.json();check(typeof job.id==='string','Export acknowledgement missing');save({job_id:job.id});
  }else{await page.goto(origin+'/#/jobs/'+state.job_id);save({observation_only:true});}
  let job:any;const deadline=Date.now()+90000;
  do{job=await(await page.request.get(api+'/v1/jobs/'+state.job_id,{headers})).json();if(['completed','failed','partial','cancelled'].includes(job.state))break;await page.waitForTimeout(250);}while(Date.now()<deadline);
  save({terminal_state:job.state,error_code:job.error?.code??null,job_post_count:observe?state.job_post_count:jobPosts,source_upload_posts:uploads});
  check(job.state==='completed'&&job.route==='editor-export'&&job.charged_credits===5&&job.released_credits===0&&job.max_credits===5,'CPU export did not complete/settle five credits');
  check(jobPosts===(observe?0:1)&&uploads===0,'Unexpected job or upload requests');
  const asset=job.result.assets[0];check(job.result.assets.length===1&&asset.width===1280&&asset.height===720&&asset.frame_rate===24&&Math.abs(asset.duration_ms-2000)<=100,'Export geometry/timing differs');
  check(asset.synthetic===false&&asset.originals_immutable===true&&asset.source_assets.length===1,'Actual immutable editor provenance absent');const pin=asset.source_assets[0];check(pin.asset_id===state.source_asset_id&&pin.sha256===state.source_sha256&&pin.offset_ms===1000&&pin.duration_ms===2000,'Original source lineage differs');save({manifest:asset});
  await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');check(await page.getByRole('button',{name:'Review',exact:true}).count()===0,'Unexpected Review button');
  const video=page.getByLabel('Generated video preview',{exact:true});await expect.poll(()=>video.evaluate((e:HTMLVideoElement)=>e.readyState),{timeout:15000}).toBeGreaterThanOrEqual(1);
  const media=await video.evaluate((e:HTMLVideoElement)=>({width:e.videoWidth,height:e.videoHeight,duration:e.duration}));check(media.width===1280&&media.height===720&&Math.abs(media.duration-asset.duration_ms/1000)<.05,'Browser export dimensions/duration differ');
  await video.evaluate(async(e:HTMLVideoElement)=>{e.muted=true;e.playbackRate=1;await e.play();});await expect.poll(()=>video.evaluate((e:HTMLVideoElement)=>e.ended),{timeout:10000}).toBe(true);
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await(await download).path())!);check(sha(bytes)===asset.sha256&&bytes.length===asset.size_bytes,'Export download checksum differs');writeFileSync(state.download_path,bytes,{mode:0o600});
  const original=await(await page.request.get(api+'/v1/assets/'+state.source_asset_id,{headers})).json();check(original.sha256===state.source_sha256&&original.size_bytes===state.source_size_bytes&&await originalBytes()===state.source_sha256,'Original asset changed after export');
  const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();check(wallet.held_credits===0&&wallet.available_credits===state.wallet_before.available_credits-5,'Editor wallet delta differs');
  save({browser_passed:true,normal_speed_full_playback:true,browser_media:media,download_sha256_verified:true,original_download_sha256_unchanged:true,wallet_after:wallet,no_review_button:true,finished_at:new Date().toISOString()});
 }finally{await context.close();}
});
