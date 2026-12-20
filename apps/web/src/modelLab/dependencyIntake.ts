export type MethodProtocol='physical_v1'|'perceived_camera_v1';
export type DependencyIntake={
 schema_version:'ltx-campaign-dependency-intake-v1';
 scope:{workspace_id:string;campaign_id:string;head_epoch:number;dataset_id:string;dataset_digest:string|null;source_sha256:string;proposed_method_protocol:MethodProtocol;proposed_primary_endpoint:string};
 profiles:Record<string,{state:'missing'|'invalid'|'configured_unverified'|'header_valid_unverified';header_sha256?:string|null}>;
 source_reviews:{approve:number;reject:number;needs_correction:number};eligible_other_accounts:number;accounts_are_independent_people:false;
 assessment_submitter_counts:Record<string,number>;
 requirements:{id:string;owner:string;description:string;state:'registered_current'|'missing';evidence:{evidence_id:string;digest:string}[]}[];
 unsigned_request:Record<string,unknown>;unsigned_request_sha256:string;
 admission_granted:false;providers_probed:false;dataset_media_read:false;resources_observed:false;notice:string;
};
const record=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const sha=(v:unknown)=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const count=(v:unknown)=>Number.isSafeInteger(v)&&Number(v)>=0;
export function validateDependencyIntake(value:unknown,campaign:string,workspace:string,protocol:MethodProtocol,headEpoch:number):DependencyIntake{
 if(!record(value)||value.schema_version!=='ltx-campaign-dependency-intake-v1'||!record(value.scope)||value.scope.campaign_id!==campaign||value.scope.workspace_id!==workspace||value.scope.proposed_method_protocol!==protocol||!count(value.scope.head_epoch)||Number(value.scope.head_epoch)<1||value.scope.head_epoch!==headEpoch||!sha(value.scope.source_sha256)||!(value.scope.dataset_digest===null||sha(value.scope.dataset_digest))||value.scope.proposed_primary_endpoint!==(protocol==='physical_v1'?'camera_compliance':'perceived_camera_adherence'))throw Error('Dependency scope changed. Refresh the current campaign.');
 if(['admission_granted','providers_probed','dataset_media_read','resources_observed','accounts_are_independent_people'].some(k=>value[k]!==false)||!count(value.eligible_other_accounts)||!record(value.source_reviews)||!['approve','reject','needs_correction'].every(k=>count((value.source_reviews as Record<string,unknown>)[k]))||!record(value.assessment_submitter_counts)||!Object.values(value.assessment_submitter_counts).every(count))throw Error('Invalid dependency authority or counts.');
 if(!record(value.profiles)||!Object.values(value.profiles).every(p=>record(p)&&['missing','invalid','configured_unverified','header_valid_unverified'].includes(String(p.state))&&(p.header_sha256===undefined||p.header_sha256===null||sha(p.header_sha256))))throw Error('Invalid dependency profile status.');
 if(!Array.isArray(value.requirements)||value.requirements.length<1||value.requirements.length>32||!value.requirements.every(r=>record(r)&&typeof r.id==='string'&&typeof r.owner==='string'&&typeof r.description==='string'&&['missing','registered_current'].includes(String(r.state))&&Array.isArray(r.evidence)&&r.evidence.every(e=>record(e)&&typeof e.evidence_id==='string'&&sha(e.digest))))throw Error('Invalid dependency requirements.');
 const unsigned=value.unsigned_request;
 if(!record(unsigned)||unsigned.schema_version!=='ltx-campaign-dependency-intake-v1-unsigned-request'||unsigned.approval_granted!==false||unsigned.registration_payload!==false||!record(unsigned.scope)||unsigned.scope.campaign_id!==campaign||unsigned.scope.workspace_id!==workspace||unsigned.scope.head_epoch!==value.scope.head_epoch||unsigned.scope.proposed_method_protocol!==protocol||!sha(value.unsigned_request_sha256)||typeof value.notice!=='string')throw Error('Invalid unsigned dependency request.');
 return value as DependencyIntake;
}
