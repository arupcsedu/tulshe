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

test('one scheduled original synthetic subject animation binds scoped rights and publishes exact source lineage',async({page,context})=>{
 test.skip(process.env.TULSHE_WEB_NATIVE_WAN!=='1','Exactly one root-scheduled GPU1 public job; disabled by default.');test.setTimeout(60000);
 const actor=await connect(page),audio=originalMaster();
 const catalog=await(await page.request.get(api+'/v1/capabilities',{headers:{'X-Workspace-ID':actor.workspace}})).json(),capability=catalog.capabilities.find((value:{id:string})=>value.id==='video-wan22-performer'),budget=capability?.limits?.max_execution_seconds;
 expect(Number.isSafeInteger(budget)&&budget>0&&budget<=3600,'An explicit bounded server-owned generation limit is required before submission.').toBe(true);test.setTimeout((budget+120)*1000);
 await page.getByLabel('Creation type',{exact:true}).selectOption('video');
 await page.getByLabel('Model',{exact:true}).selectOption('video-wan22-performer');
 await expect(page.getByRole('region',{name:'Creation details'})).toContainText(`${budget/60} minutes`);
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
 writeFileSync(path.join(root,'.data/run/web-native-wan-job.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,project_id:job.project_id,master_asset_id:masterID,reference_asset_id:referenceID,declared_budget_seconds:budget},null,2)+'\n',{mode:0o600});
 console.log('NATIVE_WAN_JOB '+job.id);
 const deadline=Date.now()+(budget+90)*1000;let terminal:any;
 const current=async()=>{const response=await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}});expect(response.ok()).toBe(true);terminal=await response.json();return terminal;};
 const progressRegion=page.getByRole('region',{name:'Video generation progress',exact:true}),progressCircle=progressRegion.getByRole('progressbar');
 await expect(progressCircle).toBeVisible();
 const firstObserved=await current();
 if(['queued','processing','validating'].includes(firstObserved.state)&&!firstObserved.progress){
  // No native count means an indeterminate circle, never a timer-derived percent.
  const initialPercentage=await progressCircle.getAttribute('aria-valuenow');
  if(initialPercentage===null){await expect(progressRegion.locator('.video-progress-center')).toHaveText('Working');}
  else{const newer=await current();expect(newer.progress,'The model may report its first passes between the API and UI reads.').toBeTruthy();expect(Number(initialPercentage)).toBeLessThanOrEqual(99);}
 }

 await expect.poll(async()=>{const value=await current();return ['completed','partial','failed','cancelled'].includes(value.state)?'terminal':value.progress?.completed_units>0?'progress':'waiting';},{timeout:Math.min(budget,600)*1000}).not.toBe('waiting');
 expect(['processing','validating'],JSON.stringify(terminal.error)).toContain(terminal.state);const beforeReload=terminal.progress;expect(beforeReload.total_units).toBe(80);
 await expect(progressCircle).toHaveAttribute('aria-valuemax','100');await expect(progressRegion).toContainText('of 80 native generation passes completed');
 await expect(progressCircle).toHaveAttribute('aria-valuenow',/^\d{1,2}$/);const nativePercentage=Number(await progressCircle.getAttribute('aria-valuenow'));expect(Number.isInteger(nativePercentage)).toBe(true);expect(nativePercentage).toBeGreaterThanOrEqual(0);expect(nativePercentage).toBeLessThanOrEqual(99);
 await expect(progressRegion.locator('.video-progress-ring')).toHaveClass(/is-active/);await expect(progressRegion.locator('.video-progress-center')).not.toHaveText('100%');
 await page.reload();await expect(progressCircle).toBeVisible();
 const restored=await current();expect(restored.id).toBe(job.id);expect(restored.progress.completed_units).toBeGreaterThanOrEqual(beforeReload.completed_units);
 await context.setOffline(true);await expect(page.getByRole('status').filter({hasText:'You are offline'})).toBeVisible();await page.waitForTimeout(1200);await context.setOffline(false);await page.reload();await expect(progressCircle).toBeVisible();const afterReconnect=(await current()).progress;expect(afterReconnect.completed_units).toBeGreaterThanOrEqual(beforeReload.completed_units);expect(submits).toBe(1);
 writeFileSync(path.join(root,'.data/run/web-native-wan-progress.json'),JSON.stringify({job_id:job.id,declared_budget_seconds:budget,before_reload:beforeReload,after_reconnect:afterReconnect,post_submissions:submits,source:'Actual server-reported passes; circular pass percentage capped99 until authoritative completion. No timer-derived percentage or ETA.'},null,2)+'\n',{mode:0o600});
 await expect.poll(async()=>['completed','partial','failed','cancelled'].includes((await current()).state),{timeout:Math.max(1,deadline-Date.now())}).toBe(true);expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');expect(submits).toBe(1);
 const canonical=await (await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(canonical.state).toBe('completed');
 await expect(progressCircle).toHaveAttribute('aria-valuenow','100');await expect(progressRegion.locator('.video-progress-center')).toHaveText('100%');await expect(progressRegion.locator('.video-progress-ring')).not.toHaveClass(/is-active/);
 const asset=canonical.result.assets[0];expect(asset.synthetic).toBe(false);expect(asset.conditioning_target).toBe('wan22-performer');expect(asset.reference_asset_id).toBe(referenceID);expect(asset.reference_source_sha256).toBe(createHash('sha256').update(reference).digest('hex'));expect(asset.performer_consent_digest).toMatch(/^[0-9a-f]{64}$/);expect(asset.master_asset_id).toBe(masterID);expect(asset.master_offset_ms).toBe(1000);expect(asset.master_audio_preserved).toBe(false);expect(asset.master_source_sha256).toBe(createHash('sha256').update(audio).digest('hex'));expect(asset.width).toBe(1024);expect(asset.height).toBe(704);
 const player=page.locator('video[aria-label="Generated video preview"]');await expect.poll(()=>player.evaluate((element:HTMLVideoElement)=>element.readyState)).toBeGreaterThanOrEqual(1);expect(await player.evaluate((element:HTMLVideoElement)=>element.duration)).toBeGreaterThanOrEqual(4.9);
 await player.evaluate(async(element:HTMLVideoElement)=>{element.muted=true;await element.play();});await expect.poll(()=>player.evaluate((element:HTMLVideoElement)=>element.ended),{timeout:15000}).toBe(true);
 const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await (await downloaded).path())!);expect(createHash('sha256').update(bytes).digest('hex')).toBe(asset.sha256);
 const source=await (await page.request.get(api+`/v1/assets/${masterID}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(source.sha256).toBe(createHash('sha256').update(audio).digest('hex'));
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(wallet.held_credits).toBe(0);expect(canonical.charged_credits).toBe(225);
 writeFileSync(path.join(root,'.data/run/web-native-wan-result.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,project_id:job.project_id,asset_id:asset.asset_id,master_asset_id:masterID,reference_asset_id:referenceID,rights_record:'apps/web/tests/fixtures/synthetic-mannequin.json',manifest:asset,wallet,declared_budget_seconds:budget,progress_before_reload:beforeReload,progress_after_reconnect:afterReconnect,one_submit:submits===1,full_playback:true,download_sha256_verified:true,source_original_unchanged:true,qualification:'One original synthetic mannequin/tone integration and scoped artwork-rights record. No actual-person consent verification, lip-sync, human quality, fidelity or bit-identical compressed audio qualification.'},null,2)+'\n',{mode:0o600});
});
