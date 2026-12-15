import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,it,expect} from 'vitest';
import JobProgress,{GenerationLimit} from '../src/JobProgress';
import {reportedProgress,executionLimit,durationLimit,videoProgress,elapsedGenerationSeconds,elapsedGenerationLabel} from '../src/progress';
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


describe('circular video progress',()=>{
 const html=(value:unknown,state:Job['state']='processing',active=true)=>renderToStaticMarkup(createElement(JobProgress,{value,mode:'video',state,active}));
 it('renders a rotating indeterminate video ring when native progress is absent or invalid',()=>{
  for(const value of [null,undefined,{}, {...progress,total_units:0}]){
   const markup=html(value);expect(markup).toContain('video-progress-ring is-active');expect(markup).toContain('role="progressbar"');expect(markup).toContain('Working');expect(markup).not.toContain('aria-valuenow');expect(markup).not.toMatch(/\d%/);expect(markup).toContain('has not reported a completion percentage');
  }
 });
 it('uses actual pass fractions, retains the counts, and caps active progress below100',()=>{
  expect(videoProgress(progress,true,'processing')?.percent).toBe(10);
  const markup=html(progress);expect(markup).toContain('10%');expect(markup).toContain('aria-valuenow="10"');expect(markup).toContain('8 of 80 native generation passes completed');
  for(const phase of ['denoising','completed','encoding']){const completePasses={...progress,phase,completed_units:80};expect(videoProgress(completePasses,true,'validating')?.percent).toBe(99);expect(html(completePasses,'validating')).not.toMatch(/aria-valuenow="100"|>100%<\/span>/);}
 });
 it('keeps an activity indicator even at zero actual passes',()=>{const markup=html({...progress,completed_units:0});expect(markup).toContain('0%');expect(markup).toContain('video-progress-pulse');});
 it('only the completed video job reaches100 and the ring stops circulating',()=>{
  const markup=html(null,'completed',false);expect(markup).toContain('100%');expect(markup).toContain('aria-valuenow="100"');expect(markup).toContain('Video ready');expect(markup).not.toContain('is-active');expect(markup).not.toContain('video-progress-pulse');
 });
 it.each(['failed','cancelled','partial'] as const)('does not claim100 for %s',state=>{const markup=html({...progress,completed_units:80},state,false);expect(markup).not.toContain('100%');expect(markup).not.toContain('aria-valuenow');expect(markup).not.toContain('is-active');expect(markup).toContain('role="status"');});
 it('does not reuse stale generation passes while queued',()=>{const result=videoProgress(progress,true,'queued');expect(result?.label).toBe('Video queued');expect(result?.percent).toBeNull();expect(result?.progress).toBeNull();expect(html(progress,'queued')).toContain('Waiting for the video worker.');});
 it('has no guessed percentage without an active or authoritative terminal job',()=>{expect(videoProgress(progress,false)).toBeNull();expect(html(progress,undefined,false)).toBe('');});
 it('renders unknown phase strings as escaped text',()=>{const markup=html({...progress,phase:'<script>phase</script>'});expect(markup).toContain('&lt;script&gt;phase&lt;/script&gt;');expect(markup).not.toContain('<script>');});
 it('reports elapsed time separately and never uses it to invent progress',()=>{
  const now=Date.parse('2026-12-14T12:00:00Z');expect(elapsedGenerationSeconds('2026-12-14T11:59:00Z',now)).toBe(60);expect(elapsedGenerationLabel(60)).toBe('1m 00s elapsed');expect(elapsedGenerationLabel(8)).toBe('8s elapsed');expect(videoProgress(null,true,'processing')?.percent).toBeNull();
  for(const value of [undefined,'','1','not-a-date','2026-12-15T12:00:00Z'])expect(elapsedGenerationSeconds(value,now)).toBeNull();
 });
});
