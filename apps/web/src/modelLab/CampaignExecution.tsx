import {useEffect,useRef,useState} from 'react';
import {APIError,requestContext} from '../api';
import {storeAccountValue} from '../localPrivacy';
import {campaignExecutionAPI,definiteCampaignExecutionRejection} from './campaignExecutionAPI';
import {blocksCampaignAdmission,campaignBudgetError,campaignExecutionKey,restoreCampaignExecutionPending} from './campaignExecution';
import type {CampaignBudget,CampaignExecution as Execution,CampaignExecutionPending,CampaignRun,EngineeringProgress as Engineering} from './campaignExecution';
import {readable} from './helpers';
import EngineeringProgress from './EngineeringProgress';

export default function CampaignExecution({campaignID,userID,workspaceID,onError}:{campaignID:string;userID:string;workspaceID:string;onError:(error:unknown)=>void}){
 const [data,setData]=useState<Execution|null>(null),[run,setRun]=useState<CampaignRun|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[pending,setPending]=useState<CampaignExecutionPending|null>(null);
 const [engineering,setEngineering]=useState<Engineering|null>(null);
 const [device,setDevice]=useState(0),[selected,setSelected]=useState<string[]>([]),[budget,setBudget]=useState<CampaignBudget>({max_wall_seconds:7200,max_native_operations:30,max_storage_bytes:24*1024**3,max_credits:500});
 const epoch=useRef(0),reads=useRef(0),locked=useRef(false),failure=useRef(onError);failure.current=onError;
 const key=campaignExecutionKey(userID,workspaceID,campaignID);
 const current=(generation:number)=>epoch.current===generation&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 function fail(e:unknown){setError(e instanceof Error?e.message:'Campaign execution is unavailable.');if(e instanceof APIError&&[401,403].includes(e.status)){setData(null);setEngineering(null);setRun(null);if(e.status===401||e.code==='workspace_access_removed')failure.current(e);}}
 async function load(){const generation=epoch.current,read=++reads.current,valid=()=>current(generation)&&reads.current===read;try{
  const value=await campaignExecutionAPI.get(campaignID);if(!valid())return;setData(value);setEngineering(null);setError('');
  const original=restoreCampaignExecutionPending(sessionStorage.getItem(key),{userID,workspaceID,campaignID});setPending(original);
  if(original){try{const found=await campaignExecutionAPI.byRequest(campaignID,original.body.request_id);if(!valid())return;sessionStorage.removeItem(key);setPending(null);setRun(found);}catch(e){if(valid()&&!(e instanceof APIError&&e.status===404))fail(e);}}
  else{const latest=value.runs.find(r=>blocksCampaignAdmission(r.status))??value.runs[0];if(latest){const detail=await campaignExecutionAPI.detail(campaignID,latest.id);if(valid())setRun(detail);}}
 }catch(e){if(!valid())return;if(e instanceof APIError&&e.status===404){setData(null);setRun(null);setSelected([]);try{const value=await campaignExecutionAPI.engineering(campaignID);if(!valid())return;setEngineering(value);setError('');setPending(restoreCampaignExecutionPending(sessionStorage.getItem(key),{userID,workspaceID,campaignID}));return;}catch(fallback){if(valid())fail(fallback);return;}}fail(e);}}
 useEffect(()=>{epoch.current++;setData(null);setEngineering(null);setRun(null);setPending(null);setError('');setSelected([]);locked.current=false;void load();return()=>{epoch.current++;};},[campaignID,userID,workspaceID]);
 useEffect(()=>{if(!run||!blocksCampaignAdmission(run.status)||run.status==='uncertain')return;const timer=setInterval(()=>{if(!locked.current)void load();},5000);return()=>clearInterval(timer);},[run?.id,run?.status,campaignID,userID,workspaceID]);
 async function submit(){if(locked.current||busy||pending||!data?.ready||!data.authorization.can_setup||!data.matrix_digest||!selected.length||campaignBudgetError(budget,data.budget_limits,data.registered_budget)||run&&blocksCampaignAdmission(run.status))return;
  locked.current=true;reads.current++;setBusy(true);setError('');const generation=epoch.current;
  const original:CampaignExecutionPending={userID,workspaceID,campaignID,body:{request_id:crypto.randomUUID(),matrix_digest:data.matrix_digest,comparison_ids:selected,device,budget}};
  try{const raw=JSON.stringify(original);storeAccountValue(userID,key,raw);if(sessionStorage.getItem(key)!==raw)throw new Error('The execution request could not be saved. No run was submitted.');setPending(original);
   const value=await campaignExecutionAPI.run(campaignID,original.body);if(!current(generation))return;sessionStorage.removeItem(key);setPending(null);setRun(value);
  }catch(e){if(current(generation)){if(definiteCampaignExecutionRejection(e)){sessionStorage.removeItem(key);setPending(null);}fail(e);}}finally{locked.current=false;if(current(generation))setBusy(false);}}
 async function cancel(){if(!run||locked.current||!blocksCampaignAdmission(run.status)||run.status==='uncertain')return;locked.current=true;reads.current++;setBusy(true);const generation=epoch.current;try{const value=await campaignExecutionAPI.cancel(campaignID,run.id);if(current(generation))setRun(value);}catch(e){if(current(generation))fail(e);}finally{locked.current=false;if(current(generation))setBusy(false);}}
 const budgetError=data?campaignBudgetError(budget,data.budget_limits,data.registered_budget):null;
 const labels:Record<string,string>={independent_source_reviews:'Independent source, caption and timing reviews are required.',metric_qualification:'The camera evaluator still needs qualification.',model_lab_matrix_required:'The verified experiment plan must be frozen.',model_lab_powered_cohort_required:'The powered evaluation cohort must be frozen.',native_activation:'Activate the verified native recipes.'};
 return <section className="lab-budget" aria-label="Full campaign execution"><div className="model-lab-header"><h4>Full campaign execution</h4><button className="secondary-button" disabled={busy} onClick={()=>void load()}>Refresh execution</button></div>
  {error&&<p role="alert">{error}</p>}{!data&&!engineering&&!error&&<p role="status">Loading campaign execution…</p>}
  {!data&&engineering&&<><p>Campaign training awaits verified activation.</p><EngineeringProgress value={engineering}/></>}
  {pending&&<p role="status">The original execution request is unconfirmed. Refresh execution to check it. Another submission remains blocked.</p>}
  {data&&<><p>{data.ready?'Registered prerequisites are ready.':'Training waits for the following verified prerequisites.'}</p>{!!data.blockers.length&&<ul>{data.blockers.map(code=><li key={code}>{labels[code]??readable(code)}</li>)}</ul>}
   <p>Independent source reviews: {data.source_review_counts.approve} approved · {data.source_review_counts.needs_correction} need correction · {data.source_review_counts.reject} rejected.</p>
   {data.engineering&&<EngineeringProgress value={data.engineering}/>}
   <details><summary>Seven coordinating agents</summary><ul>{data.agents.map(agent=><li key={agent.id}><strong>{agent.label}</strong>: {readable(run?.events?.filter(e=>e.role===agent.id).at(-1)?.kind??'waiting')}<p>{agent.responsibility}</p></li>)}</ul></details>
   <fieldset disabled={busy||!!pending||!data.authorization.can_setup||!!run&&blocksCampaignAdmission(run.status)}><legend>Bounded experiment settings</legend>
    <label>GPU<select aria-label="Campaign GPU" value={device} onChange={e=>setDevice(Number(e.target.value))}><option value={0}>A100 0</option><option value={4}>A100 4</option></select></label>
    {(['max_wall_seconds','max_native_operations','max_credits'] as const).map(name=><label key={name}>{({max_wall_seconds:'Wall-time limit (seconds)',max_native_operations:'Maximum native operations',max_credits:'Credit limit'})[name]}<input type="number" step="1" min={data.budget_limits[name][0]} max={Math.min(data.budget_limits[name][1],data.registered_budget?.[name]??data.budget_limits[name][1])} value={budget[name]} onChange={e=>setBudget(b=>({...b,[name]:Number(e.target.value)}))}/></label>)}
    <label>Storage limit (GiB)<input type="number" min="1" step="1" value={budget.max_storage_bytes/1024**3} onChange={e=>setBudget(b=>({...b,max_storage_bytes:Number(e.target.value)*1024**3}))}/></label>
    <details><summary>Registered comparisons ({selected.length} selected)</summary>{data.comparisons.map(c=><label key={c.id}><input type="checkbox" checked={selected.includes(c.id)} onChange={e=>setSelected(v=>e.target.checked?[...v,c.id]:v.filter(id=>id!==c.id))}/>{c.id} · {c.techniques.join(', ')}</label>)}{!data.comparisons.length&&<p>No verified experiment matrix is registered yet.</p>}</details>
   </fieldset>{budgetError&&<p>{budgetError}</p>}<button className="secondary-button" disabled={busy||!!pending||!data.ready||!selected.length||!!budgetError||!!run&&blocksCampaignAdmission(run.status)} onClick={()=>void submit()}>Start selected comparisons</button>
  </>}
  {run&&<div><p role="status">Run {run.id}: {readable(run.status)} · A100 {run.device}</p>{run.error_code&&<p>{readable(run.error_code)}</p>}{!!run.attempts.length&&<><progress aria-label="Verified campaign attempts" max={run.attempts.length} value={run.attempts.filter(a=>['completed','cancelled','failed','blocked'].includes(a.status)).length}/><ul>{run.attempts.map(a=><li key={a.id}>{a.comparison_id}: {readable(a.status)}{a.error_code&&<> · {readable(a.error_code)}</>}</li>)}</ul></>}{blocksCampaignAdmission(run.status)&&run.status!=='uncertain'&&<button className="secondary-button" disabled={busy||run.cancel_requested} onClick={()=>void cancel()}>Cancel campaign run</button>}{run.status==='uncertain'&&<p>The original native operation needs reconciliation. Another run stays blocked.</p>}</div>}
 </section>;
}
