import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,it,expect} from 'vitest';
import type {Capability,Job,Quote} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import CalculatorOutput,{calculatorOutputText,completedCalculatorOutput,hasCalculatorOutput} from '../src/CalculatorOutput';
import {sameDisplayedTerms,validateCreationParameters,promptFileError,supportsPromptFiles} from '../src/composer';

const snapshot=(id:string)=>structuredClone(vectors.snapshots.find(row=>row.id===id)!.value);
const saved=()=>snapshot('job-calculator') as unknown as Job;
const quote=()=>snapshot('quote-calculator') as unknown as Quote;
const capability=()=>(snapshot('capabilities-calculator') as {capabilities:Capability[]}).capabilities.find(row=>row.id==='text-standard')!;
describe('complete exact calculator delivery',()=>{
 it('displays a verified reduced fraction, safe Unicode answer and complete copy payload',()=>{
  const job=saved(),output=completedCalculatorOutput(job)!;
  expect(output.tool_result.result).toEqual({numerator:'-3',denominator:'4'});
  expect(JSON.parse(calculatorOutputText(output))).toEqual(output);
  const html=renderToStaticMarkup(createElement(CalculatorOutput,{job}));
  expect(html).toContain('-3/4');expect(html).toContain('বাংলা');expect(html).toContain('&lt;result&gt;');
  expect(html).toContain('Copy calculator result');expect(html).toContain('no model inference');
 });
 it.each(['queued','processing','validating','partial','cancelled','failed'] as const)('withholds every intermediate result in %s',state=>{
  const job={...saved(),state};expect(completedCalculatorOutput(job)).toBeNull();
  expect(renderToStaticMarkup(createElement(CalculatorOutput,{job}))).toBe('');
 });
 it.each([
  [{operation:'add',left:1000000000,right:1000000000},{numerator:'2000000000',denominator:'1'}],
  [{operation:'subtract',left:-1000000000,right:1000000000},{numerator:'-2000000000',denominator:'1'}],
  [{operation:'multiply',left:999999999,right:999999999},{numerator:'999999998000000001',denominator:'1'}],
  [{operation:'divide',left:6,right:-8},{numerator:'-3',denominator:'4'}],
  [{operation:'divide',left:0,right:-8},{numerator:'0',denominator:'1'}],
 ] as const)('checks exact arithmetic beyond JavaScript float precision (%j)',(args,result)=>{
  const job=saved();job.result!.tool_result!.arguments={...args};job.result!.tool_result!.result={...result};
  expect(completedCalculatorOutput(job)).not.toBeNull();
 });
 it.each([
  {numerator:'-6',denominator:'8'},{numerator:'-03',denominator:'4'},
  {numerator:'-0',denominator:'1'},{numerator:'-3',denominator:'-4'},
  {numerator:'-3',denominator:'0'},{numerator:'-3',denominator:'4',extra:1},
  {numerator:'-3',denominator:'1.0'},{numerator:'3',denominator:'4'},
 ])('rejects a noncanonical or incorrect receipt %j',result=>{
  const job=saved();Object.assign(job.result!.tool_result!.result,result);expect(completedCalculatorOutput(job)).toBeNull();
 });
 it('rejects zero division, inexact operands, bools, unknown operations and extra fields',()=>{
  for(const args of [{operation:'divide',left:1,right:0},{operation:'add',left:1.5,right:2},
   {operation:'add',left:true,right:2},{operation:'add',left:1000000001,right:2},
   {operation:'execute',left:1,right:2},{operation:'add',left:1,right:2,code:'unsafe'}]){
   const job=saved();Object.assign(job.result!.tool_result!.arguments,args);expect(completedCalculatorOutput(job)).toBeNull();
  }
 });
 it('binds result to the accepted profile, model, schema and complete answer',()=>{
  for(const mutate of [(job:Job)=>{job.tool_profile_sha256='a'.repeat(64);},
   (job:Job)=>{job.tool_profile!.model_id='foreign';},(job:Job)=>{job.tool_profile!.release_id='foreign';},
   (job:Job)=>{job.result!.tool_result!.tool_schema_sha256='a'.repeat(64);},
   (job:Job)=>{job.tool_profile!.protocol='fixed-calculator-roundtrip-v1';},
   (job:Job)=>{job.result!.text='';job.output_text='';},(job:Job)=>{job.result!.text='   ';job.output_text='   ';},
   (job:Job)=>{job.output_text='different';},(job:Job)=>{job.result!.text='\ud800';job.output_text='\ud800';}]){
   const job=saved();mutate(job);expect(completedCalculatorOutput(job)).toBeNull();
  }
 });
 it('withholds an unverified completed receipt and identifies missing-output jobs',()=>{
  const job=saved();job.result!.tool_result!.result.numerator='incorrect';
  expect(renderToStaticMarkup(createElement(CalculatorOutput,{job}))).toContain('could not be verified');
  expect(hasCalculatorOutput(job)).toBe(true);expect(hasCalculatorOutput({...job,tool_profile:undefined,tool_profile_sha256:undefined,result:null})).toBe(false);
 });
 it('uses preset-specific terms and rejects withdrawal or changed profile before creation',()=>{
  const q=quote(),cap=capability();expect(sameDisplayedTerms(q,cap)).toBe(true);
  for(const update of [{tool_presets:[]},{tool_presets:[{...cap.tool_presets![0],tool_profile_sha256:'a'.repeat(64)}]}])expect(sameDisplayedTerms(q,{...cap,...update})).toBe(false);
  expect(sameDisplayedTerms({...q,cancel_terms:'changed'},cap)).toBe(false);
  expect(sameDisplayedTerms({...q,tool_profile_sha256:undefined},cap)).toBe(false);
  expect(validateCreationParameters(cap,{tool_preset:'calculator-v1'})).toBeNull();
  expect(validateCreationParameters(cap,{tool_preset:'calculator-v1',output_preset:'answer-json-v1'})).toMatch(/either/);
  expect(validateCreationParameters({...cap,tool_presets:[]},{tool_preset:'calculator-v1'})).toMatch(/no longer available/);
  for(const max_output_tokens of [0,511,2001,512.5,'512'])expect(validateCreationParameters(cap,{tool_preset:'calculator-v1',max_output_tokens})).toMatch(/512 to 2000/);
  expect(validateCreationParameters(cap,{tool_preset:'calculator-v1',max_output_tokens:2000})).toBeNull();
 });
 it('rejects retained attachments in calculator mode including the CPU fixture',()=>{
  const cap=capability();expect(supportsPromptFiles(cap)).toBe(true);
  expect(supportsPromptFiles(cap,{tool_preset:'calculator-v1'})).toBe(false);
  expect(promptFileError(cap,[{}],{tool_preset:'calculator-v1'})).toMatch(/Remove attached files/);
  expect(promptFileError(cap,[],{tool_preset:'calculator-v1'})).toBeNull();
 });
});
