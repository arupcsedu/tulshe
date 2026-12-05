/** Actual App DOM with wholly synthetic intercepted HTTP; no backend/native call. */
import {test,expect,type Page} from '@playwright/test';
import {readFileSync} from 'node:fs';
const originalFeed=JSON.parse(readFileSync(new URL('../../../../contracts/fixtures/capabilities.json',import.meta.url),'utf8'));
test.skip(process.env.TULSHE_PREPARATION_UI_REGRESSION!=='1','Explicit synthetic UI regression opt-in required.');
const WEB=process.env.TULSHE_PREPARATION_UI_WEB??'http://127.0.0.1:5197';
const ACCOUNT={user:'user_alice',workspace:'workspace_alpha',project:'project_ui_preparation'};
async function studio(page:Page,{role='owner',kind='text',attachmentCount=2,submission=false}:{role?:string;kind?:'text'|'image';attachmentCount?:number;submission?:boolean}={}){
 if(process.env.TULSHE_PREPARATION_UI_REGRESSION!=='1')throw Error('Explicit synthetic UI regression opt-in required');
 const address=new URL(WEB);if(address.protocol!=='http:'||!['127.0.0.1','localhost'].includes(address.hostname)||address.port!=='5197')throw Error('Owned UI-only port5197 required');
 let loggedIn=false,ready=false;const counts={auth:0,prepare:0,quote:0,job:0},unexpected:string[]=[];
 const capabilityID=kind==='text'?'text-qwen35-9b':'image-flux-klein-pair-edit',profileID=kind==='text'?'qwen35-9b-plain-v1':'flux-klein-pair-v1';
 const feed=()=>{const result=structuredClone(originalFeed)as any;const base=result.capabilities.find((c:any)=>c.mode===(kind==='text'?'text':'image'));
  result.capabilities=result.capabilities.filter((c:any)=>c.id!==capabilityID);result.capabilities.unshift({...base,id:capabilityID,mode:kind,name:'Synthetic preparation UI model',label:'Synthetic preparation UI model',model_id:kind==='text'?'Qwen/Qwen3.5-9B':'closed-pair-fixture',release_id:'synthetic-ui-release',route:kind==='text'?'native-vllm-text':'native-diffusers-pair-image',available:ready,readiness:ready?'dev_ready':'blocked',environment_profile:'gpu-staging',qualified:false,external:false,provider:null,inputs:kind==='text'?['text']:['text','image'],outputs:[kind],price_credits:20,supports_reference_images:kind==='image',conditioning:undefined,limits:{max_input_tokens:8000,max_output_tokens:2000,max_reference_images:2},parameters:kind==='text'?{max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:512,title:'Maximum output tokens'}}:{},preparation:ready?undefined:{available:true,profile_id:profileID,estimated_wait_seconds:600,max_wait_seconds:900}});return result;};
 const asset=(index:number)=>({schema_version:'1.0.0',id:'asset_ui_reference_'+index,workspace_id:ACCOUNT.workspace,project_id:ACCOUNT.project,filename:'reference-'+index+'.png',mime_type:'image/png',size_bytes:512,sha256:String(index).repeat(64),state:'ready',expires_at:'2030-01-01T00:00:00Z',technical:{width:256,height:256}});
 const session={schema_version:'1.0.0',user:{id:ACCOUNT.user,name:'Alice',email:'alice-ui@example.test',is_staff:false},csrf_token:'synthetic-ui-csrf',workspaces:[{id:ACCOUNT.workspace,name:'Alpha',plan:'creator',role}]};
 const project={id:ACCOUNT.project,workspace_id:ACCOUNT.workspace,name:'Existing two-reference draft',is_archived:false,revision:1,created_at:'2026-12-05T00:00:00Z',updated_at:'2026-12-05T00:00:00Z'};
 const preparedQuote={id:'quote_original_unknown',workspace_id:ACCOUNT.workspace,project_id:ACCOUNT.project,capability_id:capabilityID,model_id:feed().capabilities[0].model_id,release_id:'synthetic-ui-release',route:feed().capabilities[0].route,mode:kind,input:{prompt:'Original nonempty prompt'},parameters:{max_output_tokens:512},max_credits:20,expires_at:'2030-01-01T00:00:00Z',routing:{selection:'explicit',difficulty:'standard'}};
 await page.addInitScript(({account,id,group,assets,oldQuote,uncertain})=>{sessionStorage.clear();sessionStorage.setItem(`tulshe:draft:${account.user}:${account.workspace}`,JSON.stringify({projectID:account.project,prompt:'',lyrics:'',style:'',group,parameters:group==='text'?{max_output_tokens:512}:{},difficulty:'standard',capabilityID:id,attachment_ids:assets}));if(uncertain)sessionStorage.setItem(`tulshe:submission:${account.user}:${account.workspace}`,JSON.stringify({quote:oldQuote,key:'original-unknown-job-key',phase:'uncertain'}));},{account:ACCOUNT,id:capabilityID,group:kind,assets:Array.from({length:attachmentCount},(_,index)=>asset(index+1).id),oldQuote:preparedQuote,uncertain:submission});
 await page.route('**/v1/**',async route=>{
  const request=route.request(),url=new URL(request.url()),method=request.method(),pathname=url.pathname;
  if(url.origin!==new URL(WEB).origin){unexpected.push(method+' foreign origin');await route.abort('blockedbyclient');return;}
  const fulfill=(value:unknown,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(value)});
  if(method==='GET'){
   if(pathname==='/v1/auth/config')return fulfill({fixture_login_enabled:true,oidc_enabled:false});
   if(pathname==='/v1/me')return loggedIn?fulfill(session):fulfill({detail:{code:'unauthenticated',message:'Fixture login required'}},401);
   if(pathname==='/v1/capabilities')return fulfill(feed());
   if(pathname==='/v1/projects')return fulfill({items:[project],next_cursor:null});
   if(pathname==='/v1/jobs'||pathname==='/v1/assets/uploads'||pathname==='/v1/notifications')return fulfill({items:[],next_cursor:null});
   if(pathname==='/v1/billing/credits')return fulfill({workspace_id:ACCOUNT.workspace,plan:'creator',available_credits:900,held_credits:0,lots:[],transactions:[]});
   if(pathname==='/v1/notifications/unread-count')return fulfill({count:0,unread_count:0});
   const match=/^\/v1\/assets\/asset_ui_reference_([12])$/.exec(pathname);if(match)return fulfill(asset(Number(match[1])));
   const knownStatus=/^\/v1\/model-preparations\/prepare_[a-f0-9]{32}$/.test(pathname);if(knownStatus)return fulfill({schema_version:'1.0.0',id:'prepare_'+'a'.repeat(32),workspace_id:ACCOUNT.workspace,capability_id:capabilityID,profile_id:profileID,state:'ready',generation_calls:0,credits_reserved:0,created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null});
  }
  if(method==='POST'&&pathname==='/v1/auth/dev-session'){counts.auth++;expect(request.postDataJSON()).toEqual({user_id:ACCOUNT.user});loggedIn=true;return fulfill(session);}
  if(method==='POST'&&pathname==='/v1/model-preparations'){
   counts.prepare++;expect(counts.prepare).toBe(1);expect(request.postDataJSON()).toEqual({capability_id:capabilityID});expect(request.headers()['idempotency-key']).toMatch(/^[0-9a-f-]{36}$/);expect(request.headers()['x-workspace-id']).toBe(ACCOUNT.workspace);ready=true;
   return fulfill({schema_version:'1.0.0',id:'prepare_'+'a'.repeat(32),workspace_id:ACCOUNT.workspace,capability_id:capabilityID,profile_id:profileID,state:'ready',generation_calls:0,credits_reserved:0,created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:new Date(Date.now()+30000).toISOString(),error:null},202);
  }
  if(method==='POST'&&pathname==='/v1/quotes')counts.quote++;
  if(method==='POST'&&pathname==='/v1/jobs')counts.job++;
  unexpected.push(method+' '+pathname);return fulfill({detail:{code:'fixture_unplanned_request',message:'No real backend calls are allowed.'}},418);
 });
 await page.goto(WEB);await page.getByRole('button',{name:'Connect workspace',exact:true}).click();await page.getByRole('button',{name:/^Alice /}).click();await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();await expect(page.getByLabel('Model',{exact:true})).toHaveValue(capabilityID);
 const region=page.getByRole('region',{name:'Creation studio',exact:true});
 if(attachmentCount)await expect(region.getByRole('button',{name:kind==='text'?'Remove attachment':/^Remove reference/})).toHaveCount(attachmentCount);
 return {region,counts,unexpected};
}

