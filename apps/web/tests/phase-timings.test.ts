import {describe,expect,it} from 'vitest';
import {phaseTimings} from '../src/modelLab/phaseTimings';
const recorded=()=>({schema_version:'tulshe-model-lab-phase-summary-v1',status:'recorded',records:[
 {phase:'media',label:'Baseline video',role:null,variant:'baseline',status:'measured',wall_seconds:143.25,scope:'one_video_request_with_ordinary_moderation_and_cleanup',budget_qualified:false},
 {phase:'agent',label:'Data verifier',role:'data_verifier',variant:null,status:'pending',wall_seconds:null,scope:'one_canonical_model_agent_call_with_cleanup',budget_qualified:false}],
 quality_qualified:false,gpu_busy_measured:false,operating_cost_measured:false});
describe('prospective phase timing contract',()=>{
 it('retains wall measurements without creating GPU, cost or quality measurements',()=>{
  const value=phaseTimings(recorded());expect(value.records[0].wall_seconds).toBe(143.25);expect(value.records[1].wall_seconds).toBeNull();
  expect(value.gpu_busy_measured).toBe(false);expect(value.operating_cost_measured).toBe(false);expect(value.quality_qualified).toBe(false);
 });
 it('represents absent historical collection as an empty unrecorded response',()=>{
  expect(phaseTimings({...recorded(),status:'unrecorded',records:[]}).records).toEqual([]);
 });
 it.each(['NaN','zero','negative','too_long','pending_number','GPU','cost','quality','budget','wrong_phase','too_many','empty_recorded','unsupported','array_status','array_phase','array_variant','unsupported_scope','cross_phase_scope'])('rejects unsupported or contradictory timing %s',damage=>{
  const value:Record<string,unknown>=recorded();const rows=value.records as Array<Record<string,unknown>>;
  if(damage==='NaN')rows[0].wall_seconds=NaN;
  else if(damage==='zero')rows[0].wall_seconds=0;
  else if(damage==='negative')rows[0].wall_seconds=-1;
  else if(damage==='too_long')rows[0].wall_seconds=7201;
  else if(damage==='pending_number')rows[1].wall_seconds=1;
  else if(damage==='GPU')value.gpu_busy_measured=true;
  else if(damage==='cost')value.operating_cost_measured=true;
  else if(damage==='quality')value.quality_qualified=true;
  else if(damage==='budget')rows[0].budget_qualified=true;
  else if(damage==='wrong_phase')rows[0].phase='agent';
  else if(damage==='too_many')value.records=Array.from({length:12},()=>({...rows[0]}));
  else if(damage==='empty_recorded')value.records=[];
  else if(damage==='array_status')value.status=['recorded'];
  else if(damage==='array_phase')rows[0].phase=['media'];
  else if(damage==='array_variant')rows[0].variant=['baseline'];
  else if(damage==='unsupported_scope')rows[0].scope='kernel_gpu_seconds';
  else if(damage==='cross_phase_scope')rows[0].scope=rows[1].scope;
  else value.schema_version='unknown';
  expect(()=>phaseTimings(value)).toThrow('unavailable or unsupported');
 });
});
