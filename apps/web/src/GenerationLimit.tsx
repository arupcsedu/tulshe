import {durationLimit,executionLimit} from './progress';
export default function GenerationLimit({limits}:{limits:Record<string,unknown>|undefined}){
 const seconds=executionLimit(limits);return seconds===null?null:<p className="generation-limit"><strong>Up to {durationLimit(seconds)} for local generation.</strong> Queueing and final file checks can add time.</p>;
}