test('actual App prepares empty text draft with two retained ready PNGs; Create keeps all generation checks',async({page})=>{
 const{region,counts,unexpected}=await studio(page);await expect(page.getByLabel('Prompt',{exact:true})).toHaveValue('');
 const prepare=region.getByRole('button',{name:'Prepare model',exact:true});await expect(prepare).toBeEnabled();await prepare.click();
 const create=region.getByRole('button',{name:'Create',exact:true});await expect(create).toBeVisible();await expect(create).toBeDisabled();
 await page.getByLabel('Prompt',{exact:true}).fill('A valid future text prompt.');await expect(create).toBeDisabled();
 await region.getByRole('button',{name:'Remove attachment',exact:true}).first().click();await region.getByRole('button',{name:'Remove attachment',exact:true}).first().click();await expect(create).toBeEnabled();
 expect(counts).toEqual({auth:1,prepare:1,quote:0,job:0});expect(unexpected).toEqual([]);
});

test('actual App can prepare cold pair before empty prompt/reference inputs are supplied',async({page})=>{
 const{region,counts,unexpected}=await studio(page,{kind:'image',attachmentCount:0});const prepare=region.getByRole('button',{name:'Prepare model',exact:true});await expect(prepare).toBeEnabled();await prepare.click();await expect(region.getByRole('button',{name:'Create',exact:true})).toBeDisabled();expect(counts).toEqual({auth:1,prepare:1,quote:0,job:0});expect(unexpected).toEqual([]);
});

test('actual App preparation remains unavailable to a read-only workspace role',async({page})=>{
 const{region,counts,unexpected}=await studio(page,{role:'viewer'});await expect(region.getByRole('button',{name:'Prepare model',exact:true})).toBeDisabled();expect(counts).toEqual({auth:1,prepare:0,quote:0,job:0});expect(unexpected).toEqual([]);
});

test('actual App preserves an original uncertain job instead of offering preparation',async({page})=>{
 const{region,counts,unexpected}=await studio(page,{attachmentCount:0,submission:true});await expect(region.getByRole('button',{name:'Prepare model',exact:true})).toHaveCount(0);await expect(region.getByRole('button',{name:'Retry creation',exact:true})).toBeEnabled();expect(counts).toEqual({auth:1,prepare:0,quote:0,job:0});expect(unexpected).toEqual([]);
});
