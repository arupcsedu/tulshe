export interface PhaseTiming {
 phase:'agent'|'media';label:string;role:string|null;variant:'baseline'|'candidate'|null;
 status:'measured'|'pending'|'unavailable';wall_seconds:number|null;scope:string;budget_qualified:false;
}
export interface PhaseTimingSummary {
 schema_version:'tulshe-model-lab-phase-summary-v1';status:'recorded'|'unrecorded';records:PhaseTiming[];
 quality_qualified:false;gpu_busy_measured:false;operating_cost_measured:false;
}
const object=(value:unknown):value is Record<string,unknown>=>value!==null&&typeof value==='object'&&!Array.isArray(value);
const text=(value:unknown,maximum:number):value is string=>typeof value==='string'&&value.trim().length>0&&value.length<=maximum;
const scopes={media:'one_video_request_with_ordinary_moderation_and_cleanup',agent:'one_canonical_model_agent_call_with_cleanup'} as const;
export function phaseTimings(value:unknown):PhaseTimingSummary {
 if(!object(value)||value.schema_version!=='tulshe-model-lab-phase-summary-v1'
  ||!['recorded','unrecorded'].some(status=>value.status===status)||!Array.isArray(value.records)||value.records.length>11
  ||['quality_qualified','gpu_busy_measured','operating_cost_measured'].some(key=>value[key]!==false)
  ||(value.status==='unrecorded')!==(value.records.length===0))throw new Error('Recorded execution timing is unavailable or unsupported.');
 for(const row of value.records){
  if(!object(row)||!['agent','media'].some(phase=>row.phase===phase)||!text(row.label,200)||!text(row.scope,240)
   ||row.scope!==scopes[row.phase as keyof typeof scopes]
   ||!['measured','pending','unavailable'].some(status=>row.status===status)||row.budget_qualified!==false
   ||(row.phase==='agent'?(!text(row.role,120)||row.variant!==null):(row.role!==null||!['baseline','candidate'].some(variant=>row.variant===variant)))
   ||(row.status==='measured'?(typeof row.wall_seconds!=='number'||!Number.isFinite(row.wall_seconds)||row.wall_seconds<=0||row.wall_seconds>7200):row.wall_seconds!==null)){
   throw new Error('Recorded execution timing is unavailable or unsupported.');
  }
 }
 return value as unknown as PhaseTimingSummary;
}
