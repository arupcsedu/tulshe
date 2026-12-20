import {useEffect,useRef,useState} from 'react';
import {APIError,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {saveBlob} from '../artifacts';
import SourceReview from './SourceReview';
import CampaignExecution from './CampaignExecution';
import CampaignAssessments from './CampaignAssessments';
import {curriculumPendingKey,restoreCurriculumPending} from './curriculum';
import {curriculumAPI,definiteCampaignRejection,downloadReviewPacket} from './curriculumAPI';
import type {Curriculum as CurriculumData,CurriculumPending,CurriculumCampaign,CurriculumStage} from './curriculum';
import {readable} from './helpers';

export default function Curriculum({userID,workspaceID,onError}:{userID:string;workspaceID:string;onError:(error:unknown)=>void}){
 const [data,setData]=useState<CurriculumData|null>(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[pending,setPending]=useState<CurriculumPending|null>(null);
 const [revisionReasons,setRevisionReasons]=useState<Record<string,string>>({});
 const epoch=useRef(0),reads=useRef(0),locked=useRef(false),downloads=useRef(new AbortController()),failure=useRef(onError);failure.current=onError;
 const current=(generation:number)=>epoch.current===generation&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 function fail(error:unknown){setError(error instanceof Error?error.message:'Dataset campaign status is unavailable.');if(error instanceof APIError&&[401,403].includes(error.status)){setData(null);if(error.status===401||error.code==='workspace_access_removed')failure.current(error);}}
 async function load(generation=epoch.current){
  if(locked.current)return;const revision=++reads.current;setBusy(true);
  try{
   const next=await curriculumAPI.get();if(!current(generation)||revision!==reads.current)return;setData(next);setError('');
   const receipt=restoreCurriculumPending(sessionStorage.getItem(curriculumPendingKey(userID,workspaceID)),userID,workspaceID);
   let recorded=!!receipt&&next.stages.some(stage=>stage.id===receipt.datasetID&&[stage.campaign,...stage.history??[]].some(campaign=>campaign?.request_id===receipt.requestID&&campaign.dataset_id===receipt.datasetID));
   if(receipt&&!recorded){
    try{const original=await curriculumAPI.byRequest(receipt.requestID);if(!current(generation)||revision!==reads.current)return;recorded=original.request_id===receipt.requestID&&original.dataset_id===receipt.datasetID;}
    catch(error){if(!(error instanceof APIError&&error.status===404))throw error;}
   }
   if(receipt&&recorded){
    sessionStorage.removeItem(curriculumPendingKey(userID,workspaceID));setPending(null);setNotice('The original dataset campaign is recorded. Status was recovered without repeating the request.');
   }
  }catch(error){if(current(generation)&&revision===reads.current)fail(error);}finally{if(current(generation)&&revision===reads.current)setBusy(false);}
 }
 useEffect(()=>{
  const generation=++epoch.current,controller=new AbortController();downloads.current=controller;setData(null);setError('');setNotice('');setRevisionReasons({});setPending(restoreCurriculumPending(sessionStorage.getItem(curriculumPendingKey(userID,workspaceID)),userID,workspaceID));void load(generation);
  return()=>{epoch.current++;controller.abort();};
 },[userID,workspaceID]);
 async function create(datasetID:string){
  if(locked.current||busy||pending||!data?.authorization.can_setup||!data.stages.some(stage=>stage.id===datasetID&&!stage.locked&&!stage.campaign))return;
  locked.current=true;setBusy(true);setError('');setNotice('');const generation=epoch.current;
  const receipt={requestID:crypto.randomUUID(),datasetID,userID,workspaceID},key=curriculumPendingKey(userID,workspaceID);
  try{
   const raw=JSON.stringify(receipt);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw new Error('The dataset request could not be saved. No campaign was submitted.');setPending(receipt);
   await curriculumAPI.create(receipt);if(!current(generation))return;
   sessionStorage.removeItem(key);setPending(null);setNotice('Dataset campaign created. Training waits for verified data, the frozen experiment matrix and resource qualification.');
   const next=await curriculumAPI.get();if(current(generation))setData(next);
  }catch(error){if(current(generation)){if(definiteCampaignRejection(error)){sessionStorage.removeItem(key);setPending(null);}fail(error);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 async function revise(stage:CurriculumStage){
  const campaign=stage.campaign,reason=(campaign&&revisionReasons[campaign.id]||'').trim();
  if(locked.current||busy||pending||!data?.authorization.can_setup||stage.locked||!campaign?.is_current||!Number.isSafeInteger(campaign.head_epoch)||reason.length<20||reason.length>2000)return;
  locked.current=true;setBusy(true);setError('');setNotice('');const generation=epoch.current,receipt={requestID:crypto.randomUUID(),datasetID:stage.id,userID,workspaceID},key=curriculumPendingKey(userID,workspaceID);
  try{
   const raw=JSON.stringify(receipt);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw new Error('The version request could not be saved. No new version was submitted.');setPending(receipt);
   await curriculumAPI.revise(campaign.id,campaign.head_epoch!,reason,receipt);if(!current(generation))return;setData(null);
   sessionStorage.removeItem(key);setPending(null);setRevisionReasons({});setNotice('New campaign version recorded. Previous evidence remains in history; this version requires its own verified evidence.');
   const next=await curriculumAPI.get();if(current(generation))setData(next);
  }catch(error){if(current(generation)){if(definiteCampaignRejection(error)){sessionStorage.removeItem(key);setPending(null);}if(!definiteCampaignRejection(error)||error instanceof APIError&&['campaign_head_changed','campaign_superseded'].includes(error.code))setData(null);fail(error);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 async function reviewPacket(campaign:CurriculumCampaign){
  if(locked.current||busy||!campaign.review_packet)return;locked.current=true;setBusy(true);setError('');const generation=epoch.current;
  try{const blob=await downloadReviewPacket(campaign.id,campaign.review_packet,{userID,workspaceID},downloads.current.signal);if(current(generation))saveBlob(blob,campaign.review_packet.filename);}
  catch(error){if(current(generation)&&!downloads.current.signal.aborted)fail(error);}finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 return <section className="panel lab-curriculum" aria-label="Dataset campaign sequence"><div className="model-lab-header"><div><h2>Dataset campaigns</h2><p>Complete every planned technique and its release decision before opening the next dataset.</p></div><button className="secondary-button" disabled={busy} onClick={()=>void load()}>Refresh dataset campaigns</button></div>
  {error&&<p role="alert" className="lab-error">{error}</p>}{notice&&<p role="status" className="lab-notice">{notice}</p>}{busy&&!data&&<p role="status">Loading dataset campaigns…</p>}
  {pending&&<p role="status">The original campaign request is unconfirmed. Refresh dataset campaigns to check its status; another campaign submission stays blocked.</p>}
  {data&&<><p className="lab-muted">{data.authorization.reason??'A100s 0 and 4 only. Each dataset starts from the pinned LTX-2.5 base.'}</p><ol className="lab-curriculum-stages">{data.stages.map(stage=><li key={stage.id}><article aria-label={stage.label}><div className="model-lab-header"><h3>{stage.label}</h3><span className="lab-status">{stage.locked?'Locked':readable(stage.status)}</span></div>
   {stage.lock_reason&&<p>{stage.lock_reason}</p>}{stage.campaign&&<p>Campaign: {stage.campaign.id}{stage.campaign.revision&&<> · version {stage.campaign.revision}</>} · {readable(stage.campaign.state)}</p>}
   {!!stage.history?.length&&<details><summary>Campaign versions ({stage.history.length})</summary><ul>{stage.history.map(version=><li key={version.id}>Version {version.revision??'unknown'}: {version.id} · {version.is_current?'current':readable(version.state)}</li>)}</ul></details>}
   {stage.campaign?.review_packet&&<div className="lab-budget"><p>Source review: {stage.campaign.review_packet.examples} examples · {stage.campaign.review_packet.review_windows} clip windows · blank review form.</p><p>{stage.campaign.review_packet.purpose}</p><button className="secondary-button" disabled={busy} onClick={()=>void reviewPacket(stage.campaign!)}>Download source review packet</button><p className="lab-muted">Open index.html in the downloaded ZIP and complete the blank review form. Downloading does not record approval.</p></div>}
   {stage.campaign?.review_packet&&stage.campaign.dataset_manifest_digest&&<SourceReview key={stage.campaign.id+':'+stage.campaign.review_packet.packet_digest} campaignID={stage.campaign.id} packetDigest={stage.campaign.review_packet.packet_digest} datasetDigest={stage.campaign.dataset_manifest_digest} userID={userID} workspaceID={workspaceID}/>}
   {!!stage.campaign?.resource_profiles?.length&&<details><summary>Native prerequisite checks ({stage.campaign.resource_profiles.length})</summary><div className="lab-table-wrap"><table className="lab-table"><caption>Measured resource probes by physical GPU</caption><thead><tr><th>Configuration</th><th>GPU</th><th>Updates</th><th>Executor wall</th><th>Peak allocated memory</th></tr></thead><tbody>{stage.campaign.resource_profiles.map(profile=><tr key={profile.native_action_id??profile.config_digest}><th scope="row">{profile.trial_id??profile.config_digest.slice(0,8)}</th><td>{profile.physical_device===0||profile.physical_device===4?`A100 ${profile.physical_device}`:'Not recorded'}</td><td>{profile.new_updates??profile.updates}</td><td>{profile.measurements.elapsed_seconds.toFixed(2)} s</td><td>{(profile.measurements.peak_vram_bytes/1024**3).toFixed(2)} GiB</td></tr>)}</tbody></table></div><p className="lab-muted">These bounded probes exclude controller startup/restoration time. They do not complete planned techniques, establish video-quality gains or measure actual operating cost.</p></details>}
   {!stage.locked&&stage.campaign?.is_current&&<CampaignExecution key={stage.campaign.id} campaignID={stage.campaign.id} userID={userID} workspaceID={workspaceID} onError={onError}/>}
   {!stage.locked&&stage.campaign?.is_current&&<CampaignAssessments key={stage.campaign.id+':assessments'} campaignID={stage.campaign.id} userID={userID} workspaceID={workspaceID}/>}
   {!stage.locked&&<><h4>Prerequisites</h4><ul>{stage.prerequisites.map(check=><li key={check.id}><strong>{check.label}</strong>: {readable(check.status)}{check.reason&&<> — {check.reason}</>}</li>)}</ul><details><summary>Required techniques ({stage.techniques.filter(technique=>technique.status==='completed').length}/10 completed)</summary><ul>{stage.techniques.map(technique=><li key={technique.id}><strong>{technique.id}: {technique.label}</strong> · {readable(technique.status)}{technique.reason&&<> — {technique.reason}</>}</li>)}</ul></details></>}
   {!stage.locked&&!stage.campaign&&<button className="secondary-button" disabled={busy||!!pending||!data.authorization.can_setup} onClick={()=>void create(stage.id)}>Create {stage.label} campaign</button>}
   {!stage.locked&&stage.campaign?.is_current&&<details><summary>Correct or restart this campaign</summary><p>Previous records remain immutable. A new version resets qualification and requires fresh held-out groups; later datasets stay locked until it closes. Active GPU work must finish and restore its services first.</p><label>Reason for new campaign version<textarea aria-label={`Reason for new ${stage.label} campaign version`} maxLength={2000} minLength={20} rows={3} value={revisionReasons[stage.campaign.id]??''} disabled={busy||!!pending||!data.authorization.can_setup} onChange={event=>setRevisionReasons(value=>({...value,[stage.campaign!.id]:event.target.value}))}/></label><button className="secondary-button" disabled={busy||!!pending||!data.authorization.can_setup||(revisionReasons[stage.campaign.id]??'').trim().length<20} onClick={()=>void revise(stage)}>Create corrected campaign version</button></details>}
  </article></li>)}</ol><p className="lab-muted">A successful training run is one piece of evidence. Release also requires held-out improvement, independent review, permitted distribution and verified web generation.</p></>}
 </section>;
}
