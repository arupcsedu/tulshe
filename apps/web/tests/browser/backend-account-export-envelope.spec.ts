import {test,expect,type APIRequestContext} from '@playwright/test';
import {readFileSync,writeFileSync,unlinkSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {performance} from 'node:perf_hooks';
import path from 'node:path';

test('real maximum-size resumed upload and 500 MiB account ZIP respect the 512 MiB envelope',async({page,browser})=>{
 if(process.env.TULSHE_ACCOUNT_EXPORT_EXECUTION_RELEASE!=='1')throw new Error('Explicit isolated account-export release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_ACCOUNT_EXPORT_FIXTURE!,'utf8'));
 const api=fixture.api,web=fixture.web,control={'X-Export-Fixture-Key':fixture.control_key};
 const checks:string[]=[],receipts:any={uploads:[],archives:[],download_events:0};
 const check=(id:string)=>{checks.push(id);writeFileSync(fixture.checks_file,JSON.stringify(checks));};
 const save=()=>writeFileSync(fixture.browser_receipt,JSON.stringify(receipts,null,2));
 const evidence=async()=>{
  const response=await page.request.get(api+'/_fixture/evidence',{headers:control,timeout:45000});
  expect(response.ok(),await response.text()).toBe(true);return response.json();
 };
 const inspect=async(filename:string,projectID?:string)=>{
  const response=await page.request.post(api+'/_fixture/inspect-archive',{
   headers:control,data:{path:filename,project_id:projectID??null},timeout:60000});
  expect(response.ok(),await response.text()).toBe(true);const value=await response.json();
  expect(value.passed).toBe(true);receipts.archives.push(value);save();return value;
 };
 const content=(source:any)=>{
  const buffer=Buffer.alloc(source.size_bytes,Buffer.from(source.pattern,'ascii'));
  expect(createHash('sha256').update(buffer).digest('hex')).toBe(source.sha256);
  return buffer;
 };
 page.on('download',()=>{receipts.download_events++;save();});
 const login=await page.request.post(api+'/v1/auth/dev-session',{data:{user_id:fixture.actors.owner.user}});
 expect(login.ok()).toBe(true);const session=await login.json();
 const headers={'X-Workspace-ID':fixture.actors.owner.workspace,'X-CSRF-Token':session.csrf_token};
 const projects=[];
 for(const name of ['Account export first project','Account export second project']){
  const response=await page.request.post(api+'/v1/projects',{headers,data:{name}});
  expect(response.status()).toBe(201);projects.push(await response.json());
 }
 await page.goto(web+'/#/projects/'+projects[0].id);
 await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
 await page.getByRole('button',{name:'Create',exact:true}).first().click();
 await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
 let assetID='',interrupt=true;const requestedParts:Record<string,number>={};
 page.on('request',request=>{
  const match=new URL(request.url()).pathname.match(/\/v1\/assets\/([^/]+)\/parts\/(\d+)\/content$/);
  if(request.method()==='PUT'&&match){const key=match[1]+':'+match[2];requestedParts[key]=(requestedParts[key]??0)+1;}
 });
 // Abort before part3 reaches the real API. Every successful response remains
 // the application's response; this route never creates a successful fixture.
 await page.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url());
  if(![new URL(api).origin,new URL(web).origin].includes(url.origin))throw new Error('Account browser attempted an unowned origin');
  if(interrupt&&request.method()==='PUT'&&/\/parts\/3\/content$/.test(url.pathname))return route.abort('failed');
  return route.continue();
 });
 const reserved=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/assets/uploads'&&response.request().method()==='POST');
 const source=fixture.originals[0],file={name:source.filename,mimeType:'text/plain',buffer:content(source)};
 await page.getByLabel('Attach a file',{exact:true}).setInputFiles(file);
 const reservationResponse=await reserved;expect(reservationResponse.status()).toBe(201);
 const reservation=await reservationResponse.json();assetID=reservation.asset.id;
 expect(reservation.asset.project_id).toBe(projects[0].id);
 expect(reservation.multipart.total_parts).toBe(4);expect(reservation.multipart.part_size_bytes).toBe(5*1024*1024);
 await expect(page.getByRole('alert')).toContainText('Upload paused',{timeout:45000});
 const paused=await page.request.get(api+'/v1/assets/'+assetID+'/parts',{headers});
 expect((await paused.json()).parts.map((part:any)=>part.part_number)).toEqual([1,2]);
 await page.reload();await expect(page.getByRole('button',{name:'Choose original file to resume'})).toBeVisible();
 interrupt=false;
 const choose=page.waitForEvent('filechooser');await page.getByRole('button',{name:'Choose original file to resume'}).click();
 await(await choose).setFiles(file);
 await expect(page.locator('.attachment').filter({hasText:source.filename})).toContainText('ready',{timeout:90000});
 await expect(page.getByRole('button',{name:'Choose original file to resume'})).toHaveCount(0);
 expect(requestedParts[assetID+':1']).toBe(1);expect(requestedParts[assetID+':2']).toBe(1);
 const completed=await(await page.request.get(api+'/v1/assets/'+assetID,{headers})).json();
 expect(completed.id).toBe(assetID);expect(completed.sha256).toBe(source.sha256);expect(completed.state).toBe('ready');
 receipts.resumed_asset_id=assetID;receipts.resumed_request_counts=requestedParts;save();
 check('actual-20mib-four-part-ui-upload-resumes-the-same-asset-without-repeating-confirmed-parts');

 async function upload(request:APIRequestContext,index:number){
  const source=fixture.originals[index],buffer=content(source),project=projects[index%2];
  const started=performance.now();
  const response=await request.post(api+'/v1/assets/uploads',{headers,
   data:{project_id:project.id,filename:source.filename,mime_type:'text/plain',size_bytes:buffer.length,sha256:source.sha256,multipart:true}});
  expect(response.status()).toBe(201);const reservation=await response.json(),id=reservation.asset.id;
  expect(reservation.multipart.total_parts).toBe(4);
  for(let number=1;number<=4;number++){
   const signed=await request.post(api+'/v1/assets/'+id+'/parts/'+number+'/url',{headers,data:{}});
   expect(signed.ok()).toBe(true);const target=await signed.json();
   expect(new URL(target.url).origin).toBe(api);
   const uploaded=await request.put(target.url,{headers:target.headers,data:buffer.subarray((number-1)*5*1024*1024,number*5*1024*1024),timeout:120000});
   expect(uploaded.status()).toBe(200);expect((await uploaded.json()).size_bytes).toBe(5*1024*1024);
   await uploaded.dispose();await signed.dispose();
  }
  const manifestResponse=await request.get(api+'/v1/assets/'+id+'/parts',{headers}),manifest=await manifestResponse.json();
  const completion=await request.post(api+'/v1/assets/'+id+'/complete',{headers,timeout:90000,
   data:{sha256:source.sha256,parts:manifest.parts.map((part:any)=>({part_number:part.part_number,etag:part.etag}))}});
  expect(completion.status()).toBe(200);const asset=await completion.json();
  expect(asset.state).toBe('ready');expect(asset.sha256).toBe(source.sha256);expect(asset.size_bytes).toBe(20*1024*1024);
  receipts.uploads.push({index,asset_id:id,project_id:project.id,sha256:source.sha256,bytes:buffer.length,seconds:(performance.now()-started)/1000});save();
  await response.dispose();await manifestResponse.dispose();await completion.dispose();return asset;
 }
 for(let index=1;index<25;index++)await upload(page.request,index);
 let canonical=await evidence();expect(canonical.assets).toHaveLength(25);expect(canonical.original_bytes).toBe(500*1024*1024);
 expect(canonical.assets.every((row:any)=>row.encrypted_at_rest&&row.full_offline_text_decode&&!row.safety_qualified)).toBe(true);
 for(const number of [1,2,3,4])expect(canonical.calls.filter((row:any)=>row.method==='PUT'&&row.status===200&&row.path==='/v1/assets/'+assetID+'/parts/'+number+'/content')).toHaveLength(1);
 check('twenty-five-distinct-max-size-originals-pass-real-offline-validation-and-encrypted-persistence');

 await page.getByRole('button',{name:'Account',exact:true}).click();
 await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();
 await expect(page.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();
 const archiveResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/account/export/archive');
 const downloaded=page.waitForEvent('download',{timeout:150000}),downloadStarted=performance.now();
 await page.getByRole('button',{name:'Export account data',exact:true}).click();
 const archiveHeaders=await archiveResponse;expect(archiveHeaders.status()).toBe(200);
 expect(archiveHeaders.headers()['content-type']).toContain('application/zip');expect(archiveHeaders.headers()['cache-control']).toContain('no-store');
 const download=await downloaded;expect(await download.failure()).toBeNull();
 const archivePath=await download.path();expect(archivePath).toBeTruthy();
 const seconds=(performance.now()-downloadStarted)/1000;expect(seconds).toBeLessThanOrEqual(150);
 const inspected=await inspect(archivePath!);expect(inspected.asset_count).toBe(25);expect(inspected.original_bytes).toBe(500*1024*1024);
 receipts.account_download_seconds=seconds;receipts.account_http_content_length=Number(archiveHeaders.headers()['content-length']);
 expect(receipts.account_http_content_length).toBe(inspected.archive_bytes);save();
 await download.delete();
 check('fresh-stepup-and-real-account-ui-download-deliver-the-complete-500mib-archive-with-exact-originals-and-no-secret-fields');
 await expect.poll(async()=>{const value=await evidence();return value.remaining_export_scratch.length+value.remaining_decrypted_artifacts.length;},{timeout:10000}).toBe(0);

 await upload(page.request,25);canonical=await evidence();expect(canonical.assets).toHaveLength(26);expect(canonical.original_bytes).toBe(520*1024*1024);
 await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();
 const overflowResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/account/export/archive');
 const beforeDownloads=receipts.download_events;
 await page.getByRole('button',{name:'Export account data',exact:true}).click();
 const overflow=await overflowResponse;expect(overflow.status()).toBe(413);expect((await overflow.json()).error.code).toBe('data_export_too_large');
 await expect(page.getByRole('alert')).toContainText('512 MiB');
 await expect(page.getByRole('button',{name:'Export account data',exact:true})).toBeEnabled();
 expect(receipts.download_events).toBe(beforeDownloads);receipts.overflow_status=413;receipts.overflow_code='data_export_too_large';save();
 check('actual-520mib-account-export-fails-closed-with-413-and-no-new-download');

 for(const project of projects){
  const started=performance.now();
  const response=await page.request.get(api+'/v1/account/export/archive?project_id='+project.id,{timeout:150000});
  expect(response.status()).toBe(200);expect(response.headers()['content-type']).toContain('application/zip');
  const filename=path.join(fixture.downloads,project.id+'.zip');writeFileSync(filename,await response.body());
  const value=await inspect(filename,project.id);expect(value.asset_count).toBe(13);expect(value.original_bytes).toBe(260*1024*1024);
  receipts.archives.at(-1).request_seconds=(performance.now()-started)/1000;save();
  unlinkSync(filename);await response.dispose();
 }
 check('both-thirteen-asset-project-scope-archives-remain-exact-and-exportable-after-account-overflow');

 const foreign=await browser.newContext();
 try{
  const login=await foreign.request.post(api+'/v1/auth/dev-session',{data:{user_id:fixture.actors.foreign.user}});expect(login.ok()).toBe(true);
  const session=await login.json();const stepup=await foreign.request.post(api+'/v1/auth/step-up',{headers:{'X-CSRF-Token':session.csrf_token},data:{}});expect(stepup.ok()).toBe(true);
  const denied=await foreign.request.get(api+'/v1/account/export/archive?project_id='+projects[0].id);expect(denied.status()).toBe(404);
 }finally{await foreign.close();}
 check('freshly-verified-foreign-account-cannot-export-an-owner-project');
 await expect.poll(async()=>{const value=await evidence();return value.remaining_export_scratch.length+value.remaining_decrypted_artifacts.length;},{timeout:10000}).toBe(0);
 canonical=await evidence();
 expect(Object.values(canonical.counts).every(value=>value===0)).toBe(true);expect(canonical.held_credits).toBe(0);
 expect(canonical.decoder_calls).toHaveLength(26);expect(canonical.unexpected_operations).toEqual([]);
 expect(canonical.calls.filter((row:any)=>row.method==='POST'&&row.path==='/v1/assets/uploads'&&row.status===201)).toHaveLength(26);
 const acceptedParts=canonical.calls.filter((row:any)=>row.method==='PUT'&&/\/parts\/\d+\/content$/.test(row.path)&&row.status===200);
 expect(acceptedParts).toHaveLength(104);expect(acceptedParts.reduce((sum:number,row:any)=>sum+row.received_bytes,0)).toBe(520*1024*1024);
 expect(canonical.calls.filter((row:any)=>row.method==='POST'&&/\/v1\/assets\/[^/]+\/complete$/.test(row.path)&&row.status===200)).toHaveLength(26);
 const exports=canonical.calls.filter((row:any)=>row.path==='/v1/account/export/archive');
 expect(exports.filter((row:any)=>row.status===200)).toHaveLength(3);
 for(const row of exports.filter((row:any)=>row.status===200)){
  expect(row.header_seconds).toBeLessThanOrEqual(120);expect(row.whole_seconds).toBeLessThanOrEqual(150);
  expect(row.response_bytes).toBeGreaterThan(260*1024*1024);expect(row.response_bytes).toBeLessThanOrEqual(512*1024*1024);
 }
 expect(receipts.download_events).toBe(1);receipts.canonical=canonical;save();
 check('final-canonical-state-has-zero-financial-or-generation-effects-and-no-export-plaintext-residue');
});
