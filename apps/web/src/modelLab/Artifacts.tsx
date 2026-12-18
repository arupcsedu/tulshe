import {useEffect,useRef,useState} from 'react';
import {artifactPath,fetchArtifact,pairedArtifacts} from './artifacts';
import {saveBlob} from '../artifacts';
import type {LabArtifact,LabExperiment} from './types';

export default function Artifacts({experiment,userID,workspaceID}:{experiment:LabExperiment;userID:string;workspaceID:string}){
 const [urls,setURLs]=useState<Record<string,string>>({}),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const controller=useRef(new AbortController()),ownedURLs=useRef<string[]>([]),locked=useRef(false);
 const artifacts=experiment.artifacts??[],pairs=pairedArtifacts(artifacts);
 useEffect(()=>{const owned=new AbortController();controller.current=owned;const abort=()=>{owned.abort();for(const url of ownedURLs.current)URL.revokeObjectURL(url);ownedURLs.current=[];};window.addEventListener('tulshe:context',abort);return()=>{abort();window.removeEventListener('tulshe:context',abort);};},[]);
 async function load(artifact:LabArtifact,download=false){
  if(locked.current||controller.current.signal.aborted)return;locked.current=true;setBusy(true);setError('');
  try{const blob=await fetchArtifact(experiment.id,artifact,{userID,workspaceID},controller.current.signal);controller.current.signal.throwIfAborted();
   if(download)saveBlob(blob,artifact.filename);
   else{const url=URL.createObjectURL(blob);ownedURLs.current.push(url);setURLs(value=>({...value,[artifact.filename]:url}));}
  }catch(error){if(!controller.current.signal.aborted)setError(error instanceof Error?error.message:'The artifact could not be loaded.');}
  finally{locked.current=false;if(!controller.current.signal.aborted)setBusy(false);}
 }
 return <section className="panel" aria-label="Verified experiment artifacts"><h2>{experiment.operation==='production_evaluation'?'Baseline and candidate videos':'Actual paired previews and adapter'}</h2><p>{experiment.operation==='production_evaluation'?'Verified baseline and candidate videos. Loading a preview performs no generation.':'Artifacts appear only after the server verifies their immutable manifest. Loading a preview or downloading an adapter performs no generation.'}</p>{error&&<p role="alert">{error}</p>}
  {busy&&<p role="status">Loading and verifying the requested file…</p>}
  {!artifacts.length&&<p>No verified artifacts have been recorded.</p>}{pairs.map(pair=><div key={JSON.stringify([pair.sampleID,pair.seed,pair.baseline.mime_type])}><h3>{pair.sampleID} · generation seed {pair.seed}</h3><div className="lab-preview-grid">{(['baseline','candidate'] as const).map(variant=>{const artifact=pair[variant],label=`${variant} result for ${pair.sampleID}, generation seed ${pair.seed}`;return <figure key={variant}><figcaption>{variant==='baseline'?'Baseline':'Candidate'} · same sample and seed</figcaption>{urls[artifact.filename]?(artifact.mime_type==='video/mp4'?<video src={urls[artifact.filename]} aria-label={label} controls preload="metadata" playsInline/>:<img src={urls[artifact.filename]} alt={label}/>):<button className="secondary-button" disabled={busy||!artifactPath(experiment.id,artifact)} onClick={()=>void load(artifact)}>Load {variant} preview</button>}<small>SHA-256 {artifact.sha256}</small></figure>;})}</div></div>)}
  {artifacts.length>0&&<details><summary>Verified downloadable files ({artifacts.length})</summary><ul>{artifacts.map(artifact=><li key={artifact.filename}><span>{artifact.filename} · {(artifact.size_bytes/1048576).toFixed(2)} MiB · {artifact.role}</span> <button className="text-button" disabled={busy||!artifactPath(experiment.id,artifact)} onClick={()=>void load(artifact,true)}>Download {artifact.filename}</button></li>)}</ul><p className="lab-muted">Downloads require current authorized experiment access. The browser checks the declared size and checksum before displaying or saving each file.</p></details>}
 </section>;
}
