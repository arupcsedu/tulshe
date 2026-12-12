import type {Job, JobEvent, Quote} from './types';
import {reportedProgress} from './progress';
import {activityHidden,mergeActivities,reportedActivity,recordedActivities} from './agentActivity';
export const terminal = (state:string) => ['completed','partial','failed','cancelled'].includes(state);
export const stateCopy:Record<string,string> = {queued:'In the queue',processing:'Creating',validating:'Checking the result',completed:'Ready',partial:'Partial result',failed:'Could not finish',cancelled:'Cancelled'};
export function quoteExpired(quote:Quote, now=Date.now()):boolean {const expiry=new Date(quote.expires_at).getTime();return !Number.isFinite(expiry)||expiry<=now;}
export function applyEvent(job:Job,event:JobEvent):Job {
  const last=cursorSequence(job);
  if(!Number.isSafeInteger(event.sequence)||event.sequence<1||event.sequence<=last||event.job_id!==job.id||event.id!==`${job.id}:${event.sequence}`)return job;
  const next={...job,event_cursor:event.id};
  if(activityHidden(job))return next;
  if(event.type==='activity'){
    const activity=reportedActivity(event.data.activity);
    if(activity?.sequence===event.sequence)next.agent_activity=mergeActivities(job.agent_activity,[activity]);
    return next;
  }
  if(terminal(job.state))return next;
  if(!['state','token','progress','usage','result','error','snapshot','terminal'].includes(event.type))return next;
  const d=event.data;
  if(event.type==='token')next.output_text=job.output_text+String(d.token??d.delta??d.text??'');
  if(typeof d.state==='string')next.state=d.state as Job['state'];
  if(typeof d.charge_state==='string')next.charge_state=d.charge_state as Job['charge_state'];
  if(typeof d.reconciling==='boolean')next.reconciling=d.reconciling;
  if(event.type==='progress'){const progress=reportedProgress(d.progress);if(progress)next.progress=progress;}
  return next;
}
export function cursorSequence(job:Pick<Job,'id'|'event_cursor'>):number {
 const raw=job.event_cursor?.slice(job.id.length+1);
 return job.event_cursor?.startsWith(job.id+':')&&/^(?:0|[1-9]\d*)$/.test(raw)&&Number.isSafeInteger(Number(raw))?Number(raw):0;
}
export function mergeJobSnapshot(current:Job|null,incoming:Job):Job {
 if(activityHidden(incoming)){
  if(current?.id===incoming.id&&terminal(current.state))return {...current,error:incoming.error,result:null,output_text:'',agent_activity:[],
   event_cursor:cursorSequence(incoming)>cursorSequence(current)?incoming.event_cursor:current.event_cursor,
   ...(incoming.document_source_expires_at!==undefined?{document_source_expires_at:incoming.document_source_expires_at}:{})};
  return {...incoming,agent_activity:[]};
 }
 if(!current||current.id!==incoming.id)return {...incoming,agent_activity:recordedActivities(incoming.agent_activity)};
 const published=['completed','partial'].includes(incoming.state)&&incoming.error===null;
 // Required-safety release may follow hidden SSE events at the same cursor.
 // A fresh canonical published snapshot is the authority for releasing it.
 if(activityHidden(current)){
  const reviewRelease=current.state==='validating'&&current.error?.code==='safety_review_required'
   &&!activityHidden({...current,error:null})&&published;
  if(!reviewRelease)return current;
 }
 if(cursorSequence(incoming)<cursorSequence(current))return current;
 if(terminal(current.state)&&!terminal(incoming.state))return current;
 // Canonical omission is authoritative: an endpoint can hide intermediate or
 // revoked activity without fabricating an event or preserving stale evidence.
 return {...incoming,agent_activity:incoming.agent_activity===undefined?[]:recordedActivities(incoming.agent_activity)};
}
export function safeSourceURL(raw:string):string|null {
  try {const u=new URL(raw);return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:null;}catch{return null;}
}
export function parseSSE(block:string):JobEvent|null {
  let id='',type='state';const data:string[]=[];
  for(const line of block.split(/\r?\n/)) {
    if(line.startsWith('id:'))id=line.slice(3).trim();
    if(line.startsWith('event:'))type=line.slice(6).trim();
    if(line.startsWith('data:'))data.push(line.slice(5).trimStart());
  }
  if(!id||!data.length)return null;
  const split=id.lastIndexOf(':'),job_id=id.slice(0,split),raw=id.slice(split+1),sequence=Number(raw);
  if(split<1||job_id.length>160||job_id.includes(':')||/[\u0000-\u0020\u007f]/.test(job_id)||!/^\d+$/.test(raw)||raw!==String(sequence)||!Number.isSafeInteger(sequence)||sequence<1)return null;
  try{const parsed=JSON.parse(data.join('\n'));const value=parsed.data??parsed;if(!value||typeof value!=='object'||Array.isArray(value))return null;return {id,job_id,sequence,type:type as JobEvent['type'],created_at:typeof parsed.created_at==='string'?parsed.created_at:'',data:value};}catch{return null;}
}
