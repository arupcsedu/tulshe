import {it as test} from 'vitest';import assert from 'node:assert/strict';
import * as m from '../src/modelPreparation';
const cap={id:'text-qwen35-9b',available:false,preparation:{available:true,profile_id:'qwen35-9b-plain-v1'}};
const key='00000000-1111-2222-3333-444444444444';
const make=()=>m.newPreparation(cap,'alice','alpha',key);
const status=(state='queued')=>({schema_version:'1.0.0',id:'prepare_'+'a'.repeat(32),workspace_id:'alpha',capability_id:cap.id,profile_id:'qwen35-9b-plain-v1',state,generation_calls:0,credits_reserved:0,created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:null,error:null});
test('only advertised cold eligible profiles offer preparation',()=>{assert.equal(m.canPrepare(cap),true);assert.equal(m.canPrepare({...cap,available:true}),false);assert.equal(m.canPrepare({...cap,id:'speech-maya-bn'}),false);assert.equal(m.canPrepare({...cap,id:'video-ltx'}),false);assert.equal(m.canPrepare({...cap,preparation:undefined}),false);});
test('text JSON tools and cache controls do not expand warmup scope',()=>{for(const parameters of [{output_preset:'x'},{tool_preset:'x'},{cache_profile_id:'x'}])assert.equal(m.canPrepare(cap,parameters),false);assert.equal(m.canPrepare(cap,{max_output_tokens:32}),true);});
test('first request has only capability body no prompt assets quote or credits',()=>{const v=make();assert.deepEqual(v.body,{capability_id:cap.id});assert.equal(v.key,key);assert.equal(v.state,'sending');assert.equal(v.id,null);});
test('reload after lost POST ACK preserves exact original key body and unknown state',()=>{const v=make();const restored=m.restorePreparation(JSON.stringify(v),'alice','alpha');assert.equal(restored.state,'unknown');assert.equal(restored.key,key);assert.deepEqual(restored.body,v.body);});
test('workspace and user switch cannot restore another scope',()=>{const v=JSON.stringify(make());assert.equal(m.restorePreparation(v,'bob','alpha'),null);assert.equal(m.restorePreparation(v,'alice','beta'),null);});
test('storage key separates workspaces',()=>{assert.notEqual(m.preparationKey('alice','alpha'),m.preparationKey('alice','beta'));});
test('pending operation resumes read-only status identity',()=>{const v=m.acceptPreparation(make(),status());const restored=m.restorePreparation(JSON.stringify(v),'alice','alpha');assert.equal(restored.id,v.id);assert.equal(restored.key,key);assert.equal(m.preparationPending(restored),true);});
test('ready only changes readiness state and never creates a quote or job',()=>{const v=m.acceptPreparation(make(),status('ready'));assert.equal(v.state,'ready');assert.equal(m.preparationPending(v),false);assert.deepEqual(v.body,{capability_id:cap.id});assert.equal(v.result.generation_calls,0);assert.equal(v.result.credits_reserved,0);assert.match(m.preparationMessage(v),/Create/);});
test('unknown and operator-uncertain keep original key and never become new sending work',()=>{for(const state of ['unknown','uncertain']){const v={...make(),state};const restored=m.restorePreparation(JSON.stringify(v),'alice','alpha');assert.equal(restored.state,state);assert.equal(restored.key,key);assert.equal(m.preparationPending(restored),false);}});
for(const[field,value]of [['workspace_id','beta'],['capability_id','image-flux-klein-pair-edit'],['profile_id','unqualified-model'],['generation_calls',1],['credits_reserved',20],['state','completed'],['id','foreign']])test('server response cannot change original '+field,()=>assert.throws(()=>m.acceptPreparation(make(),{...status(),[field]:value})));
test('known original response cannot be replaced by different operation ID',()=>{const v=m.acceptPreparation(make(),status());assert.throws(()=>m.acceptPreparation(v,{...status(),id:'prepare_'+'b'.repeat(32)}));});
test('terminal failure is truthful and retains retry identity',()=>{const v=m.acceptPreparation(make(),{...status('failed'),error:{code:'preparation_withdrawn',message:'Unavailable. No credits reserved.'}});assert.equal(v.key,key);assert.match(m.preparationMessage(v),/No credits/);});
test('malformed stored request cannot add hidden controller or DSN fields',()=>{const v=make();v.body.profile='speech-bengali';assert.equal(m.restorePreparation(JSON.stringify(v),'alice','alpha'),null);});

