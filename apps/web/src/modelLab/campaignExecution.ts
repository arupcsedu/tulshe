export type CampaignBudget={max_wall_seconds:number;max_native_operations:number;max_storage_bytes:number;max_credits:number};
export type CampaignAgent={id:string;label:string;kind:string;responsibility:string;skill_sha256:string};
export type CampaignRun={id:string;campaign_id:string;head_epoch:number;request_id:string;status:string;device:number;budget:CampaignBudget;cancel_requested:boolean;error_code:string|null;attempts:{id:string;comparison_id:string;status:string;error_code:string|null}[];events?:{role:string;kind:string;detail:Record<string,unknown>;created_at:string}[]};
export type CampaignExecution={schema_version:'ltx-scientific-campaign-execution-v1';campaign_id:string;head_epoch:number;authorization:{can_setup:boolean;reason:string|null};ready:boolean;blockers:string[];source_review_counts:{approve:number;reject:number;needs_correction:number};matrix_digest:string|null;registered_budget:CampaignBudget|null;budget_limits:Record<keyof CampaignBudget,[number,number]>;comparisons:{id:string;techniques:string[];recipe_digest:string}[];agents:CampaignAgent[];runs:CampaignRun[]};
export type CampaignSubmission={request_id:string;matrix_digest:string;comparison_ids:string[];device:number;budget:CampaignBudget};
export type CampaignExecutionPending={userID:string;workspaceID:string;campaignID:string;body:CampaignSubmission};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/;
const SHA=/^[a-f0-9]{64}$/;
const BUDGET_KEYS=['max_wall_seconds','max_native_operations','max_storage_bytes','max_credits'] as const;
export const campaignExecutionKey=(userID:string,workspaceID:string,campaignID:string)=>`tulshe:submission:${userID}:${workspaceID}:campaign-execution:${campaignID}`;
export const blocksCampaignAdmission=(status:string)=>['queued','running','cancel_requested','uncertain'].includes(status);
export function campaignBudgetError(budget:CampaignBudget,limits:CampaignExecution['budget_limits'],registered:CampaignBudget|null):string|null{
 for(const key of BUDGET_KEYS){const value=budget[key],bound=limits[key];if(!Number.isSafeInteger(value)||!Array.isArray(bound)||bound.length!==2||!bound.every(Number.isSafeInteger)||value<bound[0]||value>bound[1]||registered&&value>registered[key])return 'Use whole-number limits within the registered campaign budget.';}
 return null;
}
export function validateCampaignExecution(data:CampaignExecution,campaignID:string):CampaignExecution{
 if(data?.schema_version!=='ltx-scientific-campaign-execution-v1'||data.campaign_id!==campaignID||!ID.test(campaignID)||!Number.isSafeInteger(data.head_epoch)||data.head_epoch<1||typeof data.ready!=='boolean'||typeof data.authorization?.can_setup!=='boolean'||!Array.isArray(data.blockers)||data.blockers.length>100||data.blockers.some(v=>typeof v!=='string'||v.length>200)||!Array.isArray(data.agents)||data.agents.length!==7||new Set(data.agents.map(v=>v.id)).size!==7||data.agents.some(v=>!ID.test(v.id)||typeof v.label!=='string'||!SHA.test(v.skill_sha256))||!Array.isArray(data.comparisons)||data.comparisons.length>100000||data.comparisons.some(v=>!ID.test(v.id)||!SHA.test(v.recipe_digest))||new Set(data.comparisons.map(v=>v.id)).size!==data.comparisons.length||!Array.isArray(data.runs)||data.runs.length>20||data.matrix_digest!==null&&!SHA.test(data.matrix_digest))throw new Error('Campaign execution metadata is incomplete. Refresh before starting a run.');
 for(const key of BUDGET_KEYS){const v=data.budget_limits?.[key];if(!Array.isArray(v)||v.length!==2||!v.every(Number.isSafeInteger)||v[0]<1||v[0]>v[1]||data.registered_budget!==null&&(!Number.isSafeInteger(data.registered_budget[key])||data.registered_budget[key]<v[0]||data.registered_budget[key]>v[1]))throw new Error('The campaign budget cannot be verified.');}
 if(data.ready&&(!data.matrix_digest||!data.registered_budget||!data.comparisons.length||data.blockers.length))throw new Error('The campaign readiness and its registered evidence disagree.');
 return data;
}
export function restoreCampaignExecutionPending(raw:string|null,scope:{userID:string;workspaceID:string;campaignID:string}):CampaignExecutionPending|null{
 try{const value=JSON.parse(raw??'null') as CampaignExecutionPending;if(!value||Object.keys(value).sort().join(',')!=='body,campaignID,userID,workspaceID'||value.userID!==scope.userID||value.workspaceID!==scope.workspaceID||value.campaignID!==scope.campaignID)return null;
  const b=value.body;if(!b||Object.keys(b).sort().join(',')!=='budget,comparison_ids,device,matrix_digest,request_id'||!ID.test(b.request_id)||!SHA.test(b.matrix_digest)||![0,4].includes(b.device)||!Array.isArray(b.comparison_ids)||!b.comparison_ids.length||b.comparison_ids.length>100000||b.comparison_ids.some(v=>typeof v!=='string'||!ID.test(v))||new Set(b.comparison_ids).size!==b.comparison_ids.length||!b.budget||Object.keys(b.budget).sort().join(',')!==[...BUDGET_KEYS].sort().join(',')||BUDGET_KEYS.some(k=>!Number.isSafeInteger(b.budget[k])||b.budget[k]<1))return null;
  return value;
 }catch{return null;}
}
