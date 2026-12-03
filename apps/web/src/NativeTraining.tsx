import {useEffect,useRef,useState} from 'react';
import {APIError,request,requestContext} from './api';
import {storeAccountValue} from './localPrivacy';

export const nativeTrainingProfiles=['qwen35-9b-lora','ace15-turbo-lora','flux2-klein4b-lora'] as const;
export type NativeTrainingProfileID=typeof nativeTrainingProfiles[number];
const actionFields={
 'native_training.dataset_fixture':['profile_id'],
 'native_training.train':['profile_id','dataset_id','steps','seed'],
 'native_training.resume':['run_id','steps'],
 'native_training.evaluate':['run_id'],
 'native_training.register':['run_id'],
 'native_training.deploy':['release_id'],
 'native_training.withdraw':['dataset_id'],
 'native_training.pause':['paused'],
} as const;
export type NativeTrainingKind=keyof typeof actionFields;
type Parameters=Record<string,string|number|boolean>;
export interface NativeTrainingProfile {id:NativeTrainingProfileID;label:string;model_id:string;available:boolean;reason?:string|null;limits:Record<string,unknown>}
export interface NativeTrainingDataset {id:string;profile_id:NativeTrainingProfileID;state:string;namespace?:string;object_count?:number;rights?:unknown}
export interface NativeTrainingRun {id:string;profile_id:NativeTrainingProfileID;dataset_id?:string;state:string;checkpoint_id?:string|null;total_steps?:number;runtime_compatible?:boolean;compatibility_reason?:string;metrics:Record<string,unknown>|null;can_resume:boolean;evaluation?:Record<string,unknown>|null}
export interface NativeTrainingRelease {id:string;profile_id:NativeTrainingProfileID;state:string;namespace:string;evaluation?:Record<string,unknown>|null}
export interface NativeTrainingOverview {profiles:NativeTrainingProfile[];datasets:NativeTrainingDataset[];runs:NativeTrainingRun[];releases:NativeTrainingRelease[];training_paused:boolean}
export interface NativeTrainingPending {key:string;kind:NativeTrainingKind;parameters:Parameters;workspaceID:string;userID:string}
interface ActionReceipt {id:string;kind:string;state:string;error_code?:string|null;result?:unknown}
const active=(state:string)=>['queued','running','resuming','training','evaluating','deploying'].includes(state);
const identifier=(value:unknown):value is string=>typeof value==='string'&&value.length>=1&&value.length<=160&&/^[A-Za-z0-9]/.test(value)&&!/[^A-Za-z0-9_-]/.test(value);

export function nativeTrainingAction(kind:NativeTrainingKind,parameters:Parameters){
 if(!Object.hasOwn(actionFields,kind))throw new Error('Choose a supported native training action.');
 const fields=actionFields[kind];
 if(!fields||Object.keys(parameters).length!==fields.length||Object.keys(parameters).some(key=>!(fields as readonly string[]).includes(key)))throw new Error('Use only the declared native training action fields.');
 if('profile_id'in parameters&&!nativeTrainingProfiles.includes(parameters.profile_id as NativeTrainingProfileID))throw new Error('Choose an approved training profile.');
 for(const field of ['dataset_id','run_id','release_id'])if(field in parameters&&!identifier(parameters[field]))throw new Error('Choose a recorded training identifier.');
 if(kind==='native_training.train'&&(![2,4].includes(parameters.steps as number)||!Number.isInteger(parameters.steps)||parameters.seed!==42))throw new Error('Use two or four initial steps and seed 42.');
 if(kind==='native_training.resume'&&(![2,3].includes(parameters.steps as number)||!Number.isInteger(parameters.steps)))throw new Error('Choose two or three additional steps.');
 if(kind==='native_training.pause'&&typeof parameters.paused!=='boolean')throw new Error('Choose an explicit training admission state.');
 return {kind,parameters:{...parameters}};
}

// The existing submission prefix participates in account-data erasure. This
// separate suffix cannot collide with the composer's saved job submission.
export const nativeTrainingPendingKey=(userID:string,workspaceID:string)=>`tulshe:submission:${userID}:${workspaceID}:native-training`;
export function restoreNativeTrainingPending(raw:string|null,userID:string,workspaceID:string):NativeTrainingPending|null {
 try{
  const value=JSON.parse(raw??'null');
  if(!value||Object.keys(value).sort().join(',')!=='key,kind,parameters,userID,workspaceID'||value.userID!==userID||value.workspaceID!==workspaceID||typeof value.key!=='string'||value.key.length<16||value.key.length>128||/[^A-Za-z0-9_-]/.test(value.key)||!value.parameters||typeof value.parameters!=='object'||Array.isArray(value.parameters))return null;
  nativeTrainingAction(value.kind,value.parameters);
  return value;
 }catch{return null;}
}

