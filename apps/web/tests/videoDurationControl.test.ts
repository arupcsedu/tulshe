import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import VideoDurationControl from '../src/VideoDurationControl';
import {adjacentDuration,applyDurationEdit,durationAtPosition,durationDraft,durationHint,durationPosition,durationRaw,durationValidity,supportedDurations,synchronizeDurationDraft} from '../src/durationControlState';

const all=Array.from({length:30},(_,index)=>index+1);
describe('supported video duration control',()=>{
 it('keeps only declared positive integer choices, sorted without duplicates',()=>{
  expect(supportedDurations([10,5,10,NaN,Infinity,-1,0,1.5,Number.MAX_SAFE_INTEGER+1])).toEqual([5,10]);
  expect(durationHint([5,10,30])).toBe('Supported durations: 5, 10, 30 seconds.');
  expect(durationHint(all)).toBe('Choose 1–30 whole seconds.');
 });
 it.each(['',' ','1.5','1e1','+5','-1','abc','Infinity','NaN','9007199254740992'])('retains invalid typed input %j without a committed value',raw=>{
  const result=durationValidity(raw,all);expect(result).toMatchObject({raw,valid:false,value:null});expect(result.error).toBeTruthy();
  const draft=durationDraft(raw,5,all,'model-a');
  expect(durationRaw(draft,5,all,'model-a')).toBe(raw);
 });
 it.each(['0','31','60'])('does not clamp an out-of-range duration %s to a previous or boundary value',raw=>{
  expect(durationValidity(raw,all)).toMatchObject({valid:false,raw,value:null});
 });
 it('reports validity synchronously before committing a new valid duration and never commits an invalid edit',()=>{
  const events:unknown[]=[];
  applyDurationEdit('12',all,state=>events.push(['validity',state]),seconds=>events.push(['commit',seconds]));
  expect(events).toEqual([['validity',{valid:true,raw:'12',value:12,error:null}],['commit',12]]);
  events.length=0;
  applyDurationEdit('',all,state=>events.push(['validity',state]),seconds=>events.push(['commit',seconds]));
  expect(events).toHaveLength(1);expect(events[0]).toEqual(['validity',{valid:false,raw:'',value:null,error:'Enter a duration in whole seconds.'}]);
 });
 it('treats unsupported gaps as invalid and never offers them through slider or step buttons',()=>{
  const values=[5,10,30];expect(durationValidity('7',values)).toMatchObject({valid:false,value:null});
  expect(values.map((_,index)=>durationAtPosition(index,values))).toEqual([5,10,30]);
  expect(adjacentDuration(5,1,values)).toBe(10);expect(adjacentDuration(10,-1,values)).toBe(5);
  expect(adjacentDuration(30,1,values)).toBeNull();expect(adjacentDuration(5,-1,values)).toBeNull();
  for(const position of [-1,3,.5,NaN])expect(durationAtPosition(position,values)).toBeNull();
 });
 it('synchronizes accepted text edits with the controlled value while retaining their raw text',()=>{
  const draft=durationDraft('07',5,all,'a');
  expect(durationValidity(draft.raw,all)).toMatchObject({valid:true,value:7,raw:'07',error:null});
  expect(durationRaw(draft,5,all,'a')).toBe('07');
  expect(durationRaw(draft,7,all,'a')).toBe('07');
  expect(durationPosition(7,all)).toBe(6);
  expect(durationRaw(draft,12,all,'a')).toBe('12');
 });
 it('does not resurrect a former proposal when the parent later restores its original controlled value',()=>{
  const proposal=durationDraft('7',5,all,'a');
  const accepted=synchronizeDurationDraft(proposal,7,all,'a');
  expect(accepted?.sourceValue).toBe(7);
  expect(durationRaw(accepted,5,all,'a')).toBe('5');
  expect(synchronizeDurationDraft(accepted,5,all,'a')).toBeUndefined();
 });
 it('resets a draft for a changed capability or option set, even when the previous number matches',()=>{
  const draft=durationDraft('',5,all,'a');
  expect(durationRaw(draft,5,all,'b')).toBe('5');
  expect(durationRaw(draft,5,[5,10],'a')).toBe('5');
  expect(durationRaw(draft,undefined,[5,10],'b')).toBe('');
  expect(synchronizeDurationDraft(draft,5,all,'b')).toBeUndefined();
 });
 it('does not allow absent choices or an unsupported restored value to become valid',()=>{
  expect(durationValidity('5',[])).toMatchObject({valid:false,value:null});
  expect(durationValidity(durationRaw(undefined,30,[5]),[5])).toMatchObject({raw:'30',valid:false,value:null});
 });
 it('renders a labelled horizontal slider, editable seconds, explicit button names and endpoint locks',()=>{
  const markup=renderToStaticMarkup(createElement(VideoDurationControl,{values:all,value:1,onChange:()=>{}}));
  expect(markup).toContain('Duration (seconds)');expect(markup).toContain('aria-label="Video duration"');
  expect(markup).toContain('aria-valuetext="1 second"');expect(markup).toContain('type="text"');
  expect(markup).toContain('inputMode="numeric"');expect(markup).toContain('aria-label="Decrease video duration" disabled=""');
  expect(markup).not.toContain('aria-label="Increase video duration" disabled=""');
  const maximum=renderToStaticMarkup(createElement(VideoDurationControl,{values:all,value:30,onChange:()=>{}}));
  expect(maximum).toContain('aria-label="Increase video duration" disabled=""');
 });
 it('shows an invalid restored duration, rather than silently substituting the fixed capability value',()=>{
  const markup=renderToStaticMarkup(createElement(VideoDurationControl,{values:[5],value:30,onChange:()=>{}}));
  expect(markup).toContain('value="30"');expect(markup).toContain('aria-invalid="true"');
  expect(markup).toContain('role="alert"');expect(markup).toContain('This model supports 5 seconds.');
  expect(markup).toContain('aria-label="Increase video duration" disabled=""');
  expect(markup).toContain('aria-label="Decrease video duration" disabled=""');
 });
 it('honors a disabled control and does not expose unsupported intermediate choices',()=>{
  const markup=renderToStaticMarkup(createElement(VideoDurationControl,{values:[5,10,30],value:10,disabled:true,onChange:()=>{}}));
  expect(markup).toContain('aria-valuetext="10 seconds"');expect(markup).toContain('Supported durations: 5, 10, 30 seconds.');
  expect(markup).toContain('min="0" max="2" step="1"');expect(markup.match(/disabled=""/g)).toHaveLength(4);
 });
});
