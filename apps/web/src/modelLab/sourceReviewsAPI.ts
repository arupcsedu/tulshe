import {APIError,request} from '../api';
import type {SourceReviewDraft,SourceReviewSummary} from './sourceReviews';

export function definiteSourceReviewRejection(error:unknown):boolean{
 return error instanceof APIError&&([400,404,422].includes(error.status)
  ||error.status===403&&['step_up_required','permission_denied','invalid_origin','csrf_failed','independent_source_reviewer_required'].includes(error.code)
  ||error.status===409&&['model_lab_source_packet_changed','model_lab_source_review_exists'].includes(error.code));
}

export const sourceReviewsAPI={
 get:(id:string)=>request<SourceReviewSummary>(`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(id)}/source-reviews`),
 create:(id:string,packetDigest:string,draft:SourceReviewDraft,key:string)=>request<SourceReviewSummary>(`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(id)}/source-reviews`,{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify({request_id:key,packet_digest:packetDigest,...draft})}),
};
