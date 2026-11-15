import {parseSSE} from './state';
import type {Asset,Capabilities,CreditWallet,Job,JobEvent,Project,Quote,QuoteRequest,Session} from './types';
const API=import.meta.env.VITE_API_URL??'';
export class APIError extends Error {constructor(public status:number, public code:string,message:string){super(message);}}
let csrfToken='';let workspaceID='';let userID='';
export function requestContext(){return {userID,workspaceID};}
export function apiURL(path:string){return path.startsWith('/')?API+path:path;}
export function setSession(session:Session|null){csrfToken=session?.csrf_token??'';userID=session?.user.id??'';}
export function setWorkspace(id:string){workspaceID=id;}
export async function request<T>(path:string, options:RequestInit={}):Promise<T>{
  const expected=requestContext();
  const headers=new Headers(options.headers);
  if(workspaceID)headers.set('X-Workspace-ID',workspaceID);
  if(options.body && !(options.body instanceof Blob))headers.set('Content-Type','application/json');
  if(options.method && !['GET','HEAD'].includes(options.method))headers.set('X-CSRF-Token',csrfToken);
  const response=await fetch(API+path,{...options,headers,credentials:'include',cache:'no-store',signal:options.signal??AbortSignal.timeout(30000)});
  if(expected.userID!==userID||expected.workspaceID!==workspaceID)throw new APIError(409,'scope_changed','The account or workspace changed during this request.');
  if(!response.ok){const body=await response.json().catch(()=>({})); const detail=body.error??body.detail??body;throw new APIError(response.status,typeof detail==='object'?detail.code??'request_failed':'request_failed',typeof detail==='object'?detail.message??'The request could not be completed.':String(detail));}
  if(response.status===204)return undefined as T;
  return response.json();
}
export async function allPages<T>(path:string):Promise<{items:T[]}>{const context=requestContext();const items:T[]=[];let cursor:string|null=null;const seen=new Set<string>();do{const page:{items:T[];next_cursor?:string|null}=await request<{items:T[];next_cursor?:string|null}>(path+(path.includes('?')?'&':'?')+'limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''));if(requestContext().userID!==context.userID||requestContext().workspaceID!==context.workspaceID)throw new APIError(409,'scope_changed','The workspace changed while loading its history.');items.push(...page.items);cursor=page.next_cursor??null;if(cursor&&seen.has(cursor))throw new Error('History cursor did not advance.');if(cursor)seen.add(cursor);}while(cursor);return {items};}
export const api={
  me:()=>request<Session>('/v1/me'),
  login:(user_id:string)=>request<Session>('/v1/auth/dev-session',{method:'POST',body:JSON.stringify({user_id})}),
  logout:()=>request<void>('/v1/auth/logout',{method:'POST'}),
  capabilities:()=>request<Capabilities>('/v1/capabilities'),
  projects:()=>allPages<Project>('/v1/projects?include_archived=true'),
  createProject:(name:string)=>request<Project>('/v1/projects',{method:'POST',body:JSON.stringify({name})}),
  jobs:()=>allPages<Job>('/v1/jobs'),
  job:(id:string)=>request<Job>('/v1/jobs/'+encodeURIComponent(id)),
  quote:(project_id:string,capability_id:string,prompt:string,parameters:Record<string,unknown>,asset_ids:string[]=[],consent?:import('../../../sdk/typescript').Consent,routing?:Pick<QuoteRequest,'mode_group'|'difficulty'|'selection'>,music?:{lyrics?:string;style?:string})=>request<Quote>('/v1/quotes',{method:'POST',body:JSON.stringify({project_id,capability_id,input:{prompt,asset_ids,...music},parameters,consent,...routing})}),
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
