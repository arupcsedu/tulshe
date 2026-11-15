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

test('one scheduled original synthetic subject animation binds scoped rights and publishes exact source lineage',async({page})=>{
 test.skip(process.env.TULSHE_WEB_NATIVE_WAN!=='1','Exactly one root-scheduled GPU1 public job; disabled by default.');test.setTimeout(720000);
 const actor=await connect(page),audio=originalMaster();
 await page.getByLabel('Creation type',{exact:true}).selectOption('video');
 await page.getByLabel('Model',{exact:true}).selectOption('video-wan22-performer');
 const reference=readFileSync(path.join(root,'apps/web/tests/fixtures/synthetic-mannequin.png'));
 await page.getByLabel('Attach a file',{exact:true}).setInputFiles({name:'original-cc0-synthetic-mannequin.png',mimeType:'image/png',buffer:reference});
 const referenceField=page.getByRole('combobox',{name:'Reference image',exact:true});await expect(referenceField).not.toHaveValue('');const referenceID=await referenceField.inputValue();
 await expect(page.getByRole('region',{name:'Creation studio'})).toContainText('This model uses the selected audio excerpt as conditioning.');
 await page.getByLabel('Prompt',{exact:true}).fill('Animate this original fictional wooden mannequin with a subtle head turn in a quiet studio. A procedural synthetic character, no real person.');
 await page.getByLabel('Attach a file',{exact:true}).setInputFiles({name:'original-synthetic-eight-second-tone.wav',mimeType:'audio/wav',buffer:audio});
 const master=page.getByRole('combobox',{name:'Master audio',exact:true});await expect(master).not.toHaveValue('');const masterID=await master.inputValue();
 await page.getByLabel('Five-second excerpt starts at(seconds)',{exact:true}).fill('1');
 await page.getByLabel('Performer identity or permission record subject',{exact:true}).fill('synthetic-mannequin-v1');
 await page.getByLabel('Permission evidence reference',{exact:true}).fill('cc0-original-mannequin-animation-v1');
 await expect(page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true})).toBeDisabled();
 await page.getByRole('checkbox',{name:'I have explicit permission and the rights required to animate this subject using this image and audio.',exact:true}).check();
 let submits=0;page.on('request',request=>{if(new URL(request.url()).pathname==='/v1/jobs'&&request.method()==='POST')submits++;});
 const admitted=page.waitForResponse(response=>new URL(response.url()).pathname==='/v1/jobs'&&response.request().method()==='POST');
 await page.getByRole('region',{name:'Creation studio'}).getByRole('button',{name:'Create',exact:true}).click();
 const response=await admitted;expect(response.ok()).toBe(true);const job=await response.json();
 writeFileSync(path.join(root,'.data/run/web-native-wan-job.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,project_id:job.project_id,master_asset_id:masterID,reference_asset_id:referenceID},null,2)+'\n',{mode:0o600});
 console.log('NATIVE_WAN_JOB '+job.id);
 let terminal:any;await expect.poll(async()=>{const response=await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}});expect(response.ok()).toBe(true);terminal=await response.json();return ['completed','partial','failed','cancelled'].includes(terminal.state);},{timeout:650000}).toBe(true);expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');expect(submits).toBe(1);
 const canonical=await (await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(canonical.state).toBe('completed');
 const asset=canonical.result.assets[0];expect(asset.synthetic).toBe(false);expect(asset.conditioning_target).toBe('wan22-performer');expect(asset.reference_asset_id).toBe(referenceID);expect(asset.reference_source_sha256).toBe(createHash('sha256').update(reference).digest('hex'));expect(asset.performer_consent_digest).toMatch(/^[0-9a-f]{64}$/);expect(asset.master_asset_id).toBe(masterID);expect(asset.master_offset_ms).toBe(1000);expect(asset.master_audio_preserved).toBe(false);expect(asset.master_source_sha256).toBe(createHash('sha256').update(audio).digest('hex'));expect(asset.width).toBe(1024);expect(asset.height).toBe(704);
 const player=page.locator('video[aria-label="Generated video preview"]');await expect.poll(()=>player.evaluate((element:HTMLVideoElement)=>element.readyState)).toBeGreaterThanOrEqual(1);expect(await player.evaluate((element:HTMLVideoElement)=>element.duration)).toBeGreaterThanOrEqual(4.9);
 await player.evaluate(async(element:HTMLVideoElement)=>{element.muted=true;await element.play();});await expect.poll(()=>player.evaluate((element:HTMLVideoElement)=>element.ended),{timeout:15000}).toBe(true);
 const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await (await downloaded).path())!);expect(createHash('sha256').update(bytes).digest('hex')).toBe(asset.sha256);
 const source=await (await page.request.get(api+`/v1/assets/${masterID}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(source.sha256).toBe(createHash('sha256').update(audio).digest('hex'));
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(wallet.held_credits).toBe(0);expect(canonical.charged_credits).toBe(225);
 writeFileSync(path.join(root,'.data/run/web-native-wan-result.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,project_id:job.project_id,asset_id:asset.asset_id,master_asset_id:masterID,reference_asset_id:referenceID,rights_record:'apps/web/tests/fixtures/synthetic-mannequin.json',manifest:asset,wallet,one_submit:submits===1,full_playback:true,download_sha256_verified:true,source_original_unchanged:true,qualification:'One original synthetic mannequin/tone integration and scoped artwork-rights record. No actual-person consent verification, lip-sync, human quality, fidelity or bit-identical compressed audio qualification.'},null,2)+'\n',{mode:0o600});
});
