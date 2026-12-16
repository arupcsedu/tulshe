import {useId} from 'react';
import type {Capability} from './types';
import {hasVideoFormats,selectedVideoFormat,videoFormats,type VideoOutputFormat} from './videoFormats';
import './VideoFormatControl.css';

export interface VideoFormatControlProps {
 capability:Capability|undefined;
 parameters:Record<string,unknown>;
 disabled?:boolean;
 onChange:(format:VideoOutputFormat)=>void;
}
export default function VideoFormatControl({capability,parameters,disabled=false,onChange}:VideoFormatControlProps){
 const id=useId();if(!hasVideoFormats(capability))return null;
 const formats=videoFormats(capability),selected=selectedVideoFormat(capability,parameters);
 const resolutions=[...new Set(formats.map(row=>row.resolution))],ratios=[...new Set(formats.map(row=>row.aspect_ratio))];
 const choose=(resolution:string,aspect:string)=>{
  const format=formats.find(row=>row.resolution===resolution&&row.aspect_ratio===aspect)??formats.find(row=>row.resolution===resolution);if(!disabled&&format)onChange(format);
 };
 return <section className="video-format-control" aria-label="Video dimensions">
  <div className="video-format-fields"><label htmlFor={id+'-resolution'}>Resolution<select id={id+'-resolution'} aria-label="Video resolution" disabled={disabled||!formats.length} value={selected?.resolution??''} onChange={event=>choose(event.target.value,selected?.aspect_ratio??ratios[0])}>
   {!selected&&<option value="" disabled>Choose resolution</option>}{resolutions.map(value=><option value={value} key={value}>{value}</option>)}
  </select></label><label htmlFor={id+'-aspect'}>Aspect ratio<select id={id+'-aspect'} aria-label="Video aspect ratio" disabled={disabled||!formats.length} value={selected?.aspect_ratio??''} onChange={event=>choose(selected?.resolution??resolutions[0],event.target.value)}>
   {!selected&&<option value="" disabled>Choose aspect ratio</option>}{ratios.map(value=><option value={value} key={value} disabled={!formats.some(row=>row.aspect_ratio===value&&row.resolution===(selected?.resolution??resolutions[0]))}>{value==='16:9'?'16:9 · Landscape':'9:16 · Portrait'}</option>)}
  </select></label></div>
  {selected?<p className="video-format-dimensions" aria-live="polite">{selected.width} × {selected.height} pixels{selected.resolution==='480p'&&<span> · Rounded {selected.aspect_ratio} dimensions</span>}</p>:<p role="alert">Choose an available resolution and aspect ratio before creating.</p>}
 </section>;
}
