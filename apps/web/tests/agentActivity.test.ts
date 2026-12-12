import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,it,expect} from 'vitest';
import type {Job,JobActivity,JobEvent,Source,ResearchReport} from '../../../sdk/typescript';
import AgentActivity from '../src/AgentActivity';
import {reportedActivity,recordedActivities,mergeActivities,jobActivities,activitySources,activityHidden} from '../src/agentActivity';
import {applyEvent,mergeJobSnapshot,parseSSE} from '../src/state';
import {sha256UTF8} from '../src/registeredJSON';
import fixture from '../../../contracts/fixtures/job.json';
const row=(sequence=2,extra:Partial<JobActivity>={}):JobActivity=>({id:'source-search',sequence,agent:'Research agent',label:'Find sources',status:'running',summary:'Searching the configured source collection.',...extra});
const job=(extra:Partial<Job>={}):Job=>({...fixture,state:'processing',event_cursor:'job_fixture:2',agent_activity:[row()],...extra}) as Job;
const event=(sequence:number,activity:unknown):JobEvent=>({id:`job_fixture:${sequence}`,job_id:'job_fixture',sequence,type:'activity',data:{activity},created_at:'2026-12-11T12:00:00Z'});
const html=(value:Job,connected=true)=>renderToStaticMarkup(createElement(AgentActivity,{job:value,connected,onSource:()=>{}}));

describe('bounded public agent activity',()=>{
 it('retains only the public action contract, preserving Unicode and concrete tool/evidence/decisions',()=>{
  const value=row(3,{tool_name:'Source retrieval',source_ids:['source_one'],decision_summary:'Use only the captured quotation.',summary:'বাংলা source status'});
  expect(reportedActivity(value)).toEqual(value);
  for(const extra of [{analysis:'private reasoning'},{reasoning:'private reasoning'},{chain_of_thought:'private reasoning'},{prompt:'private prompt'},{raw_tool_output:'private payload'}])expect(reportedActivity({...value,...extra})).toBeNull();
 });
 it.each([{sequence:0},{sequence:NaN},{sequence:true},{summary:''},{summary:'x'.repeat(801)},{agent:'x'.repeat(65)},{label:'x'.repeat(81)},{status:'thinking'},{tool_name:'\u0000secret'},{source_ids:Array(11).fill('s')},{source_ids:['duplicate','duplicate']},{decision_summary:'x'.repeat(801)}])('rejects malformed, unbounded or unqualified activity: %j',change=>{
  expect(reportedActivity({...row(),...change})).toBeNull();
 });
 it('updates a stable stage once, ignores older versions and bounds recovery snapshots',()=>{
  const original=row(),updated=row(4,{status:'completed'});
  expect(mergeActivities([original],[updated,original])).toEqual([updated]);
  expect(recordedActivities(Array(65).fill(original))).toEqual([]);
  const many=Array.from({length:64},(_,index)=>row(index+1,{id:'stage-'+index}));
  expect(mergeActivities(many,[row(65,{id:'new-stage'})])).toHaveLength(64);
 });
 it('renders an accessible recorded activity list and an honest empty state without simulated progress',()=>{
  const rendered=html(job({agent_activity:[row(2,{tool_name:'Source retrieval',decision_summary:'Compare captured passages.'})]}),false);
  expect(rendered).toContain('aria-label="Agent activity"');expect(rendered).toContain('<ol');expect(rendered).toContain('role="status"');expect(rendered).toContain('aria-live="polite"');
  expect(rendered).toContain('Tool: Source retrieval');expect(rendered).toContain('Compare captured passages.');expect(rendered).toContain('Recorded activity stays visible');expect(rendered).not.toMatch(/Thinking|ETA|\d%|chain.of.thought/);
  expect(html(job({agent_activity:[]}))).toContain('not available in this snapshot');
 });
 it('escapes server labels and summaries instead of interpreting tool or source markup',()=>{
  const rendered=html(job({agent_activity:[row(2,{label:'<script>fake()</script>',summary:'<img src=x onerror=alert(1)>',agent:'<strong>Agent</strong>'})]}));
  expect(rendered).not.toContain('<script>');expect(rendered).not.toContain('<img');expect(rendered).toContain('&lt;script&gt;');
 });
});

