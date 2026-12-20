import type {CurriculumResourceProfile} from './curriculum';

const PIPELINE='host_entry_through_post_cleanup_before_telemetry_persistence';
const RESERVED='controller_admission_reserved_device_seconds';
const positive=(value:unknown):value is number=>typeof value==='number'&&Number.isFinite(value)&&value>0;
export function resourceSeconds(value:unknown){return positive(value)?`${value.toFixed(2)} s`:'Unmeasured';}
export function hostInterval(profile:CurriculumResourceProfile,kind:'pipeline'|'reservation'){
 const m=profile.measurements;
 if(m.source_kind!=='signed_host_engineering_result')return 'Unmeasured';
 return kind==='pipeline'&&m.pipeline_scope===PIPELINE?resourceSeconds(m.pipeline_wall_seconds):
  kind==='reservation'&&m.reserved_gpu_scope===RESERVED?resourceSeconds(m.reserved_gpu_seconds):'Unmeasured';
}
export default function ResourceProfiles({profiles}:{profiles:CurriculumResourceProfile[]}){
 return <details><summary>Native prerequisite checks ({profiles.length})</summary><div className="lab-table-wrap"><table className="lab-table"><caption>Measured resource probes by physical GPU</caption><thead><tr><th>Configuration</th><th>GPU</th><th>Updates</th><th>Input records</th><th>Executor wall</th><th>Whole host pipeline</th><th>GPU reservation</th><th>Peak allocated memory</th></tr></thead><tbody>{profiles.map(profile=>{
  const m=profile.measurements;
  return <tr key={profile.native_action_id??profile.config_digest}><th scope="row">{profile.trial_id??profile.config_digest.slice(0,8)}</th><td>{profile.physical_device===0||profile.physical_device===4?`A100 ${profile.physical_device}`:'Not recorded'}</td><td>{profile.new_updates??profile.updates}</td><td>{Number.isSafeInteger(m.input_records)&&Number(m.input_records)>0?m.input_records:'Not recorded'}</td><td>{resourceSeconds(m.elapsed_seconds)}</td><td>{hostInterval(profile,'pipeline')}</td><td>{hostInterval(profile,'reservation')}</td><td>{positive(m.peak_vram_bytes)?`${(m.peak_vram_bytes/1024**3).toFixed(2)} GiB`:'Unmeasured'}</td></tr>;
 })}</tbody></table></div><p className="lab-muted">Whole host pipeline includes input preparation, controller wait, drain, restoration and cleanup; final telemetry signing and persistence are excluded. GPU reservation includes CPU and idle time under controller admission. It measures neither GPU kernel busy time nor operating cost. Older probes have no recorded pipeline or reservation interval. Each result covers only its exact inputs and optimizer updates; it does not qualify a full training configuration, video quality or release.</p></details>;
}
