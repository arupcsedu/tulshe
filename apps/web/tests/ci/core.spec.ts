import {test,expect} from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('real CPU API: one Create, terminal history, one 20-credit charge and no replay',async({page})=>{
 await page.goto('/');
 const user=process.env.TULSHE_CI_BROWSER_USER,workspace=process.env.TULSHE_CI_BROWSER_WORKSPACE;
 if(!user||!workspace)throw new Error('A dedicated disposable CI browser actor is required');
 const session=await page.request.post('/v1/auth/dev-session',{data:{user_id:user}});expect(session.ok()).toBe(true);
 await page.reload();
 await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
 await page.getByLabel('Model',{exact:true}).selectOption('text-standard');
 const headers={'X-Workspace-ID':workspace};
 const before=await(await page.request.get('/v1/billing/credits',{headers})).json();
 const submissions:string[]=[];
 page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/v1/jobs')submissions.push(request.postData()??'');});
 await page.getByLabel('Prompt',{exact:true}).fill('A synthetic CI welcome sentence.');
 await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);
 const admitted=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname==='/v1/jobs');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await admitted;expect(response.status()).toBe(202);const job=await response.json();
 expect(job.capability_id).toBe('text-standard');expect(job.max_credits).toBe(20);
 await expect.poll(async()=>{const result=await page.request.get(`/v1/jobs/${job.id}`,{headers});return(await result.json()).state;}).toBe('completed');
 const terminal=await(await page.request.get(`/v1/jobs/${job.id}`,{headers})).json();
 expect(terminal.charge_state).toBe('settled');expect(terminal.charged_credits).toBe(20);
 expect(terminal.result.provenance.synthetic).toBe(true);
 await page.goto(`/#/jobs/${job.id}`);
 await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');
 await page.reload();await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');
 expect(submissions).toHaveLength(1);
 const after=await(await page.request.get('/v1/billing/credits',{headers})).json();
 expect(before.available_credits-after.available_credits).toBe(20);expect(after.held_credits).toBe(0);
});

test('simple task dropdown and keyboard access remain usable at mobile width',async({page})=>{
 await page.goto('/');await page.keyboard.press('Tab');
 await expect(page.getByRole('link',{name:'Skip to content'})).toBeFocused();
 for(const label of ['Texts','Images','Music','Videos','Research'])await expect(page.getByLabel('Creation type').locator('option',{hasText:label})).toHaveCount(1);
 await page.setViewportSize({width:390,height:844});
 await expect(page.locator('body')).toHaveJSProperty('scrollWidth',390);
 const scan=await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();
 expect(scan.violations).toEqual([]);
});
