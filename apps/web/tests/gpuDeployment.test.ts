import {describe,expect,it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import GPUDeployment,{gpuSnapshotAge} from '../src/admin/GPUDeployment';
import type {AdminActionDTO,GPUDeploymentOverview,GPUDeploymentSnapshot} from '../../../sdk/typescript';

const observed='2026-11-24T04:00:00Z';
function snapshot():GPUDeploymentSnapshot{return {schema_version:'1.0.0',observed_at:observed,profile:'two-a100',
 allowed_devices:[0,4],maximum_a100_devices:2,runtime_mode:'exclusive-cold-profiles',controller_state:'observed',reason_code:null,
 model_health_checked:false,live_model_qualification:false,devices:[
  {device:0,cold_profiles:['text','research','image'],running_profiles:[],maintenance:false,fault:false,foreign_allocation_count:1,blocked_reasons:['foreign_allocation']},
  {device:4,cold_profiles:['speech','music'],running_profiles:['speech'],maintenance:true,fault:true,foreign_allocation_count:0,blocked_reasons:['maintenance','fault']}]};}
function action(state:AdminActionDTO['state']):AdminActionDTO{return {id:'admin_synthetic',kind:'operations.gpu_snapshot',parameters:{},
 state,cancellable:false,cancel_requested:false,result:null,error_code:null,created_at:observed,updated_at:observed};}
function render(value?:GPUDeploymentOverview){return renderToStaticMarkup(createElement(GPUDeployment,{value,disabled:false,onRefresh(){}}));}

describe('dated staff GPU observations',()=>{
 it('tolerates older overview responses without claiming GPU readiness',()=>{
  const text=render();expect(text).toContain('No saved GPU deployment observation');expect(text).toContain('Refresh GPU status');
  expect(text).not.toContain('Configuration observed');expect(text).toContain('0 and 4');
 });
 it('shows configuration, cold profiles and independent blocking fences',()=>{
  const text=render({snapshot:snapshot(),latest_action:action('completed')});
  for(const expected of ['Configuration observed','text, research, image','Foreign workload allocation blocks activation',
   'Maintenance fence present','Recovery fault fence present','None; stopped','Model health and output quality are not checked'])expect(text).toContain(expected);
 });
 it('preserves a prior dated observation after a failed refresh',()=>{
  const failed={...action('failed'),error_code:'authorization_changed'};
  const text=render({snapshot:snapshot(),latest_action:failed});
  expect(text).toContain('last GPU status refresh failed');expect(text).toContain('Staff authorization changed');expect(text).toContain(observed);
 });
 it('queued refresh disables repeat dispatch while keeping saved observations visible',()=>{
  const text=render({snapshot:snapshot(),latest_action:action('queued')});
  expect(text).toMatch(/<button[^>]+disabled/);expect(text).toContain('refresh is queued');expect(text).toContain('Configuration observed');
 });
 it('unknown observations stay distinct from stopped and zero foreign allocations',()=>{
  const value=snapshot();value.controller_state='unavailable';value.reason_code='observation_failed';
  value.devices=value.devices.map(row=>({...row,running_profiles:null,maintenance:null,fault:null,foreign_allocation_count:null,blocked_reasons:['observation_failed']}));
  const text=render({snapshot:value,latest_action:action('completed')});
  expect(text).toContain('Running profiles at observation: Unknown');expect(text).toContain('Foreign allocations: Unknown');expect(text).toContain('Deployment observation unavailable');
 });
 it('measures age independently of UI reload and flags stale or future clocks',()=>{
  const moment=Date.parse(observed);
  expect(gpuSnapshotAge(observed,moment+1000)).toEqual({text:'1 second old',stale:false});
  expect(gpuSnapshotAge(observed,moment+360000)).toEqual({text:'6 minutes old',stale:true});
  expect(gpuSnapshotAge(observed,moment-31000).stale).toBe(true);
  expect(gpuSnapshotAge('invalid-time',moment).stale).toBe(true);
 });
});
