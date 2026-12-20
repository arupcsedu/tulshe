import {APIError,apiURL,request,requestContext,requestEpoch,scopedTransfer} from '../api';
import {readArtifact} from '../artifacts';

export const designAssessmentKinds=['statistical_design','source_independence','source_timing','operational_design','critical_safety','campaign_budget','rights','release'] as const;
export const humanAssessmentKinds=['blinded_preference','visual_quality'] as const;
export type AssessmentKind=typeof designAssessmentKinds[number]|typeof humanAssessmentKinds[number];
export type AssessmentList={campaign_id:string;can_assess:boolean;targets:{id:string;kind:AssessmentKind;target_digest:string;created_at:string}[]};
export type BlindSample={asset_id:string;url:string;expires_at:string;sha256:string;size_bytes:number;mime_type:'video/mp4'};
export type AssessmentTarget={target_id:string;kind:AssessmentKind;target_digest:string;instructions:string;quality_approval_granted:false;submitted:{id:string;content_sha256:string;created_at:string}|null;review_document?:Record<string,unknown>;samples?:{A:BlindSample;B:BlindSample}};
export type AssessmentDraft={decision:''|'approve'|'reject'|'needs-correction';scores:{A:string;B:string};attestation:string};
export type AssessmentPending={userID:string;workspaceID:string;campaignID:string;targetID:string;targetDigest:string;requestID:string};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/,SHA=/^[a-f0-9]{64}$/;
const kinds=[...designAssessmentKinds,...humanAssessmentKinds];
export const isBlindedAssessment=(kind:AssessmentKind)=>humanAssessmentKinds.includes(kind as typeof humanAssessmentKinds[number]);
export const assessmentKey=(userID:string,workspaceID:string,campaignID:string)=>`tulshe:submission:${userID}:${workspaceID}:campaign-assessment:${campaignID}`;
export function validateAssessmentList(value:AssessmentList,campaignID:string){
 if(!value||value.campaign_id!==campaignID||typeof value.can_assess!=='boolean'||!Array.isArray(value.targets)||value.targets.length>100000||new Set(value.targets.map(t=>t.id)).size!==value.targets.length||value.targets.some(t=>!ID.test(t.id)||!kinds.includes(t.kind)||!SHA.test(t.target_digest)))throw new Error('The independent assessment assignments cannot be verified.');return value;
}
export function validateAssessmentTarget(value:AssessmentTarget,identity:{id:string;target_digest:string}){
 if(!value||value.target_id!==identity.id||value.target_digest!==identity.target_digest||!kinds.includes(value.kind)||typeof value.instructions!=='string'||value.instructions.length>8000||value.quality_approval_granted!==false||value.submitted!==null&&(!ID.test(value.submitted?.id??'')||!SHA.test(value.submitted?.content_sha256??'')))throw new Error('The immutable assessment assignment changed. Refresh assignments.');
 if(isBlindedAssessment(value.kind)){if(value.review_document!==undefined||!value.samples||Object.keys(value.samples).sort().join(',')!=='A,B'||Object.values(value.samples).some(s=>!s||!ID.test(s.asset_id)||!SHA.test(s.sha256)||!Number.isSafeInteger(s.size_bytes)||s.size_bytes<1||s.size_bytes>512*1024**2||s.mime_type!=='video/mp4'||typeof s.url!=='string'||s.url.length>8192))throw new Error('The blinded media pair cannot be verified.');}
 else if(!value.review_document||typeof value.review_document!=='object'||Array.isArray(value.review_document)||value.samples!==undefined)throw new Error('The bound review document is unavailable.');return value;
}
export function assessmentDraftError(draft:AssessmentDraft,kind:AssessmentKind):string|null{
 if(!['approve','reject','needs-correction'].includes(draft.decision))return 'Choose your own assessment decision.';
 if(draft.attestation.trim().length<20||draft.attestation.length>4000)return 'Describe your own completed review in 20–4000 characters.';
 if(isBlindedAssessment(kind)&&(['A','B'] as const).some(label=>!draft.scores[label].trim()||!Number.isFinite(Number(draft.scores[label]))||Number(draft.scores[label])<0||Number(draft.scores[label])>1))return 'Score each blinded clip from 0 to 1. Equal scores are allowed.';return null;
}
export function restoreAssessmentPending(raw:string|null,scope:{userID:string;workspaceID:string;campaignID:string}):AssessmentPending|null{
 try{const v=JSON.parse(raw??'null') as AssessmentPending;if(!v||Object.keys(v).sort().join(',')!=='campaignID,requestID,targetDigest,targetID,userID,workspaceID'||v.userID!==scope.userID||v.workspaceID!==scope.workspaceID||v.campaignID!==scope.campaignID||!ID.test(v.targetID)||!SHA.test(v.targetDigest)||!ID.test(v.requestID))return null;return v;}catch{return null;}
}
const base=(id:string)=>`/v1/model-lab/curriculum/campaigns/${encodeURIComponent(id)}/assessments`;
export const campaignAssessmentsAPI={
 list:(id:string)=>request<AssessmentList>(base(id)).then(v=>validateAssessmentList(v,id)),
 target:(id:string,target:{id:string;target_digest:string})=>request<AssessmentTarget>(`${base(id)}/${encodeURIComponent(target.id)}`).then(v=>validateAssessmentTarget(v,target)),
 submit:(id:string,target:AssessmentTarget,draft:AssessmentDraft,key:string)=>request<{assessment_id:string;content_sha256:string;quality_approval_granted:false}>(`${base(id)}/${encodeURIComponent(target.target_id)}`,{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify({target_digest:target.target_digest,decision:draft.decision,scores:isBlindedAssessment(target.kind)?{A:Number(draft.scores.A),B:Number(draft.scores.B)}:null,attestation:draft.attestation})}),
};
export function definiteAssessmentRejection(error:unknown){return error instanceof APIError&&([400,404,422].includes(error.status)||error.status===403&&['step_up_required','permission_denied','independent_reviewer_required','invalid_origin','csrf_failed'].includes(error.code)||error.status===409&&['model_lab_review_target_changed','model_lab_assessment_panel_frozen'].includes(error.code));}
export function blindSamplePath(sample:BlindSample,baseURL=apiURL('/'),origin=window.location.origin){
 const expected=new URL(baseURL,origin),url=new URL(sample.url,origin);
 if(url.origin!==expected.origin||url.username||url.password||url.hash||url.pathname!==`/v1/assets/${encodeURIComponent(sample.asset_id)}/download-content`||[...url.searchParams.keys()].sort().join(',')!=='expires,sid,token')throw new Error('The blinded preview has an unexpected download identity.');return url.href;
}
export async function fetchBlindSample(sample:BlindSample,scope:{userID:string;workspaceID:string},signal:AbortSignal){
 const epoch=requestEpoch(),transfer=scopedTransfer(signal),deadline=setTimeout(()=>transfer.controller.abort(new Error('The blinded preview timed out. Refresh the assignment.')),150000);
 const check=()=>{transfer.controller.signal.throwIfAborted();const c=requestContext();if(epoch!==requestEpoch()||c.userID!==scope.userID||c.workspaceID!==scope.workspaceID)throw new Error('The account or workspace changed during review.');};
 try{check();if(!crypto.subtle)throw new Error('Use HTTPS or localhost to verify review previews.');const response=await fetch(blindSamplePath(sample),{credentials:'include',headers:{'X-Workspace-ID':scope.workspaceID},cache:'no-store',redirect:'error',signal:transfer.controller.signal});check();const blob=await readArtifact(response,sample,transfer.controller.signal);check();return blob;}finally{clearTimeout(deadline);transfer.close();}
}
