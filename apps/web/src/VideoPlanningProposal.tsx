import {useEffect,useId,useState} from 'react';
import {videoPlanApprovalError,videoPlanPending,type VideoPlan} from './videoPlanning';
import './VideoPlanningProposal.css';

export type VideoPlanningProposalProps={plan:VideoPlan;value:string;onChange:(value:string)=>void;onApprove:()=>void;onEditOriginal:()=>void;disabled?:boolean;maxLength:number;stale?:boolean};
const statusLabel={pending:'Waiting',running:'In progress',completed:'Done',failed:'Failed',blocked:'Needs changes'};
const stateLabel:Record<VideoPlan['state'],string>={queued:'Waiting to plan your video',resolving:'Understanding your request',researching:'Checking source evidence',planning:'Preparing the scene plan',critiquing:'Checking the proposed scenes',repairing:'Revising the proposal',ready:'Your video proposal is ready',blocked:'Your request needs changes',failed:'Planning could not finish',uncertain:'The original plan needs reconciliation',approved:'Your video prompt is approved',expired:'This proposal has expired',cancelled:'Planning was cancelled'};

export default function VideoPlanningProposal({plan,value,onChange,onApprove,onEditOriginal,disabled=false,maxLength,stale=false}:VideoPlanningProposalProps){
 const id=useId(),[now,setNow]=useState(Date.now),proposal=plan.proposal;
 useEffect(()=>{setNow(Date.now());const timer=window.setInterval(()=>setNow(Date.now()),1000);return()=>window.clearInterval(timer);},[plan.id,plan.expires_at]);
 const error=videoPlanApprovalError(plan,value,{maxLength,now,stale}),pending=videoPlanPending(plan),editable=!disabled&&plan.state==='ready'&&!stale;
 const description=[id+'-note',id+'-length',error&&!pending?id+'-error':null].filter(Boolean).join(' ');
 const latest=[...plan.stages].reverse().find(s=>s.status==='running')??plan.stages.at(-1);
 const limitations=[...(proposal?.context.uncertainties??[]),...(proposal?.unresolved_questions??[])].filter((v,i,a)=>a.indexOf(v)===i);
 return <section className="video-planning-proposal" aria-label="Video scene proposal">
  <h3>{stateLabel[plan.state]}</h3>
  {plan.output_format&&<p className="video-planning-format"><strong>Video format:</strong> {plan.output_format.resolution} · {plan.output_format.aspect_ratio} · {plan.output_format.width} × {plan.output_format.height} pixels</p>}
  <p className="video-planning-note">Your original request is unchanged. Video generation requires your explicit approval.</p>
  <p className="video-planning-note">Planning and an edited-prompt check use up to 120 credits. Video generation is charged separately.</p>
  <p className="sr-only" role="status" aria-live="polite" aria-atomic="true">{latest?`${latest.agent}: ${latest.label}. ${statusLabel[latest.status]}.`:stateLabel[plan.state]}</p>
  {plan.stages.length>0&&<ol className="video-planning-stages" aria-label="Video planning stages">{plan.stages.map(stage=><li className="video-planning-stage" data-status={stage.status} key={stage.id}>
   <strong>{stage.agent}</strong><span>{statusLabel[stage.status]}</span><p>{stage.label}{stage.summary?` — ${stage.summary}`:''}</p>
  </li>)}</ol>}
  {proposal&&<>
   {proposal.context.explicit_alternate_history&&<p><strong>Alternate history requested.</strong> The proposed scene intentionally follows your fictional changes; source passages describe the historical record.</p>}
   {proposal.corrections.length>0&&<div className="video-planning-corrections"><h4>Context corrections to approve</h4>{proposal.corrections.map((correction,index)=>{
    const fact=proposal.verified_facts.find(row=>row.id===correction.replacement_fact_id);
    return <div className="video-planning-correction" key={index}><p><strong>Your request:</strong> <q>{correction.original_text}</q></p><p>{correction.explanation}</p>{fact&&<p><strong>Source passage:</strong> <q>{fact.quote}</q></p>}</div>;
   })}</div>}
   {proposal.verified_facts.length>0&&<div className="video-planning-evidence"><h4>Source-backed facts</h4><p className="video-planning-note">These exact passages were captured from the linked sources. Creative scene details are listed separately.</p>
    {proposal.verified_facts.map(fact=>{const source=proposal.sources.find(row=>row.id===fact.source_id)!;return <div className="video-planning-fact" key={fact.id}><blockquote dir="auto">{fact.quote}</blockquote><a href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a><p className="video-planning-note">{source.source_kind==='primary'?'Primary source':'Encyclopedia source'} · {source.license}</p></div>;})}
   </div>}
   {proposal.context.kind==='creative'&&proposal.verified_facts.length===0&&<p className="video-planning-note">This creative proposal adds no verified factual claims.</p>}
   {proposal.creative_choices.length>0&&<div className="video-planning-choices"><h4>Proposed creative choices</h4><p className="video-planning-note">Camera, style and incidental scene details are suggestions for you to change or approve.</p><ul>{proposal.creative_choices.map(choice=><li key={choice.id}>{choice.text}</li>)}</ul></div>}
   <div className="video-planning-scenes"><h4>Scene plan</h4><ol>{proposal.scenes.map(scene=><li key={scene.index}><strong>{scene.duration_seconds} {scene.duration_seconds===1?'second':'seconds'}:</strong> {scene.description}</li>)}</ol></div>
   {limitations.length>0&&<div><h4>Uncertainties</h4><ul>{limitations.map((line,index)=><li key={index}>{line}</li>)}</ul></div>}
  </>}
  {plan.critic?.issues.length? <div><h4>Changes requested by the critic</h4><ul>{plan.critic.issues.map((issue,index)=><li key={index}>{issue.message}</li>)}</ul></div>:plan.critic?.verdict==='pass'&&<p className="video-planning-note">The proposal passed its source and scene checks. Generated visual accuracy still needs evaluation.</p>}
  {plan.error&&<p role="alert" className="video-planning-error">{plan.error.message}</p>}
  {proposal&&<>
   <label htmlFor={id+'-prompt'}>Proposed video prompt</label>
   <textarea id={id+'-prompt'} dir="auto" rows={7} value={value} disabled={!editable} aria-invalid={error&&!pending?true:undefined} aria-describedby={description} onChange={event=>onChange(event.target.value)}/>
   <p id={id+'-length'} className="video-planning-length">{Array.from(value).length.toLocaleString()} / {Number.isSafeInteger(maxLength)&&maxLength>0?maxLength.toLocaleString():'—'} characters</p>
   <p id={id+'-note'} className="video-planning-note">{plan.state==='approved'?'Continue creation uses this exact approved prompt and recovers any existing submission.':'Review or edit the prompt. Any edit is checked again before it can be approved for generation.'}</p>
  </>}
  {error&&!pending&&<p id={id+'-error'} role="alert" className="video-planning-error">{error}</p>}
  <div className="button-row">{proposal&&<button type="button" className="primary-button" disabled={disabled||error!==null} onClick={onApprove}>{plan.state==='approved'?'Continue creation':'Approve and create'}</button>}
   <button type="button" className="secondary-button" disabled={disabled} onClick={onEditOriginal}>Edit original prompt</button></div>
 </section>;
}
