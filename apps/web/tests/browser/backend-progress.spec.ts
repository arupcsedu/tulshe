import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {connect,api,root} from './backend-fixtures';

for(const missing of [false,true])test(`declared generation time ${missing?'must be present':'drift is disclosed'} before any admission`,async({page})=>{
 await page.route('**/v1/capabilities',async route=>{const response=await route.fetch(),body=await response.json(),cap=body.capabilities.find((value:{id:string})=>value.id==='text-standard');cap.limits={...cap.limits,max_execution_seconds:3000};await route.fulfill({response,json:body});});
 await page.route('**/v1/quotes',async route=>{if(route.request().method()!=='POST')return route.continue();const response=await route.fetch(),body=await response.json();if(missing)delete body.limits.max_execution_seconds;else body.limits.max_execution_seconds=600;await route.fulfill({response,json:body});});
 await connect(page);await page.getByLabel('Prompt',{exact:true}).fill('A synthetic execution-budget disclosure check.');await expect(page.getByRole('region',{name:'Creation details'})).toContainText('50 minutes');let submissions=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')submissions++;});await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 if(missing)await expect(page.getByRole('alert')).toContainText('generation time limit is unavailable');else{await expect(page.getByRole('region',{name:'Creation details'})).toContainText('10 minutes');await expect(page.getByRole('region',{name:'Creation details'}).getByText(/generation time terms changed/)).toBeVisible();}
 expect(submissions).toBe(0);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('A synthetic execution-budget disclosure check.');await expect(page.getByRole('button',{name:'Review',exact:true})).toHaveCount(0);await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('an existing active native job restores actual progress through reload and offline reconnect without another admission',async({page,context})=>{
 test.skip(process.env.TULSHE_WEB_PROGRESS_ONLY!=='1','Read-only opt-in for the one coordinator-scheduled active Wan job.');test.setTimeout(660000);
 const saved=JSON.parse(readFileSync(path.join(root,'.data/run/web-native-wan-job.json'),'utf8'));await connect(page,{user:saved.user_id,workspace:saved.workspace_id,name:'Active native progress'});let posts=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')posts++;});await page.goto(`/#/jobs/${saved.job_id}`);
 let before:any;await expect.poll(async()=>{const response=await page.request.get(api+`/v1/jobs/${saved.job_id}`,{headers:{'X-Workspace-ID':saved.workspace_id}});expect(response.ok()).toBe(true);before=await response.json();return before.progress?.completed_units??0;},{timeout:600000}).toBeGreaterThan(0);
 const bar=page.getByRole('progressbar',{name:'Native generation passes',exact:true});await expect(bar).toHaveAttribute('max','80');await expect(page.getByRole('region',{name:'Generation progress'})).not.toContainText(/ETA|remaining|\d%/);await page.reload();await expect(bar).toBeVisible();await context.setOffline(true);await expect(page.getByRole('status').filter({hasText:'You are offline'})).toBeVisible();await context.setOffline(false);await page.reload();await expect(bar).toBeVisible();
 const restored=await(await page.request.get(api+`/v1/jobs/${saved.job_id}`,{headers:{'X-Workspace-ID':saved.workspace_id}})).json();expect(restored.id).toBe(saved.job_id);expect(restored.progress.completed_units).toBeGreaterThanOrEqual(before.progress.completed_units);expect(posts).toBe(0);
});
