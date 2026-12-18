import {APIError,apiURL,request,requestContext,requestEpoch,scopedTransfer} from '../api';
import {readArtifact} from '../artifacts';
import {reviewPacketPath,validateCurriculum} from './curriculum';
import type {Curriculum,CurriculumCampaign,CurriculumPending,CurriculumReviewPacket} from './curriculum';

export function definiteCampaignRejection(error:unknown):boolean{
 return error instanceof APIError&&([400,404,422].includes(error.status)
  ||error.status===403&&['step_up_required','operator_required','permission_denied','invalid_origin','csrf_failed'].includes(error.code)
  ||error.status===409&&['model_lab_dataset_locked','model_lab_campaign_exists','campaign_head_changed','campaign_superseded','campaign_revision_busy'].includes(error.code));
}

export const curriculumAPI={
 get:()=>request<Curriculum>('/v1/model-lab/curriculum').then(validateCurriculum),
 byRequest:(id:string)=>request<CurriculumCampaign>(`/v1/model-lab/curriculum/campaigns/by-request/${encodeURIComponent(id)}`),
 create:(pending:CurriculumPending)=>request<CurriculumCampaign>('/v1/model-lab/curriculum/campaigns',{method:'POST',headers:{'Idempotency-Key':pending.requestID},body:JSON.stringify({request_id:pending.requestID,dataset_id:pending.datasetID})}),
 revise:(id:string,epoch:number,reason:string,pending:CurriculumPending)=>request<CurriculumCampaign>(`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(id)}/revisions`,{method:'POST',headers:{'Idempotency-Key':pending.requestID},body:JSON.stringify({request_id:pending.requestID,expected_head_epoch:epoch,reason})}),
};
export async function downloadReviewPacket(campaignID:string,packet:CurriculumReviewPacket,scope:{userID:string;workspaceID:string},signal:AbortSignal):Promise<Blob>{
 const path=reviewPacketPath(campaignID,packet),epoch=requestEpoch(),transfer=scopedTransfer(signal);
 const check=()=>{transfer.controller.signal.throwIfAborted();const next=requestContext();if(epoch!==requestEpoch()||next.userID!==scope.userID||next.workspaceID!==scope.workspaceID)throw new APIError(409,'scope_changed','The account or workspace changed during review download.');};
 const deadline=setTimeout(()=>transfer.controller.abort(new Error('The review packet download timed out.')),150000);
 try{
  check();if(!path)throw new Error('This review packet has no valid bounded download identity.');if(!crypto.subtle)throw new Error('Use HTTPS or localhost to verify the review packet.');
  const response=await fetch(apiURL(path),{credentials:'include',cache:'no-store',headers:{'X-Workspace-ID':scope.workspaceID},signal:transfer.controller.signal});check();
  const blob=await readArtifact(response,packet,transfer.controller.signal);check();return blob;
 }finally{clearTimeout(deadline);transfer.close();}
}
