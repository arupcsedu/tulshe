import {useEffect,useRef,useState} from 'react';
import {request,requestContext} from '../api';
import {saveBlob} from '../artifacts';
import {validateDependencyIntake} from './dependencyIntake';
import type {DependencyIntake as Intake,MethodProtocol} from './dependencyIntake';

export default function DependencyIntake({campaignID,userID,workspaceID,headEpoch}:{campaignID:string;userID:string;workspaceID:string;headEpoch:number}){
 const [data,setData]=useState<Intake|null>(null),[protocol,setProtocol]=useState<MethodProtocol>('physical_v1'),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const epoch=useRef(0),lock=useRef(false);
 const current=(e:number)=>epoch.current===e&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 useEffect(()=>{epoch.current++;lock.current=false;setData(null);setError('');setBusy(false);setProtocol('physical_v1');return()=>{epoch.current++;};},[campaignID,userID,workspaceID,headEpoch]);
 async function load(method=protocol){if(lock.current)return;lock.current=true;const e=epoch.current;setBusy(true);setError('');try{
  const value=validateDependencyIntake(await request<unknown>('/v1/model-lab/curriculum/campaigns/'+encodeURIComponent(campaignID)+'/dependencies?method_protocol='+method),campaignID,workspaceID,method,headEpoch);
  if(current(e))setData(value);
 }catch(x){if(current(e)){setData(null);setError(x instanceof Error?x.message:'Dependency inputs unavailable.');}}finally{if(current(e)){lock.current=false;setBusy(false);}}}
 function download(){if(!data||!current(epoch.current))return;saveBlob(new Blob([JSON.stringify(data.unsigned_request,null,2)+'\n'],{type:'application/json'}),'ltx-unsigned-dependencies-'+campaignID+'.json');}
 return <details className="lab-budget" onToggle={e=>{if(e.currentTarget.open&&!data&&!busy)void load();}}><summary>Qualification dependencies</summary><section aria-label="Qualification dependencies">
  <p>Inspect current evidence and prepare an unsigned request for missing inputs. This view does not start work or approve evidence.</p>
  <label>Proposed camera measurement protocol<select aria-label="Proposed camera measurement protocol" disabled={busy} value={protocol} onChange={e=>{const next=e.target.value as MethodProtocol;setProtocol(next);setData(null);void load(next);}}><option value="physical_v1">Physical camera geometry</option><option value="perceived_camera_v1">Perceived camera adherence</option></select></label>
  <button className="secondary-button" disabled={busy} onClick={()=>void load()}>Refresh qualification dependencies</button>
  {busy&&<p role="status">Reading dependency metadata…</p>}{error&&<p role="alert">{error}</p>}
  {data&&<><p>Source reviews: {data.source_reviews.approve} approvals, {data.source_reviews.reject} rejections, {data.source_reviews.needs_correction} corrections requested. Eligible other accounts: {data.eligible_other_accounts}; account eligibility does not establish reviewer independence.</p>
   <ul>{data.requirements.map(r=><li key={r.id}><strong>{r.id.replaceAll('_',' ')}</strong>: {r.state==='registered_current'?'current record registered':'input needed'} · {r.owner.replaceAll('_',' ')}. {r.description}</li>)}</ul>
   <details><summary>Configuration metadata</summary><ul>{Object.entries(data.profiles).map(([key,value])=><li key={key}>{key.replaceAll('_',' ')}: {value.state.replaceAll('_',' ')}</li>)}</ul><p>A configured profile or valid header still needs genuine evidence and current admission checks.</p></details>
   <button className="secondary-button" onClick={download}>Download unsigned dependency request</button><p>{data.notice}</p>
  </>}
 </section></details>;
}
