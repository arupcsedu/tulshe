import {storeAccountValue} from '../localPrivacy';
import {useEffect,useRef,useState} from 'react';
import {api,APIError,requestContext} from '../api';
import {composerModel,creationType,sameDisplayedTerms,restoreCreation,preparedNeedsRefresh,preparedAvailabilityValid,type CreationType,type Difficulty,type PreparedCreation} from '../composer';
import {quoteExpired} from '../state';
import {executionLimit} from '../progress';
import {availabilityLabel} from '../availability';
import AvailabilityDetails from '../AvailabilityDetails';
import GenerationLimit from '../GenerationLimit';
import type {Capabilities,Capability,Job,Quote} from '../../../../sdk/typescript';

interface Unit {id:string;prompt:string;prepared?:PreparedCreation;job?:Job;error?:string}
const initial=():Unit=>({id:crypto.randomUUID(),prompt:''});
const fundingLabel=(source:Quote['funding_source'])=>source==='allowance'?'Included credits':source==='paid'?'Purchased credits':source==='mixed'?'Included and purchased credits':null;

function BatchTerms({quote,capability}:{quote?:Quote;capability?:Capability}){
 const expiry=quote?availabilityLabel(quote.expires_at):null;
 const cancelTerms=quote?quote.cancel_terms:capability?.cancel_terms,partialTerms=quote?quote.partial_terms:capability?.partial_terms,dataTerms=quote?quote.data_handling_terms:capability?.data_handling_terms;
 return <div className="batch-terms" role="group" aria-label="Creation terms">
  <p>Model: <strong>{quote?.model_id??capability?.name??capability?.model_id??'Unavailable'}</strong></p>
  <GenerationLimit limits={quote?quote.limits:capability?.limits}/>
  <AvailabilityDetails capability={capability} quote={quote}/>
  {quote&&<p>{fundingLabel(quote.funding_source)?`Funding: ${fundingLabel(quote.funding_source)}.`:'Saved funding details are unavailable.'}</p>}
  {quote&&(expiry?<p>Price available until <time dateTime={quote.expires_at}>{expiry}</time>.</p>:<p>Saved price expiry is unavailable.</p>)}
  {cancelTerms&&<p>{cancelTerms}</p>}
  {partialTerms&&<p>{partialTerms}</p>}
  {dataTerms&&<p>{dataTerms}</p>}
 </div>;
}

