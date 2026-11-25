import {createHash} from 'node:crypto';
import {describe,expect,it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import type {FixedJSONOutputProfile,Job} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import definitions from '../../../contracts/fixtures/registered-json-formats.json';
import StructuredOutput,{completedJSONOutput,jsonOutputText} from '../src/StructuredOutput';
import {sha256UTF8,validRegisteredOutput} from '../src/registeredJSON';

const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
const registeredJobs=vectors.snapshots.filter(row=>row.schema==='Job'&&row.id.startsWith('registered-json-'));
const saved=()=>clone(registeredJobs[0].value) as unknown as Job;
const rebind=(job:Job,schema:unknown|string)=>{
 const text=typeof schema==='string'?schema:JSON.stringify(schema);
 for(const profile of [job.output_profile!,job.result!.structured_output!.output_profile]){
  profile.schema_json=text;profile.schema_sha256=createHash('sha256').update(text).digest('hex');
 }
};

describe('approved registered JSON browser validation',()=>{
 it.each(['','abc','a'.repeat(55),'a'.repeat(56),'a'.repeat(64),'a'.repeat(1000),'বাংলা · Café · 🎵'])('hashes exact UTF-8 bytes against the independent Node implementation',value=>{
  expect(sha256UTF8(value)).toBe(createHash('sha256').update(value).digest('hex'));
 });
 it('keeps the standard SHA256 empty and abc vectors',()=>{
  expect(sha256UTF8('')).toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
  expect(sha256UTF8('abc')).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
 });
 it('renders every approved fixture without requiring legacy answer fields',()=>{
  expect(registeredJobs).toHaveLength(2);
  for(const row of registeredJobs){
   const job=clone(row.value) as unknown as Job,output=completedJSONOutput(job);
   expect(output).not.toBeNull();expect(output!.value).not.toHaveProperty('answer');
   expect(JSON.parse(jsonOutputText(output!))).toEqual(output!.value);
   const html=renderToStaticMarkup(createElement(StructuredOutput,{job}));
   expect(html).toContain('Copy JSON');expect(html).toContain('Local synthetic fixture');
  }
 });
 it('matches independently installed schema bytes rather than JavaScript reserialization',()=>{
  const job=saved();const schema={type:'object',properties:{confidence:{type:'number',minimum:0,maximum:1}},required:['confidence'],additionalProperties:false};
  const text=JSON.stringify(schema).replace('"maximum":1','"maximum":1.0');rebind(job,text);
  job.result!.structured_output!.value={confidence:0.75};
  expect(completedJSONOutput(job)).not.toBeNull();
  expect(sha256UTF8(text)).not.toBe(sha256UTF8(JSON.stringify(JSON.parse(text))));
 });
 it('requires a frozen accepted profile, exact identity, digest and result binding',()=>{
  for(const mutate of [
   (job:Job)=>{job.output_profile=undefined;},
   (job:Job)=>{job.output_profile!.format_sha256='a'.repeat(64);},
   (job:Job)=>{job.result!.structured_output!.output_profile.schema_json+=' ';},
   (job:Job)=>{job.result!.structured_output!.output_profile.schema_sha256='f'.repeat(64);},
   (job:Job)=>{job.result!.structured_output!.output_profile.version=1;},
   (job:Job)=>{job.result!.structured_output!.output_profile.preset_id='registered-json-'+'0'.repeat(64);},
   (job:Job)=>{job.result!.structured_output!.output_profile.model_id='unbound';},
  ]){const job=saved();mutate(job);expect(completedJSONOutput(job)).toBeNull();}
 });
 it('validates nested arrays, enums, nullable strings, booleans and closed keys',()=>{
  for(const value of [
   {items:[],status:'ready'},
   {items:[{owner:'Alice',task:'Do it',due_date:null,done:'false'}],status:'ready'},
   {items:[{owner:'Alice',task:'',due_date:null,done:false}],status:'ready'},
   {items:[{owner:'Alice',task:'Do it',due_date:5,done:false}],status:'ready'},
   {items:[{owner:'Alice',task:'Do it',due_date:null,done:false,extra:true}],status:'ready'},
   {items:[{owner:'Alice',task:'Do it',due_date:null,done:false}],status:'unknown'},
   {items:[{owner:'Alice',task:'Do it',due_date:null,done:false}],status:'ready',extra:true},
  ]){const job=saved();job.result!.structured_output!.value=value;expect(completedJSONOutput(job)).toBeNull();}
  const job=saved();job.result!.structured_output!.value={items:[{owner:'🎵'.repeat(64),task:'<script>safe text</script>',due_date:null,done:true}],status:'blocked'};
  expect(completedJSONOutput(job)).not.toBeNull();
  const html=renderToStaticMarkup(createElement(StructuredOutput,{job}));expect(html).not.toContain('<script>');expect(html).toContain('&lt;script&gt;');
  (job.result!.structured_output!.value.items as {owner:string}[])[0].owner+='🎵';expect(completedJSONOutput(job)).toBeNull();
 });
 it('rejects duplicate keys, references, permissive or unbounded schema definitions',()=>{
  const bad=[
   '{"type":"array","type":"object","properties":{},"required":[],"additionalProperties":false}',
   {type:'object',properties:{},required:[],additionalProperties:true},
   {type:'object',properties:{value:{$ref:'https://example.test/schema'}},required:['value'],additionalProperties:false},
   {type:'object',properties:{value:{type:'integer'}},required:['value'],additionalProperties:false},
   {type:'object',properties:{value:{type:'integer',minimum:0,maximum:9007199254740992}},required:['value'],additionalProperties:false},
   {type:'object',properties:{value:{type:'array',items:{type:'boolean'}}},required:['value'],additionalProperties:false},
   {type:'object',properties:{value:{type:'string'}},required:['value'],additionalProperties:false},
   {type:'object',properties:{value:{type:'string',maxLength:10}},required:[],additionalProperties:false},
  ];
  for(const schema of bad){const job=saved();rebind(job,schema);expect(completedJSONOutput(job)).toBeNull();}
 });
 it('handles bounded integers, numbers, nullable values, constants and scalar enums',()=>{
  const job=saved();rebind(job,{type:'object',properties:{count:{type:'integer',minimum:-9007199254740991,maximum:9007199254740991},score:{type:'number',minimum:0,maximum:1},note:{type:['string','null'],maxLength:8},flag:{type:'boolean',const:true},category:{type:'string',enum:['ready','blocked']}},required:['count','score','note','flag','category'],additionalProperties:false});
  const profile=job.output_profile!,value={count:9007199254740991,score:0.75,note:null,flag:true,category:'ready'};
  expect(validRegisteredOutput(profile,value)).toBe(true);
  for(const patch of [{count:9007199254740992},{count:1.5},{score:Infinity},{score:NaN},{score:1.1},{note:'\ud800'},{flag:false},{category:'other'}])expect(validRegisteredOutput(profile,{...value,...patch})).toBe(false);
 });
 it.each(['queued','processing','validating','partial','cancelled','failed'] as const)('never displays fragments in %s',state=>{
  const job={...saved(),state,output_text:'{"items":['};expect(completedJSONOutput(job)).toBeNull();expect(renderToStaticMarkup(createElement(StructuredOutput,{job}))).toBe('');
 });
 it('bounds raw schema bytes and catches invalid inputs without executing anything',()=>{
  const profile=clone(saved().output_profile!) as FixedJSONOutputProfile;
  profile.schema_json=' '.repeat(32769);profile.schema_sha256=sha256UTF8(profile.schema_json);
  expect(validRegisteredOutput(profile,{})).toBe(false);
  expect(definitions.formats).toHaveLength(2);
 });
 it('accepts the full backend schema depth including nullable leaf metadata',()=>{
  let schema:unknown={type:['string','null'],maxLength:4,enum:['x',null]},value:unknown='x';
  for(let i=0;i<8;i++){schema={type:'object',properties:{child:schema},required:['child'],additionalProperties:false};value={child:value};}
  const job=saved();rebind(job,schema);expect(validRegisteredOutput(job.output_profile!,value)).toBe(true);
  rebind(job,{type:'object',properties:{child:schema},required:['child'],additionalProperties:false});
  expect(validRegisteredOutput(job.output_profile!,{child:value})).toBe(false);
 });
 it('accepts bounded wide enums without confusing JSON token nodes with schema nodes',()=>{
  const properties:Record<string,unknown>={},value:Record<string,unknown>={};
  for(let group=0;group<4;group++){
   const leaves:Record<string,unknown>={},parts:Record<string,string>={};
   for(let i=0;i<40;i++){leaves['field'+i]={type:'string',enum:Array(32).fill('x')};parts['field'+i]='x';}
   properties['group'+group]={type:'object',properties:leaves,required:Object.keys(leaves),additionalProperties:false};value['group'+group]=parts;
  }
  const job=saved();rebind(job,{type:'object',properties,required:Object.keys(properties),additionalProperties:false});
  expect(new TextEncoder().encode(job.output_profile!.schema_json!).length).toBeLessThan(32768);
  expect(validRegisteredOutput(job.output_profile!,value)).toBe(true);
 });
 it('permits finite fractional bounds around integer fields while rejecting fractional values',()=>{
  const job=saved();rebind(job,{type:'object',properties:{count:{type:'integer',minimum:1.5,maximum:3.5}},required:['count'],additionalProperties:false});
  expect(validRegisteredOutput(job.output_profile!,{count:2})).toBe(true);
  expect(validRegisteredOutput(job.output_profile!,{count:2.5})).toBe(false);
 });
});
