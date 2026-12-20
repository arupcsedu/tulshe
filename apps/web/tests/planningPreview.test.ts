import {expect,it} from 'vitest';
import fixture from './planningPreviewFixture.json';
import {planningParametersError,validatePlanningPreview,validatePlanningSchema} from '../src/modelLab/planningPreview';
import type {PlanningParameters,PlanningPreview,PlanningSchema} from '../src/modelLab/planningPreview';
const p=fixture.parameters as PlanningParameters;
const preview=()=>structuredClone(fixture.unknown) as PlanningPreview;
it('renders the backend calculator fixture without turning arithmetic into qualification',()=>{
 expect(validatePlanningSchema(fixture.schema as PlanningSchema,'campaign_synthetic').available).toBe(true);
 const v=validatePlanningPreview(preview(),'campaign_synthetic',p);
 expect(v.quote_credit_floor).toBe(4089260);expect(v.validation_video_requests).toBe(11200);
 expect(v.primary_power.conditional_normal_required_independent_groups).toBeNull();expect(v.actual_operating_cost_usd).toBeNull();
 const assumed=fixture.assumed as PlanningPreview;
 expect(validatePlanningPreview(assumed,'campaign_synthetic',assumed.parameters).primary_power.conditional_normal_required_independent_groups).toBe(283);
 expect(assumed.primary_power.planned_group_count_meets_conditional_primary_requirement).toBe(false);
});
it('rejects stale head, changed assumptions, authority claims and invented costs',()=>{
 const changes=[{head_epoch:2},{campaign_id:'other'},...['admission_granted','freeze_allowed','budget_approved','quality_qualified','release_qualified','groups_frozen','source_independence_verified','sealed_media_accessed'].map(key=>({[key]:true})),{actual_operating_cost_usd:0},{complete_campaign_wall_seconds:0},{assumed_scene_variance:0},{parameters:{...p,cameras:2}},{inventory_evidence_sha256:[]},{quote_credit_floor:NaN},{unknown_phases:[]},{unqualified_other_endpoints:[]}];
 for(const change of changes)expect(()=>validatePlanningPreview({...preview(),...change} as PlanningPreview,'campaign_synthetic',p)).toThrow();
 expect(()=>validatePlanningPreview({...preview(),primary_power:{...preview().primary_power,planned_final_independent_groups:1600}},'campaign_synthetic',{...p,cameras:8})).toThrow();
});
it('rejects unsafe counts, nonfinite hypotheses, unknown fields and malformed inventory',()=>{
 for(const change of [{seeds:4},{validation_groups:0},{cameras:1.5},{safety_cases:299},{assumed_scene_variance:NaN},{assumed_scene_variance:Infinity},{target_power:1},{quote_credit_ceiling:0},{path:'/private'}])expect(planningParametersError({...p,...change})).not.toBeNull();
 for(const change of [{head_epoch:0},{available_validation_publisher_groups:201},{budget_approved:true},{limits:{}}])expect(()=>validatePlanningSchema({...fixture.schema,...change} as PlanningSchema,'campaign_synthetic')).toThrow();
});
