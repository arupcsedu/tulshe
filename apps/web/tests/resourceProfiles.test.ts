import {expect,it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import ResourceProfiles,{hostInterval,resourceSeconds} from '../src/modelLab/ResourceProfiles';
import type {CurriculumResourceProfile} from '../src/modelLab/curriculum';

const legacy=():CurriculumResourceProfile=>({config_digest:'a'.repeat(64),image_digest:'sha256:'+'b'.repeat(64),executor_digest:'c'.repeat(64),engine_digest:'d'.repeat(64),trial_id:'S02',physical_device:0,native_action_id:'old_probe',updates:2,measurements:{elapsed_seconds:23,peak_vram_bytes:38497799168}});
const host=():CurriculumResourceProfile=>({...legacy(),native_action_id:'host_probe',measurements:{...legacy().measurements,
 source_kind:'signed_host_engineering_result',input_records:4,pipeline_wall_seconds:118.830175168,
 pipeline_scope:'host_entry_through_post_cleanup_before_telemetry_persistence',reserved_gpu_seconds:31.635865454,
 reserved_gpu_scope:'controller_admission_reserved_device_seconds'}});
it('leaves historical intervals unmeasured and renders the separate exact host intervals',()=>{
 const html=renderToStaticMarkup(createElement(ResourceProfiles,{profiles:[legacy(),host()]}));
 expect(html).toContain('Native prerequisite checks (2)');expect(html).toContain('118.83 s');expect(html).toContain('31.64 s');
 expect(html).toContain('<td>4</td>');expect(html.match(/Unmeasured/g)).toHaveLength(2);
 expect(html).toContain('CPU and idle time');expect(html).toContain('neither GPU kernel busy time nor operating cost');
 expect(html).toContain('only its exact inputs and optimizer updates');expect(html).not.toContain('0.00 s');
});
it('requires exact source and reservation/pipeline scopes rather than numerical labels alone',()=>{
 for(const profile of [legacy(),{...host(),measurements:{...host().measurements,source_kind:undefined}},
  {...host(),measurements:{...host().measurements,reserved_gpu_scope:'kernel_busy_seconds',pipeline_scope:'executor_wall'}}]){
  expect(hostInterval(profile,'pipeline')).toBe('Unmeasured');expect(hostInterval(profile,'reservation')).toBe('Unmeasured');
 }
});
it('never imputes zero or displays nonfinite/malformed timing numbers',()=>{
 for(const value of [undefined,null,NaN,Infinity,-1,0,'31.6'])expect(resourceSeconds(value)).toBe('Unmeasured');
 expect(resourceSeconds(31.635865454)).toBe('31.64 s');
 for(const value of [null,NaN,Infinity,-1,0]){
  const profile=host();profile.measurements.pipeline_wall_seconds=value;profile.measurements.reserved_gpu_seconds=value;
  expect(hostInterval(profile,'pipeline')).toBe('Unmeasured');expect(hostInterval(profile,'reservation')).toBe('Unmeasured');
 }
});
