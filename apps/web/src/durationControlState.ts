export type DurationValidity={valid:boolean;raw:string;value:number|null;error:string|null};
export type DurationDraft={raw:string;sourceValue:number|undefined;proposedValue:number|null;optionsKey:string;resetKey:string|number|undefined};

export function supportedDurations(values:readonly number[]):number[]{
 return [...new Set(values.filter(value=>Number.isSafeInteger(value)&&value>0))].sort((a,b)=>a-b);
}

export function durationHint(values:readonly number[]):string{
 if(values.length===0)return 'No supported video duration is available.';
 if(values.length===1)return `This model supports ${values[0]} seconds.`;
 if(values.every((value,index)=>index===0||value===values[index-1]+1))return `Choose ${values[0]}–${values.at(-1)} whole seconds.`;
 return `Supported durations: ${values.join(', ')} seconds.`;
}

export function durationValidity(raw:string,values:readonly number[]):DurationValidity{
 const invalid=(error:string):DurationValidity=>({valid:false,raw,value:null,error});
 if(values.length===0)return invalid('No supported video duration is available.');
 if(raw==='')return invalid('Enter a duration in whole seconds.');
 if(!/^\d+$/.test(raw)||!Number.isSafeInteger(Number(raw)))return invalid('Enter a duration in whole seconds.');
 const value=Number(raw);
 if(!values.includes(value))return invalid(durationHint(values));
 return {valid:true,raw,value,error:null};
}

export function applyDurationEdit(raw:string,values:readonly number[],report:(state:DurationValidity)=>void,commit:(seconds:number)=>void):void{
 const state=durationValidity(raw,values);
 report(state);
 if(state.valid&&state.value!==null)commit(state.value);
}

export function durationDraft(raw:string,value:number|undefined,values:readonly number[],resetKey?:string|number):DurationDraft{
 return {raw,sourceValue:value,proposedValue:durationValidity(raw,values).value,optionsKey:values.join(','),resetKey};
}

export function durationRaw(draft:DurationDraft|undefined,value:number|undefined,values:readonly number[],resetKey?:string|number):string{
 const current=draft&&draft.optionsKey===values.join(',')&&draft.resetKey===resetKey&&
  (Object.is(value,draft.sourceValue)||draft.proposedValue!==null&&value===draft.proposedValue);
 return current?draft.raw:value===undefined?'':String(value);
}

export function synchronizeDurationDraft(draft:DurationDraft|undefined,value:number|undefined,values:readonly number[],resetKey?:string|number):DurationDraft|undefined{
 if(!draft||draft.optionsKey!==values.join(',')||draft.resetKey!==resetKey)return undefined;
 if(draft.proposedValue!==null&&value===draft.proposedValue){
  return Object.is(draft.sourceValue,value)?draft:{...draft,sourceValue:value};
 }
 return Object.is(draft.sourceValue,value)?draft:undefined;
}

export function durationPosition(value:number|null|undefined,values:readonly number[]):number{
 const index=value===null||value===undefined?-1:values.indexOf(value);
 return index<0?0:index;
}

export function durationAtPosition(position:number,values:readonly number[]):number|null{
 return Number.isInteger(position)&&position>=0&&position<values.length?values[position]:null;
}

export function adjacentDuration(value:number|null|undefined,direction:-1|1,values:readonly number[]):number|null{
 return durationAtPosition(durationPosition(value,values)+direction,values);
}