export function completedNativeTrainingSteps(run:NativeTrainingRun):number|null {
 const value=run.total_steps??run.metrics?.total_steps??run.metrics?.steps;
 return typeof value==='number'&&Number.isSafeInteger(value)&&value>=0&&value<=4?value:null;
}
export function canResumeNativeTraining(run:NativeTrainingRun,additional:number){
 const before=completedNativeTrainingSteps(run);
 return run.can_resume===true&&!!run.checkpoint_id&&!active(run.state)&&before!==null&&[2,3].includes(additional)&&before+additional<=4;
}
export function NativeTrainingRunEvidence({run}:{run:NativeTrainingRun}){
 const total=completedNativeTrainingSteps(run),evaluation=run.evaluation??run.metrics?.evaluation;
 return <div><p>Run {run.id} · {run.state}</p><p>Saved checkpoint: {run.checkpoint_id??'None recorded'}. Completed optimizer steps: {total===null?'Unknown':total}.</p>
  {run.runtime_compatible===false&&<p>{run.compatibility_reason??'Run a fresh experiment for the current runtime.'}</p>}
  <details><summary>Recorded training metrics</summary><pre>{JSON.stringify(run.metrics??{},null,2)}</pre></details>
  {evaluation?<details><summary>Independent evaluation evidence</summary><pre>{JSON.stringify(evaluation,null,2)}</pre></details>:<p>No independent evaluation is recorded for this run.</p>}
 </div>;
}