test('selecting another cold model cannot replace an unconfirmed original key',()=>{const original={...make(),state:'unknown'};assert.equal(m.mayStartPreparation(original,'image-flux-klein-pair-edit'),false);assert.equal(original.key,key);assert.equal(m.mayStartPreparation(original,cap.id),true);assert.equal(m.mayStartPreparation({...original,state:'failed'},'image-flux-klein-pair-edit'),true);});

test('direct original-key recovery returning ready refreshes catalog without creation',async()=>{const value=m.acceptPreparation({...make(),state:'unknown'},status('ready'));let gets=0,applied=0;const result=await m.refreshPreparationReady(value,{catalog:async()=>{gets++;return{capabilities:[{...cap,available:true}]};},current:()=>true,apply:()=>applied++,pause:async()=>{}});assert.equal(result,true);assert.equal(gets,1);assert.equal(applied,1);assert.equal(value.key,key);});
test('ready catalog refresh never publishes into a switched scope',async()=>{const value=m.acceptPreparation(make(),status('ready'));let current=true,applied=0;await m.refreshPreparationReady(value,{catalog:async()=>{current=false;return{capabilities:[{...cap,available:true}]};},current:()=>current,apply:()=>applied++,pause:async()=>{}});assert.equal(applied,0);});
test('readiness refresh is bounded while cold and does not mutate original key',async()=>{const value=m.acceptPreparation(make(),status('ready'));let gets=0,pauses=0;assert.equal(await m.refreshPreparationReady(value,{catalog:async()=>{gets++;return{capabilities:[cap]};},current:()=>true,apply:()=>{},pause:async()=>pauses++}),false);assert.equal(gets,4);assert.equal(pauses,3);assert.equal(value.key,key);});
test('queued state performs no catalog refresh or creation',async()=>{await m.refreshPreparationReady(m.acceptPreparation(make(),status()),{catalog:async()=>{throw Error('no GET');},current:()=>true,apply:()=>assert.fail(),pause:async()=>{}});});

// Engineering readiness remains explicit and accepts only this plain-text64K ID.
test('64K preparation retains original receipt and rejects cache tools and FP8 aliases',()=>{
 const long={...cap,id:'text-qwen38-27b-64k-bf16',preparation:{available:true,profile_id:'qwen38-27b-64k-bf16-v1'}};
 assert.equal(m.canPrepare(long,{max_output_tokens:2048}),true);
 for(const parameters of [{output_preset:'x'},{tool_preset:'x'},{cache_profile_id:'x'}])assert.equal(m.canPrepare(long,parameters),false);
 assert.equal(m.canPrepare({...long,id:'text-qwen38-27b-64k-fp8'}),false);
 const draft=m.newPreparation(long,'alice','alpha',key);
 assert.deepEqual(draft.body,{capability_id:long.id});
 const recovered=m.restorePreparation(JSON.stringify(draft),'alice','alpha');
 assert.equal(recovered.key,key);assert.equal(recovered.state,'unknown');
 assert.equal(recovered.profile_id,'qwen38-27b-64k-bf16-v1');
});

