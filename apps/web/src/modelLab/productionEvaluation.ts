import type {LabPending} from './types';
export type ProductionPair={id:string;label:string;campaign_id:string;head_epoch:number;pair_digest:string;adapter_sha256:string;source_adapter_campaign_id:string;parameters:{duration_seconds:number;resolution:string;aspect_ratio:string;seed:number;num_inference_steps?:number};budgets:{max_credits:number;max_execution_seconds:number;max_storage_bytes:number};quality_qualified:false};
export type ProductionSchema={schema_version:'ltx-production-evaluation-ui-v1';authorization:{can_create:boolean;reason:string|null};approved_pairs:ProductionPair[];limitations:string[]};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/;
export const productionPendingKey=(userID:string,workspaceID:string)=>`tulshe:submission:${userID}:${workspaceID}:model-lab-production`;
export function restoreProductionPending(raw:string|null,userID:string,workspaceID:string):LabPending|null{
 try{const value=JSON.parse(raw??'null')as LabPending|null;return value&&Object.keys(value).sort().join(',')==='requestID,userID,workspaceID'&&typeof value.requestID==='string'&&ID.test(value.requestID)&&value.userID===userID&&value.workspaceID===workspaceID?value:null;}catch{return null;}
}
export function validateProductionSchema(value:ProductionSchema):ProductionSchema{
 if(value?.schema_version!=='ltx-production-evaluation-ui-v1'||typeof value.authorization?.can_create!=='boolean'||!Array.isArray(value.approved_pairs)||value.approved_pairs.length>20||!Array.isArray(value.limitations))throw new Error('The private evaluation response is unsupported. Refresh after updating the client.');
 const ids=new Set<string>();for(const pair of value.approved_pairs){
  if(!pair||typeof pair.id!=='string'||!ID.test(pair.id)||ids.has(pair.id)||typeof pair.label!=='string'||!pair.label||typeof pair.campaign_id!=='string'||!ID.test(pair.campaign_id)||!Number.isSafeInteger(pair.head_epoch)||pair.head_epoch<1||!/^[a-f0-9]{64}$/.test(pair.pair_digest)||!/^[a-f0-9]{64}$/.test(pair.adapter_sha256)||typeof pair.source_adapter_campaign_id!=='string'||!ID.test(pair.source_adapter_campaign_id)||pair.quality_qualified!==false||pair.parameters?.duration_seconds!==5||pair.parameters.resolution!=='480p'||pair.parameters.aspect_ratio!=='16:9'||pair.parameters.seed!==42||pair.parameters.num_inference_steps!==undefined&&pair.parameters.num_inference_steps!==30||!pair.budgets||(['max_credits','max_execution_seconds','max_storage_bytes']as const).some(key=>!Number.isSafeInteger(pair.budgets[key])||pair.budgets[key]<=0))throw new Error('The approved private pair or execution limits cannot be verified.');ids.add(pair.id);
 }
 return value;
}
