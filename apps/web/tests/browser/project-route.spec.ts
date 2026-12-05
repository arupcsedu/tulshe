import {test,expect,type Page} from '@playwright/test';
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import catalog from '../../../../contracts/fixtures/capabilities.json' with {type:'json'};
import baseQuote from '../../../../contracts/fixtures/quote.json' with {type:'json'};

const projects=['first','requested'].map(id=>({id,workspace_id:'workspace_alpha',name:`Project ${id}`,
 revision:1,is_archived:false,created_at:'2026-12-04T00:00:00Z',updated_at:'2026-12-04T00:00:00Z'}));
const timeline={clips:[],captions:[],master_asset_id:null,master_offset_ms:0,width:1280,height:720};

async function routes(page:Page,{holdProjects=false,prepared=false,emptyCapabilities=false}={}){
 const detailRequests:string[]=[];
 let listed=projects.map(project=>({...project}));
 let release!:()=>void;
 const gate=holdProjects?new Promise<void>(resolve=>{release=resolve;}):Promise.resolve();
 await page.addInitScript(({user,prepared,quote})=>{
  sessionStorage.setItem(`tulshe:draft:${user}:workspace_alpha`,JSON.stringify({projectID:'first',prompt:'Original first-project draft.',group:'text',capabilityID:'text-standard',parameters:{},attachment_ids:[]}));
  if(prepared)sessionStorage.setItem(`tulshe:submission:${user}:workspace_alpha`,JSON.stringify({quote,key:'immutable-recovery-key',phase:'uncertain'}));
 },{user:session.user.id,prepared,quote:{...baseQuote,project_id:'first',workspace_id:'workspace_alpha',expires_at:'2099-01-01T00:00:00Z',input:{prompt:'Original accepted first-project prompt.',asset_ids:[]}}});
 await page.route('**/v1/**',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  let body:unknown={};
  if(path==='/v1/me')body=session;
  else if(path==='/v1/auth/config')body={fixture_login_enabled:false,oidc_enabled:false};
  else if(path==='/v1/capabilities')body=emptyCapabilities?{...catalog,capabilities:[]}:catalog;
  else if(path==='/v1/projects'){await gate;body={items:listed,next_cursor:null};}
  else if(path==='/v1/jobs')body={items:[],next_cursor:null};
  else if(path==='/v1/billing/credits')body={workspace_id:'workspace_alpha',plan:'creator',available_credits:1000,held_credits:0,allowance_credits:1000,paid_credits:0,lots:[],transactions:[]};
  else if(/^\/v1\/projects\//.test(path)){
   detailRequests.push(path);
   const id=decodeURIComponent(path.split('/')[3]);
   if(!listed.some(project=>project.id===id)){await route.fulfill({status:404,json:{error:{code:'not_found',message:'Project unavailable'}}});return;}
   if(request.method()==='DELETE'&&path===`/v1/projects/${id}`){listed=listed.filter(project=>project.id!==id);body={deleted:true};}
   else if(path.endsWith('/timeline'))body={project_id:id,revision:1,timeline};
   else body={items:[],next_cursor:null};
  }
  await route.fulfill({json:body});
 });
 return {detailRequests,release:()=>release?.()};
}

test('direct second-project link and reload never render or fetch the remembered first project',async({page})=>{
 const fixture=await routes(page,{holdProjects:true});
 await page.goto('/#/projects/requested');
 await expect(page.getByRole('status').filter({hasText:'Loading project…'})).toBeVisible();
 await expect(page.getByRole('region',{name:'Project details'})).toHaveCount(0);
 expect(fixture.detailRequests).toEqual([]);
 fixture.release();
 await expect(page.getByRole('region',{name:'Project details'}).getByRole('heading',{name:'Project requested',exact:true})).toBeVisible();
 expect(fixture.detailRequests.length).toBeGreaterThan(0);
 expect(fixture.detailRequests.every(path=>path.startsWith('/v1/projects/requested/'))).toBe(true);
 await page.reload();
 await expect(page.getByRole('region',{name:'Project details'}).getByRole('heading',{name:'Project requested',exact:true})).toBeVisible();
 expect(fixture.detailRequests.every(path=>path.startsWith('/v1/projects/requested/'))).toBe(true);
});

test('an unavailable URL does not show or fetch any other owned project',async({page})=>{
 const fixture=await routes(page);
 await page.goto('/#/projects/not-authorized');
 await expect(page.getByRole('heading',{name:'Project unavailable',exact:true})).toBeVisible();
 await expect(page.getByRole('region',{name:'Project details'})).toHaveCount(0);
 expect(fixture.detailRequests).toEqual([]);
});

test('project routing resolves when the capability list is empty',async({page})=>{
 const fixture=await routes(page,{emptyCapabilities:true});
 await page.goto('/#/projects/requested');
 await expect(page.getByRole('region',{name:'Project details'}).getByRole('heading',{name:'Project requested',exact:true})).toBeVisible();
 expect(fixture.detailRequests.every(path=>path.startsWith('/v1/projects/requested/'))).toBe(true);
});

test('viewing another project leaves the prepared first-project submission unchanged',async({page})=>{
 const fixture=await routes(page,{prepared:true});
 await page.goto('/#/projects/requested');
 await expect(page.getByRole('region',{name:'Project details'}).getByRole('heading',{name:'Project requested',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Create in this project',exact:true}).click();
 await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('Original accepted first-project prompt.');
 const stored=await page.evaluate(user=>JSON.parse(sessionStorage.getItem(`tulshe:submission:${user}:workspace_alpha`)??'null'),session.user.id);
 expect(stored).toMatchObject({key:'immutable-recovery-key',phase:'uncertain',quote:{project_id:'first'}});
 expect(fixture.detailRequests.every(path=>path.startsWith('/v1/projects/requested/'))).toBe(true);
});

test('deleting the viewed project does not erase recovery for another composer project',async({page})=>{
 const fixture=await routes(page,{prepared:true});
 await page.goto('/#/projects/requested');
 await expect(page.getByRole('region',{name:'Project details'}).getByRole('heading',{name:'Project requested',exact:true})).toBeVisible();
 await page.getByText('Delete project',{exact:true}).click();
 await page.getByLabel('Type project name to delete',{exact:true}).fill('Project requested');
 await expect(page.getByRole('button',{name:'Permanently delete project',exact:true})).toBeEnabled();
 await page.getByRole('button',{name:'Permanently delete project',exact:true}).click();
 await expect(page.getByRole('region',{name:'Project details'})).toHaveCount(0);
 const stored=await page.evaluate(user=>JSON.parse(sessionStorage.getItem(`tulshe:submission:${user}:workspace_alpha`)??'null'),session.user.id);
 expect(stored).toMatchObject({key:'immutable-recovery-key',phase:'uncertain',quote:{project_id:'first'}});
 await page.getByRole('button',{name:'Create',exact:true}).first().click();
 await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('Original accepted first-project prompt.');
 expect(fixture.detailRequests.every(path=>path==='/v1/projects/requested'||path.startsWith('/v1/projects/requested/'))).toBe(true);
});
