import type {LabExperiment,LabMetricDefinition,LabSchema} from './types';
import {activeExperiment,finite,metricValue,metricInterval,metricDelta,metricDirection,pairedMetricBound,readable} from './helpers';
import {agentWorkflowRoles} from './agentWorkflow';
import {privatePreviewScope,readPrivatePreviewTimeline} from './privateVideoPreview';

export function ProductionJobs({experiment}:{experiment:LabExperiment}){
 if(experiment.operation!=='production_evaluation')return null;
 const jobs=experiment.production_jobs?.jobs??{},active=activeExperiment(experiment.status);
 const scope=privatePreviewScope(experiment);
 const settings=(experiment.config.production as {settings?:{timeline?:unknown}}|undefined)?.settings;
 const timeline=scope?.timeline_sha256?readPrivatePreviewTimeline(settings?.timeline,Number(scope.duration_seconds)):null;
 return <section className="panel lab-video-jobs" aria-label="Canonical video jobs"><h2>Video generation status</h2><p>Each video shows its recorded job state.</p><div className="lab-agent-grid">{(['baseline','candidate']as const).map(variant=>{
  const job=jobs[variant],label=variant==='baseline'?'Baseline':'Candidate',busy=!!job&&['processing','validating'].includes(job.state);
  const state=job?readable(job.state):variant==='candidate'&&active?'Waiting for baseline completion and restoration':'Not admitted';
  return <article className="lab-agent" key={variant} aria-label={label+' video job'} aria-busy={busy}><h3>{label} video</h3><p className="lab-video-state" role="status" aria-live="polite" aria-label={label+' video status'}>{busy&&<span className="processing-orbit" aria-hidden="true"/>}<span>{state}</span></p>{job&&<p>Job <code>{job.id}</code></p>}{job?.timeline_windows_applied&&<p>Timeline instructions applied to {job.timeline_windows_applied} generation windows.</p>}</article>;
 })}</div>{timeline&&<details><summary>Approved timeline</summary><ol>{timeline.beats.map(beat=><li key={beat.id}><strong>{Number((beat.start_frame/24).toFixed(3))}–{Number((beat.end_frame/24).toFixed(3))} s</strong> {beat.text}</li>)}</ol></details>}</section>;
}

export function Metrics({experiment,definitions}:{experiment:LabExperiment;definitions:LabMetricDefinition[]}){
 const metrics=new Map(experiment.metrics.map(metric=>[metric.id,metric]));
 const rows:LabMetricDefinition[]=[...definitions,...experiment.metrics.filter(metric=>!definitions.some(definition=>definition.id===metric.id)).map(metric=>({id:metric.id,label:metric.label??metric.id}))];
 const candidate=experiment.operation==='production_evaluation'?(typeof experiment.candidate_adapter_sha256==='string'&&/^[a-f0-9]{64}$/.test(experiment.candidate_adapter_sha256)?'Approved adapter SHA-256 '+experiment.candidate_adapter_sha256:'Approved adapter identity unavailable'):experiment.candidate_version_id??'Candidate not yet recorded';
 return <section className="panel" aria-label="Paired model comparison"><h2>Baseline versus candidate</h2><p>{experiment.operation==='production_evaluation'?'This private comparison uses the same prompt, reference and seed. Quality measurements require separately qualified evidence.':'Compare the same held-out examples and generation seeds. Unmeasured values stay unknown; a small sample does not establish general quality.'}</p>
  <div className="lab-table-wrap"><table className="lab-table"><caption>Recorded paired evaluation · {experiment.baseline_version_id??'Pinned baseline'} → {candidate}</caption><thead><tr><th scope="col">Metric and direction</th><th scope="col">Baseline</th><th scope="col">Candidate</th><th scope="col">Paired difference</th><th scope="col">Samples and uncertainty</th><th scope="col">Status</th></tr></thead><tbody>{rows.map(definition=>{
   const metric=metrics.get(definition.id),n=metric?.n,paired=!!metric&&pairedMetricBound(experiment,metric);
   return <tr key={definition.id}><th scope="row">{definition.label}<small>{metricDirection(definition.direction)}</small>{definition.definition&&<details><summary>Definition</summary>{definition.definition}</details>}{definition.proxy&&<small>Engineering proxy; not perceptual qualification.</small>}</th><td>{metricValue(paired?metric?.baseline:null,definition.unit)}</td><td>{metricValue(paired?metric?.candidate:null,definition.unit)}</td><td>{paired&&metric?metricDelta(metric):'Not comparable'}</td><td>{finite(n)?`n = ${n}`:'Sample count not recorded'}{finite(n)&&n>0&&n<10&&<small>Small sample; exploratory evidence.</small>}<small>95% paired-difference interval: {paired&&metric?metricInterval(metric):'Not estimated'}</small>{paired&&metric?.ci95_method&&<small>{metric.ci95_method}</small>}</td><td>{readable(metric?.status??'unmeasured')}{metric?.reason&&<small>{metric.reason}</small>}{metric?.paired&&!paired&&<small>Version or evaluation cohort binding could not be verified.</small>}{definition.human&&<small>Independent human review required.</small>}{definition.requires_qualified_method&&<small>A qualified evaluation method is required.</small>}{metric?.method_id&&<details><summary>Measurement method</summary>{metric.method_id}</details>}</td></tr>;
  })}</tbody></table></div>{rows.length===0&&<p>No metric definitions or measurements have been recorded.</p>}
 </section>;
}

