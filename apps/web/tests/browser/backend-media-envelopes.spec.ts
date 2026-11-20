import {test,expect} from '@playwright/test';
import {connect,api,root} from './backend-fixtures';
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

type Profile={name:string;id:string;prompt:string;lyrics?:string;style?:string;parameters:Record<string,string|number>;minimum_output_ms:number};
const fixtures=JSON.parse(readFileSync(path.join(root,'tests/verification/media_envelopes/inputs.json'),'utf8'));
const output=path.join(root,'.data/media-envelopes');
function save(name:string,patch:Record<string,unknown>){
 mkdirSync(output,{recursive:true});const file=path.join(output,'results.json');
 const results=existsSync(file)?JSON.parse(readFileSync(file,'utf8')):{};
 results[name]={...results[name],...patch};writeFileSync(file,JSON.stringify(results,null,2)+'\n',{mode:0o600});
}

for(const profile of fixtures.profiles as Profile[])test(`scheduled full media envelope ${profile.name} creates once and plays its verified native WAV`,async({page})=>{
 test.skip(process.env.TULSHE_WEB_MEDIA_ENVELOPES!=='1','Explicit coordinator-scheduled GPU4 envelope campaign; no hidden model calls.');test.setTimeout(600000);
 const actor=await connect(page);await page.getByLabel('Creation type',{exact:true}).selectOption('music');
 await page.getByLabel('Model',{exact:true}).selectOption(profile.id);
 await page.getByLabel('Prompt',{exact:true}).fill(profile.prompt);
 if(profile.name.startsWith('speech-'))expect(profile.prompt.length).toBe(1000);
 if(profile.lyrics)await page.getByLabel('Song lyrics',{exact:true}).fill(profile.lyrics);
 if(profile.style)await page.getByLabel('Musical style',{exact:true}).fill(profile.style);
 const catalog=await(await page.request.get(api+'/v1/capabilities',{headers:{'X-Workspace-ID':actor.workspace}})).json();
 const cap=catalog.capabilities.find((c:{id:string})=>c.id===profile.id);expect(cap.available).toBe(true);
 expect(cap.limits.max_duration_seconds).toBe(60);expect(cap.qualified).toBe(false);
 await page.getByText('Options and details',{exact:true}).click();
 for(const [key,value]of Object.entries(profile.parameters)){
  const spec=cap.parameters[key];expect(spec,'Declared control '+key).toBeTruthy();
  const control=page.getByLabel(String(spec.title??key.replaceAll('_',' ')),{exact:true});
  if(Array.isArray(spec.enum))await control.selectOption(String(value));else await control.fill(String(value));
 }
 let submissions=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')submissions++;});
 const responsePromise=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
 save(profile.name,{started_at:new Date().toISOString(),prompt_characters:profile.prompt.length,prompt_sha256:createHash('sha256').update(profile.prompt).digest('hex'),parameters:profile.parameters,capability_id:profile.id,quoted_runtime_image_digest:cap.runtime_image_digest,quoted_checkpoint_digest:cap.checkpoint_digest,case_stage:'before-admission'});
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await responsePromise;expect(response.ok()).toBe(true);const admitted=await response.json();
 save(profile.name,{admitted_at:new Date().toISOString(),job_id:admitted.id,user_id:actor.user,workspace_id:actor.workspace,case_stage:'admitted'});
 console.log('MEDIA_ENVELOPE_JOB '+profile.name+' '+admitted.id);
 let terminal:any;
 await expect.poll(async()=>{const response=await page.request.get(api+`/v1/jobs/${admitted.id}`,{headers:{'X-Workspace-ID':actor.workspace}});expect(response.ok()).toBe(true);terminal=await response.json();return ['completed','partial','failed','cancelled'].includes(terminal.state);},{timeout:400000}).toBe(true);
 save(profile.name,{terminal_at:new Date().toISOString(),state:terminal.state,error:terminal.error??null,accounting:{charge_state:terminal.charge_state,max_credits:terminal.max_credits,charged_credits:terminal.charged_credits,released_credits:terminal.released_credits},generation_requests:submissions,case_stage:'terminal'});
 expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');expect(submissions).toBe(1);
 expect(terminal.release_id).toBe(admitted.release_id);
 const asset=terminal.result.assets[0];expect(asset.synthetic).toBe(false);expect(asset.qualified).toBe(false);
 expect(asset.runtime_image_digest).toBe(cap.runtime_image_digest);expect(asset.checkpoint_digest).toBe(cap.checkpoint_digest);
 expect(asset.duration_limit_seconds).toBe(60);expect(asset.duration_ms).toBeGreaterThanOrEqual(profile.minimum_output_ms);expect(asset.duration_ms).toBeLessThanOrEqual(60000);
 if(profile.id==='song-acestep15'){expect(asset.num_inference_steps).toBe(8);expect(asset.sample_rate).toBe(48000);expect(asset.channels).toBe(2);expect(asset.instrumental).toBe(!profile.lyrics);}
 else{expect(asset.sample_rate).toBe(24000);expect(asset.channels).toBe(1);expect(asset.voice).toBe('Ryan');}
 save(profile.name,{manifest:asset,case_stage:'validated-manifest'});
 await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready',{timeout:10000});
 const audio=page.locator('audio').first();await expect.poll(()=>audio.evaluate((element:HTMLAudioElement)=>element.readyState),{timeout:10000}).toBeGreaterThanOrEqual(1);
 const duration=await audio.evaluate((element:HTMLAudioElement)=>element.duration);expect(Math.abs(duration-asset.duration_ms/1000)).toBeLessThan(.02);
 await audio.evaluate(async(element:HTMLAudioElement)=>{element.muted=true;element.playbackRate=1;await element.play();});
 await expect.poll(()=>audio.evaluate((element:HTMLAudioElement)=>element.ended),{timeout:75000}).toBe(true);
 const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();
 const bytes=readFileSync((await(await downloaded).path())!);expect(createHash('sha256').update(bytes).digest('hex')).toBe(asset.sha256);expect(bytes.length).toBe(asset.size_bytes);
 writeFileSync(path.join(output,profile.name+'.wav'),bytes,{mode:0o600});
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(wallet.held_credits).toBe(0);
 expect(terminal.charged_credits).toBe(terminal.max_credits);
 save(profile.name,{completed_at:new Date().toISOString(),case_stage:'passed',full_playback:true,browser_duration_seconds:duration,download_sha256_verified:true,download_size_bytes:bytes.length,wallet_held_credits:wallet.held_credits,qualification:'One scheduled unchanged-profile engineering output. No human lyric/locale/intelligibility/full-spoken-prompt,statistical yield,latency/cost or production qualification.'});
});
