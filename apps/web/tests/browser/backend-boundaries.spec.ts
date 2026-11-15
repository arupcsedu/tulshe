import {test,expect} from '@playwright/test';
import {actor,connect,api,project,openProject} from './backend-fixtures';

test('sign out all sessions revokes both browsers and keeps both logged out after reload',async({page,browser})=>{
 const owner=await connect(page),context=await browser.newContext(),other=await context.newPage();
 try{
  await connect(other,owner);await page.getByRole('button',{name:'Account',exact:true}).click();
  await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();
  await page.getByRole('button',{name:'Sign out all sessions',exact:true}).click();
  await expect(page.getByRole('button',{name:'Connect workspace',exact:true}).first()).toBeVisible();
  expect((await other.request.get(api+'/v1/me')).status()).toBe(401);
  await other.reload();await expect(other.getByRole('button',{name:'Connect workspace',exact:true}).first()).toBeVisible();
 }finally{await context.close();}
});

test('rechecking a pending local receipt cannot mint credits in the browser',async({page})=>{
 const owner=await connect(page);await page.getByRole('button',{name:'Account',exact:true}).click();
 await page.getByRole('button',{name:'Prepare local test checkout',exact:true}).last().click();
 await expect(page.locator('.checkout-pending')).toContainText('Pending');await page.getByRole('button',{name:'Recheck local test receipt',exact:true}).click();
 await expect(page.getByRole('status').filter({hasText:'pending receipt grants no credits'})).toBeVisible();
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':owner.workspace}})).json();expect(wallet.available_credits).toBe(1000);expect(wallet.paid_credits).toBe(0);
});

test('batch retry after a lost acknowledgement keeps one identity per item across reload',async({page})=>{
 const owner=await connect(page),draft=await project(page,owner,'Batch recovery');await page.reload();await openProject(page,draft.id);await page.getByText('Batch creation',{exact:true}).click();await page.getByLabel('Batch model',{exact:true}).selectOption('text-standard');
 await page.getByLabel('Batch prompt 1',{exact:true}).fill('Public synthetic batch item one.');await page.getByRole('button',{name:'Add batch item',exact:true}).click();await page.getByLabel('Batch prompt 2',{exact:true}).fill('Public synthetic batch item two.');
 const attempts:{key:string|undefined;body:string|null}[]=[];let once=true;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')attempts.push({key:request.headers()['idempotency-key'],body:request.postData()});});
 await page.route('**/v1/jobs',async route=>{if(once&&route.request().method()==='POST'){once=false;await route.fetch();await route.abort('failed');}else await route.continue();});
 await page.getByRole('button',{name:'Create batch',exact:true}).click();await expect(page.getByRole('button',{name:'Retry same batch attempts',exact:true})).toBeVisible();await page.reload();await page.getByText('Batch creation',{exact:true}).click();await page.getByRole('button',{name:'Retry same batch attempts',exact:true}).click();
 await expect(page.locator('.job-row').filter({hasText:'open job'})).toHaveCount(2);expect(attempts).toHaveLength(3);expect(attempts[0]).toEqual(attempts[1]);expect(attempts[2].key).not.toBe(attempts[1].key);
 const jobs=await(await page.request.get(api+'/v1/jobs',{headers:{'X-Workspace-ID':owner.workspace}})).json();expect(jobs.items.filter((item:{project_id:string})=>item.project_id===draft.id)).toHaveLength(2);
});

test('revoked invitation cannot add a member and the last owner cannot remove themselves',async({page,browser})=>{
 const owner=await connect(page),invitee=actor(),context=await browser.newContext(),other=await context.newPage();
 try{
  await page.getByRole('button',{name:'Account',exact:true}).click();await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();
  await page.getByLabel('Email(optional)').fill(invitee.user+'@example.test');await page.getByRole('button',{name:'Create invitation link',exact:true}).click();
  const link=await page.getByLabel('Copy invitation link').inputValue();await page.getByRole('button',{name:'Revoke invitation',exact:true}).click();
  await expect(page.getByRole('button',{name:'Revoke invitation',exact:true})).toHaveCount(0);
  await connect(other,invitee);await other.goto(link);await other.getByRole('button',{name:'Accept invitation',exact:true}).click();await expect(other.getByRole('alert')).toBeVisible();
  expect((await other.request.get(api+'/v1/capabilities',{headers:{'X-Workspace-ID':owner.workspace}})).status()).toBe(404);
  await page.locator('.member-row').getByRole('button',{name:'Remove member',exact:true}).click();await expect(page.getByRole('alert')).toContainText(/last owner|another owner|at least one owner/i);
  expect((await page.request.get(api+'/v1/me')).ok()).toBe(true);
 }finally{await context.close();}
});

test('staff diagnostics need a current owner grant and lose access immediately when revoked',async({page,browser})=>{
 const owner=await connect(page),operator=actor(true),context=await browser.newContext(),staff=await context.newPage();
 try{
  await connect(staff,operator);await staff.getByRole('button',{name:'Staff',exact:true}).click();await staff.getByRole('button',{name:'Verify local staff identity',exact:true}).click();
  await staff.getByLabel('Support workspace ID',{exact:true}).fill(owner.workspace);await staff.getByRole('button',{name:'Read approved support diagnostics',exact:true}).click();await expect(staff.getByRole('alert')).toBeVisible();
  await page.getByRole('button',{name:'Account',exact:true}).click();await page.getByRole('button',{name:'Verify local test identity',exact:true}).click();await page.getByText('Audit and temporary support access',{exact:true}).click();
  await page.getByLabel('Registered support operator ID').fill(operator.user);await page.getByLabel('Purpose',{exact:true}).fill('Read only synthetic acceptance diagnostics.');await page.getByRole('button',{name:'Grant temporary support access',exact:true}).click();await expect(page.getByRole('button',{name:'Revoke support access',exact:true})).toHaveCount(1);
  await staff.getByRole('button',{name:'Read approved support diagnostics',exact:true}).click();const panel=staff.locator('section').filter({has:staff.getByRole('heading',{name:'Approved support diagnostics',exact:true})});await expect(panel.locator('pre')).toContainText(owner.workspace);
  await page.getByRole('button',{name:'Revoke support access',exact:true}).click();await expect(page.getByRole('button',{name:'Revoke support access',exact:true})).toHaveCount(0);
  await staff.getByRole('button',{name:'Read approved support diagnostics',exact:true}).click();await expect(panel.locator('pre')).toHaveCount(0);expect((await staff.request.get(api+`/v1/admin/support/${owner.workspace}/diagnostics`)).status()).toBe(403);
 }finally{await context.close();}
});