export function Agents({experiment,schema}:{experiment:LabExperiment;schema:LabSchema}){
 const agents=new Map(experiment.agents.map(agent=>[agent.id,agent]));
 const roles=agentWorkflowRoles(experiment,schema);
 return <section className="panel" aria-label="Agent workflow"><h2>Development, verification and master decisions</h2><p>These are recorded workflow states and concise findings. A waiting lane has not executed work.</p><div className="lab-agent-grid">{roles.map(role=>{
  const agent=agents.get(role.id),status=agent?.status??'not_started';
  return <article key={role.id} className={'lab-agent'+((role.kind??role.role)==='master'?' lab-agent-master':'')} aria-label={role.label}><h3>{role.label}</h3>{role.responsibility&&<p className="lab-muted">{role.responsibility}</p>}<span className={'lab-status'+(status==='running'?' lab-status-running':'')}>{readable(status)}</span><p>{agent?.summary||'No execution or decision is recorded.'}</p>{agent?.native_phase&&<p>Native phase: {readable(agent.native_phase)}</p>}{agent?.feedback?.length?<details><summary>Recorded feedback and decisions ({agent.feedback.length})</summary><ul>{agent.feedback.map((feedback,index)=><li key={index}><pre>{readable(feedback)}</pre></li>)}</ul></details>:null}</article>;
 })}</div>{roles.length!==7&&<p className="lab-muted">The server has not declared all seven workflow lanes.</p>}</section>;
}

export function Gates({experiment}:{experiment:LabExperiment}){
 return <section className="panel" aria-label="Release gates"><h2>Human review and release gates</h2><p>{experiment.release_gate.qualified?'The recorded release gate passed.':'This candidate is not qualified for release.'}</p>{experiment.release_gate.missing.length>0&&<ul>{experiment.release_gate.missing.map(item=><li key={item}>{readable(item)}</li>)}</ul>}{experiment.reviews.length?<ul className="lab-review-list">{experiment.reviews.map((review,index)=><li key={index}><strong>{readable(review.kind)}: {readable(review.decision)}</strong><p>Evidence: {review.evidence_id}. Reviewer: {review.reviewer_id??'Not recorded'}.</p>{review.notes?<p>{review.notes}</p>:<p className="lab-muted">Review notes are stored privately and are not included in this summary.</p>}{review.created_at&&<small>{review.created_at}</small>}</li>)}</ul>:<p>No human review has been recorded.</p>}<p className="lab-muted">A training loss or agent approval does not replace independent quality, identity, motion, lip-sync, accessibility and release review.</p></section>;
}
