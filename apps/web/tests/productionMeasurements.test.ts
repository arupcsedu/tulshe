import {expect,it} from 'vitest';
import {completedVideoChildren,validateVideoObservation,videoObservationIdentity} from '../src/modelLab/productionMeasurements';
import {labExperiment} from './modelLabFixture';

function fixture(){
 const pair={pair_digest:'a'.repeat(64),settings_digest:'b'.repeat(64),prompt_digest:'c'.repeat(64),reference_digest:null,
  adapter_sha256:'d'.repeat(64),parameters:{duration_seconds:5,width:854,height:480},runtime:{runtime_image_digest:'sha256:'+'e'.repeat(64)}};
 const child={id:'job_baseline',state:'completed',charge_state:'settled',charged_credits:225,released_credits:0,asset_id:'asset_baseline',output_sha256:'f'.repeat(64)};
 const experiment=labExperiment({operation:'production_evaluation',config:{production:pair},production_jobs:{jobs:{baseline:child},engineering_completed:false,quality_qualified:false,release_qualified:false}});
 const manifest={canonical_job_id:child.id,job_id:child.id,workspace_id:'workspace_alpha',variant:'baseline',asset_id:child.asset_id,
  pair_digest:pair.pair_digest,settings_digest:pair.settings_digest,prompt_digest:pair.prompt_digest,reference_digest:null,adapter_sha256:null,
  runtime_image_digest:pair.runtime.runtime_image_digest,sha256:child.output_sha256,native_execution_verified:true,native_process_drained:true,
  prior_profile_restored:true,synthetic:false,decode_sandbox:{full_decode:true},completion_seconds:143.25,duration_ms:5000,frame_count:120,
  frame_rate:24,width:854,height:480,codec:'h264+aac'};
 const job={id:child.id,workspace_id:'workspace_alpha',state:'completed',mode:'video',route:'native-story-video',result:{assets:[manifest]}};
 return {experiment,job,manifest};
}
it('projects only finite, bound observations without keeping raw or private context',()=>{
 const {experiment,job}=fixture();Object.assign(job.result.assets[0],{context:{private_parent_lease:'never-rendered'}});
 expect(validateVideoObservation(experiment,'baseline','workspace_alpha',job)).toEqual({variant:'baseline',jobID:'job_baseline',wallSeconds:143.25,durationMS:5000,frames:120,width:854,height:480,codec:'h264+aac',sha256:'f'.repeat(64)});
});
it.each([{canonical_job_id:'other'},{variant:'candidate'},{sha256:'0'.repeat(64)},{pair_digest:'0'.repeat(64)},
 {settings_digest:'0'.repeat(64)},{workspace_id:'workspace_beta'},{adapter_sha256:'d'.repeat(64)},
 {native_process_drained:false},{decode_sandbox:{full_decode:false}},{duration_ms:4000},{width:1920},{codec:'unknown'}])('hides changed native proof %j',change=>{
 const {experiment,job,manifest}=fixture();Object.assign(manifest,change);expect(()=>validateVideoObservation(experiment,'baseline','workspace_alpha',job)).toThrow();
});
it.each([0,-1,NaN,Infinity,'143.25',true])('refuses nonpositive or nonnumeric pipeline wall values %j',wall=>{
 const {experiment,job,manifest}=fixture();Object.assign(manifest,{completion_seconds:wall});expect(()=>validateVideoObservation(experiment,'baseline','workspace_alpha',job)).toThrow();
});
it('reads only completed children and changes identity when the accepted job changes',()=>{
 const {experiment,job}=fixture();const original=videoObservationIdentity(experiment);expect(completedVideoChildren(experiment)).toHaveLength(1);
 experiment.production_jobs!.jobs.baseline!.state='processing';expect(completedVideoChildren(experiment)).toEqual([]);
 expect(()=>validateVideoObservation(experiment,'baseline','workspace_alpha',job)).toThrow();expect(videoObservationIdentity(experiment)).not.toBe(original);
 experiment.production_jobs!.jobs.baseline!.state='completed';experiment.production_jobs!.jobs.baseline!.output_sha256='0'.repeat(64);expect(videoObservationIdentity(experiment)).not.toBe(original);
});
it('withdrawn or inaccessible public results never expose retained measurements',()=>{
 const {experiment,job}=fixture();for(const change of [{result:null},{workspace_id:'workspace_beta'},{id:'unrelated'},{state:'failed'}]){
  expect(()=>validateVideoObservation(experiment,'baseline','workspace_alpha',{...job,...change})).toThrow();
 }
});
it('shows GPU0 only when the accepted runtime and actual result bind its exact UUID',()=>{
 const {experiment,job,manifest}=fixture(),pair=experiment.config.production as Record<string,unknown>;
 const runtime=pair.runtime as Record<string,unknown>,uuid='GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f';
 Object.assign(manifest,{physical_device:0,physical_uuid:uuid});
 expect(()=>validateVideoObservation(experiment,'baseline','workspace_alpha',job)).toThrow();
 Object.assign(runtime,{physical_device:0,gpu_uuid:uuid});
 expect(validateVideoObservation(experiment,'baseline','workspace_alpha',job).physicalDevice).toBe(0);
 for(const change of [{physical_device:4},{physical_uuid:'GPU-65be4c86-ba09-d1e9-808c-982249492645'}]){
  Object.assign(manifest,change);expect(()=>validateVideoObservation(experiment,'baseline','workspace_alpha',job)).toThrow();Object.assign(manifest,{physical_device:0,physical_uuid:uuid});
 }
});
