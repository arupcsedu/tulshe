export const DATASET_ORDER=['kubric5d-tiny-v1','multiface-subset-v1','dl3dv-selected-v1','finevideo-subset-v1'] as const;
export type CurriculumReviewPacket={filename:string;mime_type:'application/zip';size_bytes:number;sha256:string;packet_digest:string;examples:number;review_windows:number;human_reviews:number;purpose:string;url:string};
export type CurriculumResourceProfile={config_digest:string;image_digest:string;executor_digest:string;engine_digest:string;trial_id?:string;recipe_digest?:string;matrix_digest?:string;physical_device?:number;native_action_id?:string;receipt_sha256?:string;updates:number;new_updates?:number;measurements:{elapsed_seconds:number;peak_vram_bytes:number;source_kind?:'signed_host_engineering_result';pipeline_wall_seconds?:number|null;reserved_gpu_seconds?:number|null;pipeline_scope?:string|null;reserved_gpu_scope?:string|null;input_records?:number}};
export type CurriculumCampaign={id:string;request_id:string;dataset_id?:string;state:string;config_sha256:string;revision?:number;head_epoch?:number|null;is_current?:boolean;supersedes_campaign_id?:string|null;revision_reason?:string|null;dataset_manifest_digest?:string|null;review_packet?:CurriculumReviewPacket|null;resource_profiles?:CurriculumResourceProfile[]};
export type CurriculumCheck={id:string;label:string;status:string;reason?:string|null};
export type CurriculumStage={id:string;order:number;label:string;status:string;locked:boolean;lock_reason:string|null;techniques:CurriculumCheck[];prerequisites:CurriculumCheck[];campaign:CurriculumCampaign|null;history?:CurriculumCampaign[]};
export type Curriculum={schema_version:'ltx-model-lab-curriculum-v1';authorization:{can_setup:boolean;reason:string|null};policy:{devices:number[]};stages:CurriculumStage[]};
export type CurriculumPending={requestID:string;datasetID:string;userID:string;workspaceID:string};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/;
const validID=(value:unknown):value is string=>typeof value==='string'&&ID.test(value);
export function curriculumPendingKey(userID:string,workspaceID:string){return `tulshe:submission:${userID}:${workspaceID}:model-lab-curriculum`;}
export function restoreCurriculumPending(raw:string|null,userID:string,workspaceID:string):CurriculumPending|null{
 try{
  const value:unknown=JSON.parse(raw??'null');if(!value||typeof value!=='object'||Array.isArray(value))return null;
  const row=value as Record<string,unknown>;
  if(Object.keys(row).sort().join(',')!=='datasetID,requestID,userID,workspaceID'||row.userID!==userID||row.workspaceID!==workspaceID||typeof row.requestID!=='string'||!ID.test(row.requestID)||!DATASET_ORDER.includes(row.datasetID as typeof DATASET_ORDER[number]))return null;
  return row as CurriculumPending;
 }catch{return null;}
}
export function validateCurriculum(value:Curriculum):Curriculum{
 if(value?.schema_version!=='ltx-model-lab-curriculum-v1'||!Array.isArray(value.stages)||value.stages.length!==4||typeof value.authorization?.can_setup!=='boolean'||JSON.stringify(value.policy?.devices)!=='[0,4]')throw new Error('The dataset campaign response is unsupported. Refresh after updating the client.');
 for(const [index,stage] of value.stages.entries()){
  if(stage.id!==DATASET_ORDER[index]||typeof stage.locked!=='boolean'||typeof stage.label!=='string'||!Array.isArray(stage.prerequisites)||!Array.isArray(stage.techniques)||stage.techniques.length!==10||stage.techniques.some((technique,i)=>technique.id!==`T${i}`||typeof technique.status!=='string'))throw new Error('The dataset campaign gates are incomplete.');
  if(stage.campaign&&(!validID(stage.campaign.id)||!validID(stage.campaign.request_id)||stage.campaign.dataset_id!==stage.id||!Number.isSafeInteger(stage.campaign.head_epoch)||Number(stage.campaign.head_epoch)<1||!Number.isSafeInteger(stage.campaign.revision)||Number(stage.campaign.revision)<1||stage.campaign.is_current!==true))throw new Error('The current campaign version cannot be verified.');
  if(stage.history!==undefined&&(!Array.isArray(stage.history)||stage.history.length>20||new Set(stage.history.map(row=>row.id)).size!==stage.history.length||stage.history.some(row=>!row||!validID(row.id)||!validID(row.request_id)||row.dataset_id!==stage.id||!Number.isSafeInteger(row.revision)||Number(row.revision)<1||typeof row.is_current!=='boolean'||row.is_current&&row.id!==stage.campaign?.id)))throw new Error('The campaign history cannot be verified.');
 }
 return value;
}
export function reviewPacketPath(campaignID:string,packet:CurriculumReviewPacket):string|null{
 const path=`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(campaignID)}/review-packet`;
 return ID.test(campaignID)&&packet.url===path&&packet.mime_type==='application/zip'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.zip$/.test(packet.filename)&&/^[a-f0-9]{64}$/.test(packet.sha256)&&Number.isSafeInteger(packet.size_bytes)&&packet.size_bytes>0&&packet.size_bytes<=64*1024**2?path:null;
}
