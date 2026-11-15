import type {Job, JobEvent, Quote} from './types';
import {reportedProgress} from './progress';
export const terminal = (state:string) => ['completed','partial','failed','cancelled'].includes(state);
export const stateCopy:Record<string,string> = {queued:'In the queue',processing:'Creating',validating:'Checking the result',completed:'Ready',partial:'Partial result',failed:'Could not finish',cancelled:'Cancelled'};
export function quoteExpired(quote:Quote, now=Date.now()):boolean {const expiry=new Date(quote.expires_at).getTime();return !Number.isFinite(expiry)||expiry<=now;}
export function applyEvent(job:Job,event:JobEvent):Job {
  const last=Number(job.event_cursor?.split(':').pop()??0);
  if(event.sequence<=last || event.job_id!==job.id)return job;
  const next={...job,event_cursor:event.id};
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
  try{const parsed=JSON.parse(data.join('\n'));return {id,job_id:id.slice(0,id.lastIndexOf(':')),sequence:Number(id.split(':').pop()),type:type as JobEvent['type'],created_at:'',data:parsed.data??parsed};}catch{return null;}
}
