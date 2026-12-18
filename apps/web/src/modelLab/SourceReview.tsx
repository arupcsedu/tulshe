import {useEffect,useRef,useState} from 'react';
import {APIError,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {parseSourceReview,restoreSourceReview,reviewDecisions,sourceReviewError,sourceReviewKey} from './sourceReviews';
import type {SourceReviewDraft,SourceReviewPending,SourceReviewSummary} from './sourceReviews';
import {definiteSourceReviewRejection,sourceReviewsAPI} from './sourceReviewsAPI';
import {readable} from './helpers';

export default function SourceReview({campaignID,packetDigest,datasetDigest,userID,workspaceID}:{campaignID:string;packetDigest:string;datasetDigest:string;userID:string;workspaceID:string}){
 const [summary,setSummary]=useState<SourceReviewSummary|null>(null),[draft,setDraft]=useState<SourceReviewDraft>({items:[],reviewer_attestation:'',overall_decision:''}),[pending,setPending]=useState<SourceReviewPending|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const epoch=useRef(0),revision=useRef(0),locked=useRef(false),key=sourceReviewKey(userID,workspaceID,campaignID,packetDigest);
 const scope={userID,workspaceID,campaignID,packetDigest};
 const current=(generation:number)=>generation===epoch.current&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 function accepted(value:SourceReviewSummary){
  if(value.packet_digest!==packetDigest)throw new Error('The source-review packet changed. Refresh the dataset campaign.');
  setSummary(value);const original=restoreSourceReview(sessionStorage.getItem(key),scope);
  if(original&&value.own_review?.request_id===original.requestID){sessionStorage.removeItem(key);setPending(null);setDraft({items:[],reviewer_attestation:'',overall_decision:''});setNotice('Your original source review is recorded. Status recovery did not repeat the submission.');}
 }
 function fail(error:unknown){setError(error instanceof Error?error.message:'Source review is unavailable.');if(error instanceof APIError&&[401,403].includes(error.status)){setSummary(null);setDraft({items:[],reviewer_attestation:'',overall_decision:''});}}
 async function load(generation=epoch.current){if(locked.current)return;const read=++revision.current;setBusy(true);try{const value=await sourceReviewsAPI.get(campaignID);if(current(generation)&&read===revision.current){accepted(value);setError('');}}catch(error){if(current(generation)&&read===revision.current)fail(error);}finally{if(current(generation)&&read===revision.current)setBusy(false);}}
 useEffect(()=>{const generation=++epoch.current;setSummary(null);setDraft({items:[],reviewer_attestation:'',overall_decision:''});setError('');setNotice('');setPending(restoreSourceReview(sessionStorage.getItem(key),scope));void load(generation);return()=>{epoch.current++;};},[userID,workspaceID,campaignID,packetDigest]);
 async function fileChanged(file:File|undefined){
  if(!file||busy)return;const generation=epoch.current;setError('');
  try{if(file.size>1048576)throw new Error('The source review JSON exceeds 1 MiB.');const value=parseSourceReview(await file.text(),datasetDigest,userID);if(current(generation))setDraft(value);}catch(error){if(current(generation)){setDraft({items:[],reviewer_attestation:'',overall_decision:''});fail(error);}}
 }
 async function submit(event:React.FormEvent){
  event.preventDefault();if(locked.current||busy||pending||!summary?.authorization.can_submit||summary.own_review||sourceReviewError(draft))return;
  locked.current=true;setBusy(true);setError('');setNotice('');const generation=epoch.current,requestID=crypto.randomUUID(),receipt={...scope,requestID};
  try{const raw=JSON.stringify(receipt);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw new Error('The review request could not be saved. No review was submitted.');setPending(receipt);
   const value=await sourceReviewsAPI.create(campaignID,packetDigest,draft,requestID);if(!current(generation))return;accepted(value);sessionStorage.removeItem(key);setPending(null);setDraft({items:[],reviewer_attestation:'',overall_decision:''});setNotice('Your own source assessment is recorded. It does not approve model quality or release.');
  }catch(error){if(current(generation)){if(definiteSourceReviewRejection(error)){sessionStorage.removeItem(key);setPending(null);}fail(error);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 const invalid=sourceReviewError(draft);
 return <section className="lab-budget" aria-label="Independent source review"><div className="model-lab-header"><h4>Independent source review</h4><button className="text-button" disabled={busy} onClick={()=>void load()}>Refresh source reviews</button></div>{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{pending&&<p role="status">Your source-review submission is unconfirmed. Refresh source reviews to check the original request; no automatic retry will occur.</p>}
  {summary&&<><p>{summary.counts.total} source reviews · {summary.counts.approve} approve · {summary.counts.reject} reject · {summary.counts.needs_correction} need correction.</p><p className="lab-muted">{summary.purpose}</p>{summary.own_review?<p>Your assessment: {readable(summary.own_review.decision)}. Record {summary.own_review.id}.</p>:<><p>{summary.authorization.reason??'Submit only assessments you personally completed. The campaign operator cannot serve as its independent reviewer.'}</p><form onSubmit={submit}><fieldset disabled={busy||!!pending||!summary.authorization.can_submit}><label>Completed source review JSON<input aria-label="Completed source review JSON" type="file" accept="application/json,.json" onChange={event=>void fileChanged(event.target.files?.[0])}/></label><p>{draft.items.length} clip assessments loaded. Edit the packet’s blank JSON locally before loading it here.</p><label>Overall source decision<select aria-label="Overall source decision" value={draft.overall_decision} onChange={event=>setDraft(value=>({...value,overall_decision:event.target.value as SourceReviewDraft['overall_decision']}))}><option value="">Choose your decision</option>{reviewDecisions.map(value=><option key={value} value={value}>{readable(value)}</option>)}</select></label><label>Your human review attestation<textarea aria-label="Your human review attestation" rows={3} maxLength={2000} minLength={20} value={draft.reviewer_attestation} onChange={event=>setDraft(value=>({...value,reviewer_attestation:event.target.value}))}/></label>{invalid&&<p className="lab-muted">{invalid}</p>}<button type="submit" className="secondary-button" disabled={!!invalid||!!pending||busy||!summary.authorization.can_submit}>Submit my source review</button></fieldset></form></>}</>}
 </section>;
}
