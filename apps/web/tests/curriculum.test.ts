import {expect,it} from 'vitest';
import {curriculumPendingKey,restoreCurriculumPending,reviewPacketPath,validateCurriculum} from '../src/modelLab/curriculum';
import {curriculumFixture} from './curriculumFixture';
import {APIError} from '../src/api';
import {definiteCampaignRejection} from '../src/modelLab/curriculumAPI';

it('recovers only a bounded campaign request for its original account and workspace',()=>{
 const value={requestID:'request_12345',datasetID:'kubric5d-tiny-v1',userID:'alice',workspaceID:'alpha'};
 expect(restoreCurriculumPending(JSON.stringify(value),'alice','alpha')).toEqual(value);
 expect(curriculumPendingKey('alice','alpha')).toBe('tulshe:submission:alice:alpha:model-lab-curriculum');
 for(const raw of ['{','null',JSON.stringify({...value,userID:'bob'}),JSON.stringify({...value,workspaceID:'beta'}),JSON.stringify({...value,datasetID:'unknown'}),JSON.stringify({...value,requestID:'../../secrets'}),JSON.stringify({...value,body:{steps:1}})])expect(restoreCurriculumPending(raw,'alice','alpha')).toBeNull();
});
it('limits source-review downloads to the exact campaign path, checksum, type and size',()=>{
 const packet={filename:'source-review.zip',mime_type:'application/zip' as const,size_bytes:22,sha256:'a'.repeat(64),packet_digest:'b'.repeat(64),examples:12,review_windows:24,human_reviews:0,purpose:'Source review',url:'/v1/model-lab/curriculum/campaigns/campaign_1/review-packet'};
 expect(reviewPacketPath('campaign_1',packet)).toBe(packet.url);
 for(const change of [{url:'https://external.test/x.zip'},{filename:'../secret.zip'},{mime_type:'text/html' as 'application/zip'},{sha256:'unknown'},{size_bytes:0},{size_bytes:64*1024**2+1}])expect(reviewPacketPath('campaign_1',{...packet,...change})).toBeNull();
 expect(reviewPacketPath('../other',packet)).toBeNull();
});
it('releases a pending request after proved pre-admission refusals while preserving uncertain acknowledgement',()=>{
 for(const error of [new APIError(403,'step_up_required','Reverify'),new APIError(403,'csrf_failed','Refresh'),new APIError(409,'model_lab_dataset_locked','Locked'),new APIError(422,'model_lab_campaign_invalid','Invalid')])expect(definiteCampaignRejection(error)).toBe(true);
 for(const error of [new Error('connection lost'),new APIError(500,'unknown','Uncertain'),new APIError(403,'unknown','Unknown point of refusal'),new APIError(409,'idempotency_conflict','Conflicting identity')])expect(definiteCampaignRejection(error)).toBe(false);
});
it('rejects incomplete or reordered campaign gates instead of inventing available techniques',()=>{
 const value=curriculumFixture();expect(validateCurriculum(value)).toBe(value);
 for(const mutation of [()=>{value.schema_version='future' as typeof value.schema_version;},()=>{value.stages.reverse();},()=>{value.stages[0].techniques.pop();},()=>{value.policy.devices=[0,1];},()=>{value.stages[0].locked=undefined as unknown as boolean;}]){
  const original=structuredClone(value);mutation();expect(()=>validateCurriculum(value)).toThrow();Object.assign(value,original);
 }
});
