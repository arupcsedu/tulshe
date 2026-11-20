import {test,expect} from '@playwright/test';
import {connect,api,root,openProject} from './backend-fixtures';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';

function pcm(bytes:Buffer){for(let offset=12;offset+8<=bytes.length;){const length=bytes.readUInt32LE(offset+4);if(bytes.toString('ascii',offset,offset+4)==='data')return bytes.subarray(offset+8,offset+8+length);offset+=8+length+(length%2);}throw new Error('Complete PCM data chunk absent');}

test('existing23MB native120s output serves as an immutable CPU editor master without reupload or model inference',async({page})=>{
 test.skip(process.env.TULSHE_WEB_MUSIC120_EDITOR!=='1','Reuse a retained authorized native120s proof; no GPU/model call.');test.setTimeout(180000);
 const folder=path.join(root,'.data/music120-proof'),saved=JSON.parse(readFileSync(path.join(folder,'results.json'),'utf8'))['instrumental-120'];
 expect(saved.stage).toBe('passed');expect(saved.manifest.size_bytes).toBeGreaterThan(20*1024**2);
 const actor={user:saved.user_id,workspace:saved.workspace_id,name:'Existing synthetic120s master'};await connect(page,actor);
 const source=readFileSync(path.join(folder,'instrumental-120.wav'));expect(createHash('sha256').update(source).digest('hex')).toBe(saved.manifest.sha256);
 await openProject(page,saved.manifest.project_id);
 let largeUploads=0,jobPosts=0;page.on('request',r=>{const url=new URL(r.url());if(url.pathname==='/v1/jobs'&&r.method()==='POST')jobPosts++;if(url.pathname==='/v1/assets/uploads'&&r.method()==='POST'){const body=r.postDataJSON();if(body.size_bytes>20*1024**2)largeUploads++;}});
 const cover=readFileSync(path.join(root,'services/workers/media/native/fixtures/conditioned-cc0-still-life.png'));
 const coverAsset=page.locator('.asset-shelf article').filter({hasText:'music120-editor-cover.png'});
 if(!await coverAsset.count()){
  await page.getByLabel('Upload project source',{exact:true}).setInputFiles({name:'music120-editor-cover.png',mimeType:'image/png',buffer:cover});
  await expect(page.getByRole('status').filter({hasText:'Project source accepted'})).toBeVisible();
 }
 await coverAsset.getByRole('button',{name:'Add to timeline',exact:true}).click();
 await page.getByLabel('Clip 1 duration',{exact:true}).fill('5');
 await page.getByRole('combobox',{name:/^Master audio/}).selectOption(saved.manifest.asset_id);
 await page.getByLabel('Master excerpt starts at(seconds)',{exact:true}).fill('1');
 await page.getByRole('button',{name:'Save timeline',exact:true}).click();await expect(page.getByRole('status').filter({hasText:'Saved timeline revision'})).toBeVisible();
 await page.getByRole('combobox',{name:/^Export format/}).selectOption('wav');await expect(page.locator('.export-controls')).toContainText('5 credits maximum');
 const admitted=page.waitForResponse(r=>new URL(r.url()).pathname==='/v1/jobs'&&r.request().method()==='POST');await page.getByRole('button',{name:'Export',exact:true}).click();
 const response=await admitted;expect(response.ok()).toBe(true);const job=await response.json();let terminal:any;
 await expect.poll(async()=>{terminal=await(await page.request.get(api+`/v1/jobs/${job.id}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();return ['completed','failed','cancelled','partial'].includes(terminal.state);},{timeout:90000}).toBe(true);
 expect(terminal.state,JSON.stringify(terminal.error)).toBe('completed');expect(terminal.route).toBe('editor-export');expect(terminal.charged_credits).toBe(5);expect(terminal.max_credits).toBe(5);expect(jobPosts).toBe(1);expect(largeUploads).toBe(0);
 await expect(page.getByRole('region',{name:'Job result'})).toContainText('Ready');const downloaded=page.waitForEvent('download');await page.getByRole('button',{name:'Get download',exact:true}).click();const bytes=readFileSync((await(await downloaded).path())!);
 expect(createHash('sha256').update(bytes).digest('hex')).toBe(terminal.result.assets[0].sha256);
 const expected=pcm(source).subarray(48000*4,(48000+5*48000)*4);expect(pcm(bytes).equals(expected)).toBe(true);
 const current=await(await page.request.get(api+`/v1/assets/${saved.manifest.asset_id}`,{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(current.sha256).toBe(saved.manifest.sha256);expect(current.size_bytes).toBe(saved.manifest.size_bytes);
 const wallet=await(await page.request.get(api+'/v1/billing/credits',{headers:{'X-Workspace-ID':actor.workspace}})).json();expect(wallet.held_credits).toBe(0);
 mkdirSync(folder,{recursive:true});writeFileSync(path.join(folder,'editor.wav'),bytes,{mode:0o600});writeFileSync(path.join(folder,'editor.json'),JSON.stringify({job_id:job.id,user_id:actor.user,workspace_id:actor.workspace,source_asset_id:saved.manifest.asset_id,source_sha256:saved.manifest.sha256,source_size_bytes:source.length,source_project_id:saved.manifest.project_id,master_offset_ms:1000,duration_ms:5000,original_pcm_excerpt_exact:true,one_cpu_export:jobPosts===1,large_source_uploads:largeUploads,new_model_calls:0,manifest:terminal.result.assets[0],accounting:{charge_state:terminal.charge_state,charged_credits:terminal.charged_credits,released_credits:terminal.released_credits,max_credits:terminal.max_credits},wallet_held_credits:wallet.held_credits},null,2)+'\n',{mode:0o600});
});
