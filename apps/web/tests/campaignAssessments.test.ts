import {expect,it} from 'vitest';
import {APIError} from '../src/api';
import {assessmentDraftError,blindSamplePath,definiteAssessmentRejection,restoreAssessmentPending,validateAssessmentList,validateAssessmentTarget} from '../src/modelLab/campaignAssessments';
import type {AssessmentTarget,BlindSample} from '../src/modelLab/campaignAssessments';
const scope={userID:'reviewer',workspaceID:'workspace',campaignID:'campaign'},digest='a'.repeat(64);
const sample:BlindSample={asset_id:'asset_opaque',url:'https://example.test/v1/assets/asset_opaque/download-content?expires=1&sid=session&token=opaque',expires_at:'2026-12-20T01:00:00Z',sha256:'b'.repeat(64),size_bytes:1024,mime_type:'video/mp4'};
const design=():AssessmentTarget=>({target_id:'target_original',kind:'source_timing',target_digest:digest,instructions:'Independently review this evidence.',review_document:{frames_per_second:10},submitted:null,quality_approval_granted:false});
it('uses canonical assignments and rejects substituted target identities or asserted quality approval',()=>{
 const assignment={id:'target_original',target_digest:digest},value=design();
 expect(validateAssessmentTarget(value,assignment)).toEqual(value);
 expect(validateAssessmentList({campaign_id:'campaign',can_assess:false,targets:[{...assignment,kind:'source_timing',created_at:''}]},'campaign').can_assess).toBe(false);
 for(const change of [{target_digest:'c'.repeat(64)},{target_id:'other'},{quality_approval_granted:true},{review_document:null},{submitted:{id:'x',content_sha256:'forged'}}])expect(()=>validateAssessmentTarget({...value,...change} as AssessmentTarget,assignment)).toThrow();
});
it('keeps A and B blind and requires canonical bounded byte metadata for both',()=>{
 const assignment={id:'target_original',target_digest:digest},value:AssessmentTarget={...design(),kind:'blinded_preference',review_document:undefined,samples:{A:sample,B:{...sample,asset_id:'asset_other'}}};
 expect(validateAssessmentTarget(value,assignment)).toEqual(value);
 for(const samples of [{A:sample},{...value.samples,baseline:sample},{A:{...sample,sha256:'bad'},B:sample},{A:sample,B:{...sample,size_bytes:513*1024**2}}])expect(()=>validateAssessmentTarget({...value,samples} as AssessmentTarget,assignment)).toThrow();
});
it('saves only original assessment identity and never the human attestation or scores',()=>{
 const original={...scope,targetID:'target_original',targetDigest:digest,requestID:'original-key'};
 expect(restoreAssessmentPending(JSON.stringify(original),scope)).toEqual(original);
 for(const v of [{...original,attestation:'private notes'},{...original,scores:{A:1,B:0}},{...original,targetDigest:'changed'}])expect(restoreAssessmentPending(JSON.stringify(v),scope)).toBeNull();
 expect(restoreAssessmentPending(JSON.stringify(original),{...scope,userID:'operator'})).toBeNull();
 expect(restoreAssessmentPending(JSON.stringify(original),{...scope,workspaceID:'other'})).toBeNull();
});
it('requires own decisions and finite scores without supplying prefilled human conclusions',()=>{
 const draft={decision:'approve' as const,scores:{A:'0',B:'0'},attestation:'I independently inspected the supplied evidence.'};
 expect(assessmentDraftError(draft,'visual_quality')).toBeNull();expect(assessmentDraftError({...draft,scores:{A:'',B:''}},'source_timing')).toBeNull();
 for(const scores of [{A:'',B:'0'},{A:'NaN',B:'0'},{A:'0',B:'Infinity'},{A:'-1',B:'0'},{A:'0',B:'1.01'}])expect(assessmentDraftError({...draft,scores},'visual_quality')).not.toBeNull();
 expect(assessmentDraftError({...draft,decision:''},'source_timing')).not.toBeNull();expect(assessmentDraftError({...draft,attestation:' ' .repeat(40)},'source_timing')).not.toBeNull();
});
it('limits blinded downloads to the configured API origin and exact canonical asset path',()=>{
 expect(blindSamplePath(sample,'/','https://example.test')).toBe(sample.url);
 for(const url of [sample.url.replace('example.test','evil.test'),sample.url.replace('asset_opaque','another'),sample.url+'&redirect=evil',sample.url+'#fragment',sample.url.replace('https://','https://user:password@')])expect(()=>blindSamplePath({...sample,url},'/','https://example.test')).toThrow();
});
it('retains uncertain submissions and clears only proven pre-write rejections',()=>{
 for(const e of [new Error('lost ACK'),new APIError(500,'unknown','unknown'),new APIError(409,'idempotency_conflict','unknown')])expect(definiteAssessmentRejection(e)).toBe(false);
 expect(definiteAssessmentRejection(new APIError(403,'step_up_required','Verify identity'))).toBe(true);
 expect(definiteAssessmentRejection(new APIError(409,'model_lab_assessment_panel_frozen','Frozen'))).toBe(true);
});
