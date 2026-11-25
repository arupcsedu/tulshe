import {test,expect} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

test('maximum saved editor snapshot exports actual 1080p MP4 and exact stereo WAV, then cancels once',async({page})=>{
 expect(process.env.TULSHE_EDITOR_ENVELOPE_EXECUTION_RELEASE,'Packet 4 must be explicitly released').toBe('1');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_EDITOR_ENVELOPE_FIXTURE!,'utf8'));
 const {api,web}=fixture;
 const checks:string[]=[],receipt:any={source_preparation:'Public API uploads of newly created synthetic CC0 originals',
  sources:[],exports:{},negative_quotes:[],job_posts:0,download_events:0};
 const save=()=>writeFileSync(fixture.browser_receipt,JSON.stringify(receipt,null,2)+'\n',{mode:0o600});
 const check=(id:string)=>{checks.push(id);writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2)+'\n',{mode:0o600});save();};
 const hash=(bytes:Buffer)=>createHash('sha256').update(bytes).digest('hex');
 page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST'){receipt.job_posts++;save();}});
 page.on('download',()=>{receipt.download_events++;save();});
 await page.route('**/*',route=>{
  if(![new URL(api).origin,new URL(web).origin].includes(new URL(route.request().url()).origin))throw new Error('Unowned editor browser origin');
  return route.continue();
 });
 const login=await page.request.post(api+'/v1/auth/dev-session',{data:{user_id:fixture.actor.user}});
 expect(login.ok()).toBe(true);const session=await login.json();
 const headers={'X-Workspace-ID':fixture.actor.workspace,'X-CSRF-Token':session.csrf_token};
 const controls={'X-Editor-Fixture-Key':fixture.control_key};
 const evidence=async()=>{const response=await page.request.get(api+'/_fixture/evidence',{headers:controls});expect(response.ok()).toBe(true);return response.json();};
 const created=await page.request.post(api+'/v1/projects',{headers,data:{name:'Maximum synthetic editor envelope'}});
 expect(created.status()).toBe(201);const project=await created.json();receipt.project_id=project.id;save();
 for(const source of [...fixture.originals.stills,fixture.originals.master]){
  const bytes=readFileSync(source.path);expect(bytes.length).toBe(source.size_bytes);expect(hash(bytes)).toBe(source.sha256);
  const reserved=await page.request.post(api+'/v1/assets/uploads',{headers,data:{project_id:project.id,
   filename:source.filename,mime_type:source.mime_type,size_bytes:bytes.length,sha256:source.sha256}});
  expect(reserved.status()).toBe(201);const reservation=await reserved.json();
  expect(new URL(reservation.upload_url).origin).toBe(api);
  const uploaded=await page.request.put(reservation.upload_url,{headers:reservation.headers,data:bytes,timeout:90000});expect(uploaded.status()).toBe(200);
  const completed=await page.request.post(api+'/v1/assets/'+reservation.asset.id+'/complete',{
   headers,data:{sha256:source.sha256},timeout:90000});
  expect(completed.status()).toBe(200);const asset=await completed.json();
  expect(asset.state).toBe('ready');expect(asset.sha256).toBe(source.sha256);expect(asset.size_bytes).toBe(source.size_bytes);
  receipt.sources.push({asset_id:asset.id,filename:source.filename,sha256:source.sha256,bytes:source.size_bytes});save();
  await reserved.dispose();await uploaded.dispose();await completed.dispose();
 }
 check('seventeen-distinct-originals-uploaded-via-public-api-with-exact-checksums');
 await page.goto(web+'/#/projects/'+project.id);
 await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
 for(let index=0;index<16;index++){
  const source=fixture.originals.stills[index];
  await page.locator('.asset-shelf article').filter({has:page.getByText(source.filename,{exact:true})})
   .getByRole('button',{name:'Add to timeline',exact:true}).click();
  await page.getByLabel(`Clip ${index+1} duration`,{exact:true}).fill('11.25');
 }
 for(const button of await page.getByRole('button',{name:'Add to timeline',exact:true}).all())await expect(button).toBeDisabled();
 await page.getByRole('combobox',{name:/^Canvas/}).selectOption('1920x1080');
 const master=receipt.sources.find((row:any)=>row.filename===fixture.originals.master.filename);
 await page.getByRole('combobox',{name:/^Master audio/}).selectOption(master.asset_id);
 await page.getByLabel('Master excerpt starts at(seconds)',{exact:true}).fill('0');
 for(let index=0;index<100;index++){
  await page.getByRole('button',{name:'Add caption',exact:true}).click();
  const row=page.locator('.caption-row').nth(index);
  await row.getByLabel(`Caption ${index+1}`,{exact:true}).fill(`CC0 editor caption ${String(index+1).padStart(3,'0')}`);
  await row.getByLabel('From(seconds)',{exact:true}).fill(String(index*1.8));
  await row.getByLabel('To(seconds)',{exact:true}).fill(String(index*1.8+1.2));
 }
 await expect(page.getByRole('button',{name:'Add caption',exact:true})).toBeDisabled();
 const saved=page.waitForResponse(response=>new URL(response.url()).pathname===`/v1/projects/${project.id}/timeline`&&response.request().method()==='PUT');
 await page.getByRole('button',{name:'Save timeline',exact:true}).click();
 const savedResponse=await saved;expect(savedResponse.status()).toBe(200);receipt.timeline=await savedResponse.json();save();
 const timeline=receipt.timeline.timeline;
 expect(timeline.clips).toEqual(receipt.sources.filter((row:any)=>row.filename.endsWith('.png')).map((row:any)=>({asset_id:row.asset_id,
  offset_ms:0,duration_ms:11250,fade_in_ms:0,fade_out_ms:0})));
 expect(timeline.captions).toEqual(Array.from({length:100},(_,index)=>({start_ms:index*1800,end_ms:index*1800+1200,text:`CC0 editor caption ${String(index+1).padStart(3,'0')}`})));
 expect(timeline.master_asset_id).toBe(master.asset_id);expect(timeline.master_offset_ms).toBe(0);
 expect([timeline.width,timeline.height]).toEqual([1920,1080]);
 await page.getByRole('button',{name:'Reload server timeline',exact:true}).click();await page.reload();
 await expect(page.locator('.timeline-clip')).toHaveCount(16);await expect(page.locator('.caption-row')).toHaveCount(100);
 expect(await(await page.request.get(api+`/v1/projects/${project.id}/timeline`,{headers})).json()).toEqual(receipt.timeline);
 check('actual-ui-sixteen-clips-one-hundred-captions-save-and-reload-exact-180s-1080p-version');

 const before=await evidence(),walletBefore=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();
 receipt.wallet_before=walletBefore;save();
 const clone=()=>JSON.parse(JSON.stringify(timeline));
 const cases:[string,(value:any)=>void,string][]=[
  ['seventeenth-clip',value=>value.clips.push({...value.clips[0]}),'invalid_request'],
  ['one-hundred-first-caption',value=>value.captions.push({...value.captions[0]}),'invalid_request'],
  ['duration-180001ms',value=>value.clips[0].duration_ms++,'timeline_limit'],
  ['odd-width',value=>value.width=1919,'invalid_dimensions'],
  ['excess-pixels',value=>value.height=1082,'invalid_dimensions'],
  ['still-offset',value=>value.clips[0].offset_ms=1,'invalid_trim'],
 ];
 for(const [id,change,code] of cases){
  const value=clone();change(value);
  const response=await page.request.put(api+`/v1/projects/${project.id}/timeline`,{
   headers,data:{base_revision:receipt.timeline.revision,timeline:value}});
  const error=await response.json();
  receipt.negative_quotes.push({id,method:'PUT',endpoint:'project-timeline',status:response.status(),code:error.error?.code,details:error.error?.details});save();
  expect(response.status(),id).toBe(422);expect(error.error.code,id).toBe(code);
  expect(await(await page.request.get(api+`/v1/projects/${project.id}/timeline`,{headers})).json()).toEqual(receipt.timeline);
 }
 // A missing master is a valid saved still-image timeline. WAV validation must
 // therefore use the real project export endpoint against that actual version.
 receipt.timeline_initial=receipt.timeline;
 const noMaster=clone();noMaster.master_asset_id=null;
 const noMasterResponse=await page.request.put(api+`/v1/projects/${project.id}/timeline`,{
  headers,data:{base_revision:receipt.timeline.revision,timeline:noMaster}});
 expect(noMasterResponse.status()).toBe(200);const noMasterSaved=await noMasterResponse.json();
 expect(noMasterSaved.timeline).toEqual(noMaster);expect(noMasterSaved.revision).toBe(receipt.timeline.revision+1);
 receipt.negative_no_master_revision=noMasterSaved.revision;save();
 const missingMaster=await page.request.post(api+`/v1/projects/${project.id}/exports/quote`,{
  headers,data:{format:'wav',timeline_revision:noMasterSaved.revision}});
 const missingMasterError=await missingMaster.json();
 receipt.negative_quotes.push({id:'wav-with-stills-missing-master',method:'POST',endpoint:'project-export-quote',
  revision:noMasterSaved.revision,status:missingMaster.status(),code:missingMasterError.error?.code,details:missingMasterError.error?.details});save();
 expect(missingMaster.status()).toBe(422);expect(missingMasterError.error.code).toBe('audio_source_required');
 expect(await(await page.request.get(api+`/v1/projects/${project.id}/timeline`,{headers})).json()).toEqual(noMasterSaved);
 const restoredResponse=await page.request.put(api+`/v1/projects/${project.id}/timeline`,{
  headers,data:{base_revision:noMasterSaved.revision,timeline:clone()}});
 expect(restoredResponse.status()).toBe(200);const restored=await restoredResponse.json();
 expect(restored.timeline).toEqual(timeline);expect(restored.revision).toBe(noMasterSaved.revision+1);
 receipt.timeline=restored;save();
 const browserReload=page.waitForResponse(response=>new URL(response.url()).pathname===`/v1/projects/${project.id}/timeline`&&response.request().method()==='GET');
 await page.reload();
 const browserReloadResponse=await browserReload;expect(browserReloadResponse.status()).toBe(200);
 receipt.restored_browser_snapshot=await browserReloadResponse.json();expect(receipt.restored_browser_snapshot).toEqual(restored);save();
 await expect(page.locator('.timeline-clip')).toHaveCount(16);await expect(page.locator('.caption-row')).toHaveCount(100);
 await expect(page.getByRole('combobox',{name:/^Master audio/})).toHaveValue(master.asset_id);
 await expect(page.getByRole('combobox',{name:/^Canvas/})).toHaveValue('1920x1080');
 for(let index=0;index<16;index++)await expect(page.getByLabel(`Clip ${index+1} duration`,{exact:true})).toHaveValue('11.25');
 expect(await(await page.request.get(api+`/v1/projects/${project.id}/timeline`,{headers})).json()).toEqual(restored);
 receipt.restored_version_reloaded_in_browser=true;save();
 const after=await evidence();expect(after.jobs).toEqual(before.jobs);expect(after.reservations).toEqual(before.reservations);
 expect(after.held_credits).toBe(before.held_credits);
 expect(await(await page.request.get(api+'/v1/billing/credits',{headers})).json()).toEqual(walletBefore);
 check('six-public-timeline-rejections-and-one-project-wav-quote-rejection-create-no-job-reservation-or-wallet-change');

 async function submit(format:string){
  const selector=page.getByRole('combobox',{name:/^Export format/});
  if(await selector.inputValue()!==format)await selector.selectOption(format);
  await expect(page.locator('.export-controls')).toContainText('5 credits maximum');
  const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
  await page.getByRole('button',{name:'Export',exact:true}).click();
  const response=await admitted;expect(response.status()).toBe(202);return response.json();
 }
 for(const format of ['mp4','wav']){
  if(format==='wav'){await page.goto(web+'/#/projects/'+project.id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();}
  const job=await submit(format);receipt.exports[format]={job_id:job.id};save();let terminal:any;
  await expect.poll(async()=>{const response=await page.request.get(api+'/v1/jobs/'+job.id,{headers});expect(response.ok()).toBe(true);terminal=await response.json();return ['completed','failed','cancelled','partial'].includes(terminal.state);},{timeout:900000,intervals:[1000]}).toBe(true);
  expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');expect(terminal.charged_credits).toBe(5);expect(terminal.released_credits).toBe(0);
  await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready',{timeout:20000});
  const download=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();
  const downloaded=await download;expect(await downloaded.failure()).toBeNull();
  const target=path.join(fixture.downloads,'editor.'+format);await downloaded.saveAs(target);
  const bytes=readFileSync(target);expect(hash(bytes)).toBe(terminal.result.assets[0].sha256);
  receipt.exports[format]={job_id:job.id,download_sha256:hash(bytes),download_bytes:bytes.length,terminal};save();
  check('actual-browser-'+format+'-export-one-submit-one-five-credit-settlement');
 }
 for(const row of receipt.sources){
  const link=await(await page.request.get(api+'/v1/assets/'+row.asset_id+'/download',{headers})).json();
  expect(new URL(link.url).origin).toBe(api);const response=await page.request.get(link.url);expect(response.ok()).toBe(true);
  const bytes=await response.body();expect(hash(bytes)).toBe(row.sha256);expect(bytes.length).toBe(row.bytes);
  writeFileSync(path.join(fixture.downloads,'source-'+row.filename),bytes,{mode:0o600});await response.dispose();
 }
 check('all-seventeen-public-original-downloads-retain-original-sha-and-size');

 await expect.poll(async()=>{const response=await page.request.post(api+'/_fixture/pause',{headers:controls,data:{}});return response.status();},{timeout:10000}).toBe(200);
 await page.goto(web+'/#/projects/'+project.id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
 const cancelJob=await submit('mp4');const queued=await(await page.request.get(api+'/v1/jobs/'+cancelJob.id,{headers})).json();
 expect(queued.state).toBe('queued');receipt.cancel={job_id:cancelJob.id,observed_phase:queued.state,worker_intentionally_paused:true};save();
 const cancelled=page.waitForResponse(response=>new URL(response.url()).pathname===`/v1/jobs/${cancelJob.id}/cancel`&&response.request().method()==='POST');
 await page.getByRole('button',{name:'Cancel job',exact:true}).click();
 const cancelResponse=await cancelled;expect(cancelResponse.ok()).toBe(true);const terminal=await cancelResponse.json();
 expect(terminal.state).toBe('cancelled');expect(terminal.charged_credits).toBe(0);expect(terminal.released_credits).toBe(5);expect(terminal.result).toBeNull();
 expect((await page.request.post(api+'/_fixture/resume',{headers:controls,data:{}})).ok()).toBe(true);
 receipt.cancel.terminal=terminal;expect(receipt.job_posts).toBe(3);expect(receipt.download_events).toBe(2);save();
 check('third-browser-submit-cancelled-in-observed-queued-phase-with-five-credit-release');
 const final=await evidence();expect(final.jobs).toHaveLength(3);expect(final.settlements).toBe(3);expect(final.result_events).toBe(2);
 expect(new Set(final.settlement_rows.map((row:any)=>row.job_id)).size).toBe(3);
 expect(final.settlement_rows.filter((row:any)=>row.kind==='settle')).toHaveLength(2);
 expect(final.settlement_rows.filter((row:any)=>row.kind==='release')).toHaveLength(1);
 expect(final.held_credits).toBe(0);expect(final.nonterminal_jobs).toBe(0);expect(final.pending_outbox).toBe(0);
 expect(final.inference_intents).toBe(0);expect(final.runtime_purges).toBe(0);expect(final.unbalanced_journals).toBe(0);
 expect(final.verified_originals).toHaveLength(17);expect(final.worker_errors).toEqual([]);
 expect(final.outbound_http_attempts).toEqual([]);expect(final.unexpected_subprocesses).toEqual([]);expect(final.torch_imported).toBe(false);
 expect(final.production_attempt_files).toEqual([]);expect(final.production_plaintext_files).toEqual([]);expect(final.decoder_staging_files).toEqual([]);
 expect(final.production_concat_directories).toEqual([]);
 receipt.wallet=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();expect(receipt.wallet.held_credits).toBe(0);
 expect(receipt.wallet.available_credits).toBe(walletBefore.available_credits-10);
 check('canonical-three-terminal-jobs-balanced-wallet-and-app-plaintext-empty-before-harness-cleanup');
});
