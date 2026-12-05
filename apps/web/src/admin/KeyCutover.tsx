import {useEffect,useRef,useState} from 'react';
import {APIError,request,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {createIntent,dispatchIntent,nextPhase,operationID,pendingIntent,statusFor,storageKey} from './keyCutoverState';
import type {CutoverIntent,CutoverPhase,CutoverStatus} from './keyCutoverState';

export default function KeyCutover({disabled,onFailure}:{disabled:boolean;onFailure:(error:unknown)=>void}){
 const [available,setAvailable]=useState(false),[id,setID]=useState(''),[status,setStatus]=useState<CutoverStatus|null>(null),[pending,setPending]=useState<CutoverIntent|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[recoveryBlocked,setRecoveryBlocked]=useState(false);
 const epoch=useRef(0),locked=useRef(false);
 const context=requestContext(),storage=storageKey(context.userID,context.workspaceID);
 useEffect(()=>{
  const generation=++epoch.current;
  try{const value=pendingIntent(sessionStorage.getItem(storage),context.userID,context.workspaceID);if(value){setPending(value);setID(value.operationID);}}catch(value){setRecoveryBlocked(true);setError(value instanceof Error?value.message:'The saved operation needs reconciliation.');}
  void request<{available:boolean}>('/v1/admin/asset-key-cutovers').then(value=>{if(generation===epoch.current)setAvailable(value.available===true);}).catch(value=>{if(generation===epoch.current&&!(value instanceof APIError&&value.status===404))onFailure(value);});
  return()=>{epoch.current++;};
 },[context.userID,context.workspaceID,storage]);
 const current=(generation:number)=>{const now=requestContext();return epoch.current===generation&&now.userID===context.userID&&now.workspaceID===context.workspaceID;};
 async function run(task:(generation:number)=>Promise<void>){
  if(locked.current||disabled)return;locked.current=true;setBusy(true);setError('');const generation=epoch.current;
  try{await task(generation);}catch(value){if(current(generation)){setError(value instanceof Error?value.message:'The original key operation is unconfirmed.');onFailure(value);}}finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 async function read(){await run(async generation=>{
  const value=statusFor(await request<CutoverStatus>('/v1/admin/asset-key-cutovers/'+encodeURIComponent(id)),id);
  if(current(generation))setStatus(value);
 });}
 async function change(phase:CutoverPhase){await run(async generation=>{
  if(recoveryBlocked)throw new Error('Preserve the saved operation for reconciliation before another request.');
  const original=pending??createIntent(context.userID,context.workspaceID,id,phase,status,()=>crypto.randomUUID());
  if(original.operationID!==id||original.phase!==phase)throw new Error('Reconcile the saved original operation before starting another phase.');
  setPending(original);
  const value=await dispatchIntent(original,{
   persist:value=>storeAccountValue(context.userID,storage,JSON.stringify(value)),
   read:()=>pendingIntent(sessionStorage.getItem(storage),context.userID,context.workspaceID),
   current:()=>current(generation),
   send:value=>request<CutoverStatus>('/v1/admin/asset-key-cutovers/'+encodeURIComponent(value.operationID),{method:'POST',headers:{'Idempotency-Key':value.key},body:JSON.stringify({phase:value.phase})}),
   clear:()=>{sessionStorage.removeItem(storage);setPending(null);},
  });
  if(value&&current(generation))setStatus(value);
 });}
 if(!available)return null;
 const next=status?nextPhase(status.state):null;
 return <section className="panel" aria-label="Approved object key migration"><h2>Approved object key migration</h2>
  <p>Use an operation ID configured by the deployment operator. Originals and both keys stay available for rollback. This control does not retire keys or qualify managed cloud encryption.</p>
  <label>Approved operation ID<input value={id} maxLength={64} disabled={disabled||busy||!!pending||recoveryBlocked} onChange={event=>{epoch.current++;setID(event.target.value);setStatus(null);setError('');}}/></label>
  <div className="button-row"><button className="secondary-button" disabled={disabled||busy||!operationID(id)} onClick={read}>Read key operation status</button>
  {pending?<button className="secondary-button" disabled={disabled||busy||recoveryBlocked} onClick={()=>change(pending.phase)}>Retry original key request</button>:next&&<button className="secondary-button" disabled={disabled||busy||recoveryBlocked} onClick={()=>change(next)}>{next==='prepared'?'Prepare object switch':next==='cutover'?'Switch encrypted object':'Restore original object'}</button>}</div>
  {pending&&<p role="status">An original request is saved. Its outcome must be confirmed with the same identity before another phase.</p>}
  {status&&<p role="status">Recorded state: {status.state}. Read status reports historical metadata; every change authenticates the current files and writer authority.</p>}
  {error&&<p role="alert">{error}</p>}
 </section>;
}
