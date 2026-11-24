import {describe,expect,it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import type {Capability,Job,Quote} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import baseQuote from '../../../contracts/fixtures/quote.json';
import StructuredOutput,{ANSWER_JSON_SCHEMA,completedJSONOutput,hasJSONOutput,jsonOutputText} from '../src/StructuredOutput';
import {sameDisplayedTerms,validateCreationParameters} from '../src/composer';

const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
const saved=()=>clone(vectors.snapshots.find(row=>row.id==='job-fixed-json')!.value) as unknown as Job;
const quoted=()=>clone(vectors.snapshots.find(row=>row.id==='quote-fixed-json')!.value) as unknown as Quote;
const capability=():Capability=>{
 const quote=quoted();
 return {id:quote.capability_id,model_id:quote.model_id,route:quote.route,release_id:quote.release_id,
  limits:quote.limits,price_credits:quote.max_credits,parameters:{output_preset:{type:'string',enum:['answer-json-v1']}},
  cancel_terms:'Plain text cancellation',partial_terms:'Plain text partial',
  output_presets:[{preset_id:'answer-json-v1',label:'Answer JSON · synthetic fixture',schema_sha256:ANSWER_JSON_SCHEMA,
   cancel_terms:quote.cancel_terms,partial_terms:quote.partial_terms}]} as Capability;
};

describe('complete structured JSON delivery',()=>{
 it('renders and copies the parsed full object, with a visible synthetic label and escaped content',()=>{
  const job=saved(),output=completedJSONOutput(job)!;
  expect(JSON.parse(jsonOutputText(output))).toEqual(output.value);
  const html=renderToStaticMarkup(createElement(StructuredOutput,{job}));
  expect(html).toContain('JSON response');expect(html).toContain('Copy JSON');
  expect(html).toContain('Local synthetic fixture');expect(html).not.toContain('<script>');
  expect(html).toContain('&lt;script&gt;');
 });

 it.each(['queued','processing','validating','partial','cancelled','failed'] as const)('never exposes fragments for %s',state=>{
  const job={...saved(),state,output_text:'{"answer":"unfinished'};
  expect(hasJSONOutput(job)).toBe(true);expect(completedJSONOutput(job)).toBeNull();
  expect(renderToStaticMarkup(createElement(StructuredOutput,{job}))).toBe('');
 });

 it('rejects profile, model and fixed-schema mismatches instead of rendering an unbound answer',()=>{
  const changed=saved();changed.result!.structured_output!.output_profile.synthetic=false;
  expect(completedJSONOutput(changed)).toBeNull();
  const model=saved();model.model_id='different-model';expect(completedJSONOutput(model)).toBeNull();
  const schema=saved();schema.result!.structured_output!.output_profile.schema_sha256='f'.repeat(64);
  expect(completedJSONOutput(schema)).toBeNull();
  const extra=saved();Object.assign(extra.result!.structured_output!.value,{unapproved:'extra'});
  expect(completedJSONOutput(extra)).toBeNull();
 });

 it('uses Unicode code points for the declared4096-character bound',()=>{
  const job=saved();job.result!.structured_output!.value.answer='🎵'.repeat(4096);
  expect(completedJSONOutput(job)).not.toBeNull();
  job.result!.structured_output!.value.answer+='🎵';expect(completedJSONOutput(job)).toBeNull();
 });

 it('requires the advertised preset and its exact format-specific terms',()=>{
  const quote=quoted(),model=capability();
  expect(sameDisplayedTerms(quote,model)).toBe(true);
  expect(sameDisplayedTerms({...quote,partial_terms:'Plain text partial'},model)).toBe(false);
  expect(sameDisplayedTerms(quote,{...model,output_presets:[]})).toBe(false);
  expect(sameDisplayedTerms(quote,{...model,output_presets:[{...model.output_presets![0],schema_sha256:'f'.repeat(64)}]})).toBe(false);
  expect(sameDisplayedTerms({...quote,output_profile:undefined},model)).toBe(false);
  expect(sameDisplayedTerms({...quote,parameters:{}},model)).toBe(false);
 });

 it('does not add JSON selection to ordinary requests and rejects withdrawn presets before quoting',()=>{
  expect(validateCreationParameters(capability(),{})).toBeNull();
  expect(validateCreationParameters(capability(),{output_preset:'answer-json-v1'})).toBeNull();
  expect(validateCreationParameters({...capability(),output_presets:[]},{output_preset:'answer-json-v1'})).toMatch(/no longer available/);
  expect(validateCreationParameters(capability(),{response_format:{type:'json_object'}})).toMatch(/does not support/);
  expect(hasJSONOutput({...saved(),output_profile:undefined,result:null})).toBe(false);
  expect(baseQuote.parameters).not.toHaveProperty('output_preset');
 });
});
