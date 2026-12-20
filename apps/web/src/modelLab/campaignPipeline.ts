export const PIPELINE_STAGES=['source','metric','rights','calibration_budget','cohort_power','matrix_freeze','native_activation','techniques','final_evaluation','release_decision'] as const;
export type PipelineStageID=typeof PIPELINE_STAGES[number];
export type PipelineBlocker={code:string;owner:'operator'|'developer'|'independent_reviewer';message:string;action:{kind:'view'|'manual';label:string;route?:string}};
export type PipelineStage={id:PipelineStageID;label:string;status:'blocked'|'available'|'complete'|'not_applicable';depends_on:PipelineStageID[];blockers:PipelineBlocker[];facts:Record<string,unknown>;evidence:{id:string;kind:string;digest:string}[]};
export type PipelineFamily={id:string;label:string;required:number;complete:number;status:'blocked'|'complete'};
export type CampaignPipeline={schema_version:'ltx-campaign-pipeline-readiness-v1';campaign_id:string;head_epoch:number;claim_scope:'canonical_metadata_preflight';admission_granted:false;release_qualified:false;stages:PipelineStage[];next_actions:(PipelineBlocker&{stage_id:PipelineStageID})[];matrix:{required_comparisons:number;registered_complete:number;missing_ids:string[];invalid_result_count:number;families:PipelineFamily[];repeats:Record<'R01'|'R02','blocked'|'complete'>};decision:{outcome:null|'improved'|'no_gain'|'inconclusive';required_path:null|'release'|'no_release';publication_recorded:boolean;no_release_recorded:boolean;closed_if_current_snapshot:boolean;release_qualified:false}};
const ID=/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/;
const SHA=/^[a-f0-9]{64}$/;
const text=(v:unknown,max=500):v is string=>typeof v==='string'&&v.length>0&&v.length<=max;
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const count=(v:unknown)=>typeof v==='number'&&Number.isSafeInteger(v)&&v>=0;
// These GET endpoints display metadata. A preflight link never submits work or
// carries authority to change the current campaign, budget or release decision.
export function isPipelineViewRoute(route:unknown):route is string{
 return typeof route==='string'&&route.length<=300&&/^\/v1\/model-lab\/curriculum\/campaigns\/[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}\/(?:source-reviews|assessments|execution|engineering)$/.test(route);
}
function blocker(v:unknown):v is PipelineBlocker{
 if(!object(v)||!text(v.code,160)||!ID.test(v.code)||!['operator','developer','independent_reviewer'].includes(v.owner as string)||!text(v.message,1000)||!object(v.action)||!['manual','view'].includes(v.action.kind as string)||!text(v.action.label,200))return false;
 return v.action.kind==='view'?isPipelineViewRoute(v.action.route):v.action.route===undefined;
}
function metadata(v:unknown,depth=0):boolean{
 if(depth>5)return false;
 if(v===null||typeof v==='boolean'||typeof v==='number'&&Number.isFinite(v)||typeof v==='string'&&v.length<=2000)return true;
 if(Array.isArray(v))return v.length<=128&&v.every(x=>metadata(x,depth+1));
 return object(v)&&Object.keys(v).length<=64&&Object.entries(v).every(([k,x])=>text(k,160)&&metadata(x,depth+1));
}
export function validateCampaignPipeline(value:unknown,scope?:{campaignID:string;headEpoch:number}):CampaignPipeline{
 const fail=()=>{throw new Error('The campaign prerequisite report cannot be verified. Refresh execution before using it.');};
 if(!object(value)||value.schema_version!=='ltx-campaign-pipeline-readiness-v1'||!text(value.campaign_id,160)||!ID.test(value.campaign_id)||!count(value.head_epoch)||value.head_epoch===0||scope&&(value.campaign_id!==scope.campaignID||value.head_epoch!==scope.headEpoch)||value.claim_scope!=='canonical_metadata_preflight'||value.admission_granted!==false||value.release_qualified!==false||!Array.isArray(value.stages)||value.stages.length!==PIPELINE_STAGES.length) return fail();
 for(const [i,stage]of value.stages.entries()){
  if(!object(stage)||stage.id!==PIPELINE_STAGES[i]||!text(stage.label,200)||!['blocked','available','complete','not_applicable'].includes(stage.status as string)||!Array.isArray(stage.depends_on)||stage.depends_on.some(d=>!PIPELINE_STAGES.slice(0,i).includes(d as PipelineStageID))||new Set(stage.depends_on).size!==stage.depends_on.length||!Array.isArray(stage.blockers)||stage.blockers.length>100||!stage.blockers.every(blocker)||stage.status==='complete'&&stage.blockers.length||stage.status==='blocked'&&!stage.blockers.length||!object(stage.facts)||!metadata(stage.facts)||!Array.isArray(stage.evidence)||stage.evidence.length>128||stage.evidence.some(e=>!object(e)||!text(e.id,160)||!ID.test(e.id)||!text(e.kind,160)||!ID.test(e.kind)||!text(e.digest,64)||!SHA.test(e.digest)))return fail();
 }
 if(!Array.isArray(value.next_actions)||value.next_actions.length>100||!value.next_actions.every(v=>object(v)&&PIPELINE_STAGES.includes(v.stage_id as PipelineStageID)&&blocker(v))||!object(value.matrix)||value.matrix.required_comparisons!==30||!count(value.matrix.registered_complete)||(value.matrix.registered_complete as number)>30||!Array.isArray(value.matrix.missing_ids)||value.matrix.missing_ids.length>30||value.matrix.missing_ids.some(v=>!text(v,160)||!ID.test(v))||new Set(value.matrix.missing_ids).size!==value.matrix.missing_ids.length||!metadata(value.matrix.families)||!metadata(value.matrix.repeats))return fail();
 const d=value.decision;
 if(!object(d)||![null,'improved','no_gain','inconclusive'].includes(d.outcome as string|null)||![null,'release','no_release'].includes(d.required_path as string|null)||typeof d.publication_recorded!=='boolean'||typeof d.no_release_recorded!=='boolean'||typeof d.closed_if_current_snapshot!=='boolean'||d.release_qualified!==false||d.required_path!==(d.outcome==='improved'?'release':d.outcome===null?null:'no_release')||d.publication_recorded&&d.no_release_recorded||d.closed_if_current_snapshot&&!d.publication_recorded&&!d.no_release_recorded)return fail();
 const base='/v1/model-lab/curriculum/campaigns/'+value.campaign_id+'/';
 const m=value.matrix,missingIDs=m.missing_ids as unknown[];
 if(!count(m.invalid_result_count)||missingIDs.length+(m.registered_complete as number)!==30||d.publication_recorded&&d.outcome!=='improved'||d.no_release_recorded&&!['no_gain','inconclusive'].includes(d.outcome as string)||d.closed_if_current_snapshot&&(m.invalid_result_count!==0||missingIDs.length!==0))return fail();
 if(!Array.isArray(m.families)||m.families.length!==10||m.families.some((f,i)=>!object(f)||f.id!==`T${i}`||!text(f.label,200)||!count(f.required)||f.required===0||!count(f.complete)||(f.complete as number)>(f.required as number)||!['blocked','complete'].includes(f.status as string)||f.status==='complete'&&f.complete!==f.required)||!object(m.repeats)||Object.keys(m.repeats).sort().join(',')!=='R01,R02'||Object.values(m.repeats).some(v=>!['blocked','complete'].includes(v as string)))return fail();
 if(d.closed_if_current_snapshot&&((m.families as PipelineFamily[]).some(f=>f.status!=='complete')||Object.values(m.repeats as object).some(v=>v!=='complete')))return fail();
 const stages=value.stages as PipelineStage[],actions=value.next_actions as CampaignPipeline['next_actions'];
 if([...stages.flatMap(s=>s.blockers),...actions].some(b=>b.action.kind==='view'&&!b.action.route?.startsWith(base))||actions.some(a=>!stages.find(s=>s.id===a.stage_id)?.blockers.some(b=>b.code===a.code&&b.owner===a.owner&&b.message===a.message&&b.action.kind===a.action.kind&&b.action.label===a.action.label&&b.action.route===a.action.route)))return fail();
 return value as CampaignPipeline;
}
