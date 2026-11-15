import {test,expect} from '@playwright/test';
test('real multipart resumes the same asset after reload and skips its confirmed first part',async({page})=>{
 test.setTimeout(60000);
 await page.goto('/');await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/Alice/}).click();
 await expect(page.getByLabel('Model')).toBeEnabled();
 let assetID='',firstPartPuts=0,interrupt=true;
 page.on('request',request=>{if(request.method()==='PUT'&&(new URL(request.url()).pathname.includes('/parts/1/')||new URL(request.url()).searchParams.get('partNumber')==='1'))firstPartPuts++;});
 await page.route('**/v1/assets/uploads',async route=>{if(route.request().method()!=='POST')return route.continue();const response=await route.fetch();const body=await response.json();assetID=body.asset.id;await route.fulfill({response,json:body});});
 await page.route('**/*',async route=>{const url=new URL(route.request().url());if(interrupt&&route.request().method()==='PUT'&&(url.pathname.includes('/parts/2/')||url.searchParams.get('partNumber')==='2'))return route.abort('failed');await route.fallback();});
 const file={name:`resume-${Date.now()}.txt`,mimeType:'text/plain',buffer:Buffer.alloc(6*1024*1024,65)};
 await page.getByLabel('Attach a file',{exact:true}).setInputFiles(file);
 await expect(page.getByRole('alert')).toContainText('Upload paused');expect(assetID).not.toBe('');
 await page.reload();await expect(page.getByRole('button',{name:'Choose original file to resume'}).last()).toBeVisible();interrupt=false;
 const chooser=page.waitForEvent('filechooser');await page.getByRole('button',{name:'Choose original file to resume'}).last().click();await (await chooser).setFiles(file);
 await expect(page.locator('.attachment').filter({hasText:file.name})).toContainText('ready',{timeout:30000});
 expect(firstPartPuts).toBe(1);
 const value=await page.evaluate(id=>fetch(`/v1/assets/${id}`,{headers:{'X-Workspace-ID':'workspace_alpha'}}).then(r=>r.json()),assetID);expect(value.id).toBe(assetID);expect(value.state).toBe('ready');
 await expect(page.getByRole('button',{name:'Choose original file to resume'})).toHaveCount(0);
});
