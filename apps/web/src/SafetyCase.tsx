import {useEffect,useRef,useState} from 'react';
import {request} from './api';
import type {SafetyCase as Case} from '../../../sdk/typescript';
export default function SafetyCase({id,onError}:{id:string;onError:(error:unknown)=>void}){
 const [value,setValue]=useState<Case|null>(null),[reason,setReason]=useState(''),[busy,setBusy]=useState(false),[message,setMessage]=useState('');
 const generation=useRef(0),operation=useRef(0);
 async function refresh(caseID=value?.id??id){const current=generation.current,sequence=++operation.current;try{const result=await request<Case>(`/v1/safety/cases/${encodeURIComponent(caseID)}`);if(current===generation.current&&sequence===operation.current)setValue(result);}catch(error){if(current===generation.current&&sequence===operation.current)onError(error);}}
 useEffect(()=>{generation.current++;setValue(null);setBusy(false);setReason('');setMessage('');void refresh(id);return()=>{generation.current++;};},[id]);
 async function recheck(){
  if(!value?.recheckable||busy)return;
  const current=generation.current,sequence=++operation.current;setBusy(true);setMessage('');
  try{
   const result=await request<Case>(`/v1/safety/cases/${encodeURIComponent(value.id)}/recheck`,{method:'POST',body:'{}'});
   if(current===generation.current&&sequence===operation.current){setValue(result);setMessage('Safety check updated. This uses the existing result and does not start another generation.');}
  }catch(error){if(current===generation.current&&sequence===operation.current)onError(error);}
  finally{if(current===generation.current)setBusy(false);}
 }
 return <section className="panel safety-case" aria-label="Safety review"><h3>Safety review</h3><button className="text-button" disabled={busy} onClick={()=>void refresh()}>Refresh review status</button>{value?.recheckable&&<><button className="secondary-button" disabled={busy} onClick={()=>void recheck()}>{busy?'Checking safety…':'Retry safety check'}</button><p>This checks the existing result. It does not create another job or generation.</p></>}{value&&<><p>Status: {value.status}. Review expires {new Date(value.expires_at).toLocaleString()}.</p>{['review','block'].includes(value.status)&&<form onSubmit={async event=>{event.preventDefault();const current=generation.current,sequence=++operation.current;setBusy(true);try{const result=await request<Case>(`/v1/safety/cases/${encodeURIComponent(value.id)}/appeal`,{method:'POST',body:JSON.stringify({reason})});if(current===generation.current&&sequence===operation.current){setValue(result);setReason('');setMessage('Appeal submitted. The result stays private while review is pending.');}}catch(error){if(current===generation.current)onError(error);}finally{if(current===generation.current)setBusy(false);}}}><label>Reason for appeal<textarea value={reason} minLength={10} maxLength={2000} onChange={event=>setReason(event.target.value)}/></label><p>Explain the context without adding unnecessary private information.</p><button className="secondary-button" disabled={busy||reason.trim().length<10}>Submit appeal</button></form>}{value.status==='appealed'&&<p>Your appeal is pending. This does not start another generation.</p>}</>}{message&&<p role="status">{message}</p>}</section>;
}
