import {parseSSE} from './state';
import type {Asset,Capabilities,CreditWallet,Job,JobEvent,Project,Quote,QuoteRequest,Session} from './types';
const API=import.meta.env.VITE_API_URL??'';
export class APIError extends Error {constructor(public status:number, public code:string,message:string){super(message);}}
let csrfToken='';let workspaceID='';
export function setSession(session:Session|null){csrfToken=session?.csrf_token??'';}
export function setWorkspace(id:string){workspaceID=id;}
export async function request<T>(path:string, options:RequestInit={}):Promise<T>{
  const headers=new Headers(options.headers);
  if(workspaceID)headers.set('X-Workspace-ID',workspaceID);
  if(options.body && !(options.body instanceof Blob))headers.set('Content-Type','application/json');
  if(options.method && !['GET','HEAD'].includes(options.method))headers.set('X-CSRF-Token',csrfToken);
  const response=await fetch(API+path,{...options,headers,credentials:'include',cache:'no-store',signal:options.signal??AbortSignal.timeout(30000)});
  if(!response.ok){const body=await response.json().catch(()=>({})); const detail=body.error??body.detail??body;throw new APIError(response.status,typeof detail==='object'?detail.code??'request_failed':'request_failed',typeof detail==='object'?detail.message??'The request could not be completed.':String(detail));}
  if(response.status===204)return undefined as T;
  return response.json();
}
export const api={
  me:()=>request<Session>('/v1/me'),
  login:(user_id:string)=>request<Session>('/v1/auth/dev-session',{method:'POST',body:JSON.stringify({user_id})}),
  logout:()=>request<void>('/v1/auth/logout',{method:'POST'}),
  capabilities:()=>request<Capabilities>('/v1/capabilities'),
  projects:()=>request<{items:Project[]}>('/v1/projects'),
  createProject:(name:string)=>request<Project>('/v1/projects',{method:'POST',body:JSON.stringify({name})}),
  jobs:()=>request<{items:Job[]}>('/v1/jobs'),
  job:(id:string)=>request<Job>('/v1/jobs/'+encodeURIComponent(id)),
  quote:(project_id:string,capability_id:string,prompt:string,parameters:Record<string,unknown>,asset_ids:string[]=[],consent?:import('../../../sdk/typescript').Consent,routing?:Pick<QuoteRequest,'mode_group'|'difficulty'|'selection'>)=>request<Quote>('/v1/quotes',{method:'POST',body:JSON.stringify({project_id,capability_id,input:{prompt,asset_ids},parameters,consent,...routing})}),
  submit:(quote_id:string,key:string)=>request<Job>('/v1/jobs',{method:'POST',headers:{'Idempotency-Key':key},body:JSON.stringify({quote_id})}),
  cancel:(id:string)=>request<Job>(`/v1/jobs/${encodeURIComponent(id)}/cancel`,{method:'POST',body:'{}'}),
  stop:(id:string)=>request<Job>(`/v1/jobs/${encodeURIComponent(id)}/stop`,{method:'POST',body:'{}'}),
  credits:()=>request<CreditWallet>('/v1/billing/credits'),
  asset:(id:string)=>request<Asset>(`/v1/assets/${encodeURIComponent(id)}`),
  assetLink:(id:string)=>request<{url:string;expires_at:string}>(`/v1/assets/${encodeURIComponent(id)}/download`),
  exportAccount:()=>request<unknown>('/v1/account/export'),
  deleteAccount:()=>request<void>('/v1/account',{method:'DELETE'}),
};
export async function streamJob(id:string,cursor:string,onEvent:(event:JobEvent)=>void,signal:AbortSignal):Promise<void>{
  const headers=new Headers({'X-Workspace-ID':workspaceID});if(cursor)headers.set('Last-Event-ID',String(cursor));
  const response=await fetch(`${API}/v1/jobs/${encodeURIComponent(id)}/events`,{credentials:'include',cache:'no-store',headers,signal});
  if(!response.ok)throw new APIError(response.status,'stream_unavailable','Live updates paused. Recovering from job status.');
  if(!response.body)throw new Error('Streaming is unavailable.');
  const reader=response.body.getReader();const decoder=new TextDecoder();let buffer='';
  try{while(true){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});buffer=buffer.replace(/\r\n/g,'\n');let split:number;while((split=buffer.indexOf('\n\n'))!==-1){const event=parseSSE(buffer.slice(0,split));buffer=buffer.slice(split+2);if(event)onEvent(event);}}}finally{reader.releaseLock();}
}
export async function uploadFile(file:File,project_id:string,onStatus:(status:string)=>void,limits?:Capabilities['uploads']):Promise<Asset>{
  if(!limits)throw new Error('Upload settings are loading. Try again once the model catalog is ready.');
  if(file.size>limits.max_size_bytes)throw new Error(`Choose a file no larger than ${Math.floor(limits.max_size_bytes/1024/1024)} MiB.`);
  if(!limits.allowed_mime_types.includes(file.type))throw new Error('This file type is not supported by the current upload service.');
  onStatus('Checking file');
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer()))).map(b=>b.toString(16).padStart(2,'0')).join('');
  const reserved=await request<import('../../../sdk/typescript').UploadReservation>('/v1/assets/uploads',{method:'POST',body:JSON.stringify({project_id,filename:file.name,mime_type:file.type||'application/octet-stream',size_bytes:file.size,sha256:digest})});
  onStatus('Uploading');
  const response=await fetch(reserved.upload_url.startsWith('/')?API+reserved.upload_url:reserved.upload_url,{method:'PUT',body:file,headers:{'Content-Type':file.type||'application/octet-stream'},credentials:'omit'});
  if(!response.ok)throw new Error('Upload interrupted. Retry this file.');
  onStatus('Scanning');
  return request<Asset>(`/v1/assets/${encodeURIComponent(reserved.asset.id)}/complete`,{method:'POST',body:JSON.stringify({sha256:digest})});
}
