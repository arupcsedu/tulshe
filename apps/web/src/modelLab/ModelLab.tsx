import {useEffect,useRef,useState} from 'react';
import {APIError,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {definiteLabRejection,labAPI} from './api';
import {activeExperiment,experimentParameters,finite,labDraftError,pendingKey,readable,restorePending} from './helpers';
import {Agents,Gates,Metrics,ProductionJobs} from './ExperimentEvidence';
import Artifacts from './Artifacts';
import Curriculum from './Curriculum';
import ProductionEvaluation from './ProductionEvaluation';
import PrivateVideoPreview from './PrivateVideoPreview';
import ProductionMeasurements from './ProductionMeasurements';
import PhaseTimings from './PhaseTimings';
import type {LabBounds,LabExperiment,LabPending,LabSchema} from './types';
import './ModelLab.css';

const fields=[
 ['rank','LoRA rank'],['learning_rate','Learning rate'],['steps','Optimizer steps'],['batch_size','Batch size'],
 ['gradient_accumulation_steps','Gradient accumulation'],['seed','Training seed'],['sample_count','Paired evaluation samples'],
 ['width','Clip width (pixels)'],['height','Clip height (pixels)'],['num_frames','Clip frames'],['frame_rate','Frame rate'],
 ['max_execution_seconds','Execution limit (seconds)'],['max_storage_bytes','Storage limit (bytes)'],['max_credits','Credit limit'],
] as const;
const reviewKinds=['quality','identity','motion','lip_sync','accessibility','release'];
const errorText=(error:unknown)=>error instanceof Error?error.message:'Model lab status is unavailable.';
function bound(schema:LabSchema,key:string):LabBounds {
 const value=schema.bounds[key];return value&&typeof value==='object'&&!Array.isArray(value)?value as LabBounds:{};
}

export default function ModelLab({userID,workspaceID,onError}:{userID:string;workspaceID:string;onError:(error:unknown)=>void}){
 const [schema,setSchema]=useState<LabSchema|null>(null),[experiments,setExperiments]=useState<LabExperiment[]>([]),[cursor,setCursor]=useState<string|null>(null);
 const [selectedID,setSelectedID]=useState(''),[detail,setDetail]=useState<LabExperiment|null>(null),[draft,setDraft]=useState<Record<string,unknown>>({});
 const [pending,setPending]=useState<LabPending|null>(null),[busy,setBusy]=useState(''),[loading,setLoading]=useState(true),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const [confirmed,setConfirmed]=useState(false),[reviewKind,setReviewKind]=useState('quality'),[decision,setDecision]=useState('approve'),[notes,setNotes]=useState(''),[evidenceID,setEvidenceID]=useState('');
 const epoch=useRef(0),locked=useRef(false),selectedRef=useRef(''),loadRevision=useRef(0),onFailure=useRef(onError);onFailure.current=onError;
 const versionRequests=useRef(new Set<string>()),versionRevision=useRef(0);
 const scopeMatches=()=>requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 const current=(generation:number)=>generation===epoch.current&&scopeMatches();
 function fail(error:unknown){setError(errorText(error));if(error instanceof APIError&&[401,403].includes(error.status)){setSchema(null);setDetail(null);setExperiments([]);if(error.status===401||error.code==='workspace_access_removed')onFailure.current(error);}}
 function accepted(value:LabExperiment){setExperiments(items=>[value,...items.filter(item=>item.id!==value.id)]);setSelectedID(value.id);selectedRef.current=value.id;setDetail(value);}
 async function load(generation=epoch.current){
  const revision=++loadRevision.current;versionRevision.current++;setLoading(true);
  try{const [next,feed]=await Promise.all([labAPI.schema(),labAPI.experiments()]);if(!current(generation)||revision!==loadRevision.current)return;
   if(next.schema_version!=='ltx-model-lab-v1')throw new Error('This Model lab schema is not supported. Refresh after updating the client.');
   setSchema(next);setExperiments(feed.experiments);setCursor(feed.next_cursor);setDraft(old=>Object.keys(old).length?old:{...next.defaults});setConfirmed(false);setError('');
   if(selectedRef.current){const value=await labAPI.experiment(selectedRef.current);if(current(generation)&&revision===loadRevision.current&&value.id===selectedRef.current)setDetail(value);}
  }catch(error){if(current(generation)&&revision===loadRevision.current)fail(error);}finally{if(current(generation)&&revision===loadRevision.current)setLoading(false);}
 }
 async function openExperiment(id:string){
  if(locked.current)return;const generation=epoch.current;selectedRef.current=id;setSelectedID(id);setDetail(null);setNotes('');setEvidenceID('');setError('');
  if(!id)return;
  try{const value=await labAPI.experiment(id);if(current(generation)&&id===selectedRef.current)setDetail(value);}catch(error){if(current(generation)&&id===selectedRef.current)fail(error);}
 }
 async function recover(){
  if(!pending||locked.current)return;locked.current=true;setBusy('recover');setError('');const generation=epoch.current;
  try{const value=await labAPI.byRequest(pending.requestID);if(!current(generation))return;accepted(value);sessionStorage.removeItem(pendingKey(userID,workspaceID));setPending(null);setNotice('Recovered the original experiment. No training request was resubmitted.');}
  catch(error){if(current(generation)){if(error instanceof APIError&&error.status===404)setError('No experiment is recorded yet for the original request. Check status again; a new training request remains blocked.');else fail(error);}}
  finally{locked.current=false;if(current(generation))setBusy('');}
 }
 useEffect(()=>{
  const generation=++epoch.current;versionRequests.current.clear();versionRevision.current++;setSchema(null);setExperiments([]);setDetail(null);setSelectedID('');selectedRef.current='';setDraft({});setConfirmed(false);setNotes('');setEvidenceID('');setNotice('');setError('');
  setPending(restorePending(sessionStorage.getItem(pendingKey(userID,workspaceID)),userID,workspaceID));void load(generation);
  return()=>{epoch.current++;};
 },[userID,workspaceID]);
 useEffect(()=>{
  if(!detail||!activeExperiment(detail.status))return;const generation=epoch.current,id=detail.id;let polling=false;
  const timer=window.setInterval(async()=>{if(polling||locked.current)return;polling=true;try{const value=await labAPI.experiment(id);if(current(generation)&&selectedRef.current===id){setDetail(value);setExperiments(items=>items.map(item=>item.id===id?value:item));}}catch(error){if(current(generation)&&selectedRef.current===id)fail(error);}finally{polling=false;}},5000);
  return()=>window.clearInterval(timer);
 },[detail?.id,detail?.status]);
 useEffect(()=>{
  const candidate=detail?.candidate_version_id;
  if(!candidate||!schema||schema.versions.some(version=>version.id===candidate)||versionRequests.current.has(candidate))return;
  versionRequests.current.add(candidate);const generation=epoch.current,revision=++versionRevision.current;
  // Refresh only the workspace's version feed. Keep this experiment, any new
  // recipe draft, approval checkbox and uncertain admission receipt unchanged.
  void labAPI.versions().then(feed=>{if(current(generation)&&revision===versionRevision.current)setSchema(value=>value?{...value,versions:feed.versions}:value);}).catch(error=>{if(current(generation)&&revision===versionRevision.current)fail(error);});
 },[detail?.candidate_version_id,schema?.versions]);
 const dataset=schema?.datasets.find(value=>value.id===draft.dataset_id),baseline=schema?.versions.find(version=>version.kind==='baseline')??schema?.versions[0];
 const controlsBlocked=!!busy||!!pending||loading||!!error||!schema?.authorization.can_create;
 const modes=Array.isArray(schema?.bounds.modes)?schema.bounds.modes as Array<{id:string;label:string;available:boolean;reason?:string|null}>:[];
 const chosenMode=modes.find(mode=>mode.id===draft.mode);
 const draftError=schema?labDraftError(schema,draft):null;
 const formInvalid=!!draftError||!confirmed;
 function updateDraft(key:string,value:unknown){setDraft(old=>({...old,[key]:value}));setConfirmed(false);}
 async function createExperiment(event:React.FormEvent){
  event.preventDefault();if(locked.current||controlsBlocked||formInvalid||!schema)return;
  locked.current=true;setBusy('create');setError('');setNotice('');const generation=epoch.current,requestID=crypto.randomUUID();
  const receipt={requestID,userID,workspaceID};
  try{
   const encoded=JSON.stringify(receipt),key=pendingKey(userID,workspaceID);storeAccountValue(userID,key,encoded);
   if(sessionStorage.getItem(key)!==encoded)throw new Error('The original request could not be saved. Training was not submitted.');setPending(receipt);
   try{const value=await labAPI.create({...draft,request_id:requestID},requestID);if(!current(generation))return;accepted(value);sessionStorage.removeItem(key);setPending(null);setConfirmed(false);setNotice('The server recorded this experiment. Follow its authoritative progress below.');void load(generation);}
   catch(error){if(current(generation)&&definiteLabRejection(error)){sessionStorage.removeItem(key);setPending(null);}throw error;}
  }catch(error){if(current(generation))fail(error);}finally{locked.current=false;if(current(generation))setBusy('');}
 }
 async function mutation(kind:'cancel'|'review'){
  if(locked.current||!detail||!schema||kind==='cancel'&&!schema.authorization.can_cancel||kind==='review'&&(!schema.authorization.can_review||notes.trim().length<10||!/^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$/.test(evidenceID)))return;
  locked.current=true;setBusy(kind);setError('');setNotice('');const generation=epoch.current,id=detail.id;
  try{const value=kind==='cancel'?await labAPI.cancel(id):await labAPI.review(id,{kind:reviewKind,decision,evidence_id:evidenceID,notes:notes.trim()});if(current(generation)&&selectedRef.current===id){accepted(value);if(kind==='review'){setNotes('');setEvidenceID('');}setNotice(kind==='cancel'?'Cancellation was requested. Wait for the recorded terminal status.':'Your review was recorded. Release eligibility remains determined by all server gates.');}}
  catch(error){if(current(generation))fail(error);}finally{locked.current=false;if(current(generation))setBusy('');}
 }
 async function more(){if(!cursor||busy)return;const generation=epoch.current;setBusy('more');try{const feed=await labAPI.experiments(cursor);if(current(generation)){setExperiments(items=>[...items,...feed.experiments.filter(next=>!items.some(item=>item.id===next.id))]);setCursor(feed.next_cursor);}}catch(error){if(current(generation))fail(error);}finally{if(current(generation))setBusy('');}}
 return <div className="model-lab" aria-label="Model lab"><header className="model-lab-header"><div><span className="eyebrow">LTX2.5 · MODEL DEVELOPMENT</span><h1>Model lab</h1><p>Configure a bounded experiment, compare a candidate with its pinned baseline, and inspect independent verification before release.</p></div><button className="secondary-button" disabled={!!busy||loading} onClick={()=>void load()}>Refresh lab status</button></header>
  {loading&&<p role="status">Loading model lab…</p>}{error&&<p role="alert" className="lab-error">{error}</p>}{notice&&<p role="status" className="lab-notice">{notice}</p>}
  {pending&&<section className="panel" aria-label="Unconfirmed experiment"><h2>Check the original request</h2><p>The response was not confirmed. Training may already be recorded. Recovery checks status only and never repeats the training submission.</p><p>Request {pending.requestID}</p><button className="primary-button" disabled={!!busy} onClick={()=>void recover()}>Check original experiment status</button></section>}
  {schema&&<><p className="lab-muted">{schema.authorization.reason??'Permissions are checked by the server for every action.'} · Physical A100s 0 and 4 only.</p>
   <Curriculum key={userID+':'+workspaceID} userID={userID} workspaceID={workspaceID} onError={onError}/>
   <PrivateVideoPreview key={'private-preview:'+userID+':'+workspaceID} userID={userID} workspaceID={workspaceID} onAccepted={accepted} onError={onError}/>
   <ProductionEvaluation key={'production:'+userID+':'+workspaceID} userID={userID} workspaceID={workspaceID} onAccepted={accepted} onError={onError}/>
   <div className="lab-grid"><aside className="lab-stack"><section className="panel"><h2>Versions and experiments</h2><label>Model version<select aria-label="Model version" value={schema.versions.find(version=>version.experiment_id===selectedID)?.id??baseline?.id??''} disabled={!!busy} onChange={event=>{const version=schema.versions.find(value=>value.id===event.target.value);void openExperiment(version?.experiment_id??'');}}>{schema.versions.map(version=><option key={version.id} value={version.id}>{version.label} · {readable(version.state??version.kind)}</option>)}</select></label><p className="lab-muted">A candidate version appears only when the server records it. Selecting a version opens its own experiment and paired evidence.</p><div className="lab-experiments" aria-label="Recorded experiments">{experiments.map(experiment=><button key={experiment.id} aria-pressed={selectedID===experiment.id} disabled={!!busy} onClick={()=>void openExperiment(experiment.id)}><strong>{experiment.id}</strong><small>{readable(experiment.status)} · {experiment.operation==='production_evaluation'?'private video comparison':readable(experimentParameters(experiment).mode)}</small></button>)}</div>{!experiments.length&&<p>No experiments recorded in this workspace.</p>}{cursor&&<button className="text-button" disabled={!!busy} onClick={()=>void more()}>Load more experiments</button>}</section>
   <section className="panel"><h2>Current capability</h2><p>Baseline: {baseline?.label??'Not available'}</p>{schema.limitations.length>0&&<ul>{schema.limitations.map(item=><li key={item}>{item}</li>)}</ul>}{baseline?.pins&&<details><summary>Baseline component pins</summary><pre>{readable(baseline.pins)}</pre></details>}</section></aside>
   <div className="lab-stack"><section className="panel"><details className="lab-training" open={!detail}><summary>New training experiment</summary><form onSubmit={createExperiment}><fieldset disabled={controlsBlocked}><div className="lab-controls"><label>Training recipe<select aria-label="Training recipe" value={String(draft.mode??'lora')} onChange={event=>{setDraft(value=>({...value,mode:event.target.value}));setConfirmed(false);}}>{modes.map(mode=><option key={mode.id} value={mode.id} disabled={mode.id==='full'||mode.available!==true}>{mode.label}{mode.available?'':' · unavailable'}</option>)}</select></label><label>Dataset<select aria-label="Training dataset" value={String(draft.dataset_id??'')} onChange={event=>{setDraft(value=>({...value,dataset_id:event.target.value}));setConfirmed(false);}}><option value="">Choose an approved dataset</option>{schema.datasets.map(value=><option key={value.id} value={value.id} disabled={!value.ready||!value.train_eval_disjoint}>{value.label??value.id} · {value.ready?'ready':'unavailable'}</option>)}</select></label>
   {fields.filter(([key])=>Object.hasOwn(schema.defaults,key)).map(([key,label])=>{const limits=bound(schema,key),options=limits.options;return <label key={key}>{label}{options?<select aria-label={label} value={String(draft[key]??'')} onChange={event=>updateDraft(key,options.find(option=>String(option)===event.target.value))}>{options.map(option=><option key={String(option)} value={String(option)}>{String(option)}</option>)}</select>:<input aria-label={label} type="number" required min={limits.min} max={limits.max} step={key==='learning_rate'?'any':1} value={String(draft[key]??'')} onChange={event=>updateDraft(key,event.target.value===''?'':Number(event.target.value))}/>} {limits.reason&&<small>{limits.reason}</small>}</label>;})}</div>
   {chosenMode?.reason&&<p role="status">{chosenMode.reason}</p>}<p>Paired generation seeds: {readable(draft.evaluation_seeds)}. The same held-out inputs and seeds must be used for both versions.</p>
   {dataset&&<div className="lab-budget" aria-label="Dataset rights and splits"><h3>Dataset rights and split isolation</h3><p>{dataset.reason??'Inspect the recorded rights and held-out split before confirming.'}</p><p>Training samples: {dataset.counts.train} · Evaluation samples: {dataset.counts.evaluation}</p><details><summary>Dataset provenance, rights and split record</summary><pre>{readable(dataset)}</pre></details></div>}
   {draftError&&<p className="lab-muted">{draftError}</p>}<label className="lab-check"><input type="checkbox" checked={confirmed} onChange={event=>setConfirmed(event.target.checked)}/>I reviewed the dataset rights, isolated evaluation split and the displayed execution, storage and credit limits for this experiment.</label><p className="lab-muted">These are admission limits, not a forecast of quality, completion time or actual operating cost. A failed or cancelled experiment does not automatically restart.</p><button className="primary-button" disabled={formInvalid||controlsBlocked} type="submit">{busy==='create'?'Recording experiment…':'Start bounded experiment'}</button></fieldset></form></details></section>
   {selectedID&&!detail&&<p role="status">Loading selected experiment…</p>}{detail&&<><section className="panel" aria-label="Experiment status"><div className="model-lab-header"><div><h2>Experiment {detail.id}</h2><p><span className={'lab-status'+(activeExperiment(detail.status)?' lab-status-running':'')}>{readable(detail.status)}</span></p></div>{activeExperiment(detail.status)&&<button className="secondary-button" disabled={!!busy||!schema.authorization.can_cancel||detail.status==='cancel_requested'} onClick={()=>void mutation('cancel')}>{detail.status==='cancel_requested'?'Cancellation pending':'Cancel experiment'}</button>}</div><div className="lab-progress">{detail.progress&&finite(detail.progress.completed)&&finite(detail.progress.total)&&detail.progress.total>0?<><label htmlFor="lab-progress">{detail.progress.label??'Recorded work'}: {detail.progress.completed} / {detail.progress.total}</label><progress id="lab-progress" value={detail.progress.completed} max={detail.progress.total}/></>:<><label htmlFor="lab-task-progress">Completed agent tasks: {detail.agents.filter(agent=>agent.status==='completed').length} / {schema.roles.length}</label><progress id="lab-task-progress" value={detail.agents.filter(agent=>agent.status==='completed').length} max={schema.roles.length||1}/><p className="lab-muted">This counts recorded workflow tasks; it is not an optimizer or rendering percentage. Active status refreshes automatically.</p></>}</div>{detail.recovery_required===true&&<p role="status">Execution needs status recovery. This page observes the existing attempt; it does not restart training.</p>}{typeof detail.error_code==='string'&&<p role="alert">Recorded error: {readable(detail.error_code)}</p>}{detail.error&&<p role="alert">{detail.error.message??detail.error.code??'The experiment failed.'}</p>}<details><summary>Accepted recipe and immutable pins</summary><pre>{readable({config:detail.config,pins:detail.pins})}</pre></details></section>
   <ProductionJobs experiment={detail}/><PhaseTimings value={detail.phase_timings}/><ProductionMeasurements key={'observations:'+detail.id+':'+workspaceID} experiment={detail} userID={userID} workspaceID={workspaceID} onError={onError}/><Metrics experiment={detail} definitions={schema.metrics}/><Artifacts key={detail.id} experiment={detail} userID={userID} workspaceID={workspaceID}/><Agents experiment={detail} schema={schema}/><Gates experiment={detail}/>
   <section className="panel"><h2>Record an independent review</h2><p>Only an authorized reviewer may submit their own assessment. Agent summaries and automatic measurements are not human review.</p><form onSubmit={event=>{event.preventDefault();void mutation('review');}}><fieldset disabled={!!busy||!schema.authorization.can_review}><div className="lab-controls"><label>Review category<select aria-label="Review category" value={reviewKind} onChange={event=>setReviewKind(event.target.value)}>{reviewKinds.map(kind=><option key={kind} value={kind}>{readable(kind)}</option>)}</select></label><label>Review decision<select aria-label="Review decision" value={decision} onChange={event=>setDecision(event.target.value)}><option value="approve">Approve</option><option value="reject">Reject</option></select></label></div><label>Evidence record ID<input aria-label="Review evidence ID" value={evidenceID} maxLength={160} required pattern="[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}" onChange={event=>setEvidenceID(event.target.value)}/></label><label>Review notes<textarea aria-label="Review notes" value={notes} maxLength={4000} minLength={10} rows={3} required onChange={event=>setNotes(event.target.value)}/></label><button className="secondary-button" disabled={notes.trim().length<10||!evidenceID} type="submit">Record review</button></fieldset></form></section></>}
   </div></div></>}
 </div>;
}
