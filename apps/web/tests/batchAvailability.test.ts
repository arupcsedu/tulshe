import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import type {Capabilities,Capability,Job,Quote} from '../../../sdk/typescript';
import catalogFixture from '../../../contracts/fixtures/capabilities.json';
import quoteFixture from '../../../contracts/fixtures/quote.json';
import jobFixture from '../../../contracts/fixtures/job.json';
import sessionFixture from '../../../contracts/fixtures/session.json';
import {setSession,setWorkspace} from '../src/api';
import BatchCreation from '../src/project/BatchCreation';
import GenerationLimit from '../src/GenerationLimit';
import {GenerationLimit as LegacyGenerationLimit} from '../src/JobProgress';

const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
const projectID='project_batch',workspaceID='workspace_alpha';
const storageKey=`tulshe:batch:${sessionFixture.user.id}:${workspaceID}:${projectID}`;
const capability=():Capability=>({...clone(catalogFixture.capabilities.find(item=>item.id==='text-standard')!),
 name:'Current text model',retention_days:30,limits:{max_input_tokens:8000,max_output_tokens:2000,max_execution_seconds:600},
 cancel_terms:'Current cancellation terms',partial_terms:'Current partial terms',data_handling_terms:'Current data terms'} as Capability);
const catalog=(cap=capability()):Capabilities=>({...clone(catalogFixture),capabilities:[cap]} as unknown as Capabilities);
const quote=(patch:Partial<Quote>={}):Quote=>({...clone(quoteFixture),project_id:projectID,workspace_id:workspaceID,
 id:'quote_batch',model_id:'Accepted text model',retention_days:1,max_credits:45,funding_source:'mixed',
 expires_at:'2030-01-02T03:04:05.123456+00:00',limits:{max_execution_seconds:3000},
 cancel_terms:'Accepted cancellation terms',partial_terms:'Accepted partial terms',data_handling_terms:'Accepted data terms',...patch} as Quote);
const prepared=(value=quote(),phase:'ready'|'submitting'|'uncertain'='ready')=>({quote:value,key:'original-job-key',phase});
const draft=(id:string,attempt?:ReturnType<typeof prepared>)=>({id,prompt:'An original batch prompt',...(attempt?{prepared:attempt}:{})});

function render(units:unknown[],feed=catalog()){
 const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
 vi.stubGlobal('sessionStorage',{getItem:(name:string)=>name===storageKey?JSON.stringify({units,group:'text',difficulty:'standard',model:'text-standard'}):null});
 const html=renderToStaticMarkup(createElement(BatchCreation,{projectID,catalog:feed,writable:true,onJob:()=>{},onError:()=>{},onFinished:async()=>{}}));
 expect(fetch).not.toHaveBeenCalled();return html;
}

beforeEach(()=>{setSession(sessionFixture);setWorkspace(workspaceID);});
afterEach(()=>{vi.unstubAllGlobals();setSession(null);setWorkspace('');});

describe('actual per-item batch terms',()=>{
 it('discloses the selected model, time, retention and terms before an unquoted item is submitted',()=>{
  const html=render([draft('first')]);
  expect(html).toContain('Current text model');expect(html).toContain('20 credits maximum');
  expect(html).toContain('Up to 10 minutes for local generation.');expect(html).toContain('30 days');
  for(const text of ['Current cancellation terms','Current partial terms','Current data terms'])expect(html).toContain(text);
  expect(html).not.toContain('Price available until');expect(html).not.toContain('Review');
 });
 it('shows the accepted quote values instead of stale catalog defaults for that item',()=>{
  const value=quote(),html=render([draft('first',prepared(value))]);
  expect(html).toContain('Accepted text model');expect(html).toContain('45 credits maximum');expect(html).toContain('1 day');
  expect(html).toContain('Up to 50 minutes for local generation.');expect(html).toContain('Funding: Included and purchased credits.');
  expect(html).toContain('dateTime="'+value.expires_at+'"');expect(html).toContain('2030-01-02 03:04:05 UTC');
  for(const text of ['Accepted cancellation terms','Accepted partial terms','Accepted data terms'])expect(html).toContain(text);
  for(const text of ['30 days','Up to 10 minutes','Current cancellation terms','Current partial terms','Current data terms'])expect(html).not.toContain(text);
 });
 it('keeps each saved price independent and excludes admitted items from the cumulative maximum',()=>{
  const accepted={...draft('accepted'),job:{...clone(jobFixture),id:'already-admitted',max_credits:99} as Job};
  const html=render([draft('quoted',prepared(quote())),draft('new'),accepted]);
  expect(html).toContain('65 cumulative credits maximum for remaining non-empty drafts');
  expect(html).toContain('45 credits maximum');expect(html).toContain('20 credits maximum');
  expect(html).toContain('99 credits reserved');expect(html).toContain('already-admitted');
 });
 it('separately scopes different retained availability and generation bounds to each item',()=>{
  const html=render([draft('short',prepared(quote())),draft('long',prepared(quote({id:'quote_second',retention_days:7,limits:{max_execution_seconds:1200}})))]);
  const first=html.split('aria-label="Batch item 1"')[1].split('aria-label="Batch item 2"')[0],second=html.split('aria-label="Batch item 2"')[1];
  expect(first).toContain('1 day');expect(first).toContain('Up to 50 minutes');expect(first).not.toContain('7 days');
  expect(second).toContain('7 days');expect(second).toContain('Up to 20 minutes');expect(second).not.toContain('50 minutes');
 });
 it('keeps uncertain items locked and never promises a new quote while displaying unavailable saved terms',()=>{
  const html=render([draft('pending',prepared(quote({retention_days:undefined,expires_at:'2020-01-02T03:04:05Z'}),'uncertain'))]);
  expect(html).toContain('Retry same batch attempts');expect(html).toContain('<fieldset disabled=""');
  expect(html).toContain('Saved availability terms are unavailable.');expect(html).toContain('2020-01-02 03:04:05 UTC');
  expect(html).not.toContain('fresh price');expect(html).not.toContain('30 days');
 });
 it('shows restored submitting attempts as uncertain recovery, preserving the existing batch action',()=>{
  const html=render([draft('pending',prepared(quote(),'submitting'))]);
  expect(html).toContain('Retry same batch attempts');expect(html).toContain('45 credits maximum · uncertain');expect(html).not.toContain('· submitting');
 });
 it('does not fill missing accepted details from a different current catalog promise',()=>{
  const html=render([draft('legacy',prepared(quote({cancel_terms:undefined,partial_terms:undefined,data_handling_terms:undefined,limits:undefined,expires_at:'unavailable'})))]);
  expect(html).toContain('Saved price expiry is unavailable.');
  for(const text of ['Current cancellation terms','Current partial terms','Current data terms','Up to 10 minutes'])expect(html).not.toContain(text);
 });
 it('escapes saved model, prompt and policy text without creating active markup',()=>{
  const attack='<script>alert("private")</script>',value=quote({model_id:attack,cancel_terms:attack,partial_terms:attack,data_handling_terms:attack});
  const html=render([{...draft('escaped',prepared(value)),prompt:attack}]);
  expect(html).toContain('&lt;script&gt;');expect(html).not.toContain('<script>');expect(html).not.toContain('onerror=');
 });
 it('preserves the existing GenerationLimit import while sharing exactly one component',()=>{
  expect(LegacyGenerationLimit).toBe(GenerationLimit);
 });
});
