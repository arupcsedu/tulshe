import type {LabExperiment,LabPending} from './types';
import {restoreProductionPending} from './productionEvaluation';

export type PrivateVideoPreviewProfile={
 id:string;label:string;campaign_id:string;head_epoch:number;adapter_sha256:string;source_adapter_campaign_id:string;profile_digest:string;
 parameters:{resolution:'480p';aspect_ratio:'16:9';seed:42;num_inference_steps:30};
 limits:{min_duration_seconds:20;max_duration_seconds:30;max_prompt_characters:2000;max_execution_seconds:number;max_storage_bytes:536870912};
 pricing:{credits_per_video:225;agent_credits:180};quality_qualified:false;
};
export type PrivateVideoPreviewSchema={schema_version:'ltx-private-video-preview-ui-v1';authorization:{can_create:boolean;reason:string|null};profiles:PrivateVideoPreviewProfile[];limitations:string[];timeline_preview_supported?:boolean};
export type TimelineBeat={id:string;start_frame:number;end_frame:number;text:string;hold:boolean};
export type PrivatePreviewTimeline={duration_seconds:number;frame_rate:24;global_description:string;beats:TimelineBeat[]};
export type PrivatePreviewTiming={timeline:PrivatePreviewTimeline|null;sha256:string|null};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$/,SHA=/^[a-f0-9]{64}$/;
const record=(value:unknown):Record<string,unknown>|null=>value!==null&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:null;
const exactKeys=(value:Record<string,unknown>,keys:string[])=>Object.keys(value).sort().join(',')===[...keys].sort().join(',');

export const privatePreviewPendingKey=(userID:string,workspaceID:string)=>`tulshe:submission:${userID}:${workspaceID}:model-lab-private-video-preview`;
export const restorePrivatePreviewPending=(raw:string|null,userID:string,workspaceID:string):LabPending|null=>restoreProductionPending(raw,userID,workspaceID);

export function validatePrivatePreviewSchema(value:PrivateVideoPreviewSchema):PrivateVideoPreviewSchema{
 if(value?.schema_version!=='ltx-private-video-preview-ui-v1'||typeof value.authorization?.can_create!=='boolean'
  ||value.authorization.reason!==null&&typeof value.authorization.reason!=='string'||!Array.isArray(value.profiles)||value.profiles.length>16
  ||value.timeline_preview_supported!==undefined&&typeof value.timeline_preview_supported!=='boolean'
  ||!Array.isArray(value.limitations)||value.limitations.some(item=>typeof item!=='string'))throw new Error('The custom video comparison response is unsupported. Refresh after updating the client.');
 const ids=new Set<string>();for(const profile of value.profiles){
  if(!profile||typeof profile.id!=='string'||!ID.test(profile.id)||ids.has(profile.id)||typeof profile.label!=='string'||!profile.label||profile.label.length>160
   ||typeof profile.campaign_id!=='string'||!ID.test(profile.campaign_id)||!Number.isSafeInteger(profile.head_epoch)||profile.head_epoch<1
   ||!SHA.test(profile.adapter_sha256)||!SHA.test(profile.profile_digest)||typeof profile.source_adapter_campaign_id!=='string'||!ID.test(profile.source_adapter_campaign_id)
   ||profile.quality_qualified!==false||profile.parameters?.resolution!=='480p'||profile.parameters.aspect_ratio!=='16:9'||profile.parameters.seed!==42||profile.parameters.num_inference_steps!==30
   ||profile.limits?.min_duration_seconds!==20||profile.limits.max_duration_seconds!==30||profile.limits.max_prompt_characters!==2000
   ||!Number.isSafeInteger(profile.limits.max_execution_seconds)||profile.limits.max_execution_seconds<1||profile.limits.max_execution_seconds>18000||profile.limits.max_storage_bytes!==536870912
   ||profile.pricing?.credits_per_video!==225||profile.pricing.agent_credits!==180)throw new Error('The custom comparison profile or execution limits cannot be verified.');
  ids.add(profile.id);
 }
 return value;
}

export function readPrivatePreviewTimeline(value:unknown,duration:number):PrivatePreviewTimeline|null{
 const plan=record(value);
 if(!plan||plan.schema_version!=='ltx-timeline-v1'||plan.frame_rate!==24||plan.duration_seconds!==duration
  ||!Array.isArray(plan.beats)||plan.beats.length<1||plan.beats.length>64||typeof plan.global_description!=='string')return null;
 let end=0;
 const beats:TimelineBeat[]=[];
 for(const input of plan.beats){
  const beat=record(input);
  if(!beat||typeof beat.id!=='string'||!/^beat-\d{3}$/.test(beat.id)||beats.some(existing=>existing.id===beat.id)
   ||beat.start_frame!==end||typeof beat.end_frame!=='number'||!Number.isInteger(beat.end_frame)||beat.end_frame<=end
   ||beat.end_frame>duration*24||typeof beat.text!=='string'||!beat.text.trim()||typeof beat.hold!=='boolean')return null;
  beats.push({id:beat.id,start_frame:end,end_frame:beat.end_frame,text:beat.text,hold:beat.hold});
  end=beat.end_frame;
 }
 return end===duration*24?{duration_seconds:duration,frame_rate:24,global_description:plan.global_description,beats}:null;
}

