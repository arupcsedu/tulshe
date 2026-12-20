import {useEffect,useRef,useState} from 'react';
import {APIError,request,requestContext} from '../api';
import {planningLimits,planningParametersError,validatePlanningPreview,validatePlanningSchema} from './planningPreview';
import type {PlanningParameters,PlanningPreview as Preview,PlanningSchema} from './planningPreview';

export default function PlanningPreview({campaignID,userID,workspaceID}:{campaignID:string;userID:string;workspaceID:string}){
 const [schema,setSchema]=useState<PlanningSchema|null>(null),[result,setResult]=useState<Preview|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const [form,setForm]=useState({validation_groups:200,final_groups:200,cameras:1,seeds:1,reliability_pairs:368,safety_cases:300,variance:'',power:.8,credits:''});
 const epoch=useRef(0),lock=useRef(false),base='/v1/model-lab/curriculum/campaigns/'+encodeURIComponent(campaignID)+'/planning-preview';
 const current=(e:number)=>epoch.current===e&&requestContext().userID===userID&&requestContext().workspaceID===workspaceID;
 useEffect(()=>{epoch.current++;lock.current=false;setSchema(null);setResult(null);setError('');setBusy(false);return()=>{epoch.current++;};},[campaignID,userID,workspaceID]);
 async function load(){if(lock.current)return;lock.current=true;const e=epoch.current;setBusy(true);setError('');try{const v=validatePlanningSchema(await request<PlanningSchema>(base+'/schema'),campaignID);if(current(e)){setSchema(v);setResult(null);setForm(f=>({...f,validation_groups:Math.min(200,v.available_validation_tuning_groups||200),final_groups:Math.min(200,v.available_final_publisher_groups||200)}));}}catch(x){if(current(e)){setSchema(null);setResult(null);setError(x instanceof Error?x.message:'Planning inventory unavailable.');}}finally{if(current(e)){lock.current=false;setBusy(false);}}}
 async function calculate(){if(lock.current||!schema?.available)return;const e=epoch.current,p:PlanningParameters={expected_head_epoch:schema.head_epoch,validation_groups:form.validation_groups,final_groups:form.final_groups,cameras:form.cameras,seeds:form.seeds,reliability_pairs:form.reliability_pairs,safety_cases:form.safety_cases,assumed_scene_variance:form.variance.trim()===''?null:Number(form.variance),target_power:form.power,quote_credit_ceiling:form.credits.trim()===''?null:Number(form.credits)};
  const bad=planningParametersError(p);if(bad){setError(bad);setResult(null);return;}
  lock.current=true;setBusy(true);setError('');setResult(null);
  try{const v=validatePlanningPreview(await request<Preview>(base,{method:'POST',body:JSON.stringify(p)}),campaignID,p);if(current(e))setResult(v);}catch(x){if(current(e)){setError(x instanceof Error?x.message:'Planning preview unavailable.');if(x instanceof APIError&&[401,403,409].includes(x.status))setSchema(null);}}finally{if(current(e)){lock.current=false;setBusy(false);}}
 }
 const labels={validation_groups:'Validation tuning groups',final_groups:'Final publisher groups',cameras:'Views per group',seeds:'Generation seeds',reliability_pairs:'Independent reliability pairs',safety_cases:'Critical safety cases'};
 return <details className="lab-budget" onToggle={e=>{if(e.currentTarget.open&&!schema&&!busy)void load();}}><summary>Cohort and budget planning preview</summary><section aria-label="Cohort and budget planning preview"><p>Preview counts and explicit assumptions. Real measurements, independent review and funding are required before a cohort can be frozen.</p>
  {error&&<p role="alert">{error}</p>}{busy&&<p role="status">Calculating draft planning metadata…</p>}
  {!schema&&!busy&&<button className="secondary-button" onClick={()=>void load()}>Refresh planning inventory</button>}
  {schema&&!schema.available&&<p>{schema.reason}</p>}
  {schema?.available&&<><p>Publisher metadata: {schema.publisher_validation_groups} validation groups; {schema.reserved_qualification_groups} reserved for qualification; {schema.available_validation_tuning_groups} available for tuning · {schema.available_final_publisher_groups} final groups. Source independence is still unverified.</p><form onSubmit={e=>{e.preventDefault();void calculate();}}><fieldset className="lab-controls" disabled={busy}><legend>Draft assumptions</legend>
   {(Object.keys(labels)as(keyof typeof labels)[]).map(key=><label key={key}>{labels[key]}<input type="number" step="1" min={planningLimits[key][0]} max={key==='validation_groups'?schema.available_validation_tuning_groups:key==='final_groups'?schema.available_final_publisher_groups:planningLimits[key][1]} value={form[key]} onChange={e=>{setResult(null);setForm(f=>({...f,[key]:Number(e.target.value)}));}}/></label>)}
   <label>Assumed scene-level difference variance (optional)<input type="number" min="0.0000001" max="1" step="any" value={form.variance} onChange={e=>{setResult(null);setForm(f=>({...f,variance:e.target.value}));}}/></label>
   <label>Target primary power<select value={form.power} onChange={e=>{setResult(null);setForm(f=>({...f,power:Number(e.target.value)}));}}><option value={.8}>80%</option><option value={.9}>90%</option></select></label>
   <label>Declared quote-credit ceiling (optional)<input type="number" min="1" max="100000000" step="1" value={form.credits} onChange={e=>{setResult(null);setForm(f=>({...f,credits:e.target.value}));}}/></label>
  </fieldset><button className="secondary-button" disabled={busy} type="submit">Calculate planning preview</button></form></>}
  {result&&<div aria-label="Draft cohort planning result"><h5>Draft only — cohort and funding remain unapproved</h5><p>{result.required_comparisons} comparisons · {result.selected_training_actions} selected training actions · {result.validation_video_requests.toLocaleString()} validation video requests · {result.final_matched_pairs} final matched pairs.</p><p>Enumerated quote floor: <strong>{result.quote_credit_floor.toLocaleString()} credits</strong>. Actual USD cost and complete wall time remain unknown.</p>
   {result.quote_ceiling_status==='below_enumerated_quote_floor'&&<p>The declared credit ceiling is below the enumerated quote floor.</p>}
   <p>Conditional primary groups required: {result.primary_power.conditional_normal_required_independent_groups??'unknown; no variance supplied'} · planned: {result.primary_power.planned_final_independent_groups}.</p>
   {result.assumed_scene_variance!==null&&<p>Assumed variance {result.assumed_scene_variance}; conditional normal power at the planned count: {((result.primary_power.conditional_normal_power_at_planned_group_count??0)*100).toFixed(1)}%. Other endpoints and joint power remain unqualified.</p>}
   {!result.final_media_floor_met_on_counts_only&&<p>The planned final matched-pair count is below the 200-pair release floor.</p>}
   <ul>{result.limitations.map(s=><li key={s}>{s}</li>)}</ul>
  </div>}
 </section></details>;
}
