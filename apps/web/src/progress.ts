import type {JobProgress} from '../../../sdk/typescript';

export function reportedProgress(value:unknown):JobProgress|null {
 if(!value||typeof value!=='object'||Array.isArray(value))return null;
 const {phase,completed_units,total_units}=value as Record<string,unknown>;
 if(typeof phase!=='string'||!phase.trim()||phase.length>64||/[\u0000-\u001f\u007f]/.test(phase)||!Number.isSafeInteger(completed_units)||!Number.isSafeInteger(total_units))return null;
 if((completed_units as number)<0||(total_units as number)<1||(completed_units as number)>1000000||(total_units as number)>1000000||(completed_units as number)>(total_units as number))return null;
 return {phase,completed_units:completed_units as number,total_units:total_units as number};
}
export function progressPhase(phase:string):string {
 return ({preparing:'Preparing inputs',text_encoding:'Reading the prompt',denoising:'Native generation passes',encoding:'Preparing the file',completed:'Generation passes finished',failed:'Generation stopped',cancelled:'Generation cancelled'} as Record<string,string>)[phase]??phase.replaceAll('_',' ');
}
export function executionLimit(limits:Record<string,unknown>|undefined):number|null {
 const value=limits?.max_execution_seconds;
 return Number.isSafeInteger(value)&&(value as number)>0&&(value as number)<=86400?value as number:null;
}
export function durationLimit(seconds:number):string {
 const number=seconds%60===0?seconds/60:seconds,unit=seconds%60===0?'minute':'second';
 return `${number.toLocaleString()} ${unit}${number===1?'':'s'}`;
}

/** A video reaches 100 only when the authoritative job is completed.
 * Native passes exclude output encoding/validation; never turn elapsed time
 * into a synthetic percentage when the runtime has not reported those passes.
 */
export function videoProgress(value:unknown,active:boolean,state?:string){
 if(state==='completed')return {kind:'completed' as const,percent:100,label:'Video ready',progress:null};
 if(state==='failed'||state==='cancelled'||state==='partial')return {kind:'stopped' as const,percent:null,label:state==='cancelled'?'Video cancelled':state==='partial'?'Video partially completed':'Video generation stopped',progress:null};
 if(!active)return null;
 const progress=reportedProgress(value);
 if(state==='queued')return {kind:'active' as const,percent:null,label:'Video queued',progress:null};
 const finalizing=state==='validating'||progress?.phase==='completed'||progress?.phase==='encoding';
 return {kind:'active' as const,percent:progress?Math.min(99,Math.floor(100*progress.completed_units/progress.total_units)):null,
  label:finalizing?'Checking the video':progress?progressPhase(progress.phase):'Creating your video',progress};
}

export function elapsedGenerationSeconds(startedAt:string|undefined,now=Date.now()):number|null {
 if(typeof startedAt!=='string'||startedAt.length>64||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(startedAt)||!Number.isFinite(now))return null;
 const start=Date.parse(startedAt);
 return Number.isFinite(start)&&start<=now?Math.floor((now-start)/1000):null;
}
export function elapsedGenerationLabel(seconds:number):string {
 const minutes=Math.floor(seconds/60),remainder=seconds%60;
 return minutes?`${minutes.toLocaleString()}m ${remainder.toString().padStart(2,'0')}s elapsed`:`${seconds}s elapsed`;
}
