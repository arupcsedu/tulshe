import {test,expect} from '../../../apps/web/node_modules/@playwright/test/index.mjs';
import {readFileSync} from 'node:fs';
const fixture=JSON.parse(readFileSync(process.env.TULSHE_PAGINATION_FIXTURE!,'utf8'));

test('older project sources load and a saved older master remains editable without generation',async({page})=>{
 const pages:{ids:string[];cursor:string|null;position:string}[]=[],direct=new Set<string>();let generationPosts=0;
 page.on('request',request=>{const url=new URL(request.url());if(request.method()==='POST'&&url.pathname==='/v1/jobs')generationPosts++;if(request.method()==='GET'&&url.pathname.startsWith('/v1/assets/'))direct.add(url.pathname.split('/')[3]);});
 page.on('response',async response=>{const url=new URL(response.url());if(url.pathname===`/v1/projects/${fixture.project}/assets`&&response.status()===200){const body=await response.json();pages.push({ids:body.items.map((item:{id:string})=>item.id),cursor:body.next_cursor,position:url.searchParams.get('cursor')??'<first>'});}});
 const login=await page.request.post(fixture.api+'/v1/auth/dev-session',{data:{user_id:fixture.user}});expect(login.ok()).toBe(true);
 await page.goto(fixture.web+`/#/projects/${fixture.project}`);
 const detail=page.getByRole('region',{name:'Project details'}),master=detail.getByRole('combobox',{name:'Master audio',exact:true});
 await expect(detail.getByRole('heading',{name:'Independent paginated project',exact:true})).toBeVisible();
 await expect(master).toHaveValue(fixture.master);
 await expect(master.locator(`option[value="${fixture.master}"]`)).toHaveText('older-original-master.wav');
 await expect(detail.getByText('1. older-saved-clip.png',{exact:true})).toBeVisible();
 expect(direct.has(fixture.master)).toBe(true);expect(direct.has(fixture.clip)).toBe(true);
 expect(pages[0].ids).toHaveLength(100);expect(pages[0].ids).not.toContain(fixture.master);expect(pages[0].ids).not.toContain(fixture.clip);
 const more=detail.getByRole('button',{name:'Load older files',exact:true});
 let continuations=0;
 for(let index=0;index<2;index++){
  await expect(more).toBeEnabled();const length=pages.length;
  await more.click();await expect.poll(()=>pages.length).toBeGreaterThan(length);continuations++;
 }
 await expect(more).toHaveCount(0);
 expect(continuations).toBe(2);
 const traversed=[...new Map(pages.map(page=>[page.position,page])).values()];
 expect(traversed).toHaveLength(3);
 expect(new Set(traversed.flatMap(page=>page.ids)).size).toBe(fixture.asset_count);
 expect(traversed.flatMap(page=>page.ids)).toHaveLength(fixture.asset_count);
 await expect(detail.getByRole('region',{name:'Project assets'}).getByRole('article')).toHaveCount(fixture.asset_count);
 await expect(detail.getByText('older-last-library-file.png',{exact:true})).toBeVisible();
 await master.selectOption('');await master.selectOption(fixture.master);
 const saveResponse=page.waitForResponse(response=>new URL(response.url()).pathname===`/v1/projects/${fixture.project}/timeline`&&response.request().method()==='PUT');
 await detail.getByRole('button',{name:'Save timeline',exact:true}).click();
 const saved=await saveResponse;expect(saved.status(),await saved.text()).toBe(200);
 expect((await saved.json()).timeline.master_asset_id).toBe(fixture.master);
 await expect(detail.getByRole('status')).toContainText('Saved timeline revision');
 const canonical=await page.request.get(fixture.api+`/v1/projects/${fixture.project}/timeline`,{headers:{'X-Workspace-ID':fixture.workspace}});
 expect((await canonical.json()).timeline.master_asset_id).toBe(fixture.master);
 expect(generationPosts).toBe(0);
 const evidence=await(await page.request.get(fixture.api+'/_fixture/evidence')).json();
 expect(evidence).toEqual({jobs:0,reservations:0,held_credits:0,project_assets:fixture.asset_count});
});
