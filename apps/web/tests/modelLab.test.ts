import {expect,it} from 'vitest';
import {activeExperiment,metricValue,metricInterval,metricDelta,metricDirection,pairedMetricBound,labDraftError,pendingKey,restorePending} from '../src/modelLab/helpers';
import type {LabMetric} from '../src/modelLab/types';
import {labSchema,labExperiment} from './modelLabFixture';
import {APIError} from '../src/api';
import {definiteLabRejection} from '../src/modelLab/api';
import {artifactPath,pairedArtifacts,MAX_LAB_ARTIFACT_BYTES} from '../src/modelLab/artifacts';
import type {LabArtifact} from '../src/modelLab/types';

const metric=(change:Partial<LabMetric>={}):LabMetric=>({id:'heldout_loss',value:null,baseline:1,candidate:0,delta:-1,n:2,paired:true,status:'measured',ci95:null,...change});
it('never turns unknown/nonfinite measurements into zero or a comparable improvement',()=>{
 expect(metricValue(0)).toBe('0');
 for(const value of [null,undefined,NaN,Infinity,'0'])expect(metricValue(value)).toBe('Unmeasured');
 expect(metricDelta(metric())).toBe('-1');
 for(const change of [{paired:false},{paired:undefined},{n:0},{n:null},{baseline:null},{candidate:null},{delta:null}])expect(metricDelta(metric(change))).toBe('Not comparable');
});
it('labels uncertainty only for real paired samples with a valid interval',()=>{
 expect(metricInterval(metric())).toBe('Not estimated');
 expect(metricInterval(metric({ci95:[-2,0]}))).toBe('-2 to 0');
 for(const change of [{n:1},{n:null},{paired:false},{ci95:[1,-1] as [number,number]},{ci95:[NaN,0] as [number,number]}])expect(metricInterval(metric({ci95:[-2,0],...change}))).toBe('Not estimated');
 expect(metricDirection('lower_is_better')).toBe('Lower is better');expect(metricDirection('higher')).toBe('Higher is better');expect(metricDirection(undefined)).toBe('Direction not specified');
});
it('restores only a path-free status receipt for its exact account/workspace',()=>{
 const receipt={requestID:'request_abcdefghijklmnop',userID:'alice',workspaceID:'alpha'},raw=JSON.stringify(receipt);
 expect(restorePending(raw,'alice','alpha')).toEqual(receipt);expect(pendingKey('alice','alpha')).toBe('tulshe:submission:alice:alpha:model-lab');
 for(const value of [null,'{',JSON.stringify({...receipt,userID:'bob'}),JSON.stringify({...receipt,workspaceID:'beta'}),JSON.stringify({...receipt,body:{steps:1}}),JSON.stringify({...receipt,requestID:'../../secrets'})])expect(restorePending(value,'alice','alpha')).toBeNull();
});
it('polls active experiments and leaves all terminal results terminal',()=>{
 for(const state of ['queued','running','cancel_requested'])expect(activeExperiment(state)).toBe(true);
 for(const state of ['completed','failed','cancelled','blocked','rejected','expired'])expect(activeExperiment(state)).toBe(false);
});
it('compares only the selected versions and the identical held-out cohort',()=>{
 const experiment=labExperiment(),metric=experiment.metrics[0];expect(pairedMetricBound(experiment,metric)).toBe(true);
 for(const change of [{paired:false},{baseline_version_id:'other'},{candidate_version_id:'other'},{cohort_digest:'other'}])expect(pairedMetricBound(experiment,{...metric,...change})).toBe(false);
 expect(pairedMetricBound({...experiment,candidate_version_id:null},metric)).toBe(false);
});
it('requires complete server-declared bounds, a ready recipe and disjoint data before admission',()=>{
 const schema=labSchema();expect(labDraftError(schema,schema.defaults)).toBeNull();
 for(const change of [{rank:16},{steps:0},{learning_rate:NaN},{batch_size:0},{max_credits:501},{sample_count:8},{evaluation_seeds:[99]},{mode:'full'},{raw_path:'/private/data'}])expect(labDraftError(schema,{...schema.defaults,...change})).not.toBeNull();
 expect(labDraftError({...schema,datasets:schema.datasets.map(dataset=>({...dataset,train_eval_disjoint:false}))},schema.defaults)).toContain('held-out split');
 expect(labDraftError({...schema,bounds:{}},schema.defaults)).toContain('recipe');
});
it('distinguishes typed pre-admission refusal from an uncertain accepted experiment',()=>{
 for(const error of [new APIError(422,'model_lab_bounds','Rejected'),new APIError(503,'model_lab_runtime_unavailable','Rejected'),new APIError(503,'model_lab_dataset_changed','Rejected')])expect(definiteLabRejection(error)).toBe(true);
 for(const error of [new Error('network'),new APIError(500,'failed','Unknown'),new APIError(503,'gateway_failed','Unknown'),new APIError(403,'forbidden','Recheck identity'),new APIError(409,'idempotency_conflict','Unknown')])expect(definiteLabRejection(error)).toBe(false);
});
it('allows only bounded manifest-bound authenticated artifact paths',()=>{
 const artifact:LabArtifact={filename:'base-1.gif',size_bytes:100,sha256:'a'.repeat(64),mime_type:'image/gif',role:'preview',url:'/v1/model-lab/experiments/lab_1/artifacts/base-1.gif'};
 expect(artifactPath('lab_1',artifact)).toBe(artifact.url);
 for(const change of [{url:'https://external.test/image.gif'},{filename:'../secret'},{size_bytes:MAX_LAB_ARTIFACT_BYTES+1},{size_bytes:0},{sha256:'unknown'},{mime_type:'image/svg+xml'}])expect(artifactPath('lab_1',{...artifact,...change})).toBeNull();
});
it('pairs previews only for the identical sample and seed, preserving incomplete pairs as unpaired',()=>{
 const artifact:LabArtifact={filename:'base-1.gif',size_bytes:100,sha256:'a'.repeat(64),mime_type:'image/gif',role:'preview',url:'/v1/model-lab/experiments/lab_1/artifacts/base-1.gif',variant:'baseline',sample_id:'sample1',seed:42};
 const candidate={...artifact,filename:'candidate-1.gif',variant:'candidate'};
 expect(pairedArtifacts([artifact,candidate])).toHaveLength(1);
 expect(pairedArtifacts([artifact,{...candidate,seed:43}])).toEqual([]);
 expect(pairedArtifacts([artifact,{...candidate,sample_id:'sample2'}])).toEqual([]);
 expect(pairedArtifacts([artifact,{...candidate,mime_type:'application/json'}])).toEqual([]);
 expect(pairedArtifacts([artifact,candidate,{...candidate,filename:'other-candidate.gif'}])).toEqual([]);
});
