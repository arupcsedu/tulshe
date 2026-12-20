import type {EngineeringProgress as Progress} from './campaignExecution';
import {readable} from './helpers';

export default function EngineeringProgress({value}:{value:Progress}){
 return <details><summary>Recorded engineering verification</summary>
  <p>These results cover the recorded recipes, seeds and runtime versions. Campaign admission follows the current scientific prerequisites.</p>
  {!!value.per_device.length&&<table><caption>Verified native operations by GPU</caption><thead><tr><th>GPU</th><th>Operations</th><th>Completed</th><th>Expected interruptions</th><th>New optimizer updates</th></tr></thead><tbody>{value.per_device.map(v=><tr key={v.physical_device}><td>A100 {v.physical_device}</td><td>{v.native_operations}</td><td>{v.completed_resource_actions}</td><td>{v.expected_failed_interruptions}</td><td>{v.new_optimizer_updates}</td></tr>)}</tbody></table>}
  {!!value.resume_scopes.length&&<><h5>Cooperative checkpoint resume</h5><ul>{value.resume_scopes.map(v=><li key={v.profile_id}>{v.profile_id} · A100 {v.physical_device} · seed {v.training_seed} · {readable(v.scope)}</li>)}</ul></>}
  {!!value.metric_diagnostics.length&&<><h5>Camera diagnostics</h5><ul>{value.metric_diagnostics.map(v=><li key={v.content_sha256}>{v.method_id}: {v.qualified?'Qualified for '+readable(v.scope):'Qualification pending or failed'}{v.blockers.length>0&&<ul>{v.blockers.map(b=><li key={b}>{readable(b)}</li>)}</ul>}</li>)}</ul></>}
 </details>;
}