for(const [id,profile] of [['image-flux-klein','flux-klein-base-v1'],['song-acestep15','acestep15-song-v1'],['video-kandinsky6-lite','kandinsky6-lite-video-v1'],['video-kandinsky-native720','kandinsky6-native720-v1'],['video-wan22-performer','wan22-performer-v1'],['video-ltx25-audio','ltx25-audio-v1']])test('approved media preparation preserves exact scope and original key: '+id,()=>{
 const cold={...cap,id,preparation:{available:true,profile_id:profile}};
 assert.equal(m.canPrepare(cold),true);assert.equal(m.canPrepare({...cold,preparation:{available:true,profile_id:'foreign-profile'}}),false);
 const draft=m.newPreparation(cold,'alice','alpha',key),restored=m.restorePreparation(JSON.stringify(draft),'alice','alpha');
 assert.equal(restored.key,key);assert.equal(restored.profile_id,profile);assert.deepEqual(restored.body,{capability_id:id});
});
test('Auto continuation survives readiness descriptor removal but binds the original key/profile and full draft',()=>{
 const preparation=m.acceptPreparation(make(),status('ready'));
 const intent={generation:4,revision:8,draft:'project/task/difficulty/prompt/parameters/ordered-assets/model-terms',choice:'auto',key,capability_id:cap.id,profile_id:'qwen35-9b-plain-v1'};
 const context={generation:4,revision:8,draft:intent.draft,choice:'auto',capability:{...cap,available:true,preparation:undefined},preparation,creating:true};
 assert.equal(m.autoPreparationCurrent(intent,context),true);
 for(const change of [{generation:5},{revision:9},{draft:'changed project or prompt or ordered references or price'},{choice:cap.id},{capability:{...cap,id:'text-standard'}},{preparation:{...preparation,key:'different-preparation-key'}},{preparation:{...preparation,profile_id:'foreign'}},{creating:false}])assert.equal(m.autoPreparationCurrent(intent,{...context,...change}),false);
 // Intents have no storage/restore API: a recovered readiness receipt alone
 // cannot authorize a quote or a job after a page reload.
 assert.deepEqual(Object.keys(preparation.body),['capability_id']);
});


test('explicit video continues the exact selection after readiness and rejects model, mode and draft changes',()=>{
 const video={...cap,id:'video-ltx25-audio',mode:'video',preparation:{available:true,profile_id:'ltx25-audio-v1'}};
 const original=m.newPreparation(video,'alice','alpha',key);
 const preparation=m.acceptPreparation(original,{...status('ready'),capability_id:video.id,profile_id:'ltx25-audio-v1'});
 const intent={generation:4,revision:8,draft:'prompt/audio/offset/duration/model-terms',choice:video.id,key,capability_id:video.id,profile_id:'ltx25-audio-v1'};
 const context={generation:4,revision:8,draft:intent.draft,choice:video.id,capability:{...video,available:true,preparation:undefined},preparation,creating:true};
 assert.equal(m.autoPreparationCurrent(intent,context),true);
 for(const change of [{choice:'auto'},{choice:'video-wan22-performer'},{capability:{...video,id:'video-wan22-performer'}},{capability:{...video,mode:'image'}},{draft:'changed audio or duration'},{revision:9},{generation:5},{preparation:{...preparation,key:'another-original-key'}},{creating:false}])assert.equal(m.autoPreparationCurrent(intent,{...context,...change}),false);
});
test('automatic warm-up applies to image and video choices and keeps explicit text and music manual',()=>{
 for(const choice of ['auto','video-kandinsky6-lite','video-kandinsky-native720','video-wan22-performer','video-ltx25-audio'])assert.equal(m.preparationContinuesCreation('video',choice),true);
 for(const choice of ['auto','image-flux-klein','image-flux-klein-edit','image-flux-klein-pair-edit'])assert.equal(m.preparationContinuesCreation('image',choice),true);
 for(const group of ['text','music','research']){assert.equal(m.preparationContinuesCreation(group,'auto'),true);assert.equal(m.preparationContinuesCreation(group,'explicit-model'),false);}
});
test('long preparation polling follows accepted server expiry and has a bounded legacy fallback',()=>{
 const original=make();const extended=new Date(original.created_at_ms+1800000).toISOString();
 const value=m.acceptPreparation(original,{...status('preparing'),expires_at:extended});
 assert.equal(m.preparationDeadline(value),original.created_at_ms+1800000);
 for(const expires_at of ['broken',new Date(original.created_at_ms-1000).toISOString()])assert.equal(m.preparationDeadline({...value,result:{...value.result,expires_at}}),original.created_at_ms+900000);
 assert.equal(m.preparationDeadline(original),original.created_at_ms+900000);
});

