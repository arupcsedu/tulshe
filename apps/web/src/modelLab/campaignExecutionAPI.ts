import {APIError,request} from '../api';
import {validateCampaignExecution,validateCampaignRun,validateCampaignSafety,validateEngineeringProgress} from './campaignExecution';
import type {CampaignExecution,CampaignRun,CampaignSubmission,CampaignFinalSubmission,CampaignSafetyProgress,EngineeringProgress} from './campaignExecution';
const base=(id:string)=>`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(id)}`;
export const campaignExecutionAPI={
 get:(id:string)=>request<CampaignExecution>(`${base(id)}/execution`).then(v=>validateCampaignExecution(v,id)),
 engineering:(id:string)=>request<EngineeringProgress&{campaign_id:string;head_epoch:number}>(`${base(id)}/engineering`).then(v=>{if(v.campaign_id!==id||!Number.isSafeInteger(v.head_epoch)||v.head_epoch<1)throw new Error('The engineering records belong to another campaign.');return validateEngineeringProgress(v);}),
 run:(id:string,body:CampaignSubmission)=>request<CampaignRun>(`${base(id)}/runs`,{method:'POST',headers:{'Idempotency-Key':body.request_id},body:JSON.stringify(body)}).then(v=>validateCampaignRun(v,id,{requestID:body.request_id})),
 byRequest:(id:string,requestID:string,operation?:CampaignRun['operation'])=>request<CampaignRun>(`${base(id)}/runs/by-request/${encodeURIComponent(requestID)}`).then(v=>validateCampaignRun(v,id,{requestID,operation})),
 detail:(id:string,runID:string)=>request<CampaignRun>(`${base(id)}/runs/${encodeURIComponent(runID)}`).then(v=>validateCampaignRun(v,id,{runID})),
 cancel:(id:string,runID:string)=>request<CampaignRun>(`${base(id)}/runs/${encodeURIComponent(runID)}/cancel`,{method:'POST',body:'{}'}).then(v=>validateCampaignRun(v,id,{runID})),
 resume:(id:string,runID:string,configSHA:string)=>request<CampaignRun>(`${base(id)}/runs/${encodeURIComponent(runID)}/resume`,{method:'POST',body:JSON.stringify({expected_config_sha256:configSHA})}).then(v=>validateCampaignRun(v,id,{runID,configSHA})),
 final:(id:string,body:CampaignFinalSubmission)=>request<CampaignRun>(`${base(id)}/final-runs`,{method:'POST',headers:{'Idempotency-Key':body.request_id},body:JSON.stringify(body)}).then(v=>validateCampaignRun(v,id,{requestID:body.request_id,operation:'final_heldout'})),
 safety:(id:string,runID:string)=>request<CampaignSafetyProgress>(`${base(id)}/runs/${encodeURIComponent(runID)}/safety`).then(v=>validateCampaignSafety(v,runID)),
};
export function definiteCampaignExecutionRejection(error:unknown){
 return error instanceof APIError&&([400,404,422].includes(error.status)||error.status===403&&['step_up_required','permission_denied','invalid_origin','csrf_failed'].includes(error.code)||error.status===409&&['model_lab_source_reviews_required','model_lab_matrix_required','model_lab_powered_cohort_required','model_lab_campaign_budget','model_lab_comparison_unavailable','campaign_superseded','campaign_head_changed','model_lab_native_activation_required','model_lab_scientific_dependencies_required','model_lab_final_unverified','model_lab_final_prerequisites_required','model_lab_campaign_resume_changed','model_lab_campaign_status_only','model_lab_campaign_evaluation_pending','model_lab_campaign_scope_changed'].includes(error.code));
}
