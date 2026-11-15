import {test,expect} from '@playwright/test';
import {connect,api,root} from './backend-fixtures';
import {readFileSync,writeFileSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

function originalMaster(){
 const rate=24000,count=rate*8,buffer=Buffer.alloc(44+count*2);
 buffer.write('RIFF');buffer.writeUInt32LE(buffer.length-8,4);buffer.write('WAVEfmt ',8);buffer.writeUInt32LE(16,16);buffer.writeUInt16LE(1,20);buffer.writeUInt16LE(1,22);buffer.writeUInt32LE(rate,24);buffer.writeUInt32LE(rate*2,28);buffer.writeUInt16LE(2,32);buffer.writeUInt16LE(16,34);buffer.write('data',36);buffer.writeUInt32LE(count*2,40);
 for(let i=0;i<count;i++)buffer.writeInt16LE(Math.round(2500*Math.sin(2*Math.PI*330*i/rate)),44+i*2);
 return buffer;
}

test('one scheduled native audio-conditioned web Create publishes exact source lineage and a playable verified MP4',async({page})=>{
 test.skip(process.env.TULSHE_WEB_NATIVE_AUDIO!=='1','Exactly one root-scheduled GPU1 public job; disabled by default.');test.setTimeout(300000);
 const actor=await connect(page),audio=originalMaster();
 await page.getByLabel('Creation type',{exact:true}).selectOption('video');
 await page.getByLabel('Model',{exact:true}).selectOption('video-kandinsky6-audio');
 await expect(page.getByLabel('Reference image',{exact:true})).toHaveCount(0);
 await expect(page.getByRole('region',{name:'Creation studio'})).toContainText('This model uses the selected audio excerpt as conditioning.');
 await page.getByLabel('Prompt',{exact:true}).fill('An original abstract geometric landscape with slow camera movement, responding to a synthetic tone. No people.');
 await page.getByLabel('Attach a file',{exact:true}).setInputFiles({name:'original-synthetic-eight-second-tone.wav',mimeType:'audio/wav',buffer:audio});
 const master=page.getByRole('combobox',{name:'Master audio',exact:true});await expect(master).not.toHaveValue('');const masterID=await master.inputValue();
 await page.getByLabel('Five-second excerpt starts at(seconds)',{exact:true}).fill('1');
 let submits=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')submits++;});
 const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await admitted;expect(response.ok()).toBe(true);const job=await response.json();
 writeFileSync(path.join(root,'.data/run/web-native-audio-job.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,project_id:job.project_id,master_asset_id:masterID},null,2)+'\n',{mode:0o600});
 console.log('NATIVE_AUDIO_JOB '+job.id);
 let terminal:any;await expect.poll(async()=>{const response=await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}});expect(response.ok()).toBe(true);terminal=await response.json();return ['completed','partial','failed','cancelled'].includes(terminal.state);},{timeout:250000}).toBe(true);expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');expect(submits).toBe(1);
 const canonical=await (await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(canonical.state).toBe('completed');
 const asset=canonical.result.assets[0];expect(asset.synthetic).toBe(false);expect(asset.conditioning_target).toBe('kandinsky6-master-audio');expect(asset.master_asset_id).toBe(masterID);expect(asset.master_offset_ms).toBe(1000);expect(asset.master_audio_preserved).toBe(false);expect(asset.master_source_sha256).toBe(createHash('sha256').update(audio).digest('hex'));expect(asset.width).toBe(864);expect(asset.height).toBe(480);
 const player=page.locator('video[aria-label="Generated video preview"]');await expect.poll(()=>player.evaluate((element:HTMLVideoElement)=>element.readyState)).toBeGreaterThanOrEqual(1);expect(await player.evaluate((element:HTMLVideoElement)=>element.duration)).toBeGreaterThanOrEqual(4.9);
 await player.evaluate(async(element:HTMLVideoElement)=>{element.muted=true;await element.play();});await expect.poll(()=>player.evaluate((element:HTMLVideoElement)=>element.ended),{timeout:15000}).toBe(true);
 const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await (await downloaded).path())!);expect(createHash('sha256').update(bytes).digest('hex')).toBe(asset.sha256);
 const source=await (await page.request.get(api+`/v1/assets/${masterID}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(source.sha256).toBe(createHash('sha256').update(audio).digest('hex'));
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(wallet.held_credits).toBe(0);expect(canonical.charged_credits).toBe(180);
 writeFileSync(path.join(root,'.data/run/web-native-audio-result.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,project_id:job.project_id,asset_id:asset.asset_id,master_asset_id:masterID,manifest:asset,wallet,one_submit:submits===1,full_playback:true,download_sha256_verified:true,source_original_unchanged:true,qualification:'One synthetic tone integration. Native audio conditioning is not a lip-sync, quality, fidelity or bit-identical audio preservation qualification.'},null,2)+'\n',{mode:0o600});
});
