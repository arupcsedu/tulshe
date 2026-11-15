// Independent Chromium checks against the real local API, plus one injected401.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync, spawnSync} from 'node:child_process';
import {mkdirSync, writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium,expect}=require('@playwright/test');
const base=process.env.TULSHE_WEB_URL??'http://127.0.0.1:5173';
const out=path.join(root,'artifacts/verification/q3');
mkdirSync(out,{recursive:true});
const browser=await chromium.launch({headless:true});
const results=[];
const sha=execFileSync('git',['rev-parse','HEAD'],{cwd:root,encoding:'utf8'}).trim();

async function connect(page){
  await page.goto(base);
  await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
  await page.getByRole('button',{name:'Alice Owner · Alpha',exact:true}).click();
  await expect(page.getByLabel('Model')).toHaveValue('text-standard');
}
async function run(name,fn){
  const context=await browser.newContext({viewport:{width:1280,height:900}});
  const page=await context.newPage();
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  try{
    await fn(page);
    assert.deepEqual(errors,[]);
    results.push({name,status:'PASS',profile:'Chromium + actual PostgreSQL-backed CPU-dev API'});
  }catch(error){
    results.push({name,status:'FAIL',error:String(error)});
    await page.screenshot({path:path.join(out,`${name}-failure.png`),fullPage:true});
  }finally{await context.close();}
}
try{
  await run('expired-session-masks-private-draft',async page=>{
    await connect(page);
    const draft='Independent private draft that must be masked after expiry.';
    await page.getByLabel('Give an idea its first words.').fill(draft);
    await page.route('**/v1/quotes',route=>route.fulfill({status:401,json:{error:{code:'unauthenticated',message:'Synthetic session expired'}}}));
    await page.getByRole('button',{name:'Review creation',exact:true}).click();
    await expect(page.getByRole('button',{name:'Connect workspace',exact:true})).toBeVisible();
    await expect(page.getByLabel('Give an idea its first words.')).toHaveValue('');
    await page.unroute('**/v1/quotes');
    await page.getByRole('button',{name:'Connect workspace',exact:true}).click();
    await page.getByRole('button',{name:'Alice Owner · Alpha',exact:true}).click();
    await expect(page.getByLabel('Give an idea its first words.')).toHaveValue(draft);
  });
  await run('typed-duration-and-quote-bound-input',async page=>{
    await connect(page);
    await page.getByRole('tab',{name:'Sound',exact:true}).click();
    await expect(page.getByLabel('Model')).toHaveValue('song-standard');
    await page.getByLabel('Find the sound of your next idea.').fill('An independent synthetic song fixture.');
    await page.getByText('Creation settings',{exact:true}).click();
    await page.getByLabel('duration seconds',{exact:true}).fill('1');
    const quoted=page.waitForRequest(request=>new URL(request.url()).pathname==='/v1/quotes');
    await page.getByRole('button',{name:'Review creation',exact:true}).click();
    assert.equal((await quoted).postDataJSON().parameters.duration_seconds,1);
    await expect(page.getByRole('dialog')).toContainText('50 credits');
    await page.getByRole('button',{name:'Keep editing',exact:true}).click();
    await page.getByLabel('Find the sound of your next idea.').fill('A changed draft needs another accepted quote.');
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });
  await run('explicit-provider-consent-binds-the-paid-quote',async page=>{
    await connect(page);
    await page.getByRole('tab',{name:'Video',exact:true}).click();
    await page.getByLabel('Model').selectOption('external-video');
    await page.getByLabel('Move the story forward.').fill('Independent provider consent fixture.');
    await expect(page.getByRole('button',{name:'Review creation',exact:true})).toBeDisabled();
    const consent=page.getByRole('checkbox',{name:'Allow this provider to receive the prompt and approved assets for this job.'});
    await expect(consent).not.toBeChecked();
    await consent.check();
    const quoted=page.waitForRequest(request=>new URL(request.url()).pathname==='/v1/quotes');
    await page.getByRole('button',{name:'Review creation',exact:true}).click();
    const sent=(await quoted).postDataJSON();
    assert.equal(sent.consent.accepted,true);
    assert.equal(sent.consent.provider,'fixture-provider');
    assert.equal(sent.consent.policy_version,'fixture-consent-v1');
    await expect(page.getByRole('dialog')).toContainText('124 credits');
    await expect(page.getByRole('dialog')).toContainText('paid');
    await page.getByRole('button',{name:'Keep editing',exact:true}).click();
    await page.getByLabel('Model').selectOption('video-draft');
    await page.getByLabel('Model').selectOption('external-video');
    await expect(consent).not.toBeChecked();
    await expect(page.getByRole('button',{name:'Review creation',exact:true})).toBeDisabled();
  });
  await run('real-research-citation-and-keyboard-focus',async page=>{
    await connect(page);
    await page.getByRole('tab',{name:'Research',exact:true}).click();
    await page.getByLabel('Follow a question somewhere useful.').fill('solar observatory');
    await page.getByRole('button',{name:'Review creation',exact:true}).click();
    await expect(page.getByRole('dialog')).toContainText('80 credits');
    await page.getByRole('button',{name:'Create now',exact:true}).click();
    await expect(page.getByRole('region',{name:'Job result',exact:true})).toBeVisible();
    const process=spawnSync(path.join(root,'.venv/bin/python'),['-m','services.api.worker','--drain'],{cwd:root,encoding:'utf8',timeout:30000});
    assert.equal(process.status,0,process.stderr);
    const citation=page.getByRole('button',{name:'Synthetic observatory annual record',exact:true});
    await expect(citation).toBeVisible({timeout:15000});
    await citation.click();
    await expect(page.getByRole('dialog')).toContainText('42 clear nights');
    await expect(page.getByRole('dialog')).toContainText('Retrieved');
    await expect(page.getByRole('link',{name:'Open original source'})).toHaveAttribute('href','https://evidence.example.test/observatory/2026');
    await page.screenshot({path:path.join(out,'independent-citation.png'),fullPage:true});
    await page.keyboard.press('Escape');
    await expect(citation).toBeFocused();
    await page.setViewportSize({width:390,height:844});
    assert.ok(await page.locator('body').evaluate(body=>body.scrollWidth)<=390);
  });
}finally{await browser.close();}
const report={candidate_sha:sha,timestamp_utc:new Date().toISOString(),browser:'Chromium',base_url:base,results,native_device:'NOT RUN',real_model_quality:'NOT QUALIFIED'};
writeFileSync(path.join(out,'report.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify(report,null,2));
process.exitCode=results.some(result=>result.status==='FAIL')?1:0;