export default function NativeTraining({workspaceID,canOperate,onError}:{workspaceID:string;canOperate:boolean;onError:(error:unknown)=>void}){
 const [data,setData]=useState<NativeTrainingOverview|null>(null),[profileID,setProfileID]=useState<NativeTrainingProfileID>('qwen35-9b-lora');
 const [datasetID,setDatasetID]=useState(''),[runID,setRunID]=useState(''),[releaseID,setReleaseID]=useState('');
 const [confirmed,setConfirmed]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const [pending,setPending]=useState<NativeTrainingPending|null>(null),[latest,setLatest]=useState<ActionReceipt|null>(null);
 const epoch=useRef(0),loadRevision=useRef(0),locked=useRef(false),latestID=useRef(''),failureSignature=useRef(''),onFailure=useRef(onError);onFailure.current=onError;
 const userID=requestContext().userID,scopeMatches=!!workspaceID&&requestContext().workspaceID===workspaceID;
 const current=(generation:number)=>generation===epoch.current&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 function failure(value:unknown){
  const text=value instanceof Error?value.message:'Native training status is unavailable.';setError(text);
  if(value instanceof APIError&&[401,403].includes(value.status))setData(null);
  if(failureSignature.current!==text){failureSignature.current=text;onFailure.current(value);}
 }
 async function load(generation=epoch.current){
  const revision=++loadRevision.current;
  try{
   const value=await request<NativeTrainingOverview>('/v1/admin/native-training');
   if(!current(generation)||revision!==loadRevision.current)return;
   setData(value);
   if(latestID.current){const action=await request<ActionReceipt>(`/v1/admin/actions/${encodeURIComponent(latestID.current)}`);if(current(generation)&&revision===loadRevision.current)setLatest(action);}
  }catch(value){if(current(generation)&&revision===loadRevision.current)failure(value);}
 }
 useEffect(()=>{
  const generation=++epoch.current;setData(null);setConfirmed(false);setDatasetID('');setRunID('');setReleaseID('');setLatest(null);latestID.current='';setError('');setMessage('');failureSignature.current='';
  if(!canOperate||!scopeMatches||!userID){setPending(null);return;}
  setPending(restoreNativeTrainingPending(sessionStorage.getItem(nativeTrainingPendingKey(userID,workspaceID)),userID,workspaceID));
  void load(generation);const timer=setInterval(()=>{void load(generation);},5000);
  return()=>{epoch.current++;clearInterval(timer);};
 },[workspaceID,userID,canOperate,scopeMatches]);
 const profile=data?.profiles.find(value=>value.id===profileID),datasets=data?.datasets.filter(value=>value.profile_id===profileID)??[];
 const runs=data?.runs.filter(value=>value.profile_id===profileID)??[],releases=data?.releases.filter(value=>value.profile_id===profileID)??[];
 const dataset=datasets.find(value=>value.id===datasetID),run=runs.find(value=>value.id===runID),release=releases.find(value=>value.id===releaseID);
 const blocked=!canOperate||!scopeMatches||busy||!!pending,working=(data?.runs??[]).some(value=>active(value.state))||!!latest&&active(latest.state);
 const datasetReady=dataset&&['ready','approved'].includes(dataset.state),checkpointReady=run&&!!run.checkpoint_id&&run.runtime_compatible!==false&&!active(run.state);
 async function queue(kind:NativeTrainingKind,parameters:Parameters,recovery=false){
  if(locked.current||!canOperate||!scopeMatches||(!recovery&&pending))return;
  locked.current=true;setBusy(true);setError('');setMessage('');failureSignature.current='';const generation=epoch.current;
  const key=nativeTrainingPendingKey(userID,workspaceID);
  try{
   const body=nativeTrainingAction(kind,parameters),prepared=recovery?pending:{...body,key:crypto.randomUUID(),workspaceID,userID};
   if(!prepared)throw new Error('The original training request is unavailable. Refresh status.');
   const encoded=JSON.stringify(prepared);storeAccountValue(userID,key,encoded);
   if(sessionStorage.getItem(key)!==encoded)throw new Error('The training request could not be saved before submission.');
   setPending(prepared);
   try{
    const action=await request<ActionReceipt>('/v1/admin/actions',{method:'POST',headers:{'Idempotency-Key':prepared.key},body:JSON.stringify({kind:prepared.kind,parameters:prepared.parameters})});
    if(!current(generation))return;
    sessionStorage.removeItem(key);setPending(null);setLatest(action);latestID.current=action.id;setMessage(`Training action ${action.id} is ${action.state}.`);await load(generation);
   }catch(value){
    // Authentication, conflict, timeout and transport failures retain the same
    // recorded identity. Only definite input/not-found rejection clears it.
    if(current(generation)&&value instanceof APIError&&[400,404,422].includes(value.status)){sessionStorage.removeItem(key);setPending(null);}
    throw value;
   }
  }catch(value){if(current(generation))failure(value);}finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 return <section className="panel" aria-label="Native model training"><h2>Native model training</h2>
  <p>Bounded operator experiments on original CC0 fixtures. Workspace prompts, uploads and provider outputs are excluded. Training metrics do not establish useful response, music or image quality.</p>
  <p>Only A100 devices 0 and 4 may be used. A registered or deployed fixture remains unqualified for production.</p>
  {!canOperate&&<p>Verify current staff identity before using native training controls.</p>}
  {!scopeMatches&&<p>Choose the current workspace before operating on its training fixtures.</p>}
  <label className="check-label"><input type="checkbox" aria-label="Use original CC0 training fixtures" checked={confirmed} disabled={!canOperate||busy} onChange={event=>setConfirmed(event.target.checked)}/>Use only the original purpose-approved CC0 fixture generated for this profile and workspace.</label>
  <div className="button-row"><button className="secondary-button" disabled={!canOperate||!scopeMatches||busy} onClick={()=>void load()}>Refresh native training status</button>
   <button className="secondary-button" disabled={blocked||!data} onClick={()=>{if(data)void queue('native_training.pause',{paused:!data.training_paused});}}>{data?.training_paused?'Resume native training admission':'Pause native training admission'}</button></div>
  {error&&<p role="alert">{error}</p>}{message&&<p role="status">{message}</p>}
  {pending&&<div className="panel"><p>The original training action may already be recorded. Recover its saved identity before starting another action.</p><p>{pending.kind} · workspace {pending.workspaceID}</p><details><summary>Recorded action inputs</summary><pre>{JSON.stringify(pending.parameters,null,2)}</pre></details><button className="primary-button" disabled={!canOperate||busy||!scopeMatches||(['native_training.dataset_fixture','native_training.train','native_training.resume'].includes(pending.kind)&&!confirmed)} onClick={()=>void queue(pending.kind,pending.parameters,true)}>Recover same native training action</button></div>}
  {latest&&<p role="status">Recorded action {latest.id}: {latest.state}{latest.error_code?` · ${latest.error_code}`:''}</p>}
  {data&&<><p>New native training admission: {data.training_paused?'Paused':'Open'}. Workspace: {workspaceID}.</p>
   <label>Training profile<select aria-label="Training profile" value={profileID} disabled={blocked} onChange={event=>{setProfileID(event.target.value as NativeTrainingProfileID);setDatasetID('');setRunID('');setReleaseID('');setConfirmed(false);}}>{data.profiles.map(value=><option key={value.id} value={value.id}>{value.label}{value.available?'':' · unavailable'}</option>)}</select></label>
   {profile&&<><p>{profile.model_id}{!profile.available?` · ${profile.reason??'The exact training runtime is unavailable.'}`:''}</p><details><summary>Training profile limits</summary><pre>{JSON.stringify(profile.limits,null,2)}</pre></details></>}
   <button className="secondary-button" disabled={blocked||!confirmed||!profile?.available||working} onClick={()=>void queue('native_training.dataset_fixture',{profile_id:profileID})}>Create original fixture dataset</button>
   <div className="settings-grid"><label>Fixture dataset<select aria-label="Fixture dataset" value={datasetID} disabled={blocked} onChange={event=>setDatasetID(event.target.value)}><option value="">Choose a fixture dataset</option>{datasets.map(value=><option key={value.id} value={value.id} disabled={!['ready','approved'].includes(value.state)}>{value.id} · {value.state}</option>)}</select></label></div>
   {dataset&&<p>Dataset {dataset.id}: {dataset.state}{dataset.namespace?` · namespace ${dataset.namespace}`:''}{dataset.object_count!==undefined?` · ${dataset.object_count} objects`:''}.</p>}
   <div className="button-row">{([2,4] as const).map(steps=><button className="secondary-button" key={steps} disabled={blocked||working||data.training_paused||!confirmed||!profile?.available||!datasetReady} onClick={()=>void queue('native_training.train',{profile_id:profileID,dataset_id:datasetID,steps,seed:42})}>Train {steps} steps</button>)}
    <button className="text-button" disabled={blocked||!datasetReady} onClick={()=>void queue('native_training.withdraw',{dataset_id:datasetID})}>Withdraw selected fixture dataset</button></div>
   <p>Initial runs use seed 42. Resume adds steps to the saved checkpoint, with at most four total steps.</p>
   <label>Recorded training run<select aria-label="Recorded training run" value={runID} disabled={blocked} onChange={event=>setRunID(event.target.value)}><option value="">Choose a run</option>{runs.map(value=><option key={value.id} value={value.id}>{value.id} · {value.state}</option>)}</select></label>
   {run&&<><NativeTrainingRunEvidence run={run}/><div className="button-row">{([2,3] as const).map(steps=><button className="secondary-button" key={steps} disabled={blocked||working||data.training_paused||!confirmed||!profile?.available||!canResumeNativeTraining(run,steps)} onClick={()=>void queue('native_training.resume',{run_id:run.id,steps})}>Resume checkpoint +{steps} steps</button>)}
    <button className="secondary-button" disabled={blocked||working||!checkpointReady} onClick={()=>void queue('native_training.evaluate',{run_id:run.id})}>Evaluate saved run independently</button>
    <button className="secondary-button" disabled={blocked||working||!checkpointReady} onClick={()=>void queue('native_training.register',{run_id:run.id})}>Register evaluated run</button></div></>}
   <label>Registered private release<select aria-label="Registered private release" value={releaseID} disabled={blocked} onChange={event=>setReleaseID(event.target.value)}><option value="">Choose a private release</option>{releases.map(value=><option key={value.id} value={value.id}>{value.id} · {value.state}</option>)}</select></label>
   {release&&<><p>Release {release.id}: {release.state} · namespace {release.namespace}.</p><details><summary>Release evaluation evidence</summary><pre>{JSON.stringify(release.evaluation??{},null,2)}</pre></details><button className="secondary-button" disabled={blocked||working||['withdrawn','retired','deployed','active'].includes(release.state)} onClick={()=>void queue('native_training.deploy',{release_id:release.id})}>Deploy private fixture release</button><p>After verified deployment, select the compatible model explicitly in the ordinary composer.</p></>}
   <details><summary>Recorded datasets, runs and releases</summary><pre>{JSON.stringify({datasets,runs,releases},null,2)}</pre></details>
  </>}
 </section>;
}
