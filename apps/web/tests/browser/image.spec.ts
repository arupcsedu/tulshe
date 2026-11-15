import {test,expect} from '@playwright/test';
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import feed from '../../../../contracts/fixtures/capabilities.json' with {type:'json'};
import baseQuote from '../../../../contracts/fixtures/quote.json' with {type:'json'};
import baseJob from '../../../../contracts/fixtures/job.json' with {type:'json'};
import {deflateSync} from 'node:zlib';
function png():Buffer {
 const crc=(buffer:Buffer)=>{let c=0xffffffff;for(const b of buffer){c^=b;for(let n=0;n<8;n++)c=(c>>>1)^((c&1)?0xedb88320:0);}return (c^0xffffffff)>>>0;};
 const chunk=(type:string,data:Buffer)=>{const name=Buffer.from(type),length=Buffer.alloc(4),sum=Buffer.alloc(4);length.writeUInt32BE(data.length);sum.writeUInt32BE(crc(Buffer.concat([name,data])));return Buffer.concat([length,name,data,sum]);};
 const header=Buffer.alloc(13);header.writeUInt32BE(16,0);header.writeUInt32BE(16,4);header[8]=8;header[9]=2;
 const rows=Buffer.concat(Array.from({length:16},(_,y)=>Buffer.concat([Buffer.from([0]),Buffer.from(Array.from({length:48},(_,n)=>n%3===0?120+y*4:n%3===1?170:90))])));
 return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),chunk('IDAT',deflateSync(rows)),chunk('IEND',Buffer.alloc(0))]);
}
test('Images uses compatible models, declared settings and actual PNG preview without Review',async({page})=>{
 const cap={...feed.capabilities[0],id:'image-flux-klein',model_id:'image-flux-klein',name:'Image compatibility test',mode:'image',route:'fixture-image',release_id:'fixture-image-v1',available:true,qualified:false,inputs:['text'],supports_reference_images:false,parameters:{width:{type:'integer',minimum:256,maximum:1024,multipleOf:32,default:512,title:'Width'},height:{type:'integer',minimum:256,maximum:1024,multipleOf:32,default:512,title:'Height'},seed:{type:'integer',minimum:0,maximum:2147483647,default:0,title:'Seed'}}};
 const manifest={schema_version:'1.0.0',asset_id:'asset_image_test',workspace_id:'workspace_alpha',project_id:'project_fixture',job_id:'job_image_test',mime_type:'image/png',sha256:'0'.repeat(64),size_bytes:png().length,width:16,height:16,release_id:cap.release_id,environment_profile:'cpu-dev',synthetic:true};
 const job={...baseJob,id:'job_image_test',mode:'image',capability_id:cap.id,model_id:cap.model_id,release_id:cap.release_id,event_cursor:'job_image_test:5',result:{assets:[manifest]},output_text:''};
 let quoted:Record<string,unknown>|undefined;
 await page.route('**/mock-image.png',route=>route.fulfill({contentType:'image/png',body:png()}));
 await page.route('**/v1/**',async route=>{
  const path=new URL(route.request().url()).pathname;let body:unknown={};
  if(path==='/v1/me')body=session;
  if(path==='/v1/capabilities')body={...feed,capabilities:[...feed.capabilities.filter(c=>c.mode!=='image'),cap],routing:{...feed.routing,auto_routes:[...feed.routing.auto_routes.filter(r=>r.mode_group!=='image'),...['simple','standard','advanced'].map(difficulty=>({mode_group:'image',task_type:'image',difficulty,capability_id:cap.id,available:true,reason:'Fixture image renderer',limitation:'UI fixture only'}))]}};
  if(path==='/v1/projects')body={items:[{id:'project_fixture',workspace_id:'workspace_alpha',name:'Image project',revision:1,created_at:'2026-11-14T20:00:00Z',updated_at:'2026-11-14T20:00:00Z',archived:false}],next_cursor:null};
  if(path==='/v1/jobs')body=route.request().method()==='POST'?job:{items:[],next_cursor:null};
  if(path==='/v1/jobs/job_image_test')body=job;
  if(path==='/v1/billing/credits')body={workspace_id:'workspace_alpha',plan:'creator',available_credits:4000,held_credits:0,allowance_credits:4000,paid_credits:0,lots:[],transactions:[],price_version:feed.price_version};
  if(path==='/v1/quotes'){quoted=route.request().postDataJSON();body={...baseQuote,id:'quote_image_test',capability_id:cap.id,mode:'image',model_id:cap.model_id,route:cap.route,release_id:cap.release_id,max_credits:cap.price_credits,price_version:feed.price_version,expires_at:new Date(Date.now()+300000).toISOString(),input:quoted?.input,parameters:quoted?.parameters,routing:{version:feed.routing.version,selection:'auto',mode_group:'image',task_type:'image',difficulty:'standard',capability_id:cap.id,reason:'Fixture image renderer',limitation:'UI fixture only'}};}
  if(path==='/v1/assets/asset_image_test/download')body={asset_id:'asset_image_test',url:'/mock-image.png',expires_at:new Date(Date.now()+300000).toISOString()};
  await route.fulfill({json:body});
 });
 await page.goto('/');await page.getByLabel('Creation type').selectOption('image');await expect(page.getByLabel('Model')).toHaveValue('auto');
 await expect(page.getByRole('button',{name:'Attach file',exact:true})).toHaveCount(0);
 await page.getByLabel('Prompt',{exact:true}).fill('A calm painted landscape');
 await page.getByText('Options and details',{exact:true}).click();await page.getByLabel('Width',{exact:true}).fill('513');
 await page.getByRole('button',{name:'Create',exact:true}).last().click();await expect(page.getByRole('alert')).toContainText('multiple of 32');
 await page.getByLabel('Width',{exact:true}).fill('512');await page.getByRole('button',{name:'Create',exact:true}).last().click();
 await expect(page.getByRole('dialog')).toHaveCount(0);await expect(page.getByRole('img',{name:'Generated image result'})).toBeVisible();
 expect(quoted).toMatchObject({capability_id:'auto',mode_group:'image',parameters:{width:512}});
 await expect(page.getByRole('img',{name:'Generated image result'})).toHaveJSProperty('naturalWidth',16);
 await expect(page.getByRole('button',{name:'Get download'})).toBeVisible();
});
