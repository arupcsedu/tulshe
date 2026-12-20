import {useEffect,useRef,useState} from 'react';
import {APIError,request,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {bootstrapActive,bootstrapKey,canChooseNextBootstrap,restoreBootstrap,validateBootstrapCatalog,validateBootstrapStatus} from './engineeringBootstrap';
import type {BootstrapCatalog,BootstrapKind,BootstrapOriginal,BootstrapStatus} from './engineeringBootstrap';

export default function EngineeringBootstrap({campaignID,userID,workspaceID}:{campaignID:string;userID:string;workspaceID:string}){
 const [catalog,setCatalog]=useState<BootstrapCatalog|null>(null),[original,setOriginal]=useState<BootstrapOriginal|null>(null),[status,setStatus]=useState<BootstrapStatus|null>(null),[selection,setSelection]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const epoch=useRef(0),lock=useRef(false),base='/v1/model-lab/engineering-bootstrap',key=bootstrapKey(userID,workspaceID,campaignID);
 const current=(e:number)=>e===epoch.current&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 useEffect(()=>{epoch.current++;lock.current=false;setCatalog(null);setOriginal(restoreBootstrap(sessionStorage.getItem(key),userID,workspaceID,campaignID));setStatus(null);setSelection('');setError('');setBusy(false);return()=>{epoch.current++;};},[campaignID,userID,workspaceID]);
 async function recover(o:BootstrapOriginal,e:number){const v=validateBootstrapStatus(await request<BootstrapStatus>(base+'/'+o.kind+'/by-request/'+encodeURIComponent(o.requestID)),o);if(current(e))setStatus(v);}
 async function load(){if(lock.current)return;const e=epoch.current;lock.current=true;setBusy(true);setError('');setStatus(null);
  try{const v=validateBootstrapCatalog(await request<BootstrapCatalog>(base+'/schema'));if(!current(e))return;setCatalog(v);setSelection('');const saved=restoreBootstrap(sessionStorage.getItem(key),userID,workspaceID,campaignID);setOriginal(saved);if(saved)await recover(saved,e);
  }catch(x){if(current(e))setError(x instanceof Error?x.message:'Engineering metadata unavailable.');}finally{if(current(e)){lock.current=false;setBusy(false);}}
 }
 const choices=catalog?(['comparison','critical','qualification']as BootstrapKind[]).flatMap(kind=>catalog.paths[kind].profiles.filter(p=>p.campaign_id===campaignID).map(p=>({kind,profile:p,key:kind+':'+p.id}))):[];
 const chosen=choices.find(c=>c.key===selection);
 async function start(){if(lock.current||original||!catalog?.execution_enabled||!chosen)return;const e=epoch.current,o:BootstrapOriginal={userID,workspaceID,campaignID,kind:chosen.kind,requestID:'engineering_'+crypto.randomUUID(),headEpoch:chosen.profile.head_epoch};lock.current=true;setBusy(true);setError('');setStatus(null);
  try{const raw=JSON.stringify(o);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw Error('The original request could not be saved. No admission was submitted.');setOriginal(o);
   const v=validateBootstrapStatus(await request<BootstrapStatus>(base+'/'+o.kind,{method:'POST',headers:{'Idempotency-Key':o.requestID},body:JSON.stringify({request_id:o.requestID,profile_id:chosen.profile.id,expected_head_epoch:o.headEpoch})}),o);if(current(e))setStatus(v);
  }catch(x){if(current(e)){if(x instanceof APIError&&x.code==='model_lab_engineering_disabled'){sessionStorage.removeItem(key);setOriginal(null);}setError((x instanceof Error?x.message:'Admission is unconfirmed.')+' Recover the original status before doing anything else.');}}finally{if(current(e)){lock.current=false;setBusy(false);}}
 }
 async function refresh(){if(lock.current||!original)return;const e=epoch.current;lock.current=true;setBusy(true);setError('');try{await recover(original,e);}catch(x){if(current(e)){setStatus(null);setError(x instanceof Error?x.message:'Original status unavailable.');}}finally{if(current(e)){lock.current=false;setBusy(false);}}}
 async function cancel(){if(lock.current||!original||!status||!bootstrapActive(status))return;const e=epoch.current;lock.current=true;setBusy(true);setError('');try{const v=validateBootstrapStatus(await request<BootstrapStatus>(base+'/'+original.kind+'/'+encodeURIComponent(status.id)+'/cancel',{method:'POST',body:'{}'}),original);if(current(e))setStatus(v);}catch(x){if(current(e))setError(x instanceof Error?x.message:'Cancellation is unconfirmed. Recover the original status.');}finally{if(current(e)){lock.current=false;setBusy(false);}}}
 return <details onToggle={e=>{if(e.currentTarget.open&&!catalog&&!busy)void load();}}><summary>Engineering calibration operations</summary><section aria-label="Engineering calibration operations"><p>Run one explicitly approved engineering grant. Scientific experiments, cohort funding, quality and release remain separate.</p>
  {busy&&<p role="status">Checking the original engineering operation…</p>}{error&&<p role="alert">{error}</p>}
  <button className="secondary-button" disabled={busy} onClick={()=>void load()}>Refresh engineering catalog</button>
  {catalog&&!catalog.execution_enabled&&<p>The engineering consumer is disabled. No operation will start.</p>}
  {catalog&&choices.length===0&&<p>No approved engineering grant is available for this campaign and account. Scoped profiles, genuine inputs and current authority must be provisioned first.</p>}
  {!original&&catalog&&choices.length>0&&<><label>Approved engineering grant<select disabled={busy} value={selection} onChange={e=>setSelection(e.target.value)}><option value="">Select an approved grant</option>{choices.map(c=><option key={c.key} value={c.key}>{c.kind==='comparison'?'Full comparison':c.kind==='qualification'?'Qualification cohort':'Whole critical case'} · {c.profile.id}</option>)}</select></label>
   {chosen&&<p>Grant ceiling: {chosen.profile.limits.max_credits.toLocaleString()} credits · {chosen.profile.limits.max_wall_seconds.toLocaleString()} seconds · {chosen.profile.limits.max_storage_bytes.toLocaleString()} bytes. {chosen.kind==='comparison'?`${chosen.profile.planned_pairs} pairs; ${chosen.profile.coverage_mode} coverage.`:chosen.kind==='qualification'?`${chosen.profile.planned_pairs} qualification pairs; at most one active parent. No metric is qualified by generating these videos.`:'One protected critical case.'}</p>}
   <button className="secondary-button" disabled={busy||!catalog.execution_enabled||!chosen} onClick={()=>void start()}>Start approved engineering operation</button></>}
  {original&&<><p>Original {original.kind} request: {original.requestID}. Reloading recovers this request and does not start a replacement.</p><button className="secondary-button" disabled={busy} onClick={()=>void refresh()}>Recover original engineering status</button></>}
  {status&&<div aria-label="Original engineering status"><p>Status: <strong>{status.status}</strong>{status.cancel_requested?' · cancellation requested':''}.</p><p>Scientific training admitted: no · quality qualified: no · release qualified: no.</p><button className="secondary-button" disabled={busy||!bootstrapActive(status)} onClick={()=>void cancel()}>Cancel original engineering operation</button></div>}
  {status&&canChooseNextBootstrap(status)&&<button className="secondary-button" disabled={busy} onClick={()=>{sessionStorage.removeItem(key);setOriginal(null);setStatus(null);setSelection('');setError('');}}>Choose another engineering grant</button>}
  {catalog&&<ul>{catalog.limitations.map(s=><li key={s}>{s}</li>)}</ul>}
 </section></details>;
}
