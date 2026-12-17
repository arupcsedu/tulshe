import {parseSSE} from './state';
import type {Asset,Capabilities,CreditWallet,Job,JobEvent,Project,Quote,QuoteRequest,Session} from './types';
const API=import.meta.env.VITE_API_URL??'';
export class APIError extends Error {constructor(public status:number, public code:string,message:string,public details?:Record<string,unknown>){super(message);}}
export function definiteAdmissionRejection(error:unknown):boolean {
  if(!(error instanceof APIError))return false;
  if(error.status>=400&&error.status<500&&![401,403,408].includes(error.status))return true;
  // These typed errors occur before the admission transaction creates a job.
  // An untyped server/gateway failure still requires same-key recovery.
  if(error.status===403&&['release_retired','route_suspended','private_namespace_denied'].includes(error.code))return true;
  return error.status===503&&['route_unavailable','capacity_unavailable','tokenizer_unavailable','release_retired','route_suspended','model_preparation_disabled','model_preparation_unavailable'].includes(error.code);
}
let csrfToken='';let workspaceID='';let userID='';let contextEpoch=0;
const archiveRequests=new Set<AbortController>();
function changeContext(){contextEpoch++;if(typeof window!=='undefined')window.dispatchEvent(new Event('tulshe:context'));for(const controller of archiveRequests)controller.abort(new APIError(409,'scope_changed','The account or workspace changed during export.'));}
export function requestContext(){return {userID,workspaceID};}
export function requestEpoch(){return contextEpoch;}
export function scopedTransfer(signal?:AbortSignal){const controller=new AbortController();const abort=()=>controller.abort(signal?.reason);signal?.addEventListener('abort',abort,{once:true});if(signal?.aborted)abort();archiveRequests.add(controller);return {controller,close(){signal?.removeEventListener('abort',abort);archiveRequests.delete(controller);}};}
export function apiURL(path:string){return path.startsWith('/')?API+path:path;}
export function setSession(session:Session|null){const next=session?.user.id??'';if(next!==userID)changeContext();csrfToken=session?.csrf_token??'';userID=next;}
export function setWorkspace(id:string){if(id!==workspaceID)changeContext();workspaceID=id;}
function apiProblem(status:number,body:unknown):APIError {
  const object=body&&typeof body==='object'?body as Record<string,unknown>:null;
  const detail=object?.error??object?.detail??body;
  const fields=detail&&typeof detail==='object'?detail as Record<string,unknown>:null;
  return new APIError(status,typeof fields?.code==='string'?fields.code:'request_failed',typeof fields?.message==='string'?fields.message:typeof detail==='string'?detail:'The request could not be completed.',fields?.details&&typeof fields.details==='object'?fields.details as Record<string,unknown>:undefined);
}
export const MAX_ACCOUNT_ARCHIVE_BYTES=512*1024*1024;
export async function downloadAccountArchive(signal?:AbortSignal):Promise<Blob>{
  const expected={...requestContext(),epoch:contextEpoch},controller=new AbortController();
  if(!expected.userID)throw new APIError(401,'unauthenticated','Sign in before exporting account data.');
  const abort=()=>controller.abort(signal?.reason);
  signal?.addEventListener('abort',abort,{once:true});if(signal?.aborted)abort();
  archiveRequests.add(controller);
  const deadline=setTimeout(()=>controller.abort(new APIError(408,'account_export_timeout','Account export timed out. Try again.')),150000);
  let response:Response|undefined,reader:ReadableStreamDefaultReader<Uint8Array>|undefined;
  const current=()=>{controller.signal.throwIfAborted();if(expected.epoch!==contextEpoch)throw new APIError(409,'scope_changed','The account or workspace changed during export.');};
  const cancelBody=()=>{void reader?.cancel(controller.signal.reason).catch(()=>{});};
  controller.signal.addEventListener('abort',cancelBody,{once:true});
  try{
    current();response=await fetch(API+'/v1/account/export/archive',{credentials:'include',cache:'no-store',headers:{'X-Workspace-ID':expected.workspaceID},signal:controller.signal});current();
    if(!response.ok){
      const chunks:Uint8Array[]=[];let size=0;
      if(response.body){reader=response.body.getReader();while(size<65536){const {done,value}=await reader.read();current();if(done)break;const part=value.subarray(0,65536-size);chunks.push(part);size+=part.byteLength;}}
      const bytes=new Uint8Array(size);let offset=0;for(const part of chunks){bytes.set(part,offset);offset+=part.byteLength;}
      let body:unknown;try{body=JSON.parse(new TextDecoder().decode(bytes));}catch{body={};}
      throw apiProblem(response.status,body);
    }
    if(response.status!==200||response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase()!=='application/zip')throw new APIError(502,'invalid_archive','The server did not return a ZIP archive. Try again.');
    const declared=response.headers.get('Content-Length');
    if(declared!==null&&(!/^\d+$/.test(declared)||!Number.isSafeInteger(Number(declared))))throw new APIError(502,'invalid_archive','The archive size could not be validated. Try again.');
    if(declared!==null&&Number(declared)>MAX_ACCOUNT_ARCHIVE_BYTES)throw new APIError(413,'data_export_too_large','Export one workspace or project at a time; this archive exceeds512MiB.');
    if(!response.body)throw new APIError(502,'invalid_archive','The account archive was empty. Try again.');
    reader=response.body.getReader();const chunks:Uint8Array<ArrayBuffer>[]=[];const prefix=new Uint8Array(4);let prefixSize=0,size=0;
    while(true){const {done,value}=await reader.read();current();if(done)break;size+=value.byteLength;if(size>MAX_ACCOUNT_ARCHIVE_BYTES)throw new APIError(413,'data_export_too_large','Export one workspace or project at a time; this archive exceeds512MiB.');for(let i=0;i<value.byteLength&&prefixSize<4;i++)prefix[prefixSize++]=value[i];chunks.push(value as Uint8Array<ArrayBuffer>);}
    if(size<4||prefix[0]!==80||prefix[1]!==75||!((prefix[2]===3&&prefix[3]===4)||(prefix[2]===5&&prefix[3]===6)))throw new APIError(502,'invalid_archive','The downloaded file was not a valid ZIP archive. Try again.');
    if(declared!==null&&(!response.headers.get('Content-Encoding')||response.headers.get('Content-Encoding')==='identity')&&Number(declared)!==size)throw new APIError(502,'incomplete_archive','The archive download was incomplete. Try again.');
    current();return new Blob(chunks,{type:'application/zip'});
  }finally{
    clearTimeout(deadline);signal?.removeEventListener('abort',abort);controller.signal.removeEventListener('abort',cancelBody);archiveRequests.delete(controller);
    if(reader){void reader.cancel().catch(()=>{});reader.releaseLock();}else if(response?.body){void response.body.cancel().catch(()=>{});}
  }
}
export async function request<T>(path:string, options:RequestInit={}):Promise<T>{
  const expected=requestContext(),origin=contextEpoch;
  const headers=new Headers(options.headers);
  if(workspaceID)headers.set('X-Workspace-ID',workspaceID);
  if(options.body && !(options.body instanceof Blob))headers.set('Content-Type','application/json');
  if(options.method && !['GET','HEAD'].includes(options.method))headers.set('X-CSRF-Token',csrfToken);
  const response=await fetch(API+path,{...options,headers,credentials:'include',cache:'no-store',signal:options.signal??AbortSignal.timeout(30000)});
  if(origin!==contextEpoch||expected.userID!==userID||expected.workspaceID!==workspaceID)throw new APIError(409,'scope_changed','The account or workspace changed during this request.');
  if(!response.ok)throw apiProblem(response.status,await response.json().catch(()=>({})));
  if(response.status===204)return undefined as T;
  return response.json();
}
export async function allPages<T>(path:string):Promise<{items:T[]}>{const context=requestContext();const items:T[]=[];let cursor:string|null=null;const seen=new Set<string>();do{const page:{items:T[];next_cursor?:string|null}=await request<{items:T[];next_cursor?:string|null}>(path+(path.includes('?')?'&':'?')+'limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''));if(requestContext().userID!==context.userID||requestContext().workspaceID!==context.workspaceID)throw new APIError(409,'scope_changed','The workspace changed while loading its history.');items.push(...page.items);cursor=page.next_cursor??null;if(cursor&&seen.has(cursor))throw new Error('History cursor did not advance.');if(cursor)seen.add(cursor);}while(cursor);return {items};}
export const api={
  me:()=>request<Session>('/v1/me'),
  login:(user_id:string)=>request<Session>('/v1/auth/dev-session',{method:'POST',body:JSON.stringify({user_id})}),
  logout:()=>{changeContext();return request<void>('/v1/auth/logout',{method:'POST'});},
  capabilities:()=>request<Capabilities>('/v1/capabilities'),
  prepareModel:(capability_id:string,key:string)=>request<import('../../../sdk/typescript').ModelPreparation>('/v1/model-preparations',{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify({capability_id})}),
  modelPreparation:(id:string)=>request<import('../../../sdk/typescript').ModelPreparation>('/v1/model-preparations/'+encodeURIComponent(id)),
  imageReferenceCopy:(id:string,key:string)=>request<Asset>('/v1/assets/'+encodeURIComponent(id)+'/image-reference-copy',{method:'POST',headers:{'Idempotency-Key':key},body:'{}'}),
  referenceCopy:(id:string,key:string)=>request<Asset>('/v1/assets/'+encodeURIComponent(id)+'/reference-copy',{method:'POST',headers:{'Idempotency-Key':key},body:'{}'}),
  projects:()=>allPages<Project>('/v1/projects?include_archived=true'),
  createProject:(name:string)=>request<Project>('/v1/projects',{method:'POST',body:JSON.stringify({name})}),
  jobs:()=>allPages<Job>('/v1/jobs'),
  job:(id:string)=>request<Job>('/v1/jobs/'+encodeURIComponent(id)),
  jobDraft:(id:string)=>request<import('../../../sdk/typescript').JobDraft>('/v1/jobs/'+encodeURIComponent(id)+'/draft'),
  quote:(project_id:string,capability_id:string,prompt:string,parameters:Record<string,unknown>,asset_ids:string[]=[],consent?:import('../../../sdk/typescript').Consent,routing?:Pick<QuoteRequest,'mode_group'|'task_type'|'difficulty'|'selection'>,input?:Omit<QuoteRequest['input'],'prompt'|'asset_ids'>,parent_job_id?:string,videoPlan?:{video_plan_id:string;video_approval_id:string},conversation?:{chat_id:string;chat_turn_id:string})=>request<Quote>('/v1/quotes',{method:'POST',body:JSON.stringify({project_id,capability_id,input:{prompt,asset_ids,...input},parameters,consent,...routing,...(parent_job_id?{parent_job_id}:{}),...videoPlan,...conversation})}),
  submit:(quote_id:string,key:string)=>request<Job>('/v1/jobs',{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify({quote_id})}),
  cancel:(id:string)=>request<Job>(`/v1/jobs/${encodeURIComponent(id)}/cancel`,{method:'POST',body:'{}'}),
  stop:(id:string)=>request<Job>(`/v1/jobs/${encodeURIComponent(id)}/stop`,{method:'POST',body:'{}'}),
  credits:()=>request<CreditWallet>('/v1/billing/credits'),
  asset:(id:string)=>request<Asset>(`/v1/assets/${encodeURIComponent(id)}`),
  assetLink:(id:string)=>request<{url:string;expires_at:string}>(`/v1/assets/${encodeURIComponent(id)}/download`),
  exportAccount:()=>request<unknown>('/v1/account/export'),
  deleteAccount:()=>request<void>('/v1/account',{method:'DELETE'}),
};
export async function streamJob(id:string,cursor:string,onEvent:(event:JobEvent)=>void,signal:AbortSignal,onOpen=()=>{}):Promise<void>{
  const headers=new Headers({'X-Workspace-ID':workspaceID});if(cursor)headers.set('Last-Event-ID',String(cursor));
  const response=await fetch(`${API}/v1/jobs/${encodeURIComponent(id)}/events`,{credentials:'include',cache:'no-store',headers,signal});
  if(!response.ok)throw new APIError(response.status,'stream_unavailable','Live updates paused. Recovering from job status.');
  if(!response.body)throw new Error('Streaming is unavailable.');
  onOpen();
  const reader=response.body.getReader();const decoder=new TextDecoder();let buffer='';
  try{while(true){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});if(buffer.length>1048576)throw new Error('Live update is too large. Recovering from job status.');buffer=buffer.replace(/\r\n/g,'\n');let split:number;while((split=buffer.indexOf('\n\n'))!==-1){const event=parseSSE(buffer.slice(0,split));buffer=buffer.slice(split+2);if(event)onEvent(event);}}}finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
}
