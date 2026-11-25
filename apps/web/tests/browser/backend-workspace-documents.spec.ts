import {test,expect,type Page} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

const hash=(raw:Buffer|string)=>createHash('sha256').update(raw).digest('hex');
const micros=(value:string)=>{const match=value.match(/^(.*:\d\d)(?:\.(\d{1,6}))?(Z|[+-]\d\d:\d\d)$/);if(!match)throw new Error('Expected aware ISO timestamp');return BigInt(Date.parse(match[1]+match[3]))*1000n+BigInt((match[2]??'').padEnd(6,'0'));};
const QUESTION='Original laboratory study method measured samples';
test.describe.configure({mode:'serial'});

test('encrypted original workspace TXT research retains exact evidence and withdraws dependent content',async({page,browser})=>{
 if(process.env.TULSHE_WORKSPACE_DOCUMENTS_EXECUTION_RELEASE!=='1')throw new Error('Explicit owned workspace-documents release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_WORKSPACE_DOCUMENTS_FIXTURE!,'utf8'));
 const api=fixture.api,web=fixture.web,controlHeaders={'X-Workspace-Documents-Key':fixture.control_key};
 const checks:any[]=[],receipt:any={uploads:{},reports:{},exports:{},job_posts:0,quote_posts:0,export_quote_posts:0,downloads:0,unexpected_origins:[],retention_terms:{},export_availability:{passed:false,formats:{}}};
 const save=()=>writeFileSync(fixture.browser_receipt,JSON.stringify(receipt,null,2)+'\n');
 const check=(id:string)=>{checks.push({id,passed:true});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2)+'\n');save();};
 let headers:Record<string,string>={'X-Workspace-ID':'workspace_alpha'};
 const jobRequests:{key:string|undefined;body:any}[]=[];
 page.on('request',r=>{const pathname=new URL(r.url()).pathname;if(pathname==='/v1/jobs'&&r.method()==='POST'){receipt.job_posts++;jobRequests.push({key:r.headers()['idempotency-key'],body:r.postDataJSON()});save();}if(pathname==='/v1/quotes'&&r.method()==='POST'){receipt.quote_posts++;save();}if(/^\/v1\/projects\/[^/]+\/exports\/quote$/.test(pathname)&&r.method()==='POST'){receipt.export_quote_posts++;save();}if(pathname==='/v1/assets/uploads'&&r.method()==='POST'){receipt.upload_reservations=(receipt.upload_reservations??0)+1;save();}});
 page.on('download',()=>{receipt.downloads++;save();});
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());if(!['http:','https:'].includes(url.protocol)||[api,web].includes(url.origin))await route.continue();
  else{receipt.unexpected_origins.push(url.origin);save();await route.abort('blockedbyclient');}
 });
 const login=async(target:Page,name:RegExp,workspace:string)=>{
  await target.goto(web);await target.getByRole('button',{name:'Connect workspace',exact:true}).first().click();
  const session=target.waitForResponse(r=>new URL(r.url()).pathname==='/v1/auth/dev-session'&&r.request().method()==='POST');
  await target.getByRole('button',{name}).click();const response=await session;expect(response.ok()).toBe(true);const value=await response.json();
  await expect(target.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
  return {'X-Workspace-ID':workspace,'Authorization':'Bearer '+value.token};
 };
 const request=async(method:string,url:string,data?:unknown)=>page.request.fetch(api+url,{method,headers,...(data===undefined?{}:{data})});
 const job=async(id:string)=>{const r=await request('GET','/v1/jobs/'+id);expect(r.ok(),await r.text()).toBe(true);return r.json();};
 const terminal=async(id:string,state:string)=>{await expect.poll(async()=>(await job(id)).state,{timeout:30000}).toBe(state);return job(id);};
 const evidence=async()=>{const r=await page.request.get(api+'/_fixture/evidence',{headers:controlHeaders});expect(r.ok(),await r.text()).toBe(true);return r.json();};
 const control=async(release=true)=>{const r=await page.request.post(api+'/_fixture/control',{headers:controlHeaders,data:{release}});expect(r.ok()).toBe(true);};
 const retentionPolicy=async(retention_days:1|null)=>{const r=await page.request.post(api+'/_fixture/workspace-retention',{headers:controlHeaders,data:{retention_days}});expect(r.ok(),await r.text()).toBe(true);expect((await r.json()).retention_days).toBe(retention_days);};
 const composer=()=>page.getByRole('region',{name:'Creation studio',exact:true});
 const availability=()=>composer().getByRole('note',{name:'Content availability',exact:true});
 const studio=async(capability='auto',project?:string)=>{
  await page.getByRole('button',{name:'Create',exact:true}).first().click();await page.getByLabel('Creation type',{exact:true}).selectOption('research');
  await page.getByLabel('Model',{exact:true}).selectOption(capability);
  if(project){const details=page.locator('details.advanced-options');if(await details.getAttribute('open')===null)await details.locator('summary').click();await page.getByLabel('Save to project',{exact:true}).selectOption(project);}
  await page.getByLabel('Prompt',{exact:true}).fill(QUESTION);
 };
 const clearAttachments=async()=>{while(await page.getByRole('button',{name:'Remove attachment',exact:true}).count())await page.getByRole('button',{name:'Remove attachment',exact:true}).first().click();};
 const attach=async(key:string)=>{
  const original=fixture.originals[key],file=path.join(fixture.originals_folder,original.filename);
  const complete=page.waitForResponse(r=>/^\/v1\/assets\/[^/]+\/complete$/.test(new URL(r.url()).pathname)&&r.request().method()==='POST');
  await page.getByLabel('Attach a file',{exact:true}).setInputFiles(file);const response=await complete;expect(response.status(),await response.text()).toBe(200);const asset=await response.json();
  expect(asset.state).toBe('ready');expect(asset.sha256).toBe(original.sha256);expect(asset.size_bytes).toBe(original.size_bytes);receipt.uploads[key]=asset;save();return asset;
 };
 const savedText=async(keys:string[],older=false)=>{
  const uploadsBefore=receipt.upload_reservations??0,jobsBefore=receipt.job_posts;
  await page.getByRole('button',{name:'Choose project text files',exact:true}).click();
  const picker=page.getByRole('region',{name:'Project text files',exact:true});
  if(older){
   await expect(picker).toContainText('No text files are loaded yet.');
   for(let attempts=0;attempts<8;attempts++){
    if((await Promise.all(keys.map(key=>picker.getByRole('button',{name:'Add '+fixture.originals[key].filename,exact:true}).count()))).every(Boolean))break;
    await picker.getByRole('button',{name:'Load older project files',exact:true}).click();
    await expect(picker.getByRole('status').filter({hasText:'Loading project text files'})).toHaveCount(0);
   }
  }
  for(const key of keys){const add=picker.getByRole('button',{name:'Add '+fixture.originals[key].filename,exact:true});await expect(add).toBeEnabled();await add.click();await expect(add).toBeDisabled();}
  expect(receipt.upload_reservations??0).toBe(uploadsBefore);expect(receipt.job_posts).toBe(jobsBefore);
  await page.getByRole('button',{name:'Choose project text files',exact:true}).click();
 };
 const create=async()=>{
  const quoted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/quotes'&&r.request().method()==='POST');
  const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  const q=await quoted,j=await admitted;expect(q.status(),await q.text()).toBe(201);expect(j.status(),await j.text()).toBe(202);return {quote:await q.json(),job:await j.json()};
 };
 const assertReport=(report:any,keys:string[])=>{
  expect(report.layout_version).toBe('verified-evidence-sections-v1');expect(report.claims.length).toBeGreaterThan(0);
  const byAsset=Object.fromEntries(keys.map(key=>[receipt.uploads[key].id,readFileSync(path.join(fixture.originals_folder,fixture.originals[key].filename))]));
  for(const source of report.sources){const raw=byAsset[source.asset_id] as Buffer;expect(raw).toBeTruthy();const excerpt=raw.subarray(source.start_byte,source.end_byte);expect(source.source_kind).toBe('workspace_text');expect(source.url).toBe(`workspace-text:${source.asset_id}#bytes=${source.start_byte}-${source.end_byte}`);expect(source.full_asset_sha256).toBe(hash(raw));expect(source.digest).toBe(hash(excerpt));expect(source.passage).toBe(excerpt.toString('utf8'));expect([...source.passage].length).toBeLessThanOrEqual(1600);}
  for(const claim of report.claims){expect(claim.supported).toBe(true);expect(claim.source_ids.some((id:string)=>report.sources.some((s:any)=>s.id===id&&s.passage.includes(claim.text)))).toBe(true);}
  expect(report.budget.kind).toBe('workspace_text');expect(report.budget.documents_used).toBe(keys.length);expect(report.budget.input_bytes_used).toBe(keys.reduce((n,key)=>n+fixture.originals[key].size_bytes,0));expect(report.budget.captured_passages_used).toBe(report.sources.length);expect(report.budget.captured_chars_used).toBe(report.sources.reduce((n:number,s:any)=>n+[...s.passage].length,0));
  for(const key of ['model_calls','search_calls','provider_calls'])expect(report.audit[key]).toBe(0);
  expect(report.qualification.qualified).toBe(false);expect(report.qualification.llm_synthesis).toBe(false);expect(report.qualification.live_search).toBe(false);
 };
 const oldLinks:Record<string,string>={};
 const signed=async(id:string)=>{const r=await request('GET','/v1/assets/'+id+'/download');expect(r.ok(),await r.text()).toBe(true);return(await r.json()).url;};
 const download=async(filename:string,button='Get download')=>{
  const waiting=page.waitForEvent('download');await page.getByRole('button',{name:button,exact:true}).click();const value=await waiting;expect(await value.failure()).toBeNull();const target=path.join(fixture.downloads,filename);await value.saveAs(target);return readFileSync(target);
 };
 const foreign=await browser.newContext();
 await foreign.route('**/*',async route=>{const url=new URL(route.request().url());if(!['http:','https:'].includes(url.protocol)||[api,web].includes(url.origin))await route.continue();else{receipt.unexpected_origins.push(url.origin);save();await route.abort('blockedbyclient');}});
 try{
  headers=await login(page,/^Alice /,'workspace_alpha');const foreignPage=await foreign.newPage(),foreignHeaders=await login(foreignPage,/^Bob /,'workspace_beta');
  const wallet=await(await request('GET','/v1/billing/credits')).json();
  await studio();const a=await attach('a');
  await page.goto(web+'/#/projects/'+a.project_id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
  const projectComplete=page.waitForResponse(r=>/^\/v1\/assets\/[^/]+\/complete$/.test(new URL(r.url()).pathname)&&r.request().method()==='POST');
  await page.getByLabel('Upload project source',{exact:true}).setInputFiles(path.join(fixture.originals_folder,fixture.originals.b.filename));
  const uploadedB=await projectComplete;expect(uploadedB.status(),await uploadedB.text()).toBe(200);const b=await uploadedB.json();expect(b.state).toBe('ready');expect(b.sha256).toBe(fixture.originals.b.sha256);expect(b.size_bytes).toBe(fixture.originals.b.size_bytes);receipt.uploads.b=b;save();
  await page.getByRole('button',{name:'Create in this project',exact:true}).click();await clearAttachments();await savedText(['a','b']);
  await page.reload();await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue(QUESTION);for(const key of ['a','b'])await expect(page.locator('.attachments')).toContainText(fixture.originals[key].filename);
  const originalSourceDeadline=[a.expires_at,b.expires_at].sort((left,right)=>Date.parse(left)-Date.parse(right))[0];
  await expect(availability()).toContainText('Hosted content: up to 30 days.');await expect(availability()).toContainText('Earliest selected source expiry:');await expect(availability().locator('time')).toHaveAttribute('datetime',originalSourceDeadline);receipt.retention_terms.pre_create_source_deadline=originalSourceDeadline;save();
  const first=await create();expect(first.quote.capability_id).toBe('research-documents-brief');expect(first.quote.routing.selection).toBe('auto');expect(first.quote.route).toBe('workspace-documents-readonly');
  expect(first.quote.document_sources.map((s:any)=>s.id)).toEqual([a.id,b.id]);
  for(const snapshot of first.quote.document_sources)expect(Object.keys(snapshot).sort()).toEqual(['checksum','expires_at','id','mime_type','size_bytes']);
  for(const value of Object.values(fixture.originals) as any[])expect(JSON.stringify(first.quote)).not.toContain(value.filename);
  expect(JSON.stringify(first.quote)).not.toContain('ORIGINAL_PRIVATE_');expect(Date.parse(first.quote.document_source_expires_at)).toBe(Math.min(...first.quote.document_sources.map((s:any)=>Date.parse(s.expires_at))));
  const brief=await terminal(first.job.id,'partial');assertReport(brief.result.report,['a','b']);receipt.reports.brief=brief;receipt.quotes={brief:first.quote};save();
  expect(brief.document_source_expires_at).toBe(first.quote.document_source_expires_at);await page.reload();const historyAvailability=page.getByRole('region',{name:'Job result',exact:true}).getByRole('note',{name:'Content availability',exact:true});await expect(historyAvailability).toContainText('Report and exports available no later than:');await expect(historyAvailability.locator('time')).toHaveAttribute('datetime',first.quote.document_source_expires_at);receipt.retention_terms.history_deadline_after_reload=await historyAvailability.locator('time').getAttribute('datetime');save();
  const source=brief.result.report.sources[0];await page.getByRole('region',{name:'Executive findings',exact:true}).getByRole('button',{name:source.filename,exact:true}).first().click();
  const dialog=page.getByRole('dialog');await expect(dialog.getByRole('region',{name:'Workspace text source'})).toContainText(source.digest);await expect(dialog).toContainText(source.full_asset_sha256);await expect(dialog.getByRole('link',{name:/Open original source/})).toHaveCount(0);
  const originalDownload=await download('authorized-original.txt','Download original text');expect(hash(originalDownload)).toBe(source.full_asset_sha256);await dialog.getByRole('button',{name:/close/i}).click();
  const reportJSON=await download('report.json','Export evidence report');expect(JSON.parse(reportJSON.toString())).toEqual(brief.result.report);
  oldLinks[a.id]=await signed(a.id);oldLinks[b.id]=await signed(b.id);check('genuine-encrypted-txt-auto-binds-opaque-snapshots-and-source-record-downloads-exact-original');

  await studio('research-documents-deep',brief.project_id);let lose=true,deepID='';
  await page.route('**/v1/jobs',async route=>{const origin=new URL(route.request().url()).origin;if(![api,web].includes(origin)){receipt.unexpected_origins.push(origin);save();await route.abort('blockedbyclient');return;}if(lose&&route.request().method()==='POST'){lose=false;const response=await route.fetch();expect(response.status()).toBe(202);deepID=(await response.json()).id;await route.abort('failed');}else await route.continue();});
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();await expect(page.getByRole('button',{name:'Choose project text files',exact:true})).toBeDisabled();await page.reload();await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  const deep=await terminal(deepID,'partial');await page.unroute('**/v1/jobs');assertReport(deep.result.report,['a','b']);expect(deep.charged_credits).toBe(350);expect(deep.result.report.budget.captured_passages_limit).toBe(24);receipt.reports.deep=deep;save();await page.reload();await expect(page.getByRole('region',{name:'Executive findings',exact:true})).toBeVisible();check('explicit-deep-and-lost-ack-replay-preserve-original-byte-provenance-and-history');

  for(const format of ['md','html','pdf']){
   await page.goto(web+'/#/projects/'+brief.project_id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();const controls=page.locator('.export-controls');const quoted=page.waitForResponse(r=>new URL(r.url()).pathname===`/v1/projects/${brief.project_id}/exports/quote`&&r.request().method()==='POST'&&r.request().postDataJSON().format===format&&r.request().postDataJSON().report_job_id===brief.id);await controls.getByRole('combobox',{name:/^Export format/}).selectOption(format);await controls.getByRole('combobox',{name:/^Research report/}).selectOption(brief.id);const quoteResponse=await quoted;expect(quoteResponse.status(),await quoteResponse.text()).toBe(201);const exportQuote=await quoteResponse.json();await expect(controls).toContainText('5 credits maximum');
   const expectedNormal=micros(brief.created_at)+BigInt(first.quote.retention_days)*86_400_000_000n,expectedDocuments=micros(first.quote.document_source_expires_at),expectedSource=expectedNormal<expectedDocuments?expectedNormal:expectedDocuments;expect(micros(exportQuote.export_source_expires_at)).toBe(expectedSource);const note=controls.getByRole('note',{name:'Export availability',exact:true});await expect(note).toContainText(`Hosted export retention: up to ${exportQuote.retention_days} days after publication.`);await expect(note.locator('p').filter({hasText:'Price available until'}).locator('time')).toHaveAttribute('datetime',exportQuote.expires_at);await expect(note.locator('p').filter({hasText:'Upstream source availability limit:'}).locator('time')).toHaveAttribute('datetime',exportQuote.export_source_expires_at);expect(exportQuote.expires_at).not.toBe(exportQuote.export_source_expires_at);const persisted=(await evidence()).export_quotes.find((q:any)=>q.id===exportQuote.id);expect(persisted).toEqual({id:exportQuote.id,capability_id:'export-'+format,export_source_expires_at:exportQuote.export_source_expires_at});
   let exportID='';
   if(format==='md'){
    const requestsBefore=jobRequests.length,quotesBefore=receipt.export_quote_posts;let drop=true;
    await page.route('**/v1/jobs',async route=>{const origin=new URL(route.request().url()).origin;if(![api,web].includes(origin)){receipt.unexpected_origins.push(origin);save();await route.abort('blockedbyclient');return;}if(drop&&route.request().method()==='POST'){drop=false;const response=await route.fetch();expect(response.status(),await response.text()).toBe(202);exportID=(await response.json()).id;await route.abort('failed');}else await route.continue();});
    const savedExport=()=>page.evaluate(project=>{for(let i=0;i<sessionStorage.length;i++){const key=sessionStorage.key(i)!;if(key.startsWith('tulshe:editor:')&&key.endsWith(':workspace_alpha:'+project+':export'))return JSON.parse(sessionStorage.getItem(key)!);}return null;},brief.project_id);
    await controls.getByRole('button',{name:'Export',exact:true}).click();await expect.poll(async()=>(await savedExport())?.phase).toBe('uncertain');await expect(controls.getByRole('button',{name:'Retry same export',exact:true})).toBeEnabled();const saved=await savedExport();expect(saved.quote).toEqual(exportQuote);expect(receipt.export_quote_posts).toBe(quotesBefore);await page.reload();await expect(page.getByRole('region',{name:'Project details',exact:true})).toBeVisible();await expect(controls.getByRole('button',{name:'Retry same export',exact:true})).toBeEnabled();await expect(controls.getByRole('note',{name:'Export availability',exact:true}).locator('p').filter({hasText:'Upstream source availability limit:'}).locator('time')).toHaveAttribute('datetime',exportQuote.export_source_expires_at);expect(receipt.export_quote_posts).toBe(quotesBefore);const replayed=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');await controls.getByRole('button',{name:'Retry same export',exact:true}).click();const replay=await replayed;expect(replay.status(),await replay.text()).toBe(202);expect((await replay.json()).id).toBe(exportID);expect(jobRequests.slice(requestsBefore)).toHaveLength(2);expect(jobRequests[requestsBefore]).toEqual(jobRequests[requestsBefore+1]);expect(jobRequests[requestsBefore].body.quote_id).toBe(exportQuote.id);expect(jobRequests[requestsBefore].key).toBe(saved.key);expect(receipt.export_quote_posts).toBe(quotesBefore);receipt.export_availability.replay={same_quote_key_job:true,key_sha256:hash(saved.key),added_post_only:1,export_quote_refetches:0};await page.unroute('**/v1/jobs');
   }else{const accepted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');await controls.getByRole('button',{name:'Export',exact:true}).click();const response=await accepted;expect(response.status()).toBe(202);exportID=(await response.json()).id;}
   const done=await terminal(exportID,'completed');const asset=done.result.assets[0];expect(done.charged_credits).toBe(5);expect(asset.workspace_document_export).toBe(true);expect(asset.source_job_id).toBe(brief.id);expect(micros(asset.expires_at)<=micros(exportQuote.export_source_expires_at)).toBe(true);if(format==='pdf'){expect(asset.pdf_renderer_profile.profile).toBe('bengali-latin-harfbuzz-v1');expect(asset.pdf_renderer_profile.logical_text_policy).toBe('pdf-actualtext-utf16be-v1');expect(asset.pdf_renderer_profile.uharfbuzz_version).toBe('0.57.0');}
   const raw=await download('workspace.'+format);expect(hash(raw)).toBe(asset.sha256);receipt.exports[format]={job:done,quote:exportQuote,sha256:hash(raw),size_bytes:raw.length};receipt.export_availability.formats[format]={quote_id:exportQuote.id,source_limit:exportQuote.export_source_expires_at,price_expiry:exportQuote.expires_at,hosted_retention_days:exportQuote.retention_days,manifest_expiry:asset.expires_at,persisted_and_visible_exact_iso:true};oldLinks[asset.asset_id]=await signed(asset.asset_id);save();
  }
  expect(receipt.export_quote_posts).toBe(3);receipt.export_availability.successful_export_quotes=3;receipt.export_availability.passed=true;save();
  check('three-real-report-export-quotes-jobs-downloads-preserve-document-lineage-and-checksums');
  await page.goto(web+'/#/projects/'+brief.project_id);const copied=page.waitForResponse(r=>new URL(r.url()).pathname===`/v1/projects/${brief.project_id}/branches`&&r.request().method()==='POST');await page.getByRole('button',{name:'Copy project',exact:true}).click();const copyResponse=await copied;expect(copyResponse.status()).toBe(201);receipt.branch=await copyResponse.json();for(const [id,mapped] of Object.entries(receipt.branch.asset_mapping) as [string,string][]){if(oldLinks[id])oldLinks[mapped]=await signed(mapped);}save();check('synchronous-project-copy-retains-dependent-export-authority-without-new-charge');

  await studio('research-documents-brief',brief.project_id);await clearAttachments();
  const projectAssetsURL=(url:URL)=>url.pathname===`/v1/projects/${brief.project_id}/assets`;
  await page.route(projectAssetsURL,async route=>{const url=new URL(route.request().url());if(![api,web].includes(url.origin)){receipt.unexpected_origins.push(url.origin);save();await route.abort('blockedbyclient');return;}url.searchParams.set('limit','1');receipt.paged_project_file_requests=(receipt.paged_project_file_requests??0)+1;save();await route.continue({url:url.href});});
  await savedText(['a','b'],true);await page.unroute(projectAssetsURL);expect(receipt.paged_project_file_requests).toBeGreaterThanOrEqual(5);
  await expect(availability()).toContainText('Hosted content: up to 30 days.');await retentionPolicy(1);await control(false);
  const jobsBeforeTerms=receipt.job_posts,quotesBeforeTerms=receipt.quote_posts,canonicalBeforeTerms=await evidence();
  const shorterResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/quotes'&&r.request().method()==='POST');await composer().getByRole('button',{name:'Create',exact:true}).click();const shorter=await shorterResponse;expect(shorter.status(),await shorter.text()).toBe(201);const shorterQuote=await shorter.json();
  expect(shorterQuote.retention_days).toBe(1);expect(shorterQuote.document_sources).toEqual(first.quote.document_sources);expect(Date.parse(shorterQuote.document_source_expires_at)).toBe(Date.parse(shorterQuote.created_at)+86400000);await expect(composer().locator('.composer-message')).toContainText('availability terms changed');await expect(composer().getByRole('button',{name:'Create',exact:true})).toBeEnabled();await expect(availability()).toContainText('Hosted content: up to 1 day.');await expect(availability().locator('time')).toHaveAttribute('datetime',shorterQuote.document_source_expires_at);expect(receipt.job_posts).toBe(jobsBeforeTerms);expect(receipt.quote_posts).toBe(quotesBeforeTerms+1);
  const heldAfterTerms=await evidence();expect(heldAfterTerms.jobs.length).toBe(canonicalBeforeTerms.jobs.length);expect(heldAfterTerms.held_credits).toBe(canonicalBeforeTerms.held_credits);
  const stored=await page.evaluate(quoteID=>{for(const name of Object.keys(sessionStorage)){if(!name.startsWith('tulshe:submission:'))continue;try{const value=JSON.parse(sessionStorage.getItem(name)!);if(value.quote?.id===quoteID)return {key:value.key,phase:value.phase};}catch{}}return null;},shorterQuote.id);expect(stored?.phase).toBe('ready');expect(typeof stored?.key).toBe('string');
  const retainedRequest=page.waitForRequest(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST'),retainedResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');await composer().getByRole('button',{name:'Create',exact:true}).click();const acceptedRequest=await retainedRequest,acceptedResponse=await retainedResponse;expect(acceptedResponse.status(),await acceptedResponse.text()).toBe(202);expect(acceptedRequest.postDataJSON().quote_id).toBe(shorterQuote.id);expect(acceptedRequest.headers()['idempotency-key']).toBe(stored!.key);expect(receipt.quote_posts).toBe(quotesBeforeTerms+1);const cancel={quote:shorterQuote,job:await acceptedResponse.json()};receipt.retention_terms.real_policy_race={shorter_quote_id:shorterQuote.id,retention_days:1,deadline:shorterQuote.document_source_expires_at,first_click_job_posts:0,first_click_added_quote_posts:1,second_click_reused_quote_and_key:true,idempotency_key_sha256:hash(stored!.key),original_source_snapshots_unchanged:true};save();
  await expect.poll(async()=>(await evidence()).calls.document_captured).toBe(3);await page.getByRole('button',{name:'Cancel job',exact:true}).click();await control();const cancelled=await terminal(cancel.job.id,'cancelled');expect(cancelled.result).toBeNull();expect(cancelled.charged_credits).toBe(0);expect(cancelled.released_credits).toBe(80);await retentionPolicy(null);expect((await evidence()).workspace_retention_days).toBeNull();receipt.retention_terms.workspace_policy_restored_null=true;receipt.cancel=cancelled;check('running-local-document-cancel-discards-captured-excerpts-and-releases-eighty-once');
  await studio('research-documents-brief',brief.project_id);await clearAttachments();const c=await attach('c');await control(false);const deleted=await create();await expect.poll(async()=>(await evidence()).calls.document_captured).toBe(4);const removal=await request('DELETE','/v1/assets/'+c.id);expect(removal.ok(),await removal.text()).toBe(true);await control();const removed=await terminal(deleted.job.id,'cancelled');expect(removed.result).toBeNull();expect(removed.charged_credits).toBe(0);expect(removed.released_credits).toBe(80);receipt.deleted_before_publication=removed;check('actual-source-delete-after-capture-prevents-publication-and-refunds-original-hold');
  await studio('research-documents-brief',brief.project_id);await clearAttachments();const d=await attach('d');const expiry=await create();const expiring=await terminal(expiry.job.id,'partial');assertReport(expiring.result.report,['d']);receipt.reports.expiring=expiring;oldLinks[d.id]=await signed(d.id);save();

  const beforeRevocation=await evidence();receipt.before_revocation={financial_digest:beforeRevocation.financial_digest,audit_hashes:beforeRevocation.audit_hashes};
  const removedA=await request('DELETE','/v1/assets/'+a.id);expect(removedA.ok(),await removedA.text()).toBe(true);
  const expired=await page.request.post(api+'/_fixture/expire-source',{headers:controlHeaders,data:{asset_id:d.id}});expect(expired.ok()).toBe(true);
  for(const retained of [brief,deep,expiring]){
   const hidden=await job(retained.id);expect(hidden.result).toBeNull();expect(hidden.output_text??'').toBe('');expect(hidden.charged_credits).toBe(retained.charged_credits);
   const events=await request('GET','/v1/jobs/'+retained.id+'/events?follow=false');expect(events.status()).toBe(410);expect(await events.text()).not.toContain('ORIGINAL_PRIVATE_');
  }
  for(const retained of [brief,deep])for(const format of ['md','html','pdf']){const denied=await request('POST',`/v1/projects/${brief.project_id}/exports/quote`,{format,report_job_id:retained.id});expect(denied.status()).toBe(410);}
  const revokedIDs=[a.id,d.id,...Object.values(receipt.exports).map((v:any)=>v.job.result.assets[0].asset_id),...Object.entries(receipt.branch.asset_mapping).filter(([id])=>id===a.id||Object.values(receipt.exports).some((v:any)=>v.job.result.assets[0].asset_id===id)).map(([,id])=>id)] as string[];
  for(const id of revokedIDs){const fresh=await request('GET','/v1/assets/'+id+'/download');expect([404,410]).toContain(fresh.status());if(oldLinks[id]){const old=await page.request.get(oldLinks[id]);expect([404,410]).toContain(old.status());}}
  await page.getByRole('button',{name:'Account',exact:true}).click();await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();
  await expect(page.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();
  const account=await request('GET','/v1/account/export');expect(account.ok(),await account.text()).toBe(true);const accountText=await account.text();for(const marker of ['ORIGINAL_PRIVATE_ALPHA','ORIGINAL_PRIVATE_EXPIRY'])expect(accountText).not.toContain(marker);
  const archiveResponse=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/account/export/archive');
  const archiveRaw=await download('account-after-revocation.zip','Export account data');const archive=await archiveResponse;expect(archive.status()).toBe(200);expect(archive.headers()['cache-control']).toContain('no-store');receipt.account_archive={sha256:hash(archiveRaw),size_bytes:archiveRaw.length};
  const afterRevocation=await evidence();expect(afterRevocation.financial_digest).toBe(beforeRevocation.financial_digest);for(const [id,digest] of Object.entries(beforeRevocation.audit_hashes))expect(afterRevocation.audit_hashes[id]).toBe(digest);
  check('deletion-and-expiry-hide-api-sse-account-export-report-exports-and-old-fresh-copied-downloads-without-financial-loss');
  for(const id of [a.id,b.id,d.id]){const denied=await foreignPage.request.get(api+'/v1/assets/'+id+'/download',{headers:foreignHeaders});expect(denied.status()).toBe(404);}for(const id of [brief.id,deep.id]){const denied=await foreignPage.request.get(api+'/v1/jobs/'+id,{headers:foreignHeaders});expect(denied.status()).toBe(404);}check('foreign-workspace-never-acquires-original-or-report-content');
  await expect.poll(async()=>{const value=await evidence();return [value.plaintext_transients,value.decoder_staging];},{timeout:10000}).toEqual([[],[]]);
  const final=await evidence(),after=await(await request('GET','/v1/billing/credits')).json();expect(final.jobs).toHaveLength(8);expect(final.settlements).toBe(8);expect(final.total_charge).toBe(525);expect(final.total_released).toBe(160);expect(final.held_credits).toBe(0);expect(wallet.available_credits-after.available_credits).toBe(525);expect(after.held_credits).toBe(0);
  expect(final.model_stages).toBe(0);expect(final.inference_attempts).toBe(0);expect(final.unexpected_commands).toEqual([]);expect(final.unexpected_http).toEqual([]);expect(final.calls.forbidden_operation??0).toBe(0);expect(final.plaintext_transients).toEqual([]);expect(final.decoder_staging).toEqual([]);expect(final.decoder_calls).toHaveLength(4);expect(receipt.upload_reservations).toBe(4);expect(receipt.job_posts).toBe(10);expect(receipt.quote_posts).toBe(5);expect(receipt.export_quote_posts).toBe(3);expect(final.workspace_retention_days).toBeNull();expect(receipt.unexpected_origins).toEqual([]);receipt.final=final;save();check('eight-admissions-reconcile-525-charged-160-released-zero-holds-and-zero-model-search-provider-calls');
 }finally{await foreign.close().catch(()=>{});}
});

test('new project upload honors real saved retention without new research jobs',async({page})=>{
 if(process.env.TULSHE_WORKSPACE_DOCUMENTS_EXECUTION_RELEASE!=='1')throw new Error('Explicit owned workspace-documents release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_WORKSPACE_DOCUMENTS_FIXTURE!,'utf8'));
 const first=JSON.parse(readFileSync(fixture.browser_receipt,'utf8'));
 expect(first.final.jobs).toHaveLength(8);expect(first.retention_terms.workspace_policy_restored_null).toBe(true);
 const api=fixture.api,controlHeaders={'X-Workspace-Documents-Key':fixture.control_key};
 const proof:any={passed:false,scope:'Real saved workspace policy and new original TXT upload; no new jobs, quotes or model work.',upload_reservations:0,job_posts:0,research_quote_posts:0,unexpected_origins:[]};
 const save=()=>writeFileSync(fixture.upload_retention_receipt,JSON.stringify(proof,null,2)+'\n');
 await page.route('**/*',async route=>{const url=new URL(route.request().url());if(!['http:','https:'].includes(url.protocol)||[api,fixture.web].includes(url.origin))await route.continue();else{proof.unexpected_origins.push(url.origin);save();await route.abort('blockedbyclient');}});
 page.on('request',request=>{const name=new URL(request.url()).pathname;if(request.method()==='POST'){if(name==='/v1/jobs')proof.job_posts++;if(name==='/v1/quotes')proof.research_quote_posts++;if(name==='/v1/assets/uploads')proof.upload_reservations++;save();}});
 const evidence=async()=>{const response=await page.request.get(api+'/_fixture/evidence',{headers:controlHeaders});expect(response.ok(),await response.text()).toBe(true);return response.json();};
 let headers:Record<string,string>={};
 const request=async(method:string,url:string)=>page.request.fetch(api+url,{method,headers});
 try{
  await page.goto(fixture.web);await page.getByRole('button',{name:'Connect workspace',exact:true}).first().click();const sessionResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/auth/dev-session'&&response.request().method()==='POST');await page.getByRole('button',{name:/^Alice /}).click();const session=await(await sessionResponse).json();headers={'X-Workspace-ID':'workspace_alpha','Authorization':'Bearer '+session.token};await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
  const before=await evidence();expect(before.jobs).toHaveLength(8);expect(before.decoder_calls).toHaveLength(4);expect(before.held_credits).toBe(0);
  await page.getByRole('button',{name:'Account',exact:true}).click();await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Local test identity verification expires'})).toBeVisible();
  const savePolicy=async(days:string)=>{await page.getByLabel('Retention days',{exact:true}).fill(days);const changed=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/workspaces/workspace_alpha/settings'&&response.request().method()==='PATCH');await page.getByRole('button',{name:'Save workspace policies',exact:true}).click();const response=await changed;expect(response.status(),await response.text()).toBe(200);expect((await response.json()).retention_days).toBe(Number(days));await expect(page.getByRole('status').filter({hasText:'Workspace settings saved'})).toBeVisible();};
  await savePolicy('1');
  await page.goto(fixture.web+'/#/projects/'+first.reports.brief.project_id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
  const reserveResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/assets/uploads'&&response.request().method()==='POST'),completeResponse=page.waitForResponse(response=>/^\/v1\/assets\/[^/]+\/complete$/.test(new URL(response.url()).pathname)&&response.request().method()==='POST');
  const started=Date.now();await page.getByLabel('Upload project source',{exact:true}).setInputFiles(path.join(fixture.originals_folder,fixture.originals.b.filename));const reservation=await reserveResponse,completion=await completeResponse;expect(reservation.status(),await reservation.text()).toBe(201);expect(completion.status(),await completion.text()).toBe(200);const reserved=(await reservation.json()).asset,completed=await completion.json();expect(completed.state).toBe('ready');expect(completed.id).toBe(reserved.id);expect(completed.sha256).toBe(fixture.originals.b.sha256);expect(completed.expires_at).toBe(reserved.expires_at);expect(Date.parse(completed.expires_at)).toBeGreaterThanOrEqual(started+86400000);expect(Date.parse(completed.expires_at)).toBeLessThanOrEqual(Date.now()+86400000);
  const replay=await request('POST','/v1/assets/'+completed.id+'/complete');expect(replay.status(),await replay.text()).toBe(200);expect((await replay.json()).expires_at).toBe(reserved.expires_at);
  const signed=await request('GET','/v1/assets/'+completed.id+'/download');expect(signed.status(),await signed.text()).toBe(200);const oldLink=(await signed.json()).url;expect(new URL(oldLink).origin).toBe(api);const downloaded=await page.request.get(oldLink);expect(downloaded.status()).toBe(200);const originalBytes=await downloaded.body();expect(hash(originalBytes)).toBe(fixture.originals.b.sha256);writeFileSync(path.join(fixture.downloads,'upload-retention-original.txt'),originalBytes,{mode:0o600});
  await page.getByRole('button',{name:'Account',exact:true}).click();await savePolicy('30');const retained=await request('GET','/v1/assets/'+completed.id);expect(retained.status()).toBe(200);expect((await retained.json()).expires_at).toBe(reserved.expires_at);
  const expired=await page.request.post(api+'/_fixture/expire-source',{headers:controlHeaders,data:{asset_id:completed.id}});expect(expired.status()).toBe(200);expect((await request('GET','/v1/assets/'+completed.id+'/download')).status()).toBe(410);expect((await page.request.get(oldLink)).status()).toBe(404);
  const restored=await page.request.post(api+'/_fixture/workspace-retention',{headers:controlHeaders,data:{retention_days:null}});expect(restored.status()).toBe(200);
  const after=await evidence();expect(after.jobs).toHaveLength(8);expect(after.quote_count).toBe(before.quote_count);expect(after.financial_digest).toBe(before.financial_digest);expect(after.settlements).toBe(8);expect(after.total_charge).toBe(525);expect(after.total_released).toBe(160);expect(after.held_credits).toBe(0);expect(after.decoder_calls).toHaveLength(5);expect(after.workspace_retention_days).toBeNull();expect(after.plaintext_transients).toEqual([]);expect(after.decoder_staging).toEqual([]);expect(proof.upload_reservations).toBe(1);expect(proof.job_posts).toBe(0);expect(proof.research_quote_posts).toBe(0);
  expect(proof.unexpected_origins).toEqual([]);proof.passed=true;proof.reserved_expiry=reserved.expires_at;proof.completion_expiry_preserved=true;proof.replay_without_additional_decoder=true;proof.real_stepup_policy_days=1;proof.real_relaxation_days=30;proof.relaxation_did_not_extend=true;proof.authorized_original_download_sha256=hash(originalBytes);proof.fresh_expired_download_status=410;proof.old_expired_download_status=404;proof.cumulative_uploads=5;proof.cumulative_decoder_invocations=5;proof.jobs=8;proof.quotes_unchanged=true;proof.financial_digest_unchanged=true;proof.workspace_override_restored_null=true;proof.plaintext_before_disposal_empty=true;save();
 }catch(error){proof.failure_class=error instanceof Error?error.name:'Unknown';save();throw error;}
});
