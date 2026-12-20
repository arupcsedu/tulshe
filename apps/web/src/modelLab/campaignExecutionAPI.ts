import {APIError,request} from '../api';
import {validateCampaignExecution} from './campaignExecution';
import type {CampaignExecution,CampaignRun,CampaignSubmission} from './campaignExecution';
const base=(id:string)=>`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(id)}`;
export const campaignExecutionAPI={
 get:(id:string)=>request<CampaignExecution>(`${base(id)}/execution`).then(v=>validateCampaignExecution(v,id)),
 run:(id:string,body:CampaignSubmission)=>request<CampaignRun>(`${base(id)}/runs`,{method:'POST',headers:{'Idempotency-Key':body.request_id},body:JSON.stringify(body)}),
 byRequest:(id:string,requestID:string)=>request<CampaignRun>(`${base(id)}/runs/by-request/${encodeURIComponent(requestID)}`),
 detail:(id:string,runID:string)=>request<CampaignRun>(`${base(id)}/runs/${encodeURIComponent(runID)}`),
 cancel:(id:string,runID:string)=>request<CampaignRun>(`${base(id)}/runs/${encodeURIComponent(runID)}/cancel`,{method:'POST',body:'{}'}),
};
export function definiteCampaignExecutionRejection(error:unknown){
 return error instanceof APIError&&([400,404,422].includes(error.status)||error.status===409&&['model_lab_source_reviews_required','model_lab_matrix_required','model_lab_powered_cohort_required','model_lab_campaign_budget','model_lab_comparison_unavailable','campaign_superseded','campaign_head_changed','model_lab_native_activation_required','model_lab_scientific_dependencies_required'].includes(error.code));
}
