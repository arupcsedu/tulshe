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
