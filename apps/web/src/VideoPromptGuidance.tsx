import {useId} from 'react';
import {videoPromptSuggestionError,type VideoPromptCue,type VideoPromptGuidanceResponse} from './videoPromptGuidance';
import './VideoPromptGuidance.css';

const missingCopy:Record<VideoPromptCue,string>={
 subject_scene:'Name the visible subject or setting, or choose a reference image.',
 action_motion_or_still:'Describe what moves or changes, or explicitly ask for a still scene.',
};

export type VideoPromptGuidanceProps={
 guidance:VideoPromptGuidanceResponse;
 value:string;
 onChange:(value:string)=>void;
 onApprove:()=>void;
 onEditOriginal:()=>void;
 disabled?:boolean;
 maxLength:number;
};

export default function VideoPromptGuidance({guidance,value,onChange,onApprove,onEditOriginal,disabled=false,maxLength}:VideoPromptGuidanceProps){
 const id=useId(),error=videoPromptSuggestionError(value,maxLength),count=Array.from(value).length;
 const description=[id+'-note',id+'-length',error?id+'-error':null].filter(Boolean).join(' ');
 return <section className="video-prompt-guidance" aria-label="Video prompt guidance">
  <h3>{guidance.sufficient?'Review your video prompt':'Add a little more scene detail'}</h3>
  <p>Your original prompt is unchanged. Review or edit the proposal before approving it.</p>
  <p className="video-prompt-not-started">No video generation has started for this brief.</p>
  {guidance.missing_cues.length>0&&<div><h4>Details to add</h4><ul>{guidance.missing_cues.map(cue=><li key={cue}>{missingCopy[cue]}</li>)}</ul></div>}
  <div className="video-prompt-tips"><h4>Prompt guidelines</h4><ul>{guidance.guidelines.map((line,index)=><li key={index}>{line}</li>)}</ul></div>
  {guidance.added_defaults.length>0&&<div className="video-prompt-additions"><h4>Suggested additions</h4>
   <p>These are proposals for you to approve or change.</p>
   {guidance.added_defaults.map(row=><div className="video-prompt-addition" key={row.cue}><strong>{row.label}</strong><p dir="auto">{row.text}</p></div>)}
  </div>}
  <label htmlFor={id+'-suggestion'}>Suggested video prompt</label>
  <textarea id={id+'-suggestion'} dir="auto" rows={6} value={value} disabled={disabled} aria-describedby={description}
   aria-invalid={error?true:undefined} onChange={event=>onChange(event.target.value)}/>
  <p id={id+'-length'} className="video-prompt-length">{count.toLocaleString()} / {Number.isSafeInteger(maxLength)&&maxLength>0?maxLength.toLocaleString():'—'} characters</p>
  <p id={id+'-note'} className="video-prompt-note">You choose which suggestions to use. Your approved prompt will be checked again before creation.</p>
  {error&&<p id={id+'-error'} className="video-prompt-error" role="alert">{error}</p>}
  <div className="button-row"><button type="button" className="primary-button" disabled={disabled||error!==null} onClick={onApprove}>Approve and create</button>
   <button type="button" className="secondary-button" disabled={disabled} onClick={onEditOriginal}>Edit original prompt</button></div>
 </section>;
}
