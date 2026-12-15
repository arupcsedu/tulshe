import {useEffect,useState} from 'react';
import type {Job} from './types';
import {elapsedGenerationLabel,elapsedGenerationSeconds,progressPhase,reportedProgress,videoProgress} from './progress';
import './VideoJobProgress.css';
export {default as GenerationLimit} from './GenerationLimit';
export interface JobProgressProps {value:unknown;active:boolean;state?:Job['state'];mode?:string;startedAt?:string}

function VideoProgress({value,active,state,startedAt}:JobProgressProps){
 const [now,setNow]=useState(Date.now),shown=videoProgress(value,active,state),running=shown?.kind==='active';
 useEffect(()=>{if(!running||elapsedGenerationSeconds(startedAt)===null)return;setNow(Date.now());const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer);},[running,startedAt]);
 if(!shown)return null;
 const elapsed=elapsedGenerationSeconds(startedAt,now),indeterminate=shown.percent===null;
 const count=shown.progress?`${shown.progress.completed_units.toLocaleString()} of ${shown.progress.total_units.toLocaleString()} native generation passes completed`:null;
 const text=shown.kind==='completed'?'100% — video generation and final checks completed.':shown.kind==='stopped'?shown.label:indeterminate?`${shown.label}. Completion percentage is not reported yet.`:`${shown.percent}% of reported generation progress. ${count}. Final file checks follow.`;
 const circumference=2*Math.PI*34;
 return <section className={`job-progress video-job-progress is-${shown.kind}`} aria-label="Video generation progress">
  <div className={`video-progress-ring ${running?'is-active':''}`} role={shown.kind==='stopped'?'status':'progressbar'} aria-label={shown.label} aria-valuemin={shown.kind==='stopped'?undefined:0} aria-valuemax={shown.kind==='stopped'?undefined:100} aria-valuenow={indeterminate?undefined:shown.percent!} aria-valuetext={shown.kind==='stopped'?undefined:text}>
   <svg viewBox="0 0 84 84" aria-hidden="true" focusable="false"><circle className="video-progress-track" cx="42" cy="42" r="34" fill="none" strokeWidth="6"/><circle className="video-progress-arc" cx="42" cy="42" r="34" fill="none" strokeWidth="6" strokeDasharray={circumference} strokeDashoffset={circumference*(1-(shown.kind==='stopped'?0:indeterminate ? .24 : shown.percent!/100))}/>{running&&<circle className="video-progress-pulse" cx="42" cy="42" r="34" fill="none" strokeWidth="6" strokeDasharray={`8 ${circumference-8}`}/>}</svg>
   <span className={`video-progress-center ${indeterminate?'is-indeterminate':''}`} aria-hidden="true">{shown.kind==='stopped'?'Stopped':indeterminate?'Working':`${shown.percent}%`}</span>
  </div>
  <div className="video-progress-copy"><strong>{shown.label}</strong>
   {count?<p>{count}</p>:running?<p>{state==='queued'?'Waiting for the video worker.':'Generation is active. The circle stays active until the video is ready.'}</p>:shown.kind==='completed'?<p>Generation and final file checks completed.</p>:<p>{state==='partial'?'Only a partial result was produced.':'This request did not finish successfully.'}</p>}
   {running&&<small>{indeterminate?'The model has not reported a completion percentage.':'The percentage uses reported passes; final checks must finish before 100%.'}{elapsed!==null?` ${elapsedGenerationLabel(elapsed)}.`:''}</small>}
  </div>
 </section>;
}

export default function JobProgress(props:JobProgressProps){
 if(props.mode==='video')return <VideoProgress {...props}/>;
 const progress=reportedProgress(props.value);if(!props.active||!progress)return null;
 const phase=progressPhase(progress.phase),count=`${progress.completed_units.toLocaleString()} of ${progress.total_units.toLocaleString()}`;
 return <section className="job-progress" aria-label="Generation progress"><p><strong>{phase}</strong><span>{count} native generation passes completed</span></p><progress aria-label="Native generation passes" aria-valuetext={`${count} native generation passes completed. ${phase}.`} value={progress.completed_units} max={progress.total_units}>{count}</progress><small>These are generation passes. Final file checks follow.</small></section>;
}
