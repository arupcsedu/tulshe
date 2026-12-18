import type {LabBounds,LabExperiment,LabMetric,LabPending,LabSchema} from './types';
export const pendingKey=(user:string,workspace:string)=>`tulshe:submission:${user}:${workspace}:model-lab`;
export function restorePending(raw:string|null,userID:string,workspaceID:string):LabPending|null {
 try{const value=JSON.parse(raw??'null');return value&&Object.keys(value).sort().join(',')==='requestID,userID,workspaceID'&&value.userID===userID&&value.workspaceID===workspaceID&&typeof value.requestID==='string'&&/^[A-Za-z0-9_-]{16,128}$/.test(value.requestID)?value:null;}catch{return null;}
}
export const finite=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value);
export function metricValue(value:unknown,unit?:string):string {return finite(value)?new Intl.NumberFormat(undefined,{maximumFractionDigits:5}).format(value)+(unit?' '+unit:''):'Unmeasured';}
export function metricInterval(metric:LabMetric):string {
 if(metric.paired!==true||!finite(metric.n)||metric.n<2)return 'Not estimated';
 const ci=metric.ci95,low=Array.isArray(ci)?ci[0]:ci?.low,high=Array.isArray(ci)?ci[1]:ci?.high;
 return finite(low)&&finite(high)&&low<=high?`${metricValue(low)} to ${metricValue(high)}`:'Not estimated';
}
export function metricDirection(value:unknown):string {
 if(['lower','lower_is_better'].includes(String(value)))return 'Lower is better';
 if(['higher','higher_is_better'].includes(String(value)))return 'Higher is better';
 return typeof value==='string'?value.replaceAll('_',' '):'Direction not specified';
}
export function metricDelta(metric:LabMetric):string {
 // A difference needs paired observations; missing values never become zero.
 return metric.paired===true&&finite(metric.baseline)&&finite(metric.candidate)&&finite(metric.delta)&&finite(metric.n)&&metric.n>0?metricValue(metric.delta):'Not comparable';
}
export function pairedMetricBound(experiment:LabExperiment,metric:LabMetric):boolean {
 const evaluation=experiment.config.evaluation as {cohort_digest?:string}|undefined;
 return metric.paired===true&&!!experiment.candidate_version_id&&metric.baseline_version_id===experiment.baseline_version_id
  &&metric.candidate_version_id===experiment.candidate_version_id&&!!evaluation?.cohort_digest&&metric.cohort_digest===evaluation.cohort_digest;
}
export function experimentParameters(experiment:LabExperiment):Record<string,unknown> {
 const value=experiment.config.parameters;return value&&typeof value==='object'&&!Array.isArray(value)?value as Record<string,unknown>:{};
}
export function labDraftError(schema:LabSchema,draft:Record<string,unknown>):string|null {
 const expected=Object.keys(schema.defaults);
 if(Object.keys(draft).length!==expected.length||Object.keys(draft).some(key=>!expected.includes(key)))return 'Refresh the supported experiment configuration before starting.';
 const modes=schema.bounds.modes as Array<{id:string;available:boolean}>|undefined;
 if(!['lora','reference_lora'].includes(String(draft.mode))||!Array.isArray(modes)||!modes.some(mode=>mode.id===draft.mode&&mode.available===true))return 'The selected training recipe is unavailable.';
 const dataset=schema.datasets.find(value=>value.id===draft.dataset_id);
 if(!dataset?.ready||!dataset.train_eval_disjoint)return 'The selected dataset is not ready with an isolated held-out split.';
 for(const key of expected){
  if(['mode','dataset_id'].includes(key))continue;
  const value=draft[key],limits=schema.bounds[key] as LabBounds|undefined;
  if(!limits||typeof limits!=='object')return 'The server has not declared bounds for '+key.replaceAll('_',' ')+'.';
  if(key==='evaluation_seeds'){
   if(!Array.isArray(value)||!value.length||value.some(seed=>!Number.isSafeInteger(seed)))return 'Choose the declared paired evaluation seeds.';
  }else if(!finite(value)||key!=='learning_rate'&&!Number.isSafeInteger(value))return 'Use a finite supported value for '+key.replaceAll('_',' ')+'.';
  if(limits.options&&!limits.options.some(option=>JSON.stringify(option)===JSON.stringify(value))||finite(limits.min)&&(!finite(value)||value<limits.min)||finite(limits.max)&&(!finite(value)||value>limits.max))return 'The requested '+key.replaceAll('_',' ')+' exceeds the supported pilot bounds.';
 }
 return null;
}
export const activeExperiment=(state:string)=>!['completed','failed','cancelled','blocked','rejected','expired'].includes(state);
export function readable(value:unknown):string {if(value===null||value===undefined)return 'Not recorded';if(typeof value==='string')return value.replaceAll('_',' ');return JSON.stringify(value,null,2);}
