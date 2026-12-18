import {APIError,request} from '../api';
import type {LabExperiment,LabPending} from './types';
import type {ProductionPair,ProductionSchema} from './productionEvaluation';
import {validateProductionSchema} from './productionEvaluation';
export function definiteProductionRejection(error:unknown){
 return error instanceof APIError&&([400,422].includes(error.status)
  ||error.status===403&&['step_up_required','operator_required','permission_denied','invalid_origin','csrf_failed'].includes(error.code)
  ||error.status===404&&error.code==='model_lab_production_pair_unavailable'
  ||error.status===409&&['campaign_head_changed','campaign_superseded'].includes(error.code)
  ||error.status===402&&['model_lab_production_budget','insufficient_credits'].includes(error.code)
  ||error.status===429&&['spend_ceiling','member_spend_ceiling'].includes(error.code)
  ||error.status===503&&error.code==='model_lab_production_unavailable');
}
export const productionEvaluationAPI={
 schema:()=>request<ProductionSchema>('/v1/model-lab/production-evaluation/schema').then(validateProductionSchema),
 create:(pair:ProductionPair,pending:LabPending)=>request<LabExperiment>('/v1/model-lab/production-evaluations',{method:'POST',headers:{'Idempotency-Key':pending.requestID},body:JSON.stringify({request_id:pending.requestID,approved_pair_id:pair.id,expected_head_epoch:pair.head_epoch})}),
};
