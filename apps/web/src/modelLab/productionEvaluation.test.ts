import {afterEach,expect,it,vi} from 'vitest';
import {APIError,setSession,setWorkspace} from '../api';
import type {Session} from '../types';
import session from '../../../../contracts/fixtures/session.json' with {type:'json'};
import {productionPendingKey,restoreProductionPending,validateProductionSchema} from './productionEvaluation';
import type {ProductionSchema} from './productionEvaluation';
import {definiteProductionRejection,productionEvaluationAPI} from './productionEvaluationAPI';

const schema=():ProductionSchema=>({schema_version:'ltx-production-evaluation-ui-v1',authorization:{can_create:true,reason:null},
 approved_pairs:[{id:'private_pair_one',label:'Approved synthetic private comparison',campaign_id:'campaign_current',head_epoch:2,
 pair_digest:'a'.repeat(64),adapter_sha256:'b'.repeat(64),source_adapter_campaign_id:'campaign_original',
 parameters:{duration_seconds:5,resolution:'480p',aspect_ratio:'16:9',seed:42,num_inference_steps:30},
 budgets:{max_credits:630,max_execution_seconds:3600,max_storage_bytes:33554432},quality_qualified:false}],
 limitations:['Synthetic browser test; no GPU or quality qualification.']});

afterEach(()=>{vi.unstubAllGlobals();vi.restoreAllMocks();setSession(null);setWorkspace('');});

it('stores only a bounded status receipt for the exact account and workspace',()=>{
 const receipt={requestID:'production-request-one',userID:'alice',workspaceID:'alpha'};
 expect(productionPendingKey('alice','alpha')).toBe('tulshe:submission:alice:alpha:model-lab-production');
 expect(restoreProductionPending(JSON.stringify(receipt),'alice','alpha')).toEqual(receipt);
 for(const value of [null,'{','null',JSON.stringify({...receipt,userID:'other'}),JSON.stringify({...receipt,workspaceID:'other'}),
  JSON.stringify({...receipt,requestID:'../private'}),JSON.stringify({...receipt,requestID:'x'.repeat(101)}),
  JSON.stringify({...receipt,prompt:'Private prompt'}),JSON.stringify({...receipt,approved_pair_id:'pair'})]){
  expect(restoreProductionPending(value,'alice','alpha')).toBeNull();
 }
});

it('accepts unavailable schemas and the exact fixed approved profile without inventing a release',()=>{
 const value=schema();expect(validateProductionSchema(value)).toBe(value);
 const unavailable={...schema(),authorization:{can_create:false,reason:'Native profile unavailable'},approved_pairs:[]};
 expect(validateProductionSchema(unavailable)).toBe(unavailable);
 expect(value.approved_pairs[0].quality_qualified).toBe(false);
});

it.each([{head_epoch:0},{head_epoch:1.5},{head_epoch:Number.MAX_SAFE_INTEGER+1},{pair_digest:'unknown'},
 {adapter_sha256:'unknown'},{quality_qualified:true},{id:'../pair'}])('rejects an unsafe pair identity %j',change=>{
 const value=schema();Object.assign(value.approved_pairs[0],change);expect(()=>validateProductionSchema(value)).toThrow();
});

it.each([{duration_seconds:30},{resolution:'1080p'},{aspect_ratio:'9:16'},{seed:43},{num_inference_steps:31}])('refuses changed controls %j',change=>{
 const value=schema();Object.assign(value.approved_pairs[0].parameters,change);expect(()=>validateProductionSchema(value)).toThrow();
});

it('rejects duplicate pair IDs and nonfinite or unbounded numeric ceilings',()=>{
 const duplicate=schema();duplicate.approved_pairs.push(structuredClone(duplicate.approved_pairs[0]));expect(()=>validateProductionSchema(duplicate)).toThrow();
 for(const ceiling of [0,-1,1.5,NaN,Infinity,Number.MAX_SAFE_INTEGER+1]){
  const value=schema();value.approved_pairs[0].budgets.max_credits=ceiling;expect(()=>validateProductionSchema(value)).toThrow();
 }
});

it('distinguishes proven pre-admission refusals from uncertain acknowledgements',()=>{
 for(const [status,code]of [[403,'step_up_required'],[409,'campaign_head_changed'],[409,'campaign_superseded'],
  [404,'model_lab_production_pair_unavailable'],[402,'model_lab_production_budget'],[402,'insufficient_credits'],
  [429,'spend_ceiling'],[429,'member_spend_ceiling'],[503,'model_lab_production_unavailable']]as const){
  expect(definiteProductionRejection(new APIError(status,code,'Not admitted'))).toBe(true);
 }
 for(const error of [new Error('Lost ACK'),new APIError(500,'unknown','Unknown'),new APIError(403,'unknown','Unknown'),
  new APIError(409,'idempotency_conflict','Unknown original identity'),new APIError(429,'unknown','Unknown refusal'),
  new APIError(429,'overloaded','An unqualified response'),new APIError(402,'unknown','Unknown funding response')])expect(definiteProductionRejection(error)).toBe(false);
});

it('sends one exact three-field admission with its durable request key and scoped CSRF headers',async()=>{
 setSession(session as Session);setWorkspace('workspace_alpha');
 const pending={requestID:'production-request-one',userID:session.user.id,workspaceID:'workspace_alpha'},pair=schema().approved_pairs[0];
 const fetch=vi.fn().mockResolvedValue(new Response(JSON.stringify({id:'production-one',request_id:pending.requestID,operation:'production_evaluation'}),{status:201}));vi.stubGlobal('fetch',fetch);
 const response=await productionEvaluationAPI.create(pair,pending);expect(response.request_id).toBe(pending.requestID);expect(fetch).toHaveBeenCalledTimes(1);
 const [url,options]=fetch.mock.calls[0]as [string,RequestInit];expect(url).toBe('/v1/model-lab/production-evaluations');expect(options.method).toBe('POST');
 expect(JSON.parse(options.body as string)).toEqual({request_id:pending.requestID,approved_pair_id:pair.id,expected_head_epoch:pair.head_epoch});
 const headers=new Headers(options.headers);expect(headers.get('Idempotency-Key')).toBe(pending.requestID);expect(headers.get('X-Workspace-ID')).toBe('workspace_alpha');expect(headers.get('X-CSRF-Token')).toBe(session.csrf_token);
});
