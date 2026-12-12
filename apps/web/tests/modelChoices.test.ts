import {describe,it,expect} from 'vitest';
import {modelChoices,nativeModelList} from '../src/modelChoices';
import type {Capabilities,Capability} from '../../../sdk/typescript';
import fixture from '../../../contracts/fixtures/capabilities.json';
const base=fixture.capabilities[0] as Capability;
const cap=(id:string,extra:Partial<Capability>={}):Capability=>({...base,id,environment_profile:'gpu-staging',route:'native-vllm-text',...extra});
const feed=(capabilities:Capability[],native=true)=>({...fixture,capabilities,...(native?{deployment_profile:'two-a100' as const}:{})}) as Capabilities;
describe('native task model list',()=>{
 it('hides development fixtures and unsupported unavailable duplicates while retaining real ready and approved cold models',()=>{
  const ready=cap('text-ready'),cold=cap('text-qwen35-9b',{available:false,readiness:'blocked',preparation:{available:true,profile_id:'qwen35-9b-plain-v1',estimated_wait_seconds:600,max_wait_seconds:900}});
  const rows=[cold,cap('fixture',{route:'fixture-vllm'}),cap('trained',{route:'trained-smollm-cpu'}),cap('synthetic',{environment_profile:'cpu-dev'}),cap('unavailable',{available:false,readiness:'blocked'}),ready];
  expect(modelChoices(feed(rows),'text').map(c=>c.id)).toEqual([ready.id,cold.id]);
  expect(rows[0]).toBe(cold);
 });
 it('keeps ready specialized explicit and authentic provider paths without promoting them to Auto',()=>{
  const advanced=cap('text-dedicated-cache',{auto_eligible:false}),external=cap('provider-model',{external:true,route:'live-provider-text',environment_profile:'provider-staging'});
  expect(modelChoices(feed([advanced,external]),'text').map(c=>c.id)).toEqual([advanced.id,external.id]);
  expect(advanced.auto_eligible).toBe(false);
 });
 it('keeps pair and optional64K cold preparation paths when advertised',()=>{
  const long=cap('text-qwen38-27b-64k-bf16',{auto_eligible:false,available:false,readiness:'blocked',preparation:{available:true,profile_id:'qwen38-27b-64k-bf16-v1',estimated_wait_seconds:600,max_wait_seconds:900}});
  const pair=cap('image-flux-klein-pair-edit',{mode:'image',auto_eligible:false,supports_reference_images:true,available:false,readiness:'blocked',preparation:{available:true,profile_id:'flux-klein-pair-v1',estimated_wait_seconds:600,max_wait_seconds:900}});
  expect(modelChoices(feed([long,pair]),'text')).toEqual([long]);expect(modelChoices(feed([long,pair]),'image')).toEqual([pair]);
 });
 it('does not infer native deployment or hide disclosed CPU-only models from a legacy catalog',()=>{
  const cpu=base,cold=cap('unavailable',{available:false,readiness:'blocked'});
  expect(nativeModelList(feed([cpu],false))).toBe(false);expect(modelChoices(feed([cpu,cold],false),'text')).toEqual([cpu,cold]);
 });
 it('never changes an original selection, quote or model readiness while filtering',()=>{
  const hidden=cap('old-model',{available:false,readiness:'blocked'}),catalog=feed([hidden]),before=JSON.stringify(catalog);
  expect(modelChoices(catalog,'text')).toEqual([]);expect(JSON.stringify(catalog)).toBe(before);expect(hidden.id).toBe('old-model');
 });
});
