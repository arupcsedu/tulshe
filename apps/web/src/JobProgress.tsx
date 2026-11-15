import {durationLimit,executionLimit,progressPhase,reportedProgress} from './progress';
export default function JobProgress({value,active}:{value:unknown;active:boolean}){
 const progress=reportedProgress(value);if(!active||!progress)return null;
 const phase=progressPhase(progress.phase),count=`${progress.completed_units.toLocaleString()} of ${progress.total_units.toLocaleString()}`;
 return <section className="job-progress" aria-label="Generation progress"><p><strong>{phase}</strong><span>{count} native generation passes completed</span></p><progress aria-label="Native generation passes" aria-valuetext={`${count} native generation passes completed. ${phase}.`} value={progress.completed_units} max={progress.total_units}>{count}</progress><small>These are generation passes. Final file checks follow.</small></section>;
}
export function GenerationLimit({limits}:{limits:Record<string,unknown>|undefined}){
 const seconds=executionLimit(limits);return seconds===null?null:<p className="generation-limit"><strong>Up to {durationLimit(seconds)} for local generation.</strong> Queueing and final file checks can add time.</p>;
}
