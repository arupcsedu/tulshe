import {describe,expect,it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import type {Capability,Job,Quote} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import baseQuote from '../../../contracts/fixtures/quote.json';
import StructuredOutput,{ANSWER_JSON_SCHEMA,OUTLINE_JSON_SCHEMA,completedJSONOutput,hasJSONOutput,jsonOutputText} from '../src/StructuredOutput';
import {sameDisplayedTerms,validateCreationParameters} from '../src/composer';

const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
const saved=()=>clone(vectors.snapshots.find(row=>row.id==='job-fixed-json')!.value) as unknown as Job;
const quoted=()=>clone(vectors.snapshots.find(row=>row.id==='quote-fixed-json')!.value) as unknown as Quote;
const capability=():Capability=>{
 const quote=quoted();
 return {id:quote.capability_id,model_id:quote.model_id,route:quote.route,release_id:quote.release_id,
  limits:quote.limits,price_credits:quote.max_credits,retention_days:quote.retention_days,parameters:{output_preset:{type:'string',enum:['answer-json-v1']}},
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

const outlined=()=>clone(vectors.snapshots.find(row=>row.id==='job-outline-json')!.value) as unknown as Job;
describe('bounded outline JSON delivery',()=>{
 it('renders and copies the complete Unicode outline with safe escaped text',()=>{
  const job=outlined(),output=completedJSONOutput(job)!;
  expect(output.output_profile.schema_sha256).toBe(OUTLINE_JSON_SCHEMA);
  expect(JSON.parse(jsonOutputText(output))).toEqual(output.value);
  const html=renderToStaticMarkup(createElement(StructuredOutput,{job}));
  expect(html).toContain('Copy JSON');expect(html).toContain('বাংলা');expect(html).toContain('&lt;outline&gt;');
  expect(html).not.toContain('<script>');expect(html).toContain('First synthetic point.');
 });
 it('preserves the empty answer legacy preset while requiring nonempty outline fields',()=>{
  const old=saved();old.result!.structured_output!.value.answer='';expect(completedJSONOutput(old)).not.toBeNull();
  for(const key of ['answer','title'] as const){const job=outlined();job.result!.structured_output!.value[key]='';expect(completedJSONOutput(job)).toBeNull();}
 });
 it('rejects crossed preset/value and schema bindings',()=>{
  const old=saved();Object.assign(old.result!.structured_output!.value,outlined().result!.structured_output!.value);
  expect(completedJSONOutput(old)).toBeNull();
  const value=outlined();delete value.result!.structured_output!.value.title;expect(completedJSONOutput(value)).toBeNull();
  const hash=outlined();hash.output_profile!.schema_sha256=ANSWER_JSON_SCHEMA;hash.result!.structured_output!.output_profile.schema_sha256=ANSWER_JSON_SCHEMA;
  expect(completedJSONOutput(hash)).toBeNull();
 });
 it('uses Unicode codepoints at every declared text and list boundary',()=>{
  const job=outlined(),value=job.result!.structured_output!.value;
  value.answer='🎵'.repeat(4096);value.title='🎵'.repeat(160);value.bullets=Array.from({length:8},()=> '🎵'.repeat(512));
  expect(completedJSONOutput(job)).not.toBeNull();
  value.title+='🎵';expect(completedJSONOutput(job)).toBeNull();value.title='Title';
  value.bullets[0]+='🎵';expect(completedJSONOutput(job)).toBeNull();value.bullets[0]='Point';
  value.bullets.push('Ninth');expect(completedJSONOutput(job)).toBeNull();value.bullets=[];
  expect(completedJSONOutput(job)).toBeNull();
 });
 it('rejects wrong types, extra fields and invalid Unicode before display',()=>{
  for(const patch of [{bullets:'string'},{bullets:[1]},{bullets:['']},{unapproved:'extra'},{title:'\ud800'}]){
   const job=outlined();Object.assign(job.result!.structured_output!.value,patch);expect(completedJSONOutput(job)).toBeNull();
  }
 });
 it.each(['queued','processing','validating','partial','cancelled','failed'] as const)('does not expose an outline fragment in %s',state=>{
  const job={...outlined(),state,output_text:'{"title":"unfinished'};
  expect(completedJSONOutput(job)).toBeNull();expect(renderToStaticMarkup(createElement(StructuredOutput,{job}))).toBe('');
 });
 it('binds quote terms independently to the advertised outline descriptor',()=>{
  const quote=clone(vectors.snapshots.find(row=>row.id==='quote-outline-json')!.value) as unknown as Quote;
  const caps=clone(vectors.snapshots.find(row=>row.id==='capabilities-multiple-json-presets')!.value) as {capabilities:Capability[]};
  const model=caps.capabilities.find(row=>row.id==='text-standard')!;
  model.parameters={output_preset:{type:'string',enum:['answer-json-v1','outline-json-v1']}};
  expect(sameDisplayedTerms(quote,model)).toBe(true);
  expect(validateCreationParameters(model,{output_preset:'outline-json-v1'})).toBeNull();
  const withdrawn={...model,output_presets:model.output_presets!.filter(row=>row.preset_id==='answer-json-v1')};
  expect(validateCreationParameters(withdrawn,{output_preset:'outline-json-v1'})).toMatch(/no longer available/);
  expect(sameDisplayedTerms(quote,withdrawn)).toBe(false);
  expect(validateCreationParameters(withdrawn,{output_preset:'answer-json-v1'})).toBeNull();
  expect(validateCreationParameters(withdrawn,{})).toBeNull();
 });
});