export default function BatchCreation({projectID,catalog,writable,onJob,onError,onFinished}:{projectID:string;catalog:Capabilities|null;writable:boolean;onJob:(job:Job)=>void;onError:(error:unknown)=>void;onFinished:()=>Promise<void>}){
 const context=requestContext();const storage=`tulshe:batch:${context.userID}:${context.workspaceID}:${projectID}`;
 const [units,setUnits]=useState<Unit[]>(()=>{try{const saved=JSON.parse(sessionStorage.getItem(storage)??'null');if(Array.isArray(saved?.units))return saved.units.map((unit:Unit)=>({...unit,prepared:unit.prepared?restoreCreation(JSON.stringify(unit.prepared),context.workspaceID)??undefined:undefined}));}catch{}return [initial()];});
 const [group,setGroup]=useState<CreationType>(()=>{try{return JSON.parse(sessionStorage.getItem(storage)??'{}').group??'text';}catch{return 'text';}}),[difficulty,setDifficulty]=useState<Difficulty>(()=>{try{return JSON.parse(sessionStorage.getItem(storage)??'{}').difficulty??'standard';}catch{return 'standard';}}),[model,setModel]=useState(()=>{try{return JSON.parse(sessionStorage.getItem(storage)??'{}').model??'auto';}catch{return 'auto';}}),[busy,setBusy]=useState(false),[message,setMessage]=useState('');
 const lock=useRef(false),alive=useRef(true);useEffect(()=>{alive.current=true;return()=>{alive.current=false;};},[]);
 const choice=composerModel(catalog,group,difficulty,model);const cap=choice.capability;const eligible=catalog?.capabilities.filter(item=>creationType(item.mode)===group&&!item.external)??[];
 const uncertain=units.some(unit=>unit.prepared?.phase==='uncertain'||unit.prepared?.phase==='submitting');
 const maximum=units.filter(unit=>!unit.job&&unit.prompt.trim()).reduce((sum,unit)=>sum+(unit.prepared?.quote.max_credits??cap?.price_credits??0),0);
 const quotedCapability=(quote:Quote)=>catalog?.capabilities.find(item=>item.id===quote.capability_id&&item.route===quote.route);
 useEffect(()=>{storeAccountValue(context.userID,storage,JSON.stringify({units,group,difficulty,model}),{workspaceID:context.workspaceID,projectID});},[units,group,difficulty,model,storage]);
 function setUnit(id:string,value:Partial<Unit>){setUnits(current=>current.map(unit=>unit.id===id?{...unit,...value}:unit));}
 function settings(action:()=>void){action();setUnits(current=>current.map(unit=>unit.job?unit:{...unit,prepared:undefined,error:undefined}));}
 async function createBatch(){if(lock.current)return;lock.current=true;setBusy(true);setMessage('');let working=[...units];const current=()=>{const scope=requestContext();return alive.current&&scope.userID===context.userID&&scope.workspaceID===context.workspaceID;};function keep(){storeAccountValue(context.userID,storage,JSON.stringify({units:working,group,difficulty,model}),{workspaceID:context.workspaceID,projectID});if(current())setUnits([...working]);}
  try{for(let index=0;index<working.length;index++){
   let unit=working[index];if(unit.job||!unit.prompt.trim())continue;let prepared=unit.prepared;let dispatching=false;
   try{
    const now=Date.now();let unseenAvailability=false;
    if(prepared&&preparedNeedsRefresh(prepared,now,quotedCapability(prepared.quote))){
     unseenAvailability=!preparedAvailabilityValid(prepared.quote,now,quotedCapability(prepared.quote));
     prepared=undefined;working[index]={...unit,prepared:undefined,error:undefined};keep();
    }
    if(!prepared){
     if(!cap||cap.external||cap.available===false||cap.readiness==='blocked')throw new Error('Choose an available first-party model.');
     const quote=await api.quote(projectID,model,unit.prompt,{},[],undefined,{mode_group:group,difficulty,selection:model==='auto'?'auto':'explicit'});if(!current())return;
     if(model!=='auto'&&(quote.capability_id!==cap.id||quote.model_id!==cap.model_id))throw new Error('The server changed the explicit model. This item was not submitted.');
     if(executionLimit(cap.limits)!==null&&executionLimit(quote.limits)===null)throw new Error('The current generation time limit is unavailable. Refresh models before creating this item.');
     if(quoteExpired(quote))throw new Error('The price expired before creation. This draft is saved; try Create batch again.');
     if(!preparedAvailabilityValid(quote,Date.now(),quotedCapability(quote)))throw new Error('Current availability terms are unavailable. This item was not submitted. Refresh models before creating.');
     prepared={quote,key:crypto.randomUUID(),phase:'ready'};working[index]={...unit,prepared,error:undefined};keep();
     if(unseenAvailability||!sameDisplayedTerms(quote,cap,catalog?.price_version,catalog?.routing?.version)){
      setMessage('The model, credit, generation time or availability terms changed. Updated terms are shown for this item. Create batch again to use them.');break;
     }
    }
    if(!current())return;
    dispatching=true;prepared={...prepared,phase:'submitting'};working[index]={...unit,prepared,error:undefined};keep();const job=await api.submit(prepared.quote.id,prepared.key);working[index]={...unit,prepared:undefined,job,error:undefined};keep();if(!current())return;
   }catch(error){const definite=error instanceof APIError&&error.status>=400&&error.status<500&&![401,403,408].includes(error.status);working[index]={...working[index],prepared:dispatching&&!definite&&prepared?{...prepared,phase:'uncertain'}:undefined,error:error instanceof Error?error.message:'Submission interrupted.'};keep();if(current()){setMessage(dispatching&&!definite?'Retry the batch to reconcile this same quote and job key. Remaining items have not been submitted.':'The batch paused. Accepted items are listed below; remaining drafts are preserved.');if(error instanceof APIError&&error.status===401)onError(error);}break;}
  }if(current())await onFinished();}finally{lock.current=false;if(current())setBusy(false);}
 }
 return <details className="panel"><summary>Batch creation</summary><p>Create up to10 text, music, image, video or research drafts in this project. Each item keeps its own quote, charge and retry identity. This batch supports first-party text prompts; add files through Create.</p>
  <fieldset disabled={!writable||busy||uncertain}><legend className="sr-only">Batch settings</legend><div className="settings-grid">
   <label>Batch task<select aria-label="Batch task" value={group} onChange={event=>settings(()=>{setGroup(event.target.value as CreationType);setModel('auto');})}>{[['text','Texts'],['music','Music'],['image','Images'],['video','Videos'],['research','Research']].map(([id,label])=><option value={id} key={id}>{label}</option>)}</select></label>
   <label>Batch model<select aria-label="Batch model" value={model} onChange={event=>settings(()=>setModel(event.target.value))}><option value="auto">Auto</option>{eligible.map(value=><option key={value.id} value={value.id} disabled={value.available===false||value.readiness==='blocked'}>{value.name}{value.available===false||value.readiness==='blocked'?' · unavailable':''}</option>)}</select></label>
   <label>Batch difficulty<select aria-label="Batch difficulty" value={difficulty} onChange={event=>settings(()=>setDifficulty(event.target.value as Difficulty))}>{['simple','standard','advanced'].map(value=><option key={value}>{value}</option>)}</select></label>
  </div>{units.map((unit,index)=><div className="batch-unit" key={unit.id} role="group" aria-label={`Batch item ${index+1}`}>
   <label>Batch prompt {index+1}<textarea disabled={!!unit.job} maxLength={32000} value={unit.prompt} onChange={event=>setUnit(unit.id,{prompt:event.target.value,prepared:undefined,error:undefined})}/></label>
   <p>{unit.job?`${unit.job.state} · ${unit.job.max_credits} credits reserved`:unit.prepared?`${unit.prepared.quote.max_credits} credits maximum · ${unit.prepared.phase}`:`${cap?.price_credits??'—'} credits maximum`}</p>
   {!unit.job&&<BatchTerms quote={unit.prepared?.quote} capability={unit.prepared?quotedCapability(unit.prepared.quote):cap}/>}
   {unit.error&&<p role="alert">{unit.error}</p>}{!unit.job&&<button className="text-button" onClick={()=>setUnits(current=>current.filter(value=>value.id!==unit.id))}>Remove item {index+1}</button>}
  </div>)}<button className="secondary-button" disabled={units.length>=10} onClick={()=>setUnits(current=>[...current,initial()])}>Add batch item</button></fieldset>
  <p><strong>{maximum} cumulative credits maximum for remaining non-empty drafts</strong></p><p>{cap?.name} · {choice.route?.limitation??''} {cap?.limitation}</p>
  {cap?.inputs?.includes('lyrics')&&<p>Batch music uses blank lyrics and creates instrumental tracks. Use Create to supply lyrics and style.</p>}
  <p role="status">{message}</p><button className="primary-button" disabled={!writable||busy||!units.some(unit=>!unit.job&&unit.prompt.trim())||(!uncertain&&!cap)} onClick={createBatch}>{uncertain?'Retry same batch attempts':'Create batch'}</button>
  {units.filter(unit=>unit.job).map(unit=><button className="job-row" key={unit.id} onClick={()=>onJob(unit.job!)}>{unit.prompt.slice(0,80)} · {unit.job?.id} · open job</button>)}
 </details>;
}
