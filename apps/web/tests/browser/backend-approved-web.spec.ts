import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const api='http://localhost:8025',origin='http://localhost:5175';
const actor=()=>JSON.parse(readFileSync(process.env.TULSHE_WEB_RESEARCH_ACTORS!,'utf8')).owner;
test.beforeEach(async({page})=>{
 test.skip(process.env.TULSHE_WEB_APPROVED_RESEARCH!=='1','Explicit isolated API with synthetic search/source policies required.');
 expect((await page.request.post(api+'/_fixture/source-policy',{data:{enabled:true}})).ok()).toBe(true);
 expect((await page.request.post(api+'/v1/auth/dev-session',{data:{user_id:actor().user}})).ok()).toBe(true);
 await page.goto(origin);await expect(page.getByLabel('Model',{exact:true})).toBeEnabled();
 await page.getByLabel('Creation type').selectOption('research');
});
async function choose(page:Page,id:string){
 await page.getByLabel('Model',{exact:true}).selectOption(id);
 await page.getByLabel('Prompt',{exact:true}).fill('How do synthetic solar collectors store energy?');
 await expect(page.getByRole('region',{name:'Creation details'})).toContainText('Synthetic search fixture');
 await expect(page.getByRole('region',{name:'Creation details'})).toContainText('No workspace files');
 await page.getByText('Options and details',{exact:true}).click();
 await page.getByLabel('Search budget',{exact:true}).fill('1');
 await page.getByLabel('Page budget',{exact:true}).fill('2');
}
for(const [id,price] of [['research-web-brief',80],['research-web-deep',350]] as const)test(`${id} retains explicit source disclosure, exact captured excerpts and one canonical charge`,async({page})=>{
 await choose(page,id);let submitted=0;
 page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/v1/jobs')submitted++;});
 const quoteResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/quotes'&&response.request().method()==='POST');
 const jobResponse=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const q=await(await quoteResponse).json(),receipt=await(await jobResponse).json();
 expect(q.research_web_pins.profile_sha256).toMatch(/^[0-9a-f]{64}$/);
 await expect.poll(async()=> (await(await page.request.get(api+`/v1/jobs/${receipt.id}`,{headers:{'X-Workspace-ID':actor().workspace}})).json()).state).toMatch(/^(partial|failed)$/);
 const canonical=await(await page.request.get(api+`/v1/jobs/${receipt.id}`,{headers:{'X-Workspace-ID':actor().workspace}})).json();
 expect(canonical.state,JSON.stringify(canonical.error)).toBe('partial');expect(canonical.charged_credits).toBe(price);expect(submitted).toBe(1);
 const report=canonical.result.report;expect(report.component_pins).toEqual(q.research_web_pins);expect(report.sources).toHaveLength(2);
 expect(report.qualification.qualified).toBe(false);expect(report.qualification.llm_synthesis).toBe(false);
 for(const [index,source] of report.sources.entries()){
  expect(createHash('sha256').update(source.passage).digest('hex')).toBe(source.digest);
  expect(report.claims[index].text).toBe(source.passage);
 }
 await expect(page.getByRole('region',{name:'Job result'})).toContainText('Original synthetic');
 await page.locator('.claim-sources button').first().click();await expect(page.getByRole('dialog')).toContainText('Original synthetic');
 await page.getByRole('dialog').getByRole('button',{name:/close/i}).click();
 const downloading=page.waitForEvent('download');await page.getByRole('button',{name:'Export evidence report',exact:true}).click();
 const download=await downloading;const exported=JSON.parse(readFileSync((await download.path())!,'utf8'));expect(exported).toEqual(report);
 await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor().workspace}})).json();expect(wallet.held_credits).toBe(0);
});
test('a withdrawn source policy rejects admission without transferring the question or holding credits',async({page})=>{
 await choose(page,'research-web-brief');let intercepted=false;
 await page.route('**/v1/jobs',async route=>{
  if(route.request().method()==='POST'&&!intercepted){intercepted=true;await page.request.post(api+'/_fixture/source-policy',{data:{enabled:false}});}
  await route.continue();
 });
 const response=page.waitForResponse(value=>new URL(value.url()).pathname==='/v1/jobs'&&value.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 expect((await response).status()).toBeGreaterThanOrEqual(400);expect(intercepted).toBe(true);
 await expect(page.getByRole('alert')).toContainText('disabled or unavailable');
 await expect(page.getByRole('button',{name:'Retry creation',exact:true})).toHaveCount(0);
 await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('How do synthetic solar collectors store energy?');
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue('research-web-brief');
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor().workspace}})).json();expect(wallet.held_credits).toBe(0);
});
