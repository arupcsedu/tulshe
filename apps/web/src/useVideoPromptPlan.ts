import {useEffect,useRef,useState} from 'react';
import {request,requestContext} from './api';
import {storeAccountValue} from './localPrivacy';
import type {VideoOutputFormat} from './videoFormats';
import {parseVideoPlan,videoPlanApprovalError,videoPlanPending,videoPlanMatchesFormat,type VideoPlan} from './videoPlanning';

type Draft={context:string;id:string|null;key:string;body:Record<string,unknown>};
type Options={enabled:boolean;context:string;body:Record<string,unknown>;outputFormat?:VideoOutputFormat|null;maxLength:number;onApproved:(plan:VideoPlan)=>void;onError:(error:unknown)=>void};
const durable=(context:string)=>{const v=JSON.parse(context);delete v.generation;delete v.section;return JSON.stringify(v);};

/** Persist only the original planning receipt identity, never a second model intent. */
export function useVideoPromptPlan(options:Options){
 const [plan,setPlan]=useState<VideoPlan|null>(null),[value,setValue]=useState(''),[busy,setBusy]=useState(false);
 const current=useRef(options);current.current=options;
 const observed=useRef<VideoPlan|null>(null);
 const record=useRef<Draft|null>(null),approval=useRef(false),owner=useRef<object|null>(null),shownProposal=useRef('');
 const account=requestContext(),key=`tulshe:video-plan:${account.userID}:${account.workspaceID}`;
 const storage=useRef({key,userID:account.userID,workspaceID:account.workspaceID});storage.current={key,userID:account.userID,workspaceID:account.workspaceID};
 const save=(draft:Draft)=>{const s=storage.current;record.current=draft;storeAccountValue(s.userID,s.key,JSON.stringify(draft),{workspaceID:s.workspaceID,projectID:String(draft.body.project_id??'')});};
 const cancelReceipt=(draft:Draft)=>{
  const bound=JSON.parse(draft.context),active=requestContext();
  if(draft.id&&bound.user===active.userID&&bound.workspaceID===active.workspaceID&&observed.current?.state!=='approved')void request(`/v1/video-plans/${encodeURIComponent(draft.id)}/cancel`,{method:'POST'}).catch(()=>{});
 };
 const reset=(cancel=true)=>{
  const old=record.current;record.current=null;approval.current=false;owner.current=null;shownProposal.current='';setPlan(null);setValue('');setBusy(false);
  sessionStorage.removeItem(storage.current.key);
  if(cancel&&old)cancelReceipt(old);
  observed.current=null;
 };
 const accept=(raw:unknown,draft:Draft)=>{
  const parsed=parseVideoPlan(raw);
  const expired=parsed?.state==='expired'&&parsed.proposal===null&&parsed.critic===null;
  if(!parsed||parsed.workspace_id!==storage.current.workspaceID||(draft.id!==null&&parsed.id!==draft.id)||(!expired&&parsed.original_prompt!==draft.body.prompt)||parsed.capability_id!==draft.body.capability_id||parsed.duration_seconds!==(draft.body.parameters as Record<string,unknown>).duration_seconds)throw new Error('The video planning receipt could not be verified. No video was submitted.');
  if(!videoPlanMatchesFormat(parsed,draft.body.parameters as Record<string,unknown>,current.current.outputFormat))throw new Error('The approved video format differs from this draft. Prepare a new proposal before creating.');
  observed.current=parsed;save({...draft,id:parsed.id});setPlan(parsed);
  if(parsed.proposal&&shownProposal.current!==parsed.proposal.proposal_sha256){shownProposal.current=parsed.proposal.proposal_sha256;setValue(parsed.proposal.compiled_prompt);}
  if(parsed.state==='approved'){
   setValue(parsed.approved_prompt??'');
   if(approval.current){approval.current=false;current.current.onApproved(parsed);}
  }
  return parsed;
 };
 useEffect(()=>{
  const previous=record.current;if(previous&&previous.context!==durable(options.context))cancelReceipt(previous);
  owner.current=null;approval.current=false;record.current=null;shownProposal.current='';setPlan(null);setValue('');setBusy(false);
  if(!options.enabled||!account.userID||!account.workspaceID)return;
  let stored:Draft|null=null;
  try{const raw=sessionStorage.getItem(key);if(raw){const v=JSON.parse(raw);if(v&&typeof v.context==='string'&&typeof v.key==='string'&&(v.id===null||typeof v.id==='string')&&v.body&&typeof v.body==='object')stored=v;}}catch{}
  if(!stored)return;
  if(stored.context!==durable(options.context)){sessionStorage.removeItem(key);return;}
  record.current=stored;
  if(!stored.id)return; // Another deliberate Create recovers the same POST/key after a lost ACK.
  const observer={};owner.current=observer;setBusy(true);
  void request(`/v1/video-plans/${encodeURIComponent(stored.id)}`).then(raw=>{
   if(owner.current===observer&&record.current===stored)accept(raw,stored!);
  }).catch(error=>{if(owner.current===observer)current.current.onError(error);}).finally(()=>{if(owner.current===observer){owner.current=null;setBusy(false);}});
 },[options.enabled,options.context,key]);
 useEffect(()=>{
  if(!plan||!videoPlanPending(plan))return;
  const draft=record.current;if(!draft?.id)return;let cancelled=false;
  const timer=window.setTimeout(()=>{void request(`/v1/video-plans/${encodeURIComponent(draft.id!)}`).then(raw=>{
   if(!cancelled&&record.current?.id===draft.id&&draft.context===durable(current.current.context))accept(raw,draft);
  }).catch(error=>{if(!cancelled){current.current.onError(error);setPlan(current=>current?{...current}:null);}});},1200);
  return()=>{cancelled=true;window.clearTimeout(timer);};
 },[plan]);
 async function start(){
  if(owner.current)return;
  const config=current.current,context=durable(config.context);
  const original=record.current?.context===context?record.current:{context,id:null,key:crypto.randomUUID(),body:config.body};
  save(original);const token={};owner.current=token;setBusy(true);
  try{
   const raw=original.id?await request(`/v1/video-plans/${encodeURIComponent(original.id)}`):await request('/v1/video-plans',{method:'POST',headers:{'Idempotency-Key':original.key},body:JSON.stringify(original.body)});
   if(owner.current===token&&context===durable(current.current.context))accept(raw,original);
  }catch(error){if(owner.current===token)current.current.onError(error);}
  finally{if(owner.current===token){owner.current=null;setBusy(false);}}
 }
 async function approve(){
  const original=record.current;if(!original?.id||!plan||owner.current)return;
  const problem=plan.state==='approved'?null:videoPlanApprovalError(plan,value,{maxLength:current.current.maxLength});
  if(problem){current.current.onError(new Error(problem));return;}
  const token={};owner.current=token;approval.current=true;setBusy(true);
  try{
   const raw=await request(`/v1/video-plans/${encodeURIComponent(original.id)}/approve`,{method:'POST',body:JSON.stringify({prompt:value,draft_sha256:plan.draft_sha256})});
   if(owner.current===token&&original.context===durable(current.current.context))accept(raw,original);
  }catch(error){if(owner.current===token){approval.current=false;current.current.onError(error);}}
  finally{if(owner.current===token){owner.current=null;setBusy(false);}}
 }
 return {plan,value,setValue,busy,start,approve,reset};
}
