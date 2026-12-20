import {useEffect,useState} from 'react';
import {APIError,request,requestContext,scopedTransfer} from '../api';
import type {LabExperiment} from './types';
import {completedVideoChildren,validateVideoObservation,videoObservationIdentity} from './productionMeasurements';
import type {VideoObservation} from './productionMeasurements';

export default function ProductionMeasurements({experiment,userID,workspaceID,onError}:{experiment:LabExperiment;userID:string;workspaceID:string;onError:(error:unknown)=>void}){
 const identity=videoObservationIdentity(experiment),[view,setView]=useState<{identity:string;rows:VideoObservation[];loading:boolean;error:string}>({identity:'',rows:[],loading:false,error:''});
 useEffect(()=>{
  const owned=new AbortController(),transfer=scopedTransfer(owned.signal);
  const current=()=>!transfer.controller.signal.aborted&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
  const clear=()=>{owned.abort();setView({identity:'',rows:[],loading:false,error:''});};window.addEventListener('tulshe:context',clear);
  const children=completedVideoChildren(experiment);setView({identity,rows:[],loading:children.length>0,error:''});
  const deadline=children.length?window.setTimeout(()=>{if(current())setView({identity,rows:[],loading:false,error:'Recorded measurement loading timed out.'});owned.abort();},30000):undefined;
  if(children.length)void Promise.all(children.map(async({variant,job})=>{
   const value=await request<unknown>('/v1/jobs/'+encodeURIComponent(job.id),{signal:transfer.controller.signal});
   if(!current())throw new Error('The selected account or workspace changed.');return validateVideoObservation(experiment,variant,workspaceID,value);
  })).then(rows=>{if(current())setView({identity,rows,loading:false,error:''});}).catch(error=>{
   if(!current())return;setView({identity,rows:[],loading:false,error:'Recorded measurements are unavailable or their job binding changed.'});
   if(error instanceof APIError&&[401,403].includes(error.status))onError(error);
  }).finally(()=>window.clearTimeout(deadline));
  return()=>{window.clearTimeout(deadline);window.removeEventListener('tulshe:context',clear);owned.abort();transfer.close();};
 },[identity,userID,workspaceID]);
 if(experiment.operation!=='production_evaluation')return null;
 const selected=view.identity===identity?view:{rows:[],loading:false,error:''};
 const eligibleVariants=new Set(completedVideoChildren(experiment).map(child=>child.variant));
 const unavailableCompleted=(['baseline','candidate']as const).some(variant=>experiment.production_jobs?.jobs?.[variant]?.state==='completed'&&!eligibleVariants.has(variant));
 return <section className="panel" aria-label="Recorded video measurements" aria-busy={selected.loading}><h2>Recorded video measurements</h2><p>Pipeline wall time includes verification, model loading, rendering and encoding. Queueing and controller preparation/restoration are outside this measurement.</p>
  {selected.loading&&<p role="status">Loading completed video measurements…</p>}{selected.error&&<p role="status">{selected.error}</p>}
  {unavailableCompleted&&!selected.error&&<p role="status">Measurements are unavailable for one or more completed videos. Their retained details may have expired or are no longer accessible.</p>}
  {!!selected.rows.length&&<div className="lab-table-wrap"><table className="lab-table"><caption>Verified observations from completed videos</caption><thead><tr><th scope="col">Video</th><th scope="col">GPU</th><th scope="col">Pipeline wall</th><th scope="col">Duration</th><th scope="col">Frames</th><th scope="col">Dimensions</th><th scope="col">Codec</th></tr></thead><tbody>{selected.rows.map(row=><tr key={row.jobID}><th scope="row">{row.variant==='baseline'?'Baseline':'Candidate'}<small>{row.jobID}</small></th><td>{row.physicalDevice===undefined?'Not recorded':`A100 ${row.physicalDevice}`}</td><td>{row.wallSeconds<.01?row.wallSeconds.toPrecision(3):row.wallSeconds.toFixed(2)} s</td><td>{row.durationMS/1000} s</td><td>{row.frames}</td><td>{row.width} × {row.height}</td><td>{row.codec}</td></tr>)}</tbody></table></div>}
  {!selected.loading&&!selected.rows.length&&!selected.error&&!unavailableCompleted&&<p>Measurements appear after a video job completes.</p>}
 </section>;
}
