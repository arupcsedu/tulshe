import {test,expect} from '@playwright/test';
import {connect,api,root} from './backend-fixtures';
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

const output=path.join(root,'.data/music120-proof');
const source=JSON.parse(readFileSync(path.join(root,'tests/verification/media_envelopes/inputs.json'),'utf8'));
const profiles=source.profiles.slice(0,2).map((p:any)=>({...p,name:p.name.replace('-60','-120'),id:'song-acestep15-120',parameters:{...p.parameters,duration_seconds:120}}));
function save(name:string,value:Record<string,unknown>){mkdirSync(output,{recursive:true});const file=path.join(output,'results.json');const old=existsSync(file)?JSON.parse(readFileSync(file,'utf8')):{};old[name]={...old[name],...value};writeFileSync(file,JSON.stringify(old,null,2)+'\n',{mode:0o600});}

for(const profile of profiles)test(`scheduled fixed120 engineering ${profile.name} creates once and plays its strict verified WAV`,async({page})=>{
 test.skip(process.env.TULSHE_WEB_MUSIC120!=='1','Exactly two coordinator-scheduled GPU4 jobs; default no model calls.');test.setTimeout(900000);
 const actor=await connect(page);await page.getByLabel('Creation type',{exact:true}).selectOption('music');await page.getByLabel('Model',{exact:true}).selectOption(profile.id);
 await page.getByLabel('Prompt',{exact:true}).fill(profile.prompt);
 if(profile.lyrics)await page.getByLabel('Song lyrics',{exact:true}).fill(profile.lyrics);
 if(profile.style)await page.getByLabel('Musical style',{exact:true}).fill(profile.style);
 const cap=(await(await page.request.get(api+'/v1/capabilities',{headers:{'X-Workspace-ID':actor.workspace}})).json()).capabilities.find((c:any)=>c.id===profile.id);
 expect(cap.available).toBe(true);expect(cap.price_credits).toBe(100);expect(cap.qualified).toBe(false);expect(cap.auto_eligible).toBe(false);expect(cap.limits.max_execution_seconds).toBe(600);
 await page.getByText('Options and details',{exact:true}).click();
 for(const [key,value]of Object.entries(profile.parameters)){const spec=cap.parameters[key];expect(spec).toBeTruthy();const control=page.getByLabel(spec.title??key.replaceAll('_',' '),{exact:true});if(Array.isArray(spec.enum))await control.selectOption(String(value));else await control.fill(String(value));}
 let posts=0;page.on('request',r=>{if(new URL(r.url()).pathname==='/v1/jobs'&&r.method()==='POST')posts++;});
 await expect(page.getByRole('region',{name:'Creation details'})).toContainText('100');
 const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');
 save(profile.name,{started_at:new Date().toISOString(),parameters:profile.parameters,prompt_sha256:createHash('sha256').update(profile.prompt).digest('hex'),capability:cap,stage:'before-admission'});
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await admitted;expect(response.ok()).toBe(true);const job=await response.json();expect(job.max_credits).toBe(100);expect(job.price_version).toBe('price_2026_11_v4');
 save(profile.name,{job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,admitted_at:new Date().toISOString(),price_version:job.price_version,stage:'admitted'});console.log('MUSIC120_JOB '+profile.name+' '+job.id);
 let terminal:any;await expect.poll(async()=>{terminal=await(await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();return ['completed','partial','failed','cancelled'].includes(terminal.state);},{timeout:660000}).toBe(true);
 save(profile.name,{terminal_at:new Date().toISOString(),state:terminal.state,error:terminal.error??null,generation_requests:posts,accounting:{charge_state:terminal.charge_state,max_credits:terminal.max_credits,charged_credits:terminal.charged_credits,released_credits:terminal.released_credits},stage:'terminal'});
 expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');expect(posts).toBe(1);expect(terminal.capability_id).toBe(profile.id);expect(terminal.release_id).toBe('acestep15-turbo-19671f40-native-120-v1');
 const asset=terminal.result.assets[0];expect(asset.synthetic).toBe(false);expect(asset.qualified).toBe(false);expect(asset.runtime_image_digest).toBe(cap.runtime_image_digest);expect(asset.checkpoint_digest).toBe(cap.checkpoint_digest);expect(asset.adapter_digest).toBe(cap.adapter_digest);expect(asset.num_inference_steps).toBe(8);expect(asset.duration_limit_seconds).toBe(120);expect(asset.duration_ms).toBeGreaterThanOrEqual(119900);expect(asset.duration_ms).toBeLessThanOrEqual(120000);expect(asset.sample_rate).toBe(48000);expect(asset.channels).toBe(2);expect(asset.size_bytes).toBeLessThanOrEqual(23040044);expect(asset.instrumental).toBe(!profile.lyrics);expect(asset.native_forward_calls_checked).toBeGreaterThan(0);expect(asset.minimum_observed_free_gpu_bytes).toBeGreaterThanOrEqual(2*1024**3);expect(asset.decode_sandbox.full_decode).toBe(true);
 save(profile.name,{manifest:asset,stage:'validated-manifest'});
 await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready',{timeout:10000});const audio=page.locator('audio').first();await expect.poll(()=>audio.evaluate((e:HTMLAudioElement)=>e.readyState),{timeout:10000}).toBeGreaterThanOrEqual(1);const duration=await audio.evaluate((e:HTMLAudioElement)=>e.duration);expect(Math.abs(duration-asset.duration_ms/1000)).toBeLessThan(.02);
 await audio.evaluate(async(e:HTMLAudioElement)=>{e.muted=true;e.playbackRate=1;await e.play();});await expect.poll(()=>audio.evaluate((e:HTMLAudioElement)=>e.ended),{timeout:135000}).toBe(true);
 const download=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await(await download).path())!);expect(createHash('sha256').update(bytes).digest('hex')).toBe(asset.sha256);expect(bytes.length).toBe(asset.size_bytes);writeFileSync(path.join(output,profile.name+'.wav'),bytes,{mode:0o600});
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(wallet.held_credits).toBe(0);expect(terminal.charged_credits).toBe(100);
 save(profile.name,{completed_at:new Date().toISOString(),full_playback:true,browser_duration_seconds:duration,download_sha256_verified:true,wallet_held_credits:wallet.held_credits,stage:'passed',qualification:'One fixed120s native engineering output with unchanged8steps/model; no human lyrics,Bengali,P95,statistical yield,cost or production qualification.'});
});
