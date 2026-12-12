import type {Job,JobActivity,Source} from '../../../sdk/typescript';
import {sha256UTF8} from './registeredJSON';
import {validWorkspaceSource} from './workspaceDocuments';
import {availabilityInstant} from './availability';

const required=['id','sequence','agent','label','status','summary'];
const allowed=new Set([...required,'tool_name','source_ids','decision_summary']);
const text=(value:unknown,maximum:number):value is string=>typeof value==='string'&&value.trim().length>0
 &&Array.from(value).length<=maximum&&!/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\ud800-\udfff]/u.test(value);
export function reportedActivity(value:unknown):JobActivity|null {
 if(!value||typeof value!=='object'||Array.isArray(value))return null;
 const row=value as Record<string,unknown>;
 if(required.some(key=>!Object.hasOwn(row,key))||Object.keys(row).some(key=>!allowed.has(key))
  ||!text(row.id,80)||!Number.isSafeInteger(row.sequence)||(row.sequence as number)<1
  ||!text(row.agent,64)||!text(row.label,80)||!['planned','running','completed','failed'].includes(String(row.status))
  ||!text(row.summary,800)||row.tool_name!==undefined&&!text(row.tool_name,80)
  ||row.decision_summary!==undefined&&!text(row.decision_summary,800)
  ||row.source_ids!==undefined&&(!Array.isArray(row.source_ids)||row.source_ids.length>10
   ||row.source_ids.some(id=>!text(id,160))||new Set(row.source_ids).size!==row.source_ids.length))return null;
 return {id:row.id,sequence:row.sequence as number,agent:row.agent,label:row.label,status:row.status as JobActivity['status'],summary:row.summary,
  ...(row.tool_name!==undefined?{tool_name:row.tool_name as string}:{}),...(row.source_ids!==undefined?{source_ids:[...row.source_ids as string[]]}:{}),
  ...(row.decision_summary!==undefined?{decision_summary:row.decision_summary as string}:{})};
}
export function recordedActivities(value:unknown):JobActivity[] {
 if(!Array.isArray(value)||value.length>64)return [];
 const byID=new Map<string,JobActivity>();
 for(const valueRow of value){const row=reportedActivity(valueRow);if(row&&(!byID.has(row.id)||byID.get(row.id)!.sequence<row.sequence))byID.set(row.id,row);}
 return [...byID.values()].sort((left,right)=>left.sequence-right.sequence);
}
export function mergeActivities(current:unknown,updates:unknown):JobActivity[] {
 const byID=new Map(recordedActivities(current).map(row=>[row.id,row]));
 for(const row of recordedActivities(updates)){if(!byID.has(row.id)||byID.get(row.id)!.sequence<row.sequence)byID.set(row.id,row);}
 return [...byID.values()].sort((left,right)=>left.sequence-right.sequence).slice(-64);
}
const hiddenErrors=new Set(['job_content_expired','result_withdrawn','text_profile_withdrawn','safety_blocked','safety_review_required','safety_not_released']);
export function activityHidden(job:Pick<Job,'error'>&Partial<Pick<Job,'state'|'document_source_expires_at'>>,now=Date.now()):boolean {
 if(hiddenErrors.has(job.error?.code??'')||['failed','cancelled'].includes(job.state??''))return true;
 if(job.document_source_expires_at!==undefined){const deadline=availabilityInstant(job.document_source_expires_at);return deadline===null||deadline<=BigInt(now)*1000n;}
 return false;
}
export function jobActivities(job:Job):JobActivity[]{return activityHidden(job)?[]:recordedActivities(job.agent_activity);}
export function activitySources(job:Job):Source[]{
 if(activityHidden(job))return [];
 const sources=job.result?.report?.sources;
 if(!Array.isArray(sources)||sources.length>128)return [];
 return sources.filter(source=>source&&text(source.id,160)&&sources.filter(other=>other?.id===source.id).length===1
  &&text(source.title,2000)&&text(source.passage,1048576)&&/^[a-f0-9]{64}$/.test(source.digest??'')
  &&sha256UTF8(source.passage)===source.digest&&(source.source_kind!=='workspace_text'||validWorkspaceSource(source)));
}
export const activityStatus=(status:JobActivity['status'])=>({planned:'Planned',running:'In progress',completed:'Completed',failed:'Could not finish'})[status];
