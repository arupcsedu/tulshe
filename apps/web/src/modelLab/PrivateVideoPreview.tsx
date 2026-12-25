import {useEffect,useRef,useState} from 'react';
import {APIError,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import VideoDurationControl from '../VideoDurationControl';
import {labAPI} from './api';
import {definitePrivatePreviewRejection,privateVideoPreviewAPI} from './privateVideoPreviewAPI';
import {matchesPrivatePreviewAdmission,privatePreviewCredits,privatePreviewDraftError,privatePreviewPendingKey,privatePreviewScope,restorePrivatePreviewPending,type PrivatePreviewTiming,type PrivateVideoPreviewSchema} from './privateVideoPreview';
import type {LabExperiment,LabPending} from './types';

export default function PrivateVideoPreview({userID,workspaceID,onAccepted,onError}:{userID:string;workspaceID:string;onAccepted:(value:LabExperiment)=>void;onError:(error:unknown)=>void}){
 const [schema,setSchema]=useState<PrivateVideoPreviewSchema|null>(null),[profileID,setProfileID]=useState(''),[prompt,setPrompt]=useState(''),[duration,setDuration]=useState(20),[durationValid,setDurationValid]=useState(true);
 const [confirmed,setConfirmed]=useState(false),[pending,setPending]=useState<LabPending|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const [timing,setTiming]=useState<{key:string;value?:PrivatePreviewTiming;error?:string}|null>(null);
 const [timingRetry,setTimingRetry]=useState(0);
 const epoch=useRef(0),reads=useRef(0),locked=useRef(false),accepted=useRef(onAccepted),failure=useRef(onError);accepted.current=onAccepted;failure.current=onError;
 const key=privatePreviewPendingKey(userID,workspaceID),current=(generation:number)=>generation===epoch.current&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 function fail(value:unknown){setError(value instanceof Error?value.message:'Custom video comparison is unavailable.');if(value instanceof APIError&&[401,403].includes(value.status)){setSchema(null);setConfirmed(false);if(value.status===401||value.code==='workspace_access_removed')failure.current(value);}}
 async function load(generation=epoch.current){if(locked.current)return;const read=++reads.current;setBusy(true);
  try{const next=await privateVideoPreviewAPI.schema();if(!current(generation)||read!==reads.current)return;setSchema(next);setError('');setConfirmed(false);}
  catch(value){if(current(generation)&&read===reads.current)fail(value);}finally{if(current(generation)&&read===reads.current)setBusy(false);}
 }
 useEffect(()=>{const generation=++epoch.current;setSchema(null);setProfileID('');setPrompt('');setDuration(20);setDurationValid(true);setConfirmed(false);setError('');setNotice('');setPending(restorePrivatePreviewPending(sessionStorage.getItem(key),userID,workspaceID));void load(generation);return()=>{epoch.current++;};},[userID,workspaceID]);
 const profile=schema?.profiles.find(value=>value.id===profileID),draftError=privatePreviewDraftError(profile,prompt,duration,durationValid),credits=profile&&durationValid?privatePreviewCredits(profile,duration):null;
 const timelineSupported=schema?.timeline_preview_supported===true;
 const timingKey=timelineSupported&&schema?.authorization.can_create&&profile&&!draftError&&!pending
  ?JSON.stringify([userID,workspaceID,profile.profile_digest,prompt.trim(),duration]):null;
 const currentTiming=timingKey&&timing?.key===timingKey?timing:null;
 const timelineReady=!timelineSupported||!!currentTiming?.value;
 useEffect(()=>{setConfirmed(false);},[profile?.profile_digest]);
 useEffect(()=>{
  if(!timingKey)return;
  let active=true;
  const abort=new AbortController();
  const timer=window.setTimeout(()=>{
   void privateVideoPreviewAPI.timeline(prompt.trim(),duration,AbortSignal.any([abort.signal,AbortSignal.timeout(12000)]))
    .then(value=>{if(active)setTiming({key:timingKey,value});})
    .catch((failure:unknown)=>{if(active)setTiming({key:timingKey,error:failure instanceof Error?failure.message:'The timeline check failed.'});});
  },450);
  return ()=>{active=false;window.clearTimeout(timer);abort.abort();};
 },[duration,prompt,timingKey,timingRetry]);
 async function recover(){if(!pending||locked.current)return;locked.current=true;setBusy(true);setError('');const generation=epoch.current;
  try{const value=await labAPI.byRequest(pending.requestID);if(!current(generation))return;if(value.request_id!==pending.requestID||!privatePreviewScope(value))throw new Error('The original request cannot be verified as this custom comparison.');accepted.current(value);sessionStorage.removeItem(key);setPending(null);setNotice('Recovered the original custom comparison. No generation was resubmitted.');}
  catch(value){if(current(generation)){if(value instanceof APIError&&value.status===404)setError('No original comparison is recorded yet. Check its status again; another submission remains blocked.');else fail(value);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 async function create(event:React.FormEvent){event.preventDefault();if(locked.current||busy||pending||!profile||draftError||!timelineReady||!confirmed||!schema?.authorization.can_create)return;locked.current=true;setBusy(true);setError('');setNotice('');const generation=epoch.current,acceptedPrompt=prompt.trim(),receipt={requestID:crypto.randomUUID(),userID,workspaceID};
  try{const raw=JSON.stringify(receipt);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw new Error('The request identity could not be saved. No comparison was submitted.');setPending(receipt);
   const value=await privateVideoPreviewAPI.create(profile,receipt,acceptedPrompt,duration);if(!current(generation))return;if(!matchesPrivatePreviewAdmission(value,profile,receipt,acceptedPrompt,duration,currentTiming?.value?.sha256))throw new Error('The accepted custom comparison could not be verified. Recover the original request.');accepted.current(value);sessionStorage.removeItem(key);setPending(null);setConfirmed(false);setNotice('Custom comparison recorded. Follow the baseline and candidate videos in experiment status.');
  }catch(value){if(current(generation)){if(definitePrivatePreviewRejection(value)){sessionStorage.removeItem(key);setPending(null);if(!(value instanceof APIError&&value.code==='model_lab_private_preview_timeline_invalid'))setSchema(null);setConfirmed(false);}fail(value);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 return <section className="panel lab-custom-comparison" aria-label="Custom video comparison"><div className="model-lab-header"><div><h2>Private video comparison</h2><p>Write one scene and generate it with LTX2.5 baseline and the private Tulshe candidate.</p></div><button className="secondary-button" disabled={busy} onClick={()=>void load()}>Refresh comparison profiles</button></div>
  <p className="lab-muted">Private experimental testing. Video quality and release remain unqualified.</p>
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{pending&&<div><p role="status">The original custom comparison is unconfirmed. Check that request before starting another.</p><button className="primary-button" disabled={busy} onClick={()=>void recover()}>Check original custom comparison</button></div>}
  {schema&&<>{schema.authorization.reason&&<p>{schema.authorization.reason}</p>}<form onSubmit={create}><fieldset disabled={busy||!!pending||!schema.authorization.can_create}>
   <label>Private candidate<select aria-label="Private candidate" value={profileID} onChange={event=>{setProfileID(event.target.value);setDuration(20);setConfirmed(false);}}><option value="">Choose a private candidate</option>{schema.profiles.map(value=><option key={value.id} value={value.id}>{value.label}</option>)}</select></label>
   <label>Scene prompt<textarea aria-label="Comparison scene prompt" rows={5} maxLength={profile?.limits.max_prompt_characters??2000} value={prompt} onChange={event=>{setPrompt(event.target.value);setConfirmed(false);}} placeholder="Describe the subjects, setting, action, camera movement and lighting for both models."/></label>
   {timelineSupported&&<p className="lab-muted">For a timed story, start each beat on a new line, such as <code>[0:00–0:05]</code>. Put details that apply throughout above the first beat. Cover the selected duration with consecutive beats.</p>}
   <VideoDurationControl label="Comparison duration (seconds)" values={Array.from({length:11},(_,index)=>20+index)} value={duration} disabled={busy||!!pending||!schema.authorization.can_create||!profile} resetKey={userID+':'+workspaceID+':'+(profile?.profile_digest??'')} onChange={value=>{setDuration(value);setConfirmed(false);}} onValidityChange={state=>{setDurationValid(state.valid);setConfirmed(false);}}/>
   {profile&&<div className="lab-budget"><p>Two videos · same scene, duration and settings · {profile.parameters.resolution} · {profile.parameters.aspect_ratio} · seed {profile.parameters.seed}.</p><p>{credits===null?'Choose a valid duration to see the credit ceiling.':`Credit ceiling: ${credits.toLocaleString()} credits for both videos and nine agent calls.`}</p><p>Execution limit: {profile.limits.max_execution_seconds/3600} hours · storage limit: {profile.limits.max_storage_bytes/1048576} MiB. Long comparisons may take substantially longer than their playback duration.</p></div>}
   {profile&&draftError&&<p role="status">{draftError}</p>}
   {timingKey&&!currentTiming&&<p role="status">Checking story timing…</p>}
   {currentTiming?.error&&<div><p role="status">{currentTiming.error}</p><button type="button" className="text-button" onClick={()=>{setTiming(null);setTimingRetry(value=>value+1);}}>Check timeline again</button></div>}
   {currentTiming?.value?.timeline&&<section aria-label="Shared video timeline"><h3>Shared video timeline</h3>
    <ol>{currentTiming.value.timeline.beats.map(beat=><li key={beat.id}><strong>{Number((beat.start_frame/24).toFixed(3))}–{Number((beat.end_frame/24).toFixed(3))} s</strong> {beat.text}</li>)}</ol>
   </section>}
   <label className="lab-check"><input type="checkbox" checked={confirmed} disabled={!!draftError||!timelineReady} onChange={event=>setConfirmed(event.target.checked)}/>{currentTiming?.value?.timeline?'Use this timeline and duration for both models within the displayed limits.':'Use this prompt and duration for both models within the displayed credit, execution and storage limits.'}</label>
   <button className="primary-button" disabled={!profile||!!draftError||!timelineReady||!confirmed||busy||!!pending||!schema.authorization.can_create} type="submit">Generate baseline and candidate</button>
  </fieldset></form><p className="lab-muted">{schema.limitations.join(' ')}</p></>}
 </section>;
}
