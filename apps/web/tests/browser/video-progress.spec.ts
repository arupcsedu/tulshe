import {expect,test,type Page} from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import {mkdirSync} from 'node:fs';
async function fixture(page:Page){
 const forbidden:string[]=[];
 await page.route('**/*',route=>{const url=new URL(route.request().url());if(['http:','https:'].includes(url.protocol)&&(url.origin!=='http://127.0.0.1:5195'||url.pathname.startsWith('/v1/'))){forbidden.push(url.pathname);return route.abort('blockedbyclient');}return route.continue();});
 await page.goto('/tests/fixtures/video-progress.html');await expect(page.getByRole('region',{name:'Video generation progress',exact:true})).toBeVisible();return forbidden;
}
test('video without native counts keeps a rotating circle visible without inventing a percentage',async({page})=>{
 const forbidden=await fixture(page),ring=page.getByRole('progressbar',{name:'Creating your video',exact:true});
 await expect(ring).toBeVisible();await expect(ring).not.toHaveAttribute('aria-valuenow');await expect(page.locator('.video-progress-center')).toHaveText('Working');
 await expect(page.locator('.video-progress-ring')).toHaveClass(/is-active/);
 await expect.poll(()=>page.locator('.video-progress-arc').evaluate(element=>getComputedStyle(element).animationName)).toBe('video-progress-turn');
 await expect(page.getByRole('region',{name:'Video generation progress',exact:true})).toContainText('elapsed');
 mkdirSync('/raid/arup/tulshe/.data/video-quality-progress-20261214/screenshots',{recursive:true,mode:0o700});
 await page.getByRole('region',{name:'Video generation progress',exact:true}).screenshot({path:'/raid/arup/tulshe/.data/video-quality-progress-20261214/screenshots/running.png'});expect(forbidden).toEqual([]);
});
test('actual native passes stay below100 until the completed job finishes final checks',async({page})=>{
 const forbidden=await fixture(page);await page.getByLabel('Native pass counts',{exact:true}).check();
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','10');await expect(page.getByText('8 of 80 native generation passes completed',{exact:true})).toBeVisible();
 await page.getByLabel('Completed fixture passes',{exact:true}).fill('80');await page.getByLabel('Fixture job state',{exact:true}).selectOption('validating');
 await expect(page.getByRole('progressbar')).toHaveAttribute('aria-valuenow','99');await expect(page.locator('.video-progress-center')).toHaveText('99%');
 await page.getByLabel('Fixture job state',{exact:true}).selectOption('completed');await expect(page.getByRole('progressbar',{name:'Video ready',exact:true})).toHaveAttribute('aria-valuenow','100');await expect(page.locator('.video-progress-center')).toHaveText('100%');
 await expect(page.locator('.video-progress-ring')).not.toHaveClass(/is-active/);await expect(page.locator('.video-progress-pulse')).toHaveCount(0);
 await page.getByRole('region',{name:'Video generation progress',exact:true}).screenshot({path:'/raid/arup/tulshe/.data/video-quality-progress-20261214/screenshots/completed.png'});expect(forbidden).toEqual([]);
});
test('failed, cancelled and partial results stop the circle and never claim100',async({page})=>{
 const forbidden=await fixture(page);await page.getByLabel('Native pass counts',{exact:true}).check();await page.getByLabel('Completed fixture passes',{exact:true}).fill('80');
 for(const state of ['failed','cancelled','partial']){await page.getByLabel('Fixture job state',{exact:true}).selectOption(state);await expect(page.locator('.video-progress-ring')).not.toHaveClass(/is-active/);await expect(page.getByRole('progressbar')).toHaveCount(0);await expect(page.locator('.video-progress-center')).not.toContainText('100');}
 expect(forbidden).toEqual([]);
});
test('reduced motion has a static accessible circle and mobile enlarged text does not overflow',async({page})=>{
 await page.emulateMedia({reducedMotion:'reduce'});const forbidden=await fixture(page);await page.setViewportSize({width:390,height:844});await page.evaluate(()=>{document.documentElement.dataset.textSize='large';});
 await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);await expect.poll(()=>page.locator('.video-progress-arc').evaluate(element=>getComputedStyle(element).animationName)).toBe('none');
 const scan=await new AxeBuilder({page}).include('.video-job-progress').withTags(['wcag2a','wcag2aa']).analyze();expect(scan.violations).toEqual([]);expect(forbidden).toEqual([]);
});
