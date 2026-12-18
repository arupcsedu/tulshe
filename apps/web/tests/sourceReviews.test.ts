import {expect,it} from 'vitest';
import {parseSourceReview,restoreSourceReview,sourceReviewError,sourceReviewKey} from '../src/modelLab/sourceReviews';
import {APIError} from '../src/api';
import {definiteSourceReviewRejection} from '../src/modelLab/sourceReviewsAPI';

function review(){return {schema_version:'kubric-camera-caption-review-v1',dataset_manifest_digest:'a'.repeat(64),reviewer_id:null,reviewer_attestation:null,overall_decision:null,items:[{sample_id:'scn00026-cam00',frames:17,reviewer_id:'',source_accessible:'',caption_supported:'',camera_label_supported:'',timing_policy_understood:'',object_motion_confounded:'',factual_corrections:'',notes:'',decision:null}]};}
it('loads a blank packet without inventing assessments, attestation or approval',()=>{
 const draft=parseSourceReview(JSON.stringify(review()),'a'.repeat(64),'alice');expect(draft.overall_decision).toBe('');expect(draft.reviewer_attestation).toBe('');expect(draft.items[0].decision).toBeNull();expect(sourceReviewError(draft)).not.toBeNull();
});
it('rejects another dataset/reviewer, duplicate windows and unsupported uploaded fields',()=>{
 for(const change of [(r:ReturnType<typeof review>)=>{r.dataset_manifest_digest='b'.repeat(64);},(r:ReturnType<typeof review>)=>{r.reviewer_id='bob' as unknown as null;},(r:ReturnType<typeof review>)=>{r.items.push({...r.items[0]});},(r:ReturnType<typeof review>)=>{Object.assign(r.items[0],{path:'/private/input'});}]){const value=review();change(value);expect(()=>parseSourceReview(JSON.stringify(value),'a'.repeat(64),'alice')).toThrow();}
});
it('requires completed human decisions and explanations for unavailable answers',()=>{
 const value=review();Object.assign(value,{reviewer_attestation:'I personally inspected each source and recorded my assessments.',overall_decision:'needs-correction'});Object.assign(value.items[0],{decision:'needs-correction',notes:'Source fixture: several observations remain uncertain.'});const draft=parseSourceReview(JSON.stringify(value),'a'.repeat(64),'alice');expect(sourceReviewError(draft)).toBeNull();draft.items[0].notes='';expect(sourceReviewError(draft)).toContain('unavailable');
});
it('persists only same-account/workspace/campaign/packet status identity after lost acknowledgement',()=>{
 const scope={userID:'alice',workspaceID:'alpha',campaignID:'campaign_1',packetDigest:'a'.repeat(64)},receipt={...scope,requestID:'request_1'};
 expect(sourceReviewKey('alice','alpha','campaign_1',scope.packetDigest)).toContain(':source-review:campaign_1:');expect(restoreSourceReview(JSON.stringify(receipt),scope)).toEqual(receipt);
 for(const change of [{userID:'bob'},{workspaceID:'beta'},{campaignID:'campaign_2'},{packetDigest:'b'.repeat(64)},{requestID:null},{requestID:'../secret'},{items:review().items}])expect(restoreSourceReview(JSON.stringify({...receipt,...change}),scope)).toBeNull();
});

it.each([
 [403,'step_up_required'],[403,'permission_denied'],[403,'invalid_origin'],[403,'csrf_failed'],
 [403,'independent_source_reviewer_required'],
 [409,'model_lab_source_packet_changed'],[409,'model_lab_source_review_exists'],
 [400,'workspace_required'],[404,'model_lab_source_packet_unavailable'],[422,'model_lab_source_review_invalid'],
])('allows correction after a definite source-review rejection: %s %s',(status,code)=>{
 expect(definiteSourceReviewRejection(new APIError(status,code,'The server rejected this submission before insertion.'))).toBe(true);
});

it.each([
 [409,'idempotency_conflict'],[409,'unknown_conflict'],[409,'model_lab_campaign_exists'],
 [403,'unknown_forbidden'],[500,'model_lab_source_packet_changed'],
 [503,'model_lab_source_review_exists'],[401,'unauthenticated'],
])('preserves uncertain source-review identity for %s %s',(status,code)=>{
 expect(definiteSourceReviewRejection(new APIError(status,code,'The original outcome must still be recovered.'))).toBe(false);
});

it('preserves uncertain source-review identity after network errors and untrusted lookalike objects',()=>{
 expect(definiteSourceReviewRejection(new TypeError('Failed to fetch'))).toBe(false);
 expect(definiteSourceReviewRejection({status:409,code:'model_lab_source_packet_changed'})).toBe(false);
});