export function readPrivatePreviewTiming(value:unknown,duration:number):PrivatePreviewTiming{
 const response=record(value);
 if(response?.schema_version==='ltx-timeline-preview-v1'&&response.quality_qualified===false){
  if(response.timed===false&&response.timeline===null&&response.timeline_sha256===null)return {timeline:null,sha256:null};
  const timeline=readPrivatePreviewTimeline(response.timeline,duration);
  if(response.timed===true&&timeline&&typeof response.timeline_sha256==='string'&&SHA.test(response.timeline_sha256)){
   return {timeline,sha256:response.timeline_sha256};
  }
 }
 throw new Error('The timeline could not be verified. Check the scene prompt and try again.');
}

export function privatePreviewDraftError(profile:PrivateVideoPreviewProfile|undefined,prompt:string,duration:number,durationValid=true):string|null{
 if(!profile)return 'Choose a private comparison profile.';
 if(!prompt.trim())return 'Describe the scene for both models.';
 try{encodeURIComponent(prompt);}catch{return 'Use valid text in your scene prompt.';}
 if(prompt.includes('\0')||prompt.length>profile.limits.max_prompt_characters)return `Use a prompt within ${profile.limits.max_prompt_characters} characters, without null characters.`;
 if(!durationValid||!Number.isSafeInteger(duration)||duration<profile.limits.min_duration_seconds||duration>profile.limits.max_duration_seconds)return 'Choose a whole duration from 20 to 30 seconds.';
 const opening=prompt.trim().split(/\r?\n/,1)[0];
 const seconds=/\b(\d{1,3}(?:\.\d+)?)(?:[-‑]|\s+)seconds?\s+(?:(?:continuous|cinematic|documentary|tracking|uninterrupted|single|epic)\s+){0,6}(?:video|clip|film|animation|shot|take)\b/i.exec(opening);
 if(seconds&&Number(seconds[1])!==duration)return `Your prompt requests ${seconds[1]} seconds. Set the comparison duration to match or edit the prompt.`;
 return null;
}

export function privatePreviewCredits(profile:PrivateVideoPreviewProfile,duration:number):number|null{
 if(!Number.isSafeInteger(duration)||duration<profile.limits.min_duration_seconds||duration>profile.limits.max_duration_seconds)return null;
 return 2*profile.pricing.credits_per_video+profile.pricing.agent_credits;
}

/** A private preview may never borrow a scientific or five-second control. */
export function privatePreviewScope(experiment:LabExperiment):Record<string,unknown>|null{
 const marker=record(experiment.config.private_video_preview),pair=record(experiment.config.production),scope=record(pair?.preview_scope),parameters=record(pair?.parameters);
 const timed=scope?.schema_version==='ltx-private-video-preview-scope-v2';
 if(!marker||!pair||!scope||!parameters||experiment.operation!=='production_evaluation'
  ||['campaign_pair','campaign_safety','engineering_comparison','engineering_critical','engineering_qualification'].some(key=>Object.hasOwn(experiment.config,key))
  ||!exactKeys(marker,['schema_version','profile_id','profile_sha256','source_pair_identity_sha256','request_id'])
  ||!exactKeys(scope,['schema_version','profile_id','profile_sha256','request_id','prompt_digest','duration_seconds','source_pair_digest',...(timed?['timeline_sha256']:[])])
  ||marker.schema_version!=='ltx-private-video-preview-parent-v1'||!timed&&scope.schema_version!=='ltx-private-video-preview-scope-v1'
  ||typeof marker.profile_id!=='string'||!ID.test(marker.profile_id)||scope.profile_id!==marker.profile_id
  ||typeof marker.profile_sha256!=='string'||!SHA.test(marker.profile_sha256)||scope.profile_sha256!==marker.profile_sha256
  ||typeof marker.source_pair_identity_sha256!=='string'||!SHA.test(marker.source_pair_identity_sha256)
  ||marker.request_id!==experiment.request_id||scope.request_id!==experiment.request_id
  ||typeof scope.prompt_digest!=='string'||!SHA.test(scope.prompt_digest)||scope.prompt_digest!==pair.prompt_digest
  ||typeof scope.source_pair_digest!=='string'||!SHA.test(scope.source_pair_digest)
  ||!Number.isSafeInteger(scope.duration_seconds)||Number(scope.duration_seconds)<20||Number(scope.duration_seconds)>30
  ||parameters.duration_seconds!==scope.duration_seconds||parameters.resolution!=='480p'||parameters.aspect_ratio!=='16:9'||parameters.seed!==42||parameters.num_inference_steps!==30
  ||timed&&(typeof scope.timeline_sha256!=='string'||!SHA.test(scope.timeline_sha256)||!readPrivatePreviewTimeline(record(pair.settings)?.timeline,Number(scope.duration_seconds))))return null;
 return scope;
}

export function matchesPrivatePreviewAdmission(experiment:LabExperiment,profile:PrivateVideoPreviewProfile,pending:LabPending,prompt:string,duration:number,timelineSha256?:string|null):boolean{
 const scope=privatePreviewScope(experiment),pair=record(experiment.config.production);
 return !!scope&&experiment.request_id===pending.requestID&&scope.profile_id===profile.id&&scope.profile_sha256===profile.profile_digest
  &&scope.duration_seconds===duration&&pair?.prompt===prompt
  &&(timelineSha256===undefined||(scope.timeline_sha256??null)===timelineSha256);
}
