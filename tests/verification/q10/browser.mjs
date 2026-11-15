// Independent Images acceptance. The output lane uses one real admitted image job.
// Lost acknowledgement is a transport fixture; no image response is fabricated.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {mkdirSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium,expect}=require('@playwright/test');
const AxeBuilder=require('@axe-core/playwright').default;
const base=process.env.TULSHE_WEB_URL??'http://127.0.0.1:5173';
const outputEnabled=process.env.TULSHE_VERIFY_IMAGE_OUTPUT==='1';
const filter=process.env.TULSHE_Q10_FILTER??'';
const out=path.join(root,'artifacts/verification/q10');mkdirSync(out,{recursive:true});
const sha=execFileSync('git',['rev-parse','HEAD'],{cwd:root,encoding:'utf8'}).trim();
const dirty=!!execFileSync('git',['status','--porcelain','--','.',':!artifacts/verification'],{cwd:root,encoding:'utf8'}).trim();
const browser=await chromium.launch({headless:true});const results=[];
const studio=page=>page.getByRole('region',{name:'Creation studio',exact:true});
const prompt=page=>page.getByLabel('Prompt',{exact:true});
const details=page=>page.getByRole('region',{name:'Creation details',exact:true});
const create=page=>studio(page).getByRole('button',{name:/^(Create|Retry creation)$/,exact:true});
const isSubmit=request=>request.method()==='POST'&&new URL(request.url()).pathname==='/v1/jobs';
async function connectImage(page){
 await page.goto(base);await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
 await page.getByRole('button',{name:'Alice Owner · Alpha',exact:true}).click();
 await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 await page.getByLabel('Creation type',{exact:true}).selectOption('image');
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue('auto');
 await prompt(page).fill('Q10 synthetic verification: a red ceramic cup on a white desk, no lettering.');
 await expect(details(page)).toContainText('20 credits',{timeout:15000});
 await expect(create(page)).toBeEnabled({timeout:15000});
}
async function run(name,fn){
 if(filter&&!name.includes(filter))return;
 const context=await browser.newContext({viewport:{width:1280,height:900}}),page=await context.newPage();
 const errors=[];page.on('pageerror',error=>errors.push(error.message));
 try{const result=await fn(page);assert.deepEqual(errors,[]);results.push(result?.skip?{name,status:'SKIP',reason:result.skip}:{name,status:'PASS'});}
 catch(error){results.push({name,status:'FAIL',error:String(error)});await page.screenshot({path:path.join(out,`${name}-failure.png`),fullPage:true});}
 finally{await context.close();}
}
try{
 await run('images-option-auto-price-and-no-review',async page=>{
  await connectImage(page);
  assert.deepEqual(await page.getByLabel('Creation type',{exact:true}).locator('option').allTextContents(),['Texts','Music','Images','Videos','Research']);
  await expect(page.getByLabel('Task difficulty',{exact:true})).toHaveValue('standard');
  await expect(details(page)).toContainText(/FLUX.*Klein/i);
  await expect(details(page)).toContainText(/Unqualified route/i);
  await expect(page.getByRole('button',{name:/^Review/})).toHaveCount(0);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Attach file',exact:true})).toHaveCount(0);
  await page.screenshot({path:path.join(out,'images-desktop.png'),fullPage:true});
 });
 await run('image-difficulty-and-manual-model-remain-explicit',async page=>{
  await connectImage(page);
  for(const level of ['simple','advanced','standard']){
   await page.getByLabel('Task difficulty',{exact:true}).selectOption(level);
   await expect(details(page)).toContainText(/FLUX.*Klein/i);
   await expect(details(page)).toContainText('20 credits');
  }
  const model=page.getByLabel('Model',{exact:true});
  await expect(model.locator('option[value="image-z-turbo"]')).toBeDisabled();
  await model.selectOption('image-flux-klein');
  await page.getByLabel('Task difficulty',{exact:true}).selectOption('advanced');
  await expect(model).toHaveValue('image-flux-klein');
  await expect(details(page)).toContainText(/Selected model.*FLUX/i);
 });
 await run('declared-image-controls-and-invalid-dimensions-block-dispatch',async page=>{
  await connectImage(page);await page.getByText('Options and details',{exact:true}).click();
  await expect(page.getByLabel('Width (pixels)',{exact:true})).toHaveValue('512');
  await expect(page.getByLabel('Height (pixels)',{exact:true})).toHaveValue('512');
  await expect(page.getByLabel(/^Model inference steps/)).toHaveValue('4');
  await expect(page.getByLabel('Seed',{exact:true})).toHaveValue('0');
  let quotes=0,admissions=0;
  page.on('request',request=>{const p=new URL(request.url()).pathname;if(request.method()==='POST'&&p==='/v1/quotes')quotes++;if(isSubmit(request))admissions++;});
  await page.getByLabel('Width (pixels)',{exact:true}).fill('513');
  await create(page).click();await expect(page.getByRole('alert')).toContainText(/multiple|32/i);
  assert.equal(quotes,0);assert.equal(admissions,0);
  await expect(prompt(page)).toHaveValue(/Q10 synthetic verification/);
 });
 await run('one-image-job-survives-lost-ack-and-publishes-preview',async page=>{
  if(!outputEnabled)return {skip:'Physical output is an explicit opt-in; this default run does not execute or qualify image generation.'};
  await connectImage(page);
  const attempts=[],jobs=[];
  await page.route('**/v1/jobs',async route=>{
   if(!isSubmit(route.request()))return route.continue();
   attempts.push({body:route.request().postDataJSON(),key:route.request().headers()['idempotency-key']});
   const response=await route.fetch();jobs.push(await response.json());
   if(attempts.length===1)return route.abort('timedout');
   await route.fulfill({response});
  });
  await create(page).click();await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toBeEnabled({timeout:15000});
  await expect(prompt(page)).toBeDisabled();
  await page.getByRole('button',{name:'Retry creation',exact:true}).click();
  const result=page.getByRole('region',{name:'Job result',exact:true});
  await expect(result).toBeVisible({timeout:15000});
  const preview=page.getByRole('img',{name:'Generated image result',exact:true});
  await expect(preview).toBeVisible({timeout:180000});
  await expect.poll(()=>preview.evaluate(img=>img.complete&&img.naturalWidth>0&&img.naturalHeight>0),{timeout:30000}).toBe(true);
  const dimensions=await preview.evaluate(img=>({width:img.naturalWidth,height:img.naturalHeight}));
  assert.deepEqual(dimensions,{width:512,height:512});
  assert.equal(attempts.length,2);assert.deepEqual(attempts[0],attempts[1]);assert.equal(jobs[0].id,jobs[1].id);
  await expect(result).toContainText('Model output');await expect(result).toContainText('image/png');
  await expect(result.getByRole('button',{name:'Get download',exact:true})).toBeVisible();
  await result.getByRole('button',{name:'Refresh preview',exact:true}).click();
  await expect.poll(()=>preview.evaluate(img=>img.complete&&img.naturalWidth===512)).toBe(true);
  await page.screenshot({path:path.join(out,'images-live-result.png'),fullPage:true});
  writeFileSync(path.join(out,'browser-live-image.json'),JSON.stringify({job_id:jobs[0].id,quote_id:attempts[0].body.quote_id,dimensions,attempt_count:attempts.length,qualification:'GPU smoke only; no model quality or SLO claim'},null,2)+'\n');
 });
 await run('image-mobile-keyboard-and-accessibility',async page=>{
  await connectImage(page);await page.setViewportSize({width:390,height:844});
  assert.ok(await page.locator('body').evaluate(body=>body.scrollWidth)<=390);
  await page.getByLabel('Creation type',{exact:true}).focus();await page.keyboard.press('i');await page.keyboard.press('Enter');
  await expect(page.getByLabel('Creation type',{exact:true})).toHaveValue('image');
  await page.getByLabel('Task difficulty',{exact:true}).focus();await page.keyboard.press('ArrowDown');await page.keyboard.press('Enter');
  await expect(page.getByLabel('Task difficulty',{exact:true})).toHaveValue('advanced');
  await expect(create(page)).toBeEnabled();
  const scan=await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();assert.deepEqual(scan.violations,[]);
  await page.screenshot({path:path.join(out,'images-mobile.png'),fullPage:true});
 });
}finally{await browser.close();}
const report={packet:'Q10 Images browser',candidate_sha:sha,dirty_source:dirty,timestamp_utc:new Date().toISOString(),base_url:base,browser:'Chromium',real_image_output_enabled:outputEnabled,results,quality_or_slo:'NOT QUALIFIED',native_device:'NOT RUN'};
writeFileSync(path.join(out,filter?`browser-${filter.replace(/[^a-z0-9-]/gi,'')}.json`:'browser.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
process.exitCode=results.some(result=>result.status==='FAIL')?1:0;
