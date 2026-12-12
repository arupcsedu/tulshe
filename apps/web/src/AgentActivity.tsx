import type {Job,Source} from '../../../sdk/typescript';
import {activityHidden,activitySources,activityStatus,jobActivities} from './agentActivity';

export default function AgentActivity({job,connected,onSource}:{job:Job;connected:boolean;onSource:(source:Source)=>void}){
 if(activityHidden(job))return null;
 const rows=jobActivities(job),supported=['text','research_brief','deep_research'].includes(job.mode);
 if(!supported&&!rows.length)return null;
 const latest=rows.at(-1),sources=activitySources(job);
 return <section className="agent-activity" aria-label="Agent activity">
  <h3>Agent activity</h3><p className="fine-print">Reported plans, actions and evidence.</p>
  <p className="sr-only" role="status" aria-live="polite" aria-atomic="true">{latest?`${latest.agent}: ${latest.label}. ${activityStatus(latest.status)}.`:'Agent activity is not available yet.'}</p>
  {!connected&&<p className="fine-print">Live updates paused. Recorded activity stays visible while status refreshes.</p>}
  {!rows.length?<p>Agent activity is not available in this snapshot.</p>:<ol className="agent-activity-list">{rows.map(row=><li key={row.id}>
   <div className="agent-activity-heading"><strong>{row.agent}</strong><span className={`activity-state activity-${row.status}`}>{activityStatus(row.status)}</span></div>
   <h4>{row.label}</h4><p>{row.summary}</p>
   {row.tool_name&&<p className="fine-print">Tool: {row.tool_name}</p>}
   {!!row.source_ids?.length&&<div className="claim-sources" aria-label={`Evidence for ${row.label}`}>{row.source_ids.map((id,index)=>{
    const source=sources.find(value=>value.id===id);return source?<button key={id} onClick={()=>onSource(source)}>{source.title}</button>:<span className="fine-print" key={id}>Evidence {index+1}: source record not available in this snapshot</span>;
   })}</div>}
   {row.decision_summary&&<p className="activity-decision"><strong>Decision summary:</strong> {row.decision_summary}</p>}
  </li>)}</ol>}
 </section>;
}
