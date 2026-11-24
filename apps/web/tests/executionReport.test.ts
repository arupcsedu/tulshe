import {describe,expect,it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import type {ExecutionReportPage} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import ExecutionReport,{allocationEstimate,ExecutionReportDetails} from '../src/admin/ExecutionReport';

function report(){return structuredClone(vectors.snapshots.find(row=>row.id==='execution-report-first-page')!.value) as ExecutionReportPage;}
describe('staff allocation estimates',()=>{
 it('keeps absent rates and incomplete coverage distinct from a zero dollar cost',()=>{
  const summary=report().summary;
  expect(allocationEstimate({...summary,estimate_status:'unavailable',estimated_usd:null})).toContain('Unknown');
  expect(allocationEstimate({...summary,estimate_status:'unavailable',estimated_usd:'0'})).toContain('Unknown');
  expect(allocationEstimate({...summary,estimate_status:'available',estimated_usd:'0'})).toBe('USD 0');
  expect(allocationEstimate({...summary,estimate_status:'not_applicable',estimated_usd:null})).toContain('CPU leases');
 });
 it('shows a declared decimal estimate without claiming actual kernel time or delivered fiat cost',()=>{
  const value=report();value.summary.estimated_usd='0.000000000001';
  const html=renderToStaticMarkup(createElement(ExecutionReportDetails,{report:value}));
  for(const text of ['USD 0.000000000001','Distinct completed jobs: 1','Native kernel time: Unknown','Actual fiat cost: Unknown'])expect(html).toContain(text);
 });
 it('exposes missing earlier intervals and retries separately from completed jobs',()=>{
  const value=report();value.summary.missing_history_job_count=2;value.summary.lease_count=4;
  value.summary.estimate_status='unavailable';value.summary.estimated_usd=null;value.summary.estimated_usd_per_completed_job=null;
  const html=renderToStaticMarkup(createElement(ExecutionReportDetails,{report:value}));
  expect(html).toContain('Earlier claim intervals are missing');expect(html).toContain('Distinct completed jobs: 1');
  expect(html).toContain('Allocation estimate per completed job: Unknown');expect(html).toContain('Declared-rate allocation estimate: Unknown');
 });
 it('does not turn unknown placement or nullable duration into CPU or zero occupancy',()=>{
  const value=report();value.items[0].physical_device=null;value.items[0].placement_status='unknown';value.items[0].allocation_seconds=null;
  const html=renderToStaticMarkup(createElement(ExecutionReportDetails,{report:value}));
  expect(html).toContain('Device unknown');expect(html).toContain('Duration unknown');expect(html).not.toContain('0.000 allocation seconds');
 });
 it('keeps an empty staff report recoverable without any automatic capture',()=>{
  const html=renderToStaticMarkup(createElement(ExecutionReport,{actions:[],disabled:false,onCapture:async()=>{},onFailure(){}}));
  expect(html).toContain('Capture execution report');expect(html).toContain('No completed reports');
  expect(html).toContain('Customer credits are unchanged');expect(html).not.toContain('Recorded lease rows:');
 });
});
