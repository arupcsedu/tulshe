import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,it,expect} from 'vitest';
import JobProgress,{GenerationLimit} from '../src/JobProgress';
import {reportedProgress,executionLimit,durationLimit} from '../src/progress';
import {applyEvent} from '../src/state';
import {sameDisplayedTerms} from '../src/composer';
import type {Job,JobEvent,Quote} from '../src/types';
import jobFixture from '../../../contracts/fixtures/job.json';
import quoteFixture from '../../../contracts/fixtures/quote.json';
import feed from '../../../contracts/fixtures/capabilities.json';

const progress={phase:'denoising',completed_units:8,total_units:80};
const event=(sequence:number,value:unknown):JobEvent=>({id:`job_fixture:${sequence}`,job_id:'job_fixture',sequence,type:'progress',data:{progress:value},created_at:'2026-11-15T18:00:00Z'});
describe('reported generation progress',()=>{
 it('keeps actual forward counts, including zero, without deriving a percentage or time',()=>{
  expect(reportedProgress(progress)).toEqual(progress);expect(reportedProgress({...progress,completed_units:0})?.completed_units).toBe(0);
  const html=renderToStaticMarkup(createElement(JobProgress,{value:progress,active:true}));expect(html).toContain('8 of 80 native generation passes completed');expect(html).toContain('value="8"');expect(html).toContain('max="80"');expect(html).not.toMatch(/ETA|remaining|\d%/);
 });
 it.each([null,[],{},'8/80',{...progress,phase:''},{...progress,phase:'x'.repeat(65)},{...progress,phase:'bad\nphase'},{...progress,completed_units:-1},{...progress,completed_units:8.5},{...progress,completed_units:'8'},{...progress,completed_units:true},{...progress,completed_units:81},{...progress,total_units:0},{...progress,total_units:1000001},{...progress,total_units:Infinity}])('hides malformed or inconsistent server progress: %j',value=>{expect(reportedProgress(value)).toBeNull();expect(renderToStaticMarkup(createElement(JobProgress,{value,active:true}))).toBe('');});
 it('does not render stale passes as completion for a terminal job',()=>{expect(renderToStaticMarkup(createElement(JobProgress,{value:progress,active:false}))).toBe('');});
 it('applies only newer events for this job and leaves legacy progress payloads inert',()=>{
  const original={...jobFixture,state:'processing',event_cursor:'job_fixture:1'} as Job,next=applyEvent(original,event(2,progress));expect(next.progress).toEqual(progress);expect(applyEvent(next,event(2,{...progress,completed_units:1}))).toEqual(next);expect(applyEvent(next,{...event(3,{...progress,completed_units:20}),job_id:'another_job'})).toEqual(next);expect(applyEvent(next,event(3,{...progress,completed_units:'20'})).progress).toEqual(progress);expect(applyEvent(next,{...event(4,null),data:{step:'Legacy worker progress'}}).progress).toEqual(progress);
 });
 it('never changes a terminal snapshot on a later progress event',()=>{const job={...jobFixture,progress} as Job;expect(applyEvent(job,event(99,{...progress,completed_units:80})).progress).toEqual(progress);});
 it('escapes an unrecognized phase as text',()=>{expect(renderToStaticMarkup(createElement(JobProgress,{value:{...progress,phase:'<script>phase</script>'},active:true}))).not.toContain('<script>');});
});

describe('declared generation budget',()=>{
 it('discloses the exact configured budget without rounding it into an ETA',()=>{expect(executionLimit({max_execution_seconds:3000})).toBe(3000);expect(durationLimit(3000)).toBe('50 minutes');expect(durationLimit(600)).toBe('10 minutes');expect(durationLimit(61)).toBe('61 seconds');const html=renderToStaticMarkup(createElement(GenerationLimit,{limits:{max_execution_seconds:3000}}));expect(html).toContain('Up to 50 minutes for local generation.');expect(html).not.toContain('ETA');});
 it.each([undefined,{}, {max_execution_seconds:'3000'},{max_execution_seconds:true},{max_execution_seconds:0},{max_execution_seconds:1.5},{max_execution_seconds:86401}])('does not invent an omitted or invalid budget: %j',limits=>{expect(executionLimit(limits)).toBeNull();});
 it('invalidates prepared terms when the declared execution limit changes',()=>{
  const base=feed.capabilities.find(value=>value.id==='text-standard')!,cap={...base,limits:{...base.limits,max_execution_seconds:3000}},quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,limits:{...quoteFixture.limits,max_execution_seconds:3000}} as Quote;
  expect(sameDisplayedTerms(quote,cap,quote.price_version)).toBe(true);expect(sameDisplayedTerms({...quote,limits:{...quote.limits,max_execution_seconds:600}},cap,quote.price_version)).toBe(false);
 });
});
