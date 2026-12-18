export type SourceReviewDecision='approve'|'reject'|'needs-correction';
export type SourceReviewSummary={packet_digest:string;counts:{total:number;approve:number;reject:number;needs_correction:number};own_review:null|{id:string;request_id:string;packet_digest:string;decision:SourceReviewDecision;submitted_at:string};authorization:{can_submit:boolean;reason:string|null};purpose:string};
export type SourceReviewItem={sample_id:string;frames:number;reviewer_id:string;source_accessible:string;caption_supported:string;camera_label_supported:string;timing_policy_understood:string;object_motion_confounded:string;factual_corrections:string;notes:string;decision:SourceReviewDecision|''|null};
export type SourceReviewDraft={reviewer_attestation:string;overall_decision:SourceReviewDecision|'';items:SourceReviewItem[]};
export type SourceReviewPending={requestID:string;userID:string;workspaceID:string;campaignID:string;packetDigest:string};
export const reviewDecisions=['approve','reject','needs-correction'] as const;
const answers=['source_accessible','caption_supported','camera_label_supported','timing_policy_understood','object_motion_confounded'] as const;
export function sourceReviewKey(userID:string,workspaceID:string,campaignID:string,packetDigest:string){return `tulshe:submission:${userID}:${workspaceID}:source-review:${campaignID}:${packetDigest}`;}
export function restoreSourceReview(raw:string|null,scope:Omit<SourceReviewPending,'requestID'>):SourceReviewPending|null{
 try{const row=JSON.parse(raw??'null') as SourceReviewPending|null;if(!row||Object.keys(row).sort().join(',')!=='campaignID,packetDigest,requestID,userID,workspaceID'||typeof row.requestID!=='string'||!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$/.test(row.requestID)||Object.entries(scope).some(([key,value])=>row[key as keyof SourceReviewPending]!==value))return null;return row;}catch{return null;}
}
export function parseSourceReview(raw:string,datasetDigest:string,userID:string):SourceReviewDraft{
 if(raw.length>1048576)throw new Error('The source review JSON exceeds 1 MiB.');
 const value=JSON.parse(raw) as Record<string,unknown>;
 if(!value||value.schema_version!=='kubric-camera-caption-review-v1'||value.dataset_manifest_digest!==datasetDigest||!Array.isArray(value.items)||!value.items.length||value.items.length>256)throw new Error('Use the review JSON from this dataset packet.');
 if(value.reviewer_id!==null&&value.reviewer_id!==''&&value.reviewer_id!==undefined&&value.reviewer_id!==userID)throw new Error('The reviewer ID must match your signed-in Tulshe account.');
 const seen=new Set<string>();
 for(const item of value.items){
  if(!item||typeof item!=='object'||typeof item.sample_id!=='string'||!/^scn\d{5}-cam\d{2}$/.test(item.sample_id)||![17,49].includes(item.frames)||answers.some(key=>typeof item[key]!=='string'||!['yes','no','uncertain',''].includes(item[key]))||typeof item.notes!=='string'||item.notes.length>4000||typeof item.factual_corrections!=='string'||item.factual_corrections.length>2000||!['',null,...reviewDecisions].includes(item.decision)||typeof item.reviewer_id!=='string'||item.reviewer_id!==''&&item.reviewer_id!==userID)throw new Error('A clip assessment is malformed or belongs to another reviewer.');
  if(Object.keys(item).sort().join(',')!=='camera_label_supported,caption_supported,decision,factual_corrections,frames,notes,object_motion_confounded,reviewer_id,sample_id,source_accessible,timing_policy_understood')throw new Error('A clip assessment contains unsupported fields.');
  const identity=`${item.sample_id}:${item.frames}`;if(seen.has(identity))throw new Error('A clip assessment appears more than once.');seen.add(identity);
 }
 return {items:value.items as SourceReviewItem[],reviewer_attestation:typeof value.reviewer_attestation==='string'?value.reviewer_attestation:'',overall_decision:reviewDecisions.includes(value.overall_decision as SourceReviewDecision)?value.overall_decision as SourceReviewDecision:''};
}
export function sourceReviewError(draft:SourceReviewDraft):string|null{
 if(!draft.items.length)return 'Load your completed review JSON.';
 if(!reviewDecisions.includes(draft.overall_decision as SourceReviewDecision))return 'Choose your overall source-review decision.';
 if(draft.reviewer_attestation.trim().length<20||draft.reviewer_attestation.length>2000)return 'Provide your own review attestation (20–2,000 characters).';
 if(draft.items.some(row=>!reviewDecisions.includes(row.decision as SourceReviewDecision)||answers.some(key=>row[key]==='')&&row.notes.trim().length<10))return 'Complete every clip decision and explain unavailable answers in its notes before loading the JSON.';
 if(draft.overall_decision==='approve'&&draft.items.some(row=>row.decision!=='approve'))return 'Overall approval requires approval of every clip window.';
 return null;
}
