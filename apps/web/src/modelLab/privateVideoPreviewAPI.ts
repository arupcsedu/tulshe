import {APIError,request} from '../api';
import type {LabExperiment,LabPending} from './types';
import {definiteProductionRejection} from './productionEvaluationAPI';
import {validatePrivatePreviewSchema,type PrivateVideoPreviewProfile,type PrivateVideoPreviewSchema} from './privateVideoPreview';

export function definitePrivatePreviewRejection(error:unknown){
 return definiteProductionRejection(error)||error instanceof APIError&&(
  error.status===404&&['model_lab_private_preview_profile_unavailable','model_lab_private_preview_unavailable'].includes(error.code)
  ||error.status===403&&error.code==='model_lab_private_preview_session_short'
  ||error.status===409&&error.code==='model_lab_private_preview_profile_changed'
  ||error.status===402&&error.code==='model_lab_private_preview_budget'
  ||error.status===503&&error.code==='model_lab_private_preview_unavailable');
}
export const privateVideoPreviewAPI={
 schema:()=>request<PrivateVideoPreviewSchema>('/v1/model-lab/private-video-preview/schema').then(validatePrivatePreviewSchema),
 create:(profile:PrivateVideoPreviewProfile,pending:LabPending,prompt:string,duration:number)=>request<LabExperiment>('/v1/model-lab/private-video-previews',{
  method:'POST',headers:{'Idempotency-Key':pending.requestID},body:JSON.stringify({request_id:pending.requestID,profile_id:profile.id,expected_head_epoch:profile.head_epoch,expected_profile_sha256:profile.profile_digest,prompt,duration_seconds:duration}),
 }),
};
