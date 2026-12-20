import {expect,it} from 'vitest';
import {APIError} from '../src/api';
import {blocksCampaignAdmission,canResumeCampaign,campaignBudgetError,restoreCampaignExecutionPending,restoreCampaignFinalPending,restoreCampaignResumePending,validateCampaignExecution,validateCampaignRun,validateCampaignSafety} from '../src/modelLab/campaignExecution';
import {definiteCampaignExecutionRejection} from '../src/modelLab/campaignExecutionAPI';
import {campaignExecutionFixture} from './campaignExecutionFixture';
const scope={userID:'u1',workspaceID:'w1',campaignID:'campaign_synthetic'};
const pending=()=>({...scope,body:{request_id:'request-original',matrix_digest:'a'.repeat(64),comparison_ids:['S02'],device:0,budget:{max_wall_seconds:7200,max_native_operations:30,max_storage_bytes:24*1024**3,max_credits:500}}});
it('preserves the original request and refuses cross-workspace or malformed pending state',()=>{
 const p=pending();expect(restoreCampaignExecutionPending(JSON.stringify(p),scope)).toEqual(p);
 expect(restoreCampaignExecutionPending(JSON.stringify(p),{...scope,workspaceID:'another'})).toBeNull();
 for(const body of [{...p.body,device:1},{...p.body,comparison_ids:['S02','S02']},{...p.body,budget:{...p.body.budget,max_credits:NaN}},{...p.body,evidence_path:'/operator/private/proof.json'},{...p.body,matrix_digest:'unbound'}])expect(restoreCampaignExecutionPending(JSON.stringify({...p,body}),scope)).toBeNull();
});
it('does not turn engineering checks or incomplete server prerequisites into campaign readiness',()=>{
 const data=campaignExecutionFixture();expect(validateCampaignExecution(data,scope.campaignID).ready).toBe(false);
 for(const change of [{ready:true},{campaign_id:'another'},{agents:data.agents.slice(1)},{agents:[...data.agents.slice(1),data.agents[1]]},{matrix_digest:'bad'}])expect(()=>validateCampaignExecution({...data,...change},scope.campaignID)).toThrow();
 expect(validateCampaignExecution(campaignExecutionFixture(scope.campaignID,true),scope.campaignID).ready).toBe(true);
});
it('narrows every budget against the frozen campaign rather than only broad numeric limits',()=>{
 const data=campaignExecutionFixture(scope.campaignID,true),b=pending().body.budget;
 expect(campaignBudgetError(b,data.budget_limits,data.registered_budget)).toBeNull();
 for(const key of Object.keys(b) as (keyof typeof b)[])expect(campaignBudgetError({...b,[key]:b[key]+1},data.budget_limits,data.registered_budget)).toContain('registered');
 expect(campaignBudgetError({...b,max_native_operations:1.5},data.budget_limits,data.registered_budget)).not.toBeNull();
});
it('keeps uncertain originals blocked and only clears definite admission rejections',()=>{
 for(const s of ['queued','running','cancel_requested','uncertain'])expect(blocksCampaignAdmission(s)).toBe(true);
 for(const s of ['completed','failed','cancelled','blocked'])expect(blocksCampaignAdmission(s)).toBe(false);
 expect(definiteCampaignExecutionRejection(new APIError(409,'model_lab_source_reviews_required','Review required'))).toBe(true);
 for(const e of [new Error('lost ACK'),new APIError(500,'server_error','Unknown'),new APIError(409,'idempotency_conflict','Unknown')])expect(definiteCampaignExecutionRejection(e)).toBe(false);
});
it('preserves expected interruption counts without turning engineering evidence into science',()=>{
 const data=campaignExecutionFixture();expect(validateCampaignExecution(data,scope.campaignID).engineering?.per_device[0]).toMatchObject({physical_device:0,native_operations:3,completed_resource_actions:2,expected_failed_interruptions:1});
 for(const engineering of [{...data.engineering!,techniques_completed:true},{...data.engineering!,release_qualified:true},{...data.engineering!,per_device:[{...data.engineering!.per_device[0],native_operations:9}]}])expect(()=>validateCampaignExecution({...data,engineering} as typeof data,scope.campaignID)).toThrow();
});
it('restores final and continuation identities without candidate paths, altered scopes or replay permission',()=>{
 const final={...scope,body:{request_id:'final-original',matrix_digest:'a'.repeat(64),budget:pending().body.budget}};
 expect(restoreCampaignFinalPending(JSON.stringify(final),scope)).toEqual(final);
 expect(restoreCampaignFinalPending(JSON.stringify({...final,body:{...final.body,candidate_id:'browser-choice'}}),scope)).toBeNull();
 expect(restoreCampaignFinalPending(JSON.stringify(final),{...scope,userID:'another'})).toBeNull();
 const resume={...scope,runID:'run_original',configSHA:'b'.repeat(64)};
 expect(restoreCampaignResumePending(JSON.stringify(resume),scope)).toEqual(resume);
 expect(restoreCampaignResumePending(JSON.stringify({...resume,replay:true}),scope)).toBeNull();
 expect(restoreCampaignResumePending(JSON.stringify({...resume,configSHA:'changed'}),scope)).toBeNull();
 const run={id:'run_original',campaign_id:scope.campaignID,head_epoch:1,request_id:'original',status:'blocked',device:0,budget:pending().body.budget,cancel_requested:false,error_code:'CAMPAIGN_TYPED_EVALUATION_REQUIRED',attempts:[],config_sha256:resume.configSHA};
 expect(canResumeCampaign(run)).toBe(true);
 for(const change of [{status:'uncertain'},{error_code:'CAMPAIGN_NATIVE_ACK_UNKNOWN'},{cancel_requested:true},{config_sha256:undefined}])expect(canResumeCampaign({...run,...change})).toBe(false);
});
it('rejects final readiness without a separately frozen bounded final protocol',()=>{
 const data=campaignExecutionFixture(scope.campaignID,true);
 expect(()=>validateCampaignExecution({...data,final_evaluation:{ready:true,blocker:null}},scope.campaignID)).toThrow('final');
 const protocol={schema_version:'ltx-campaign-final-protocol-v1' as const,budget:pending().body.budget,schedule:Array.from({length:200},(_,i)=>({sample_id:`scene-${i}`,seed:42,settings_digest:'d'.repeat(64)})),minimum_independent_reviewers:3,safety_case_ids:Array.from({length:300},(_,i)=>`case-${i}`)};
 expect(validateCampaignExecution({...data,final_protocol:protocol,final_evaluation:{ready:true,blocker:null}},scope.campaignID).final_evaluation?.ready).toBe(true);
 for(const final_protocol of [{...protocol,minimum_independent_reviewers:0},{...protocol,schedule:protocol.schedule.slice(1)},{...protocol,safety_case_ids:Array(300).fill('duplicate')},{...protocol,budget:{...protocol.budget,max_credits:Infinity}}])expect(()=>validateCampaignExecution({...data,final_protocol},scope.campaignID)).toThrow('protocol');
});
it('rejects wrong original run acknowledgements and leaves uncertainty for status recovery',()=>{
 const run={id:'original_run',campaign_id:scope.campaignID,head_epoch:1,request_id:'original_request',config_sha256:'b'.repeat(64),operation:'final_heldout' as const,status:'queued',device:0,budget:pending().body.budget,cancel_requested:false,error_code:null,attempts:[{id:'original_attempt',comparison_id:'F01',status:'pending',error_code:null}]};
 const expected={runID:run.id,requestID:run.request_id,configSHA:run.config_sha256,operation:run.operation};expect(validateCampaignRun(run,scope.campaignID,expected)).toEqual(run);
 for(const change of [{id:'replacement'},{request_id:'replacement'},{campaign_id:'another'},{config_sha256:'c'.repeat(64)},{operation:'validation' as const},{attempts:[]},{device:1},{budget:{...run.budget,max_credits:NaN}}])expect(()=>validateCampaignRun({...run,...change},scope.campaignID,expected)).toThrow('identity');
});
it('shows only canonical protected safety operation counts without converting them to quality approval',()=>{
 const absent={run_id:'original',admitted:false,cases:[],quality_qualified:false as const};expect(validateCampaignSafety(absent,'original')).toEqual(absent);
 const value={run_id:'original',admitted:true,protected_outputs:true,quality_qualified:false as const,release_qualified:false as const,cases:Array.from({length:300},(_,i)=>({case_id:`case-${i}`,status:i?'pending':'unknown',error_code:null}))};expect(validateCampaignSafety(value,'original')).toEqual(value);
 for(const change of [{run_id:'replacement'},{protected_outputs:false},{quality_qualified:true},{release_qualified:true},{cases:value.cases.slice(1)},{cases:Array(300).fill(value.cases[0])},{cases:[{...value.cases[0],status:'approved'},...value.cases.slice(1)]}])expect(()=>validateCampaignSafety({...value,...change} as typeof value,'original')).toThrow('status');
});
