import type {PrivateVideoPreviewSchema} from '../src/modelLab/privateVideoPreview';
import {labExperiment} from './modelLabFixture';
import {createHash} from 'node:crypto';

export const privatePreviewSchema=(available=true):PrivateVideoPreviewSchema=>({schema_version:'ltx-private-video-preview-ui-v1',authorization:{can_create:available,reason:available?null:'No private custom comparison profile is available.'},profiles:available?[{
 id:'private_preview_synthetic',label:'Tulshe rank 8 · private experimental',campaign_id:'campaign_current',head_epoch:1,adapter_sha256:'b'.repeat(64),source_adapter_campaign_id:'campaign_original',profile_digest:'a'.repeat(64),
 parameters:{resolution:'480p',aspect_ratio:'16:9',seed:42,num_inference_steps:30},limits:{min_duration_seconds:20,max_duration_seconds:30,max_prompt_characters:2000,max_execution_seconds:18000,max_storage_bytes:536870912},pricing:{credits_per_video:225,agent_credits:180},quality_qualified:false,
 }]:[],limitations:['Synthetic browser fixture. No GPU work or independent quality qualification.']});

export function privatePreviewExperiment(requestID='private_request_synthetic',duration=20,prompt='A blue glass bird circles an original stone tower, viewed by a slow orbiting camera.'){
 const profile=privatePreviewSchema().profiles[0],scope={schema_version:'ltx-private-video-preview-scope-v1',profile_id:profile.id,profile_sha256:profile.profile_digest,request_id:requestID,prompt_digest:'c'.repeat(64),duration_seconds:duration,source_pair_digest:'d'.repeat(64)};
 const marker={schema_version:'ltx-private-video-preview-parent-v1',profile_id:profile.id,profile_sha256:profile.profile_digest,source_pair_identity_sha256:'e'.repeat(64),request_id:requestID};
 return labExperiment({request_id:requestID,status:'queued',operation:'production_evaluation',candidate_version_id:null,config:{private_video_preview:marker,production:{preview_scope:scope,prompt,prompt_digest:scope.prompt_digest,pair_digest:'f'.repeat(64),settings_digest:'1'.repeat(64),adapter_sha256:profile.adapter_sha256,reference_digest:null,parameters:{...profile.parameters,duration_seconds:duration,width:854,height:480},runtime:{physical_device:0,gpu_uuid:'GPU-1de0ed93-2068-9ecc-ab8f-a040f14e6a9f',runtime_image_digest:'sha256:'+'2'.repeat(64)}}}});
}

/** Synthetic accepted metadata for browser display tests; no model executes. */
export function privatePreviewWorkflowFixture(){
 const entries=[['data_developer','Data developer','developer'],['training_developer','Adapter compatibility developer','developer'],['evaluation_developer','Evaluation developer','developer'],['data_verifier','Data verifier','verifier'],['training_verifier','Adapter and execution verifier','verifier'],['evaluation_verifier','Evaluation verifier','verifier'],['master','Master coordinator','master']];
 const manifest=entries.map(([id,label,kind],index)=>({id,label,kind,responsibility:`Synthetic accepted ${label.toLowerCase()} responsibility for existing-adapter inference only.`,skill_file:`agents/model_lab_private_preview_v1/${id}/SKILL.md`,skill_sha256:String(index+1).repeat(64)}));
 const canonical=manifest.map(role=>Object.fromEntries(Object.keys(role).sort().map(key=>[key,role[key as keyof typeof role]]))),digest=createHash('sha256').update(JSON.stringify(canonical),'utf8').digest('hex');
 const experiment=privatePreviewExperiment('accepted_original_preview',30),pair=experiment.config.production as Record<string,unknown>;
 experiment.config.agents={scope:'private-preview-v1',manifest,digest};Object.assign(pair,{agent_scope:'private-preview-v1',agent_manifest_digest:digest});experiment.config_sha256='3'.repeat(64);experiment.status='running';
 experiment.agents=manifest.map(role=>({...role,role:role.id,status:role.kind==='verifier'?'pending':'completed',summary:`Original ${role.id} state retained.`,feedback:[]}));
 experiment.production_jobs={jobs:{baseline:{id:'job_original_preview_baseline',state:'processing',charge_state:'reserved',charged_credits:0,released_credits:0}},engineering_completed:false,quality_qualified:false,release_qualified:false};
 return {experiment,manifest,digest};
}
