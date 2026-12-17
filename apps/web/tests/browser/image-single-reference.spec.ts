import {test,expect} from '@playwright/test';
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import feed from '../../../../contracts/fixtures/capabilities.json' with {type:'json'};
import baseQuote from '../../../../contracts/fixtures/quote.json' with {type:'json'};
import baseJob from '../../../../contracts/fixtures/job.json' with {type:'json'};

for(const [cold,scanning,restored,explicit] of [[false,false,false,false],[true,false,false,false],[false,true,false,false],[false,false,true,false],[true,false,false,true]])test(`one optional project image uses ${cold?'cold':'ready'} ${explicit?'explicit':'Auto'} with ${scanning?'scanning':restored?'restored incompatible':'ready'} source and no extra approval`,async({page})=>{
 const template=feed.capabilities[0];
 const base={...template,id:'image-flux-klein',mode:'image',name:'FLUX text to image',model_id:'black-forest-labs/FLUX.2-klein-4B',route:'native-diffusers-image',release_id:'base-test-v1',environment_profile:'gpu-staging',available:true,readiness:'dev_ready',inputs:['text'],outputs:['image'],supports_reference_images:false,parameters:{width:{type:'integer',default:512},height:{type:'integer',default:512},num_inference_steps:{type:'integer',default:4},seed:{type:'integer',default:0}},limits:{max_width:1024,max_height:1024},price_credits:20};
 const single={...base,id:'image-flux-klein-edit',name:'FLUX single reference',release_id:'reference-test-v1',inputs:['text','image'],supports_reference_images:true,auto_eligible:false,conditioning_adapter_digest:'a'.repeat(64),conditioning:{target:'flux2-klein-reference',reference_image:'required',master_audio:'unsupported',model_conditions_on_audio:false,performer_consent_required:false,adapter_digest:'a'.repeat(64)}};
 const project={id:'project_fixture',workspace_id:'workspace_alpha',name:'Image project',revision:1,created_at:'2026-11-14T20:00:00Z',updated_at:'2026-11-14T20:00:00Z',archived:false};
 const original={id:'asset_original',workspace_id:project.workspace_id,project_id:project.id,state:scanning?'scanning':'ready',mime_type:'image/jpeg',filename:'one-reference.jpg',size_bytes:4096,sha256:'b'.repeat(64),technical:{width:513,height:769},expires_at:'2099-01-01T00:00:00Z',reference_copy_eligible:true};
 const copy={...original,state:'ready',id:'asset_copy',mime_type:'image/png',filename:'one-reference-compatible.png',size_bytes:2048,sha256:'c'.repeat(64),technical:{width:512,height:768},reference_copy_eligible:false,reference_copy:{purpose:'image-reference-copy-v1',policy_version:'image-reference-copy-v1',original_sources_unchanged:true,no_crop:false,source_assets:[{asset_id:original.id,workspace_id:original.workspace_id,project_id:original.project_id,sha256:original.sha256,mime_type:original.mime_type,size_bytes:original.size_bytes}]}};
 const route=(id:string,difficulty:string)=>({mode_group:'image',task_type:'image',difficulty,capability_id:id,available:true,reason:'Fixture image policy',limitation:null});
 const completed={...baseJob,id:'job_image_single',state:'completed',mode:'image',capability_id:single.id,model_id:single.model_id,release_id:single.release_id,event_cursor:'job_image_single:1',result:{assets:[]},output_text:''};
 let copies=0,quoted:Record<string,any>|undefined,submitted=0,preparations=0,prepared=!cold,sourceReads=0;
 await page.route('**/v1/**',async routeRequest=>{
  const request=routeRequest.request(),path=new URL(request.url()).pathname;let body:unknown={};
  if(path==='/v1/me')body=session;
  if(path==='/v1/capabilities')body={...feed,capabilities:[...feed.capabilities.filter(cap=>cap.mode!=='image'),base,{...single,available:prepared,readiness:prepared?'dev_ready':'blocked',preparation:{available:true,profile_id:'flux-klein-reference-v1',estimated_wait_seconds:600,max_wait_seconds:900}}],routing:{...feed.routing,auto_routes:[...feed.routing.auto_routes.filter(r=>r.mode_group!=='image'),...['simple','standard','advanced'].map(level=>route(base.id,level))],image_reference_auto_routes:['simple','standard','advanced'].map(level=>({...route(single.id,level),available:prepared}))}};
  if(path==='/v1/model-preparations'){expect(request.postDataJSON()).toEqual({capability_id:single.id});preparations++;prepared=true;body={schema_version:'1.0.0',id:'prepare_'+'d'.repeat(32),workspace_id:project.workspace_id,capability_id:single.id,profile_id:'flux-klein-reference-v1',state:'ready',created_at:new Date().toISOString(),expires_at:new Date(Date.now()+600000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null,generation_calls:0,credits_reserved:0};}
  if(path==='/v1/projects')body={items:[project],next_cursor:null};
  if(path===`/v1/projects/${project.id}/assets`)body={items:[original,...(copies?[copy]:[])],next_cursor:null};
  if(path===`/v1/assets/${original.id}`){sourceReads++;body={...original,state:sourceReads>=2?'ready':original.state};}
  if(path===`/v1/assets/${copy.id}`)body=copy;
  if(path===`/v1/assets/${original.id}/image-reference-copy`){expect(request.method()).toBe('POST');copies++;body=copy;}
  if(path==='/v1/billing/credits')body={workspace_id:project.workspace_id,plan:'creator',available_credits:4000,held_credits:0,allowance_credits:4000,paid_credits:0,lots:[],transactions:[],price_version:feed.price_version};
  if(path==='/v1/jobs'){
   if(request.method()==='POST'){submitted++;body=completed;}
   else body={items:[],next_cursor:null};
  }
  if(path==='/v1/jobs/job_image_single')body=completed;
  if(path==='/v1/quotes'){
   quoted=request.postDataJSON();body={...baseQuote,...single,id:'quote_image_single',capability_id:single.id,mode:'image',max_credits:20,price_version:feed.price_version,expires_at:new Date(Date.now()+300000).toISOString(),input:quoted?.input,parameters:quoted?.parameters,routing:{version:feed.routing.version,selection:quoted?.capability_id==='auto'?'auto':'explicit',...route(single.id,'standard')},retention_days:single.retention_days};
  }
  await routeRequest.fulfill({json:body});
 });
 await page.addInitScript(({user,workspace,project,reference,choice})=>sessionStorage.setItem(`tulshe:draft:${user}:${workspace}`,JSON.stringify({group:'image',capabilityID:choice,difficulty:'standard',projectID:project,prompt:'',conditioning:{reference,master:'',offset:0,subject:'',evidence:'',acceptedAt:''}})),{user:session.user.id,workspace:'workspace_alpha',project:project.id,reference:scanning||restored?original.id:'',choice:explicit?single.id:restored?'image-flux-klein':'auto'});
 await page.goto('/');
 await expect(page.getByRole('button',{name:scanning||restored?'Replace reference image':'Add reference image',exact:true})).toBeVisible();
 if(restored){
  await expect(page.getByRole('alert')).toContainText('This draft includes a reference image');
  await expect(page.getByLabel('Reference image',{exact:true})).toHaveValue(original.id);
  await expect(page.getByRole('button',{name:'Create',exact:true}).last()).toBeDisabled();
  expect(quoted).toBeUndefined();expect(submitted).toBe(0);expect(copies).toBe(0);
  await page.getByLabel('Model',{exact:true}).selectOption('auto');
 }
 await page.getByLabel('Prompt',{exact:true}).fill('Turn the reference scene into a watercolor painting.');
 if(!scanning&&!restored)await page.getByLabel('Reference image',{exact:true}).selectOption(original.id);
 await expect(page.getByLabel('Reference image',{exact:true})).toHaveValue(copy.id);
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue(explicit?single.id:'auto');
 await expect(page.getByLabel('Model',{exact:true}).locator('option[value="image-flux-klein"]')).toHaveCount(0);
 // A stale/manual DOM option must not bypass the same guard used by restored drafts.
 await page.getByLabel('Model',{exact:true}).evaluate((select:HTMLSelectElement)=>{const option=new Option('Text-only stale option','image-flux-klein');option.dataset.testStale='true';select.add(option);select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));});
 await expect(page.getByLabel('Model',{exact:true})).toHaveValue(explicit?single.id:'auto');
 await page.getByLabel('Model',{exact:true}).evaluate((select:HTMLSelectElement)=>select.querySelector('option[data-test-stale]')?.remove());
 await expect(page.getByLabel('Reference image',{exact:true})).toHaveValue(copy.id);
 expect(quoted).toBeUndefined();expect(submitted).toBe(0);

 await expect(page.getByRole('checkbox')).toHaveCount(0);
 await page.getByRole('button',{name:'Remove reference image',exact:true}).click();
 await expect(page.getByLabel('Reference image',{exact:true})).toHaveValue('');
 await expect(page.getByLabel('Model',{exact:true}).locator('option[value="image-flux-klein"]')).toHaveCount(1);
 await page.getByLabel('Reference image',{exact:true}).selectOption(copy.id);
 if(explicit)await page.getByLabel('Model',{exact:true}).selectOption(single.id);
 await page.getByRole('button',{name:'Create',exact:true}).last().click();
 await expect.poll(()=>submitted).toBe(1);
 expect(copies).toBe(1);expect(preparations).toBe(cold?1:0);
 expect(quoted).toMatchObject({capability_id:explicit?single.id:'auto',mode_group:'image',input:{reference_asset_id:copy.id,asset_ids:[],prompt:'Turn the reference scene into a watercolor painting.'}});
 await expect(page.getByRole('heading',{name:'Ready',exact:true})).toBeVisible();
});