describe('activity SSE, canonical recovery and privacy',()=>{
 it('uses actual event sequence and prevents duplicate, foreign or forged-cursor updates',()=>{
  const original=job(),update=row(3,{status:'completed'}),next=applyEvent(original,event(3,update));
  expect(next.agent_activity).toEqual([update]);expect(applyEvent(next,event(3,row(3,{status:'running'})))).toBe(next);
  expect(applyEvent(original,{...event(3,update),job_id:'other'})).toBe(original);
  expect(applyEvent(original,{...event(3,update),id:'job_fixture:100'})).toBe(original);
  expect(applyEvent(original,event(4,row(3)) ).agent_activity).toEqual(original.agent_activity);
 });
 it('ignores model reasoning events and raw private fields',()=>{
  const original=job();const next=applyEvent(original,{...event(3,row(3)),type:'reasoning' as JobEvent['type'],data:{reasoning:'secret analysis'}});
  expect(next.agent_activity).toEqual(original.agent_activity);expect(next.output_text).toEqual(original.output_text);
  expect(applyEvent(original,event(3,{...row(3),reasoning:'secret'})).agent_activity).toEqual(original.agent_activity);
 });
 it('keeps newer streamed tokens/activity while an earlier GET is in flight',()=>{
  const newer=job({event_cursor:'job_fixture:5',output_text:'Newer token',agent_activity:[row(5,{status:'completed'})]});
  expect(mergeJobSnapshot(newer,job({event_cursor:'job_fixture:3',output_text:'Old token',agent_activity:[row(3)]}))).toBe(newer);
  const canonical=job({state:'completed',event_cursor:'job_fixture:5',result:{text:'Final answer'},agent_activity:newer.agent_activity});
  expect(mergeJobSnapshot({...newer,state:'completed'},canonical).result?.text).toBe('Final answer');
 });
 it('permits only ledger updates after terminal state, and cannot reopen a completed job',()=>{
  const original=job({state:'completed'}),updated=applyEvent(original,event(3,row(3,{status:'completed'})));
  expect(updated.state).toBe('completed');expect(updated.agent_activity?.[0].status).toBe('completed');
  expect(mergeJobSnapshot(updated,job({event_cursor:'job_fixture:4'}))).toBe(updated);
 });
 it('recovers a required-safety held job from a published canonical snapshot after hidden SSE reaches the same cursor',()=>{
  const held=job({state:'validating',event_cursor:'job_fixture:5',error:{code:'safety_review_required',message:'Held for review'},agent_activity:[]});
  const hiddenUpdates=applyEvent(held,event(10,row(10,{status:'completed'})));
  const hiddenTerminal=applyEvent(hiddenUpdates,{...event(11,row(11)),type:'terminal',data:{state:'completed'}});
  expect(hiddenTerminal.event_cursor).toBe('job_fixture:11');expect(jobActivities(hiddenTerminal)).toEqual([]);
  const published=job({state:'completed',event_cursor:'job_fixture:11',error:null,result:{text:'Approved output'},agent_activity:[row(10,{status:'completed'})]});
  const recovered=mergeJobSnapshot(hiddenTerminal,published);expect(recovered.state).toBe('completed');expect(recovered.result?.text).toBe('Approved output');expect(jobActivities(recovered)).toHaveLength(1);
  const withdrawn=mergeJobSnapshot(recovered,{...held,event_cursor:'job_fixture:5'});
  expect(withdrawn.agent_activity).toEqual([]);expect(withdrawn.state).toBe('completed');expect(withdrawn.event_cursor).toBe('job_fixture:11');expect(withdrawn.result).toBeNull();expect(withdrawn.output_text).toBe('');
 });
 it.each(['job_content_expired','result_withdrawn','text_profile_withdrawn','safety_blocked','safety_not_released'])('keeps %s redaction sticky when an old published snapshot arrives at the same or a later cursor',code=>{
  const hidden=job({state:'completed',error:{code,message:'Unavailable'},result:null,output_text:'',event_cursor:'job_fixture:5',agent_activity:[]});
  for(const sequence of [5,6]){
   const old=job({state:'completed',error:null,event_cursor:`job_fixture:${sequence}`,result:{text:'Old private output'},agent_activity:[row(sequence)]});
   expect(mergeJobSnapshot(hidden,old)).toBe(hidden);expect(jobActivities(mergeJobSnapshot(hidden,old))).toEqual([]);
  }
 });
 it.each(['failed','cancelled'] as const)('cannot reopen terminal %s as completed from a stale normal snapshot',state=>{
  const stopped=job({state,error:null,result:null,output_text:'',agent_activity:[]});
  expect(mergeJobSnapshot(stopped,job({state:'completed',error:null}))).toBe(stopped);
 });
 it('does not treat an expired source or a terminal safety refusal as a recoverable review',()=>{
  const held=job({state:'validating',error:{code:'safety_review_required',message:'Held'},document_source_expires_at:'2000-01-01T00:00:00Z',agent_activity:[]});
  const incoming=job({state:'completed',error:null,event_cursor:'job_fixture:20'});expect(mergeJobSnapshot(held,incoming)).toBe(held);
  expect(mergeJobSnapshot({...held,document_source_expires_at:undefined,state:'failed'},incoming).state).toBe('failed');
 });
 it.each(['job_content_expired','result_withdrawn','text_profile_withdrawn','safety_blocked','safety_review_required','safety_not_released'])('canonical %s redaction wins over newer streams and clears the ledger',code=>{
  const previous=job({event_cursor:'job_fixture:20'}),redacted=mergeJobSnapshot(previous,job({error:{code,message:'Unavailable'},event_cursor:'job_fixture:3',agent_activity:[]}));
  expect(jobActivities(redacted)).toEqual([]);expect(html(redacted)).toBe('');
  expect(jobActivities(applyEvent(redacted,event(21,row(21))))).toEqual([]);
 });
 it('does not restore omitted activity from an intermediate or legacy canonical snapshot',()=>{
  expect(mergeJobSnapshot(job(),job({agent_activity:undefined})).agent_activity).toEqual([]);
 });
 it('hides failed, cancelled and expired workspace-source activity',()=>{
  for(const change of [{state:'failed'},{state:'cancelled'},{document_source_expires_at:'2000-01-01T00:00:00Z'},{document_source_expires_at:'invalid'}])expect(activityHidden(job(change as Partial<Job>))).toBe(true);
 });
 it('parses inert activity SSE but rejects invalid, noncanonical and unsafe sequences',()=>{
  expect(parseSSE(`id: job_fixture:3\nevent: activity\ndata: ${JSON.stringify({activity:row(3)})}`)?.data.activity).toEqual(row(3));
  for(const id of ['job_fixture:NaN','job_fixture:03','job_fixture:0','job_fixture:9007199254740992','job:fixture:3'])expect(parseSSE(`id: ${id}\ndata: {}`)).toBeNull();
 });
});

describe('activity evidence joins',()=>{
 const passage='A captured source passage.';
 const source={id:'source_one',title:'Captured source',url:'https://example.test/source',passage,digest:sha256UTF8(passage)} as Source;
 const withSources=(sources:Source[])=>job({agent_activity:[row(2,{source_ids:['source_one','missing']})],result:{report:{sources} as ResearchReport}});
 it('links only unique source records matched to their captured bytes',()=>{
  const value=withSources([source]);expect(activitySources(value)).toEqual([source]);expect(html(value)).toContain('Captured source');expect(html(value)).toContain('source record not available');
  expect(activitySources(withSources([{...source,passage:'Changed bytes'}]))).toEqual([]);
  expect(activitySources(withSources([source,source]))).toEqual([]);
 });
});
