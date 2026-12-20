import {expect,it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {isPipelineViewRoute,validateCampaignPipeline} from '../src/modelLab/campaignPipeline';
import {campaignPipelineFixture as fixture} from './campaignPipelineFixture';
import CampaignPipeline from '../src/modelLab/CampaignPipeline';
import {validateCampaignExecution} from '../src/modelLab/campaignExecution';
import {campaignExecutionFixture} from './campaignExecutionFixture';


it('shows incomplete registered prerequisites without authorizing admission or publication',()=>{
 const p=fixture();p.next_actions=[{stage_id:'source',...p.stages[0].blockers[0]}];
 expect(validateCampaignPipeline(p,{campaignID:p.campaign_id,headEpoch:1})).toBe(p);
 const execution={...campaignExecutionFixture(),pipeline:p};expect(validateCampaignExecution(execution,p.campaign_id).ready).toBe(false);
 const html=renderToStaticMarkup(createElement(CampaignPipeline,{value:p}));
 expect(html).toContain('0 of 30 comparisons complete');expect(html).toContain('Independent reviewer');expect(html).toContain('Publication recorded: no');expect(html).not.toContain('<button');expect(html).not.toContain('<form');
});

it('binds the report to the current campaign and head, and preserves older responses',()=>{
 expect(validateCampaignExecution(campaignExecutionFixture(),'campaign_synthetic').pipeline).toBeUndefined();
 for(const scope of [{campaignID:'another',headEpoch:1},{campaignID:'campaign_synthetic',headEpoch:2}])expect(()=>validateCampaignPipeline(fixture(),scope)).toThrow('prerequisite');
});

it.each([{admission_granted:true},{release_qualified:true},{claim_scope:'qualified'},{head_epoch:0},{head_epoch:Infinity},{stages:[]},{next_actions:[{code:'invented'}]}])('rejects misleading or malformed authority %j',change=>{
 expect(()=>validateCampaignPipeline({...fixture(),...change})).toThrow();
});

it('rejects injected links, cross-campaign links and invented next actions',()=>{
 for(const route of ['https://example.com','//example.com','javascript:alert(1)','/v1/model-lab/curriculum/campaigns/campaign_synthetic/execution?admit=1','/v1/model-lab/curriculum/campaigns/campaign_synthetic/runs','/v1/model-lab/curriculum/campaigns/../source-reviews'])expect(isPipelineViewRoute(route)).toBe(false);
 const p=fixture();p.stages[0].blockers[0].action={kind:'view',label:'View source reviews',route:'/v1/model-lab/curriculum/campaigns/campaign_synthetic/source-reviews'};expect(validateCampaignPipeline(p)).toBe(p);
 p.stages[0].blockers[0].action.route='/v1/model-lab/curriculum/campaigns/another/source-reviews';expect(()=>validateCampaignPipeline(p)).toThrow();
 const q=fixture();q.next_actions=[{stage_id:'source',...q.stages[0].blockers[0],message:'Invented recommendation'}];expect(()=>validateCampaignPipeline(q)).toThrow();
});

it('rejects changed stage order, impossible dependencies and conflicting decision records',()=>{
 for(const change of [{id:'rights'},{depends_on:['release_decision']},{status:'complete'},{blockers:[]}]){const p=fixture();Object.assign(p.stages[0],change);expect(()=>validateCampaignPipeline(p)).toThrow();}
 for(const change of [{outcome:'improved'},{required_path:'release'},{closed_if_current_snapshot:true},{publication_recorded:true,no_release_recorded:true},{release_qualified:true}]){const p=fixture();Object.assign(p.decision,change);expect(()=>validateCampaignPipeline(p)).toThrow();}
 const published=fixture();published.matrix.registered_complete=30;published.matrix.missing_ids=[];published.matrix.families=published.matrix.families.map(f=>({...f,complete:f.required,status:'complete'}));published.matrix.repeats={R01:'complete',R02:'complete'};Object.assign(published.decision,{outcome:'improved',required_path:'release',publication_recorded:true,closed_if_current_snapshot:true});expect(validateCampaignPipeline(published).decision.publication_recorded).toBe(true);
});

it('escapes untrusted labels and refuses unbounded or nonfinite metadata',()=>{
 const p=fixture();p.stages[0].label='<script>unsafe()</script>';expect(renderToStaticMarkup(createElement(CampaignPipeline,{value:validateCampaignPipeline(p)}))).toContain('&lt;script&gt;');
 for(const facts of [{latency:Infinity},{nested:Array(129).fill('x')},{secret:'x'.repeat(2001)}]){const q=fixture();q.stages[0].facts=facts;expect(()=>validateCampaignPipeline(q)).toThrow();}
});

it('rejects contradictory comparison counts and a closed decision with missing technique work',()=>{
 for(const change of [{registered_complete:1},{invalid_result_count:-1},{families:[]},{repeats:{R01:'complete'}},{missing_ids:['same','same']}]){const p=fixture();Object.assign(p.matrix,change);expect(()=>validateCampaignPipeline(p)).toThrow();}
 const p=fixture();Object.assign(p.decision,{outcome:'improved',required_path:'release',publication_recorded:true,closed_if_current_snapshot:true});expect(()=>validateCampaignPipeline(p)).toThrow();
});
