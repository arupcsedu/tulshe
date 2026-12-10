import {it as test} from 'vitest';import assert from 'node:assert/strict';
import * as m from '../src/modelPreparation';
const cap={id:'text-qwen35-9b',available:false,preparation:{available:true,profile_id:'qwen35-9b-plain-v1'}};
const key='00000000-1111-2222-3333-444444444444';
const make=()=>m.newPreparation(cap,'alice','alpha',key);
const status=(state='queued')=>({schema_version:'1.0.0',id:'prepare_'+'a'.repeat(32),workspace_id:'alpha',capability_id:cap.id,profile_id:'qwen35-9b-plain-v1',state,generation_calls:0,credits_reserved:0,created_at:new Date().toISOString(),expires_at:new Date(Date.now()+900000).toISOString(),ready_until:null,error:null});
test('only explicit cold eligible profiles offer preparation',()=>{assert.equal(m.canPrepare(cap),true);assert.equal(m.canPrepare({...cap,available:true}),false);assert.equal(m.canPrepare({...cap,id:'speech-maya-bn'}),false);assert.equal(m.canPrepare({...cap,id:'video-ltx'}),false);assert.equal(m.canPrepare({...cap,preparation:undefined}),false);});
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
