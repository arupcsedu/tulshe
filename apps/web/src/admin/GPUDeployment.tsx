import type {GPUDeploymentOverview} from '../../../../sdk/typescript';

export const GPU_SNAPSHOT_STALE_MS=5*60*1000;
export function gpuSnapshotAge(observedAt:string,now=Date.now()){
 const stamp=Date.parse(observedAt),age=now-stamp;
 if(!Number.isFinite(stamp)||age < -30000)return {text:'Observation time needs verification',stale:true};
 const seconds=Math.max(0,Math.floor(age/1000));
 const amount=seconds<60?seconds:seconds<3600?Math.floor(seconds/60):Math.floor(seconds/3600);
 const unit=seconds<60?'second':seconds<3600?'minute':'hour';
 return {text:`${amount} ${unit}${amount===1?'':'s'} old`,stale:age>GPU_SNAPSHOT_STALE_MS};
}
const reasonCopy:Record<string,string>={maintenance:'Maintenance fence present',fault:'Recovery fault fence present',
 foreign_allocation:'Foreign workload allocation blocks activation',unconfigured:'Deployment has not been configured',
 observation_failed:'Observation unavailable; current state is unknown'};
const failureCopy:Record<string,string>={not_applied:'The two-A100 layout has not been applied.',
 profile_mismatch:'The worker is not configured for the two-A100 profile.',
 configuration_invalid:'The configured deployment could not be verified.',
 observation_failed:'The worker could not observe the deployment. Current state is unknown.'};

export default function GPUDeployment({value,disabled,onRefresh}:{value?:GPUDeploymentOverview;disabled:boolean;onRefresh:()=>void}){
 const snapshot=value?.snapshot,action=value?.latest_action;
 const active=action?.state==='queued'||action?.state==='running';
 const age=snapshot?gpuSnapshotAge(snapshot.observed_at):null;
 return <section className="panel" aria-label="GPU deployment"><h2>GPU deployment</h2>
  <p>Allowed A100 devices: 0 and 4. One cold profile may run on each device.</p>
  <p>Saved deployment observations show configuration and blocking fences. Model health and output quality are not checked.</p>
  <button className="secondary-button" disabled={disabled||active} onClick={onRefresh}>Refresh GPU status</button>
  {active&&<p role="status">GPU status refresh is {action.state}. The saved observation remains dated below.</p>}
  {action?.state==='failed'&&<p role="alert">The last GPU status refresh failed. {action.error_code==='authorization_changed'?'Staff authorization changed before publication.':'Current state has not been established by that action.'}</p>}
  {action?.state==='cancelled'&&<p>The last GPU status refresh was cancelled. Current state was not updated.</p>}
  {!snapshot?<p>No saved GPU deployment observation is available.</p>:<>
   <p>Observed <time dateTime={snapshot.observed_at}>{new Date(snapshot.observed_at).toLocaleString()}</time> · {age?.text}</p>
   {age?.stale&&<p role="status">This observation is stale or its clock needs verification. Refresh GPU status before relying on it.</p>}
   <p>{snapshot.controller_state==='observed'?'Configuration observed':snapshot.controller_state==='unconfigured'?'Deployment unconfigured':'Deployment observation unavailable'}</p>
   {snapshot.reason_code&&<p>{failureCopy[snapshot.reason_code]??'Current deployment state is unknown.'}</p>}
   {snapshot.devices.map(device=><article className="staff-action" key={device.device} aria-label={`A100 device ${device.device}`}>
    <h3>A100 device {device.device}</h3><p>Cold profiles: {device.cold_profiles.join(', ')}</p>
    <p>Running profiles at observation: {device.running_profiles===null?'Unknown':device.running_profiles.length?device.running_profiles.join(', '):'None; stopped'}</p>
    <p>Maintenance fence: {device.maintenance===null?'Unknown':device.maintenance?'Present':'Absent'} · Recovery fault fence: {device.fault===null?'Unknown':device.fault?'Present':'Absent'}</p>
    <p>Foreign allocations: {device.foreign_allocation_count===null?'Unknown':device.foreign_allocation_count}</p>
    {device.blocked_reasons.length?<ul>{device.blocked_reasons.map(reason=><li key={reason}>{reasonCopy[reason]??'Current state is unknown'}</li>)}</ul>:<p>No deployment blocking condition was recorded. This does not establish model readiness.</p>}
   </article>)}
  </>}
 </section>;
}
