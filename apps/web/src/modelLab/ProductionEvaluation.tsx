import {useEffect,useRef,useState} from 'react';
import {APIError,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {labAPI} from './api';
import {productionEvaluationAPI,definiteProductionRejection} from './productionEvaluationAPI';
import {productionPendingKey,restoreProductionPending} from './productionEvaluation';
import type {ProductionSchema} from './productionEvaluation';
import type {LabExperiment,LabPending} from './types';

export default function ProductionEvaluation({userID,workspaceID,onAccepted,onError}:{userID:string;workspaceID:string;onAccepted:(value:LabExperiment)=>void;onError:(error:unknown)=>void}){
 const [schema,setSchema]=useState<ProductionSchema|null>(null),[pairID,setPairID]=useState(''),[confirmed,setConfirmed]=useState(false),[pending,setPending]=useState<LabPending|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const epoch=useRef(0),reads=useRef(0),locked=useRef(false),accepted=useRef(onAccepted),failure=useRef(onError);accepted.current=onAccepted;failure.current=onError;
 const key=productionPendingKey(userID,workspaceID),current=(generation:number)=>generation===epoch.current&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 function fail(value:unknown){setError(value instanceof Error?value.message:'Private evaluation is unavailable.');if(value instanceof APIError&&[401,403].includes(value.status)){setSchema(null);setConfirmed(false);if(value.status===401||value.code==='workspace_access_removed')failure.current(value);}}
 async function load(generation=epoch.current){if(locked.current)return;const read=++reads.current;setBusy(true);
  try{const next=await productionEvaluationAPI.schema();if(!current(generation)||read!==reads.current)return;setSchema(next);setError('');setConfirmed(false);}
  catch(value){if(current(generation)&&read===reads.current)fail(value);}finally{if(current(generation)&&read===reads.current)setBusy(false);}
 }
 useEffect(()=>{const generation=++epoch.current;setSchema(null);setPairID('');setConfirmed(false);setError('');setNotice('');setPending(restoreProductionPending(sessionStorage.getItem(key),userID,workspaceID));void load(generation);return()=>{epoch.current++;};},[userID,workspaceID]);
 const pair=schema?.approved_pairs.find(value=>value.id===pairID);
 useEffect(()=>{setConfirmed(false);},[pair?.pair_digest]);
 async function recover(){if(!pending||locked.current)return;locked.current=true;setBusy(true);setError('');const generation=epoch.current;
  try{const value=await labAPI.byRequest(pending.requestID);if(!current(generation))return;if(value.request_id!==pending.requestID||value.operation!=='production_evaluation')throw new Error('The original request belongs to a different operation.');accepted.current(value);sessionStorage.removeItem(key);setPending(null);setNotice('Recovered the original private evaluation. No generation was resubmitted.');}
  catch(value){if(current(generation)){if(value instanceof APIError&&value.status===404)setError('No original evaluation is recorded yet. Check its status again; another submission remains blocked.');else fail(value);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 async function create(event:React.FormEvent){event.preventDefault();if(locked.current||busy||pending||!pair||!confirmed||!schema?.authorization.can_create)return;locked.current=true;setBusy(true);setError('');setNotice('');const generation=epoch.current,receipt={requestID:crypto.randomUUID(),userID,workspaceID};
  try{const raw=JSON.stringify(receipt);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw new Error('The request identity could not be saved. No evaluation was submitted.');setPending(receipt);
   const value=await productionEvaluationAPI.create(pair,receipt);if(!current(generation))return;if(value.operation!=='production_evaluation'||value.request_id!==receipt.requestID)throw new Error('The accepted operation could not be verified. Recover the original request.');accepted.current(value);sessionStorage.removeItem(key);setPending(null);setConfirmed(false);setNotice('Private serving evaluation recorded. Its agents and native videos appear in experiment status.');
  }catch(value){if(current(generation)){if(definiteProductionRejection(value)){sessionStorage.removeItem(key);setPending(null);setSchema(null);setConfirmed(false);}fail(value);}}
  finally{locked.current=false;if(current(generation))setBusy(false);}
 }
 return <section className="panel" aria-label="Private production evaluation"><div className="model-lab-header"><div><h2>Fixed five-second verification</h2><p>Run one approved baseline/adapter pair through all seven agents and native video generation.</p></div><button className="secondary-button" disabled={busy} onClick={()=>void load()}>Refresh private pairs</button></div>
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}{pending&&<div><p role="status">The original private evaluation is unconfirmed. Check that request; it will not be submitted again automatically.</p><button className="primary-button" disabled={busy} onClick={()=>void recover()}>Check original private evaluation</button></div>}
  {schema&&<><p className="lab-muted">{schema.authorization.reason??'Private serving qualification; video quality and release remain unqualified.'}</p><form onSubmit={create}><fieldset disabled={busy||!!pending||!schema.authorization.can_create}><label>Approved private pair<select aria-label="Approved private pair" value={pairID} onChange={event=>{setPairID(event.target.value);setConfirmed(false);}}><option value="">Choose an approved pair</option>{schema.approved_pairs.map(value=><option key={value.id} value={value.id}>{value.label}</option>)}</select></label>
  {pair&&<div className="lab-budget"><p>{pair.parameters.duration_seconds} seconds · {pair.parameters.resolution} · {pair.parameters.aspect_ratio} · seed {pair.parameters.seed}. Both variants use identical scene, reference and settings.</p><p>Ceilings: {pair.budgets.max_credits} credits · {pair.budgets.max_execution_seconds} seconds · {(pair.budgets.max_storage_bytes/1048576).toFixed(0)} MiB.</p><p className="lab-muted">Candidate adapter SHA-256 {pair.adapter_sha256}. Source campaign {pair.source_adapter_campaign_id}.</p></div>}
  <label className="lab-check"><input type="checkbox" checked={confirmed} onChange={event=>setConfirmed(event.target.checked)}/>I reviewed this fixed private pair and its execution, storage and credit ceilings.</label><button className="primary-button" disabled={!pair||!confirmed||busy||!!pending||!schema.authorization.can_create} type="submit">Start private video comparison</button></fieldset></form><p className="lab-muted">{schema.limitations.join(' ')}</p></>}
 </section>;
}
