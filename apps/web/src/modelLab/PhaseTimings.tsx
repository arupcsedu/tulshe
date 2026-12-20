import {phaseTimings} from './phaseTimings';
import {readable} from './helpers';

export default function PhaseTimings({value}:{value:unknown}){
 if(value===undefined)return null;
 let summary;try{summary=phaseTimings(value);}catch{
  return <section className="panel" aria-label="Recorded execution time"><h2>Recorded execution time</h2><p role="status">Recorded execution timing is unavailable or unsupported. Refresh its status.</p></section>;
 }
 const status={measured:'Recorded',pending:'Waiting for confirmation',unavailable:'Unavailable'};
 return <section className="panel" aria-label="Recorded execution time"><h2>Recorded execution time</h2>
  <p>Wall time includes queueing and CPU work. Timings appear after the original work and cleanup are confirmed. GPU busy time and operating cost are unmeasured.</p>
  {summary.status==='unrecorded'?<p>No prospective timing was collected for this experiment.</p>:<div className="lab-table-wrap"><table className="lab-table"><caption>Prospective media and agent timings</caption><thead><tr><th scope="col">Work</th><th scope="col">Status</th><th scope="col">Wall time</th><th scope="col">Scope</th></tr></thead><tbody>{summary.records.map((row,index)=><tr key={`${row.phase}:${index}`}><th scope="row">{row.label}</th><td>{status[row.status]}</td><td>{row.wall_seconds===null?'Not recorded':row.wall_seconds<.01?'<0.01 s':`${row.wall_seconds.toFixed(2)} s`}</td><td>{readable(row.scope)}</td></tr>)}</tbody></table></div>}
  <p className="lab-muted">Execution timing does not qualify model quality, the campaign budget or a release.</p>
 </section>;
}
