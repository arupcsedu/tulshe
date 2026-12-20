import {expect,it} from 'vitest';
import {APIError} from '../src/api';
import {blocksCampaignAdmission,campaignBudgetError,restoreCampaignExecutionPending,validateCampaignExecution} from '../src/modelLab/campaignExecution';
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
