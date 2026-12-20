import type {CampaignPipeline as Pipeline,PipelineBlocker} from './campaignPipeline';
import {readable} from './helpers';
const owners={operator:'Operator',developer:'Developer',independent_reviewer:'Independent reviewer'};
function Action({value}:{value:PipelineBlocker}){return <li><strong>{owners[value.owner]}</strong>: {value.message} {value.action.kind==='view'?<a href={value.action.route} target="_blank" rel="noreferrer">{value.action.label}</a>:<span className="lab-muted">{value.action.label}</span>}</li>;}
export default function CampaignPipeline({value}:{value:Pipeline}){
 return <section className="lab-pipeline" aria-label="Campaign prerequisites and release status">
  <h5>Campaign prerequisites</h5><p>This report checks registered records for the current campaign. Starting work still requires server admission and current evidence.</p>
  <p><strong>{value.matrix.registered_complete} of {value.matrix.required_comparisons} comparisons complete</strong> · Publication recorded: {value.decision.publication_recorded?'yes':'no'} · No-release report recorded: {value.decision.no_release_recorded?'yes':'no'}.</p>
  <details><summary>T0–T9 comparison coverage</summary><div className="lab-table-wrap"><table className="lab-table" aria-label="Technique comparison coverage"><thead><tr><th>Technique</th><th>Complete / required</th><th>Status</th></tr></thead><tbody>{value.matrix.families.map(f=><tr key={f.id}><th scope="row">{f.id}: {f.label}</th><td>{f.complete} / {f.required}</td><td>{readable(f.status)}</td></tr>)}</tbody></table></div><p>Final training seed repeats: R01 {value.matrix.repeats.R01} · R02 {value.matrix.repeats.R02}.</p>{!!value.matrix.missing_ids.length&&<p>Missing comparisons: {value.matrix.missing_ids.join(', ')}.</p>}</details>
  {!!value.next_actions.length&&<div><h6>Next actions</h6><ul>{value.next_actions.map((b,i)=><Action key={`${b.code}-${i}`} value={b}/>)}</ul></div>}
  <ol className="lab-pipeline-stages">{value.stages.map(s=><li key={s.id}><details open={s.status==='blocked'}><summary><strong>{s.label}</strong> <span className="lab-status">{readable(s.status)}</span></summary>
   {!!s.blockers.length&&<ul>{s.blockers.map((b,i)=><Action key={`${b.code}-${i}`} value={b}/>)}</ul>}
   {!!Object.keys(s.facts).length&&<dl>{Object.entries(s.facts).filter(([,v])=>typeof v==='number'||typeof v==='boolean'||typeof v==='string').map(([k,v])=><div key={k}><dt>{readable(k)}</dt><dd>{typeof v==='boolean'?(v?'Yes':'No'):String(v)}</dd></div>)}</dl>}
   {!!s.evidence.length&&<p>{s.evidence.length} registered evidence record{s.evidence.length===1?'':'s'}.</p>}
  </details></li>)}</ol>
  <p>Decision: {readable(value.decision.outcome??'pending')}. Required path: {readable(value.decision.required_path??'final_evaluation')}.</p>
 </section>;
}
