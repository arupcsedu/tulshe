import {useId,useLayoutEffect,useRef,useState} from 'react';
import {adjacentDuration,applyDurationEdit,durationAtPosition,durationDraft,durationHint,durationPosition,durationRaw,durationValidity,supportedDurations,synchronizeDurationDraft,type DurationDraft,type DurationValidity} from './durationControlState';
import './VideoDurationControl.css';

export type {DurationValidity} from './durationControlState';
export type VideoDurationControlProps={
 values:readonly number[];
 value:number|undefined;
 onChange:(seconds:number)=>void;
 onValidityChange?:(state:DurationValidity)=>void;
 disabled?:boolean;
 resetKey?:string|number;
 label?:string;
};

export default function VideoDurationControl({values,value,onChange,onValidityChange,disabled=false,resetKey,label='Duration (seconds)'}:VideoDurationControlProps){
 const id=useId(),options=supportedDurations(values),optionsKey=options.join(',');
 const [draft,setDraft]=useState<DurationDraft>();
 const raw=durationRaw(draft,value,options,resetKey),validity=durationValidity(raw,options);
 const position=durationPosition(validity.value??value,options);
 const current=durationAtPosition(position,options);
 const decrease=adjacentDuration(current,-1,options),increase=adjacentDuration(current,1,options);
 const locked=disabled||options.length===0;
 const validityCallback=useRef(onValidityChange);validityCallback.current=onValidityChange;
 const lastNotification=useRef('');
 const notify=(state:DurationValidity)=>{
  const signature=JSON.stringify([state,optionsKey,resetKey,disabled]);
  if(lastNotification.current!==signature){lastNotification.current=signature;validityCallback.current?.(state);}
 };
 useLayoutEffect(()=>{
  const next=synchronizeDurationDraft(draft,value,options,resetKey);
  if(next!==draft)setDraft(next);
 },[draft,value,optionsKey,resetKey]);
 // Prop/capability resets report their actual state before the next paint.
 // A disabled toggle preserves an invalid draft; it never authorizes an old value.
 useLayoutEffect(()=>{notify(validity);},[raw,validity.valid,validity.value,validity.error,optionsKey,resetKey,disabled]);
 const edit=(nextRaw:string)=>{
  setDraft(durationDraft(nextRaw,value,options,resetKey));
  applyDurationEdit(nextRaw,options,notify,onChange); // Report invalid drafts synchronously; never commit an old value.
 };
 const choose=(seconds:number|null)=>{if(!locked&&seconds!==null)edit(String(seconds));};
 const description=[id+'-hint',validity.error?id+'-error':null].filter(Boolean).join(' ');
 return <div className="video-duration-control">
  <label className="video-duration-label" htmlFor={id+'-seconds'}>{label}</label>
  <div className="video-duration-controls">
   <button type="button" className="video-duration-step" aria-label="Decrease video duration" disabled={locked||decrease===null} onClick={()=>choose(decrease)}>−</button>
   <div className="video-duration-track">
    <input type="range" aria-label="Video duration" aria-valuetext={current===null?'No supported duration':`${current} ${current===1?'second':'seconds'}`}
     aria-describedby={description} min="0" max={Math.max(0,options.length-1)} step="1" value={position}
     disabled={locked||options.length===1} onChange={event=>choose(durationAtPosition(Number(event.target.value),options))}/>
    {options.length>0&&<div className="video-duration-endpoints" aria-hidden="true"><span>{options[0]}s</span><span>{options.at(-1)}s</span></div>}
   </div>
   <button type="button" className="video-duration-step" aria-label="Increase video duration" disabled={locked||increase===null} onClick={()=>choose(increase)}>+</button>
   <div className="video-duration-seconds"><input id={id+'-seconds'} type="text" inputMode="numeric" pattern="[0-9]*" maxLength={20}
    value={raw} disabled={locked} aria-invalid={validity.error?true:undefined} aria-describedby={description}
    onChange={event=>edit(event.target.value)}/><span aria-hidden="true">s</span></div>
  </div>
  <p id={id+'-hint'} className="video-duration-hint">{durationHint(options)}</p>
  {validity.error&&<p id={id+'-error'} className="video-duration-error" role="alert">{validity.error}</p>}
 </div>;
}
