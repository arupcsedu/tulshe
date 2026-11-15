// Reuse the single explicitly approved API image; never submit another generation.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {readFileSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../..');
const require=createRequire(path.join(root,'apps/web/package.json'));
const {chromium,expect}=require('@playwright/test');
const folder=process.env.TULSHE_VERIFY_EVIDENCE_DIR??path.join(root,'artifacts/verification/final-live');
const image=JSON.parse(readFileSync(path.join(folder,'public-image.json'),'utf8'));
const sha=execFileSync('git',['rev-parse','HEAD'],{cwd:root,encoding:'utf8'}).trim();
const dirty=!!execFileSync('git',['status','--porcelain','--','.',':!artifacts/verification'],{cwd:root,encoding:'utf8'}).trim();
const browser=await chromium.launch({headless:true});
const context=await browser.newContext({viewport:{width:390,height:844}});
const page=await context.newPage();let submissions=0;
page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/v1/jobs')submissions++;});
const report={candidate_sha:sha,dirty_source:dirty,job_id:image.job_id,scope:'Existing one-image API result displayed and refreshed in Chromium; no additional inference.',status:'FAIL'};
try{
 const session=await page.request.post('http://127.0.0.1:8000/v1/auth/dev-session',{data:{user_id:image.user_id}});
 assert.equal(session.status(),200);
 await page.goto((process.env.TULSHE_WEB_URL??'http://127.0.0.1:5173')+'/#/jobs/'+image.job_id);
 const preview=page.getByRole('img',{name:'Generated image result',exact:true});
 await expect(preview).toBeVisible({timeout:20000});
 await expect.poll(()=>preview.evaluate(node=>node.complete&&node.naturalWidth===256&&node.naturalHeight===256)).toBe(true);
 await page.getByRole('button',{name:'Refresh preview',exact:true}).click();
 await expect.poll(()=>preview.evaluate(node=>node.complete&&node.naturalWidth===256)).toBe(true);
 await expect(page.getByRole('button',{name:'Get download',exact:true})).toBeVisible();
 assert.equal(submissions,0);assert.ok(await page.locator('body').evaluate(node=>node.scrollWidth)<=390);
 await page.screenshot({path:path.join(folder,'existing-image-mobile.png'),fullPage:true});
 Object.assign(report,{status:'PASS',dimensions:{width:256,height:256},generation_submissions:0});
}catch(error){report.error=String(error);process.exitCode=1;}
finally{await browser.close();writeFileSync(path.join(folder,'existing-image-browser.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));}
