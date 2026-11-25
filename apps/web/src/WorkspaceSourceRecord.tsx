import {useEffect,useRef,useState} from 'react';
import type {Source} from '../../../sdk/typescript';
import {api,requestEpoch} from './api';
import {downloadArtifact,saveBlob} from './artifacts';
import {validWorkspaceSource,type WorkspaceTextSource} from './workspaceDocuments';

export default function WorkspaceSourceRecord({source,jobID}:{source:Source;jobID?:string}){
 const [current,setCurrent]=useState<WorkspaceTextSource|null>(null),[status,setStatus]=useState('Checking workspace source…'),[busy,setBusy]=useState(false);
 const generation=useRef(0),download=useRef<AbortController|null>(null);
 async function authorizedSource(){
  if(!jobID||!validWorkspaceSource(source))throw new Error('Source unavailable');
  const [job,asset]=await Promise.all([api.job(jobID),api.asset(source.asset_id)]);
  const retained=job.result?.report?.sources.find(row=>row.id===source.id);
  if(!retained||!validWorkspaceSource(retained)||retained.digest!==source.digest||retained.asset_id!==source.asset_id||asset.state!=='ready'||asset.mime_type!=='text/plain'||asset.sha256!==retained.full_asset_sha256||!asset.expires_at||Date.parse(asset.expires_at)<=Date.now())throw new Error('Source unavailable');
  return retained;
 }
 useEffect(()=>{
  const turn=++generation.current,epoch=requestEpoch();let active=true;setCurrent(null);setStatus('Checking workspace source…');
  const clear=()=>{generation.current++;download.current?.abort();setCurrent(null);setStatus('This workspace source is no longer available.');};
  window.addEventListener('tulshe:context',clear);
  void authorizedSource().then(value=>{if(active&&turn===generation.current&&epoch===requestEpoch()){setCurrent(value);setStatus('');}}).catch(()=>{if(active&&turn===generation.current)setStatus('This workspace source is no longer available.');});
  return()=>{active=false;generation.current++;download.current?.abort();window.removeEventListener('tulshe:context',clear);};
 },[source.id,source.digest,jobID]);
 async function getOriginal(){
  if(download.current)return;const controller=new AbortController(),turn=generation.current,epoch=requestEpoch();download.current=controller;setBusy(true);setStatus('');
  try{
   const fresh=await authorizedSource();controller.signal.throwIfAborted();
   const file=await downloadArtifact(fresh.asset_id,controller.signal);
   if(turn===generation.current&&epoch===requestEpoch()&&!controller.signal.aborted)saveBlob(file.blob,file.filename||fresh.filename);
  }catch{if(turn===generation.current){setCurrent(null);setStatus('This workspace source is no longer available.');}}
  finally{if(download.current===controller)download.current=null;if(turn===generation.current)setBusy(false);}
 }
 return <section aria-label="Workspace text source">
  {status&&<p role={status.startsWith('Checking')?'status':'alert'}>{status}</p>}
  {current&&<><span className="eyebrow">SELECTED WORKSPACE FILE · LOCAL PROCESSING</span><h3>{current.filename}</h3><blockquote>{current.passage}</blockquote>
   <dl className="source-metadata"><dt>Original bytes</dt><dd>{current.start_byte}–{current.end_byte} (end excluded)</dd><dt>Passage SHA-256</dt><dd><code>{current.digest}</code></dd><dt>Original file SHA-256</dt><dd><code>{current.full_asset_sha256}</code></dd><dt>Source expires</dt><dd>{new Date(current.expires_at).toLocaleString()}</dd></dl>
   <p className="fine-print">This excerpt comes from your selected text file. No source page was fetched.</p>
   <button className="secondary-button" disabled={busy} onClick={getOriginal}>{busy?'Downloading…':'Download original text'}</button>
  </>}
 </section>;
}