for(const[id,profile,retired]of[['video-ltx25','ltx25-formats-v2','ltx25-story-v1'],['video-wan22','wan22-ti2v-formats-v2','wan22-ti2v-story-v1']])test('cold dimension profile prepares only the current v2 identity: '+id,()=>{
 const cold={...cap,id,mode:'video',preparation:{available:true,profile_id:profile}};
 const parameters={duration_seconds:1,resolution:'720p',aspect_ratio:'9:16',width:720,height:1280,seed:42};
 assert.equal(m.canPrepare(cold,parameters),true);
 assert.equal(m.canPrepare({...cold,available:true},parameters),false);
 assert.equal(m.canPrepare({...cold,preparation:{available:true,profile_id:retired}},parameters),false);
 const original=m.newPreparation(cold,'alice','alpha',key);
 assert.deepEqual(original.body,{capability_id:id});assert.equal(original.profile_id,profile);
 const restored=m.restorePreparation(JSON.stringify(original),'alice','alpha');
 assert.equal(restored.profile_id,profile);assert.equal(restored.key,key);assert.equal(restored.state,'unknown');
 assert.equal(m.restorePreparation(JSON.stringify({...original,profile_id:retired}),'alice','alpha'),null);
 const receipt={...status('ready'),capability_id:id,profile_id:profile};
 assert.equal(m.acceptPreparation(original,receipt).state,'ready');
 assert.throws(()=>m.acceptPreparation(original,{...receipt,profile_id:retired}));
});

for(const[id,profile]of[['image-flux-klein','flux-klein-base-v1'],['image-flux-klein-edit','flux-klein-reference-v1'],['image-flux-klein-pair-edit','flux-klein-pair-v1']])test('explicit image continuation binds the original source and preparation: '+id,()=>{
 const image={...cap,id,mode:'image',preparation:{available:true,profile_id:profile}};
 const original=m.newPreparation(image,'alice','alpha',key);
 const preparation=m.acceptPreparation(original,{...status('ready'),capability_id:id,profile_id:profile});
 const intent={generation:4,revision:8,draft:'prompt/ordered-references/source-hashes/image-controls/quoted-terms',choice:id,key,capability_id:id,profile_id:profile};
 const context={generation:4,revision:8,draft:intent.draft,choice:id,capability:{...image,available:true,preparation:undefined},preparation,creating:true};
 assert.equal(m.autoPreparationCurrent(intent,context),true);
 for(const change of [{choice:'auto'},{choice:'image-z-turbo'},{capability:{...image,id:'image-z-turbo'}},{capability:{...image,mode:'text'}},{capability:{...image,mode:'video'}},{draft:'changed source/order/prompt/controls/price/model-terms'},{revision:9},{generation:5},{preparation:{...preparation,key:'another-original-key'}},{preparation:{...preparation,profile_id:'different-profile'}},{creating:false}])assert.equal(m.autoPreparationCurrent(intent,{...context,...change}),false);
});
test('an explicit text selection cannot inherit image or video continuation permission',()=>{
 const preparation=m.acceptPreparation(make(),status('ready'));
 const intent={generation:4,revision:8,draft:'text',choice:cap.id,key,capability_id:cap.id,profile_id:'qwen35-9b-plain-v1'};
 for(const mode of ['text','image','video'])assert.equal(m.autoPreparationCurrent(intent,{generation:4,revision:8,draft:'text',choice:cap.id,capability:{...cap,mode},preparation,creating:true}),false);
});
