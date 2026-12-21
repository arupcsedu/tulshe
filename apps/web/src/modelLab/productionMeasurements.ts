import type {LabExperiment} from './types';
import {privatePreviewScope} from './privateVideoPreview';

export type VideoVariant='baseline'|'candidate';
export interface VideoObservation {variant:VideoVariant;jobID:string;wallSeconds:number;durationMS:number;frames:number;width:number;height:number;codec:string;sha256:string;physicalDevice?:number}
const SHA=/^[a-f0-9]{64}$/,ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/;
const record=(value:unknown):Record<string,unknown>|null=>value!==null&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:null;
const positive=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value)&&value>0;
const integer=(value:unknown):value is number=>positive(value)&&Number.isSafeInteger(value);

export function completedVideoChildren(experiment:LabExperiment){
 if(experiment.operation!=='production_evaluation')return [];
 return (['baseline','candidate']as const).flatMap(variant=>{
  const job=experiment.production_jobs?.jobs?.[variant];
  return job?.state==='completed'&&ID.test(job.id)&&typeof job.output_sha256==='string'&&SHA.test(job.output_sha256)?[{variant,job}]:[];
 });
}

export function videoObservationIdentity(experiment:LabExperiment){
 const pair=record(experiment.config.production);
 return JSON.stringify([experiment.id,experiment.config_sha256,pair?.pair_digest,pair?.settings_digest,
  completedVideoChildren(experiment).map(({variant,job})=>[variant,job.id,job.output_sha256])]);
}

export function validateVideoObservation(experiment:LabExperiment,variant:VideoVariant,workspaceID:string,value:unknown):VideoObservation{
 const child=experiment.production_jobs?.jobs?.[variant],pair=record(experiment.config.production),job=record(value);
 const result=record(job?.result),assets=result?.assets,manifest=Array.isArray(assets)&&assets.length===1?record(assets[0]):null;
 const parameters=record(pair?.parameters),runtime=record(pair?.runtime);
 const preview=Object.hasOwn(experiment.config,'private_video_preview')?privatePreviewScope(experiment):null;
 const durationValid=Object.hasOwn(experiment.config,'private_video_preview')?!!preview:!pair?.preview_scope&&parameters?.duration_seconds===5;
 const reject=()=>{throw new Error('The completed video measurements cannot be bound to this accepted pair.');};
 if(experiment.operation!=='production_evaluation'||!child||child.state!=='completed'||!ID.test(child.id)||!SHA.test(child.output_sha256??'')
  ||!pair||!SHA.test(String(pair.pair_digest))||!SHA.test(String(pair.settings_digest))||!job||job.id!==child.id||job.workspace_id!==workspaceID
  ||job.state!=='completed'||job.mode!=='video'||job.route!=='native-story-video'||!manifest||manifest.canonical_job_id!==child.id||manifest.job_id!==child.id
  ||manifest.workspace_id!==workspaceID||manifest.variant!==variant||manifest.pair_digest!==pair.pair_digest||manifest.settings_digest!==pair.settings_digest
  ||manifest.sha256!==child.output_sha256||child.asset_id!==undefined&&manifest.asset_id!==child.asset_id
  ||manifest.native_execution_verified!==true||manifest.native_process_drained!==true||manifest.prior_profile_restored!==true||manifest.synthetic!==false
  ||record(manifest.decode_sandbox)?.full_decode!==true||!parameters||typeof parameters.duration_seconds!=='number'||!durationValid
  ||!positive(manifest.completion_seconds)||!integer(manifest.duration_ms)||manifest.duration_ms!==parameters.duration_seconds*1000
  ||!integer(manifest.frame_count)||!positive(manifest.frame_rate)||manifest.frame_count!==parameters.duration_seconds*manifest.frame_rate
  ||!integer(manifest.width)||!integer(manifest.height)||manifest.codec!=='h264+aac'
  ||typeof parameters.width==='number'&&parameters.width!==manifest.width||typeof parameters.height==='number'&&parameters.height!==manifest.height
  ||typeof pair.prompt_digest==='string'&&manifest.prompt_digest!==pair.prompt_digest
  ||'reference_digest'in pair&&manifest.reference_digest!==pair.reference_digest
  ||variant==='candidate'&&manifest.adapter_sha256!==pair.adapter_sha256||variant==='baseline'&&manifest.adapter_sha256!==null
  ||typeof runtime?.runtime_image_digest==='string'&&manifest.runtime_image_digest!==runtime.runtime_image_digest)return reject();
 const actualPreview=record(manifest.preview_scope);
 if(preview&&(!runtime||runtime.physical_device!==0||manifest.frame_rate!==24||!actualPreview||Object.keys(actualPreview).length!==Object.keys(preview).length||Object.entries(preview).some(([key,value])=>actualPreview[key]!==value)))return reject();
 if(runtime&&'physical_device'in runtime&&(![0,4].includes(runtime.physical_device as number)
  ||typeof runtime.gpu_uuid!=='string'||!/^GPU-[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(runtime.gpu_uuid)
  ||manifest.physical_device!==runtime.physical_device||manifest.physical_uuid!==runtime.gpu_uuid))return reject();
 if(manifest.physical_device===0&&runtime?.physical_device!==0)return reject();
 // Whitelist observations only; raw manifests and private native context are
 // neither retained in component state nor rendered in the dashboard.
 return {variant,jobID:child.id,wallSeconds:manifest.completion_seconds as number,durationMS:manifest.duration_ms as number,
  frames:manifest.frame_count as number,width:manifest.width as number,height:manifest.height as number,codec:manifest.codec as string,sha256:child.output_sha256!,
  ...([0,4].includes(manifest.physical_device as number)?{physicalDevice:manifest.physical_device as number}:{})};
}
