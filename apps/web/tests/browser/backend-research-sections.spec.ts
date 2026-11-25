import {test,expect,type Page} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import path from 'node:path';

const hash=(value:Buffer|string)=>createHash('sha256').update(value).digest('hex');

test('verified research sections preserve canonical evidence and real inert document exports',async({page,browser})=>{
 if(process.env.TULSHE_RESEARCH_SECTIONS_EXECUTION_RELEASE!=='1')throw new Error('Explicit owned research-sections release required');
 const fixture=JSON.parse(readFileSync(process.env.TULSHE_RESEARCH_SECTIONS_FIXTURE!,'utf8'));
 const api=fixture.api,web=fixture.web,headers={'X-Workspace-ID':'workspace_alpha'},authority={'X-Research-Fixture-Key':fixture.control_key};
 const checks:{id:string;passed:true;detail?:unknown}[]=[];
 const receipt:any={job_posts:0,download_events:0,exports:{},unexpected_browser_origins:[]};
 const save=()=>writeFileSync(fixture.browser_receipt,JSON.stringify(receipt,null,2)+'\n');
 const check=(id:string,detail?:unknown)=>{checks.push({id,passed:true,detail});writeFileSync(fixture.checks_file,JSON.stringify(checks,null,2)+'\n');save();};
 page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST'){receipt.job_posts++;save();}});
 page.on('download',()=>{receipt.download_events++;save();});
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url());
  if(!['http:','https:'].includes(url.protocol)||[api,web].includes(url.origin))await route.continue();
  else{receipt.unexpected_browser_origins.push(url.origin);save();await route.abort('blockedbyclient');}
 });
 const job=async(id:string)=>{const r=await page.request.get(api+'/v1/jobs/'+id,{headers});expect(r.status(),await r.text()).toBe(200);return r.json();};
 const terminal=async(id:string,state:string)=>{await expect.poll(async()=>(await job(id)).state,{timeout:30000}).toBe(state);return job(id);};
 const evidence=async()=>{const r=await page.request.get(api+'/_fixture/evidence',{headers:authority});expect(r.ok(),await r.text()).toBe(true);return r.json();};
 const control=async(release=true)=>{const r=await page.request.post(api+'/_fixture/control',{headers:authority,data:{release}});expect(r.ok(),await r.text()).toBe(true);};
 const login=async(target:Page,name:RegExp)=>{
  await target.goto(web);await target.getByRole('button',{name:'Connect workspace',exact:true}).first().click();
  await target.getByRole('button',{name}).click();await expect(target.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
 };
 const selectProject=async(id:string)=>{
  const details=page.locator('details.advanced-options');
  if(await details.getAttribute('open')===null)await details.locator('summary').click();
  await page.getByLabel('Save to project',{exact:true}).selectOption(id);
 };
 const create=async(capability:string,projectID?:string)=>{
  await page.getByRole('button',{name:'Create',exact:true}).first().click();
  await page.getByLabel('Creation type',{exact:true}).selectOption('research');
  await page.getByLabel('Model',{exact:true}).selectOption(capability);
  if(projectID)await selectProject(projectID);
  await page.getByLabel('Prompt',{exact:true}).fill('Synthetic solar research evidence sections.');
  const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
  await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
  const response=await admitted;expect(response.status(),await response.text()).toBe(202);return response.json();
 };
 const layout=async(report:any)=>{
  expect(report.layout_version).toBe(fixture.layout_version);
  const ids=report.claims.map((claim:any)=>claim.id),themes=['background','findings','methods','applications','timeline','risks'];
  const thematic=report.sections.filter((row:any)=>themes.includes(row.kind)).flatMap((row:any)=>row.claim_ids);
  expect([...thematic].sort()).toEqual([...ids].sort());expect(new Set(thematic).size).toBe(ids.length);
  expect(report.sections.find((row:any)=>row.kind==='executive_summary').claim_ids).toEqual(ids.slice(0,3));
  expect(report.sections.find((row:any)=>row.kind==='limitations').notes).toEqual(report.unresolved_questions);
  for(const section of report.sections){
   expect(section.id).toBe('section_'+section.kind);expect(section.title).toBe(fixture.titles[section.kind]);
   await expect(page.getByRole('region',{name:section.title,exact:true})).toBeVisible();
  }
  for(const claim of report.claims){
   const source=report.sources.find((row:any)=>row.id===claim.source_ids[0]);expect(source.passage).toContain(claim.text);expect(hash(source.passage)).toBe(source.digest);
  }
  expect(report.qualification.synthetic_corpus).toBe(true);expect(report.qualification.llm_synthesis).toBe(false);expect(report.qualification.live_search).toBe(false);
  await expect(page.locator('.research-report script,.research-report img')).toHaveCount(0);
  expect(await page.evaluate(()=>(globalThis as any).__researchSectionsXss)).toBeUndefined();
 };

 await login(page,/^Alice /);
 const before=await(await page.request.get(api+'/v1/billing/credits',{headers})).json();
 await control();
 const brief=await create('research-brief');const briefDone=await terminal(brief.id,'partial');receipt.brief=briefDone;save();
 await layout(briefDone.result.report);
 expect(briefDone.result.report.claims).toHaveLength(fixture.corpus.length);
 const source=briefDone.result.report.sources[0];
 await page.getByRole('region',{name:'Executive findings',exact:true}).getByRole('button',{name:source.title,exact:true}).first().click();
 const drawer=page.getByRole('dialog');await expect(drawer).toContainText(source.passage);await expect(drawer).toContainText(source.digest);
 await drawer.getByRole('button',{name:/close/i}).click();
 await expect(page.getByRole('button',{name:'Export evidence report',exact:true})).toBeVisible();
 check('brief-layout-links-exact-canonical-evidence-and-keeps-untrusted-markup-inert');

 let firstAck=true,deepID='';const posts:any[]=[];
 page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')posts.push({key:request.headers()['idempotency-key'],body:request.postDataJSON()});});
 await page.route('**/v1/jobs',async route=>{
  if(firstAck&&route.request().method()==='POST'){firstAck=false;const response=await route.fetch();expect(response.status()).toBe(202);deepID=(await response.json()).id;await route.abort('failed');}
  else await route.continue();
 });
 await page.getByRole('button',{name:'Create',exact:true}).first().click();await page.getByLabel('Creation type',{exact:true}).selectOption('research');
 await page.getByLabel('Model',{exact:true}).selectOption('research-deep');await selectProject(brief.project_id);
 await page.getByLabel('Prompt',{exact:true}).fill('Synthetic solar research evidence sections.');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeVisible();await page.reload();await page.getByRole('button',{name:'Retry creation',exact:true}).click();
 const deep=await terminal(deepID,'partial');expect(posts).toHaveLength(2);expect(posts[1]).toEqual(posts[0]);await page.unroute('**/v1/jobs');
 await layout(deep.result.report);expect(deep.charged_credits).toBe(350);receipt.deep=deep;save();
 await page.reload();await layout(deep.result.report);
 check('deep-research-lost-ack-recovers-same-job-layout-budget-and-history');

 const canonicalBefore=await job(brief.id);const exact='**/v1/jobs/'+brief.id;
 await page.route(exact,async route=>{
  const response=await route.fetch(),value=await response.json();
  value.result.report.sections[0].title='Injected unapproved heading';
  value.result.report.sections[0].notes=['Injected unsupported section note'];
  value.result.report.claims.push({id:'forged_added_claim',text:'Injected unsupported factual claim.',source_ids:[source.id],supported:true,conflict:false});
  await route.fulfill({response,json:value});
 });
 await page.goto(web+'/#/jobs/'+brief.id);await page.reload();
 await expect(page.getByRole('alert')).toContainText('Report sections could not be verified. Showing the saved evidence instead.');
 for(const text of ['Injected unapproved heading','Injected unsupported section note','Injected unsupported factual claim.'])await expect(page.locator('.research-report')).not.toContainText(text);
 await expect(page.locator('.research-report')).toContainText(source.passage);
 await page.unroute(exact);await page.reload();await layout(briefDone.result.report);
 expect((await job(brief.id)).result).toEqual(canonicalBefore.result);
 check('invalid-layout-and-added-unsupported-claim-fall-back-safely-and-recover-without-job-mutation');
 await page.route(exact,async route=>{const response=await route.fetch(),value=await response.json();delete value.result.report.sections;delete value.result.report.layout_version;await route.fulfill({response,json:value});});
 await page.reload();await expect(page.getByRole('region',{name:'Executive findings',exact:true})).toHaveCount(0);
 await expect(page.locator('.research-report')).toContainText(source.passage);
 await expect(page.getByRole('alert').filter({hasText:'Report sections could not be verified'})).toHaveCount(0);
 await page.unroute(exact);await page.reload();await layout(briefDone.result.report);
 check('legacy-get-response-without-both-optional-fields-remains-readable-with-quiet-fallback');

 for(const format of ['md','html','pdf']){
  await page.goto(web+'/#/projects/'+brief.project_id);await expect(page.getByRole('region',{name:'Project details'})).toBeVisible();
  const exportControls=page.locator('.export-controls');
  await exportControls.getByRole('combobox',{name:/^Export format/}).selectOption(format);
  await exportControls.getByRole('combobox',{name:/^Research report/}).selectOption(brief.id);
  await expect(page.locator('.export-controls')).toContainText('5 credits maximum');
  const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Export',exact:true}).click();const response=await admitted;expect(response.status(),await response.text()).toBe(202);const accepted=await response.json();
  const done=await terminal(accepted.id,'completed');expect(done.charged_credits).toBe(5);expect(done.result.assets[0].source_job_id).toBe(brief.id);
  const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const download=await downloaded;expect(await download.failure()).toBeNull();
  const target=path.join(fixture.downloads,'sections.'+format);await download.saveAs(target);const raw=readFileSync(target);
  expect(hash(raw)).toBe(done.result.assets[0].sha256);expect(raw.length).toBe(done.result.assets[0].size_bytes);
  if(format!=='pdf'){
   const text=raw.toString('utf8');for(const section of briefDone.result.report.sections)expect(text).toContain(section.title);
   for(const item of briefDone.result.report.sources)expect(text).toContain(item.digest);
   expect(text).not.toContain('<script>globalThis');expect(text).not.toContain('<img src=x>');
  }else{expect(raw.subarray(0,5).toString()).toBe('%PDF-');for(const action of ['/JavaScript','/OpenAction','/Launch','/URI'])expect(raw.includes(Buffer.from(action))).toBe(false);}
  receipt.exports[format]={job:done,download_sha256:hash(raw),download_bytes:raw.length};save();
  check('actual-'+format+'-quote-job-browser-download-retains-sections-evidence-and-one-five-credit-charge');
 }

 await control(false);const cancelled=await create('research-brief',brief.project_id);
 await expect.poll(async()=>(await evidence()).calls.research_start).toBe(3);
 await page.getByRole('button',{name:'Cancel job',exact:true}).click();await control();const cancelledDone=await terminal(cancelled.id,'cancelled');
 expect(cancelledDone.result).toBeNull();expect(cancelledDone.charged_credits).toBe(0);expect(cancelledDone.released_credits).toBe(80);
 receipt.cancel=cancelledDone;save();
 check('running-research-cancellation-refunds-once-without-publishing-report-or-sections');
 const foreignContext=await browser.newContext();
 try{
  const foreign=await foreignContext.newPage();await login(foreign,/^Bob /);const foreignHeaders={'X-Workspace-ID':'workspace_beta'};
  for(const id of [brief.id,deep.id]){const denied=await foreign.request.get(api+'/v1/jobs/'+id,{headers:foreignHeaders});expect(denied.status()).toBe(404);}
  for(const value of Object.values(receipt.exports) as any[]){const denied=await foreign.request.get(api+'/v1/assets/'+value.job.result.assets[0].asset_id+'/download',{headers:foreignHeaders});expect(denied.status()).toBe(404);}
 }finally{await foreignContext.close().catch(()=>{});}
 check('foreign-workspace-cannot-read-report-layout-or-any-export-download');
 const after=await(await page.request.get(api+'/v1/billing/credits',{headers})).json(),canonical=await evidence();
 expect(canonical.jobs).toHaveLength(6);expect(canonical.settlements).toBe(6);expect(canonical.total_charge).toBe(445);expect(canonical.total_released).toBe(80);expect(canonical.held_credits).toBe(0);
 expect(before.available_credits-after.available_credits).toBe(445);expect(after.held_credits).toBe(0);
 expect(canonical.model_stages).toBe(0);expect(canonical.inference_attempts).toBe(0);expect(canonical.calls.research_start).toBe(3);expect(canonical.calls.research_closed).toBe(3);
 for(const key of Object.keys(canonical.calls))expect(key.startsWith('forbidden')).toBe(false);
 expect(receipt.job_posts).toBe(7);expect(receipt.download_events).toBe(3);expect(receipt.unexpected_browser_origins).toEqual([]);
 receipt.canonical=canonical;save();check('six-canonical-jobs-reconcile-445-charged-80-released-zero-holds-zero-model-provider-egress');
});
