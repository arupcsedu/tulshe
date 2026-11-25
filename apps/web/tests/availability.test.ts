import {describe,expect,it} from 'vitest';
import type {Asset,Quote} from '../../../sdk/typescript';
import quoteFixture from '../../../contracts/fixtures/quote.json';
import catalog from '../../../contracts/fixtures/capabilities.json';
import {availabilityInstant,earliestSourceExpiry,quotedDocumentDeadline,retentionDays} from '../src/availability';
import {preparedAvailabilityValid,preparedNeedsRefresh,sameDisplayedTerms} from '../src/composer';
import {DOCUMENT_ROUTE,sameDocumentInputs} from '../src/workspaceDocuments';

const created='2030-01-02T03:04:05.123456+00:00',expires='2030-01-04T03:04:05.123456+00:00';
const now=Date.parse('2030-01-02T03:05:00Z');
const cap=catalog.capabilities.find(row=>row.id==='research-documents-brief')!;
const asset=():Asset=>({id:'asset_original',workspace_id:'workspace_alpha',project_id:'project_fixture',filename:'Original.txt',
 mime_type:'text/plain',size_bytes:120,sha256:'a'.repeat(64),state:'ready',created_at:created,expires_at:expires});
const quote=():Quote=>({...quoteFixture,capability_id:cap.id,model_id:cap.model_id,release_id:cap.release_id,route:DOCUMENT_ROUTE,
 mode:'research_brief',created_at:created,expires_at:'2030-01-02T03:09:05.123456+00:00',retention_days:30,max_credits:cap.price_credits,
 input:{prompt:'What do these notes say?',asset_ids:['asset_original']},parameters:{},limits:cap.limits,
 cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,data_handling_terms:cap.data_handling_terms,research_document_pins:cap.research_document_pins,
 document_sources:[{id:'asset_original',checksum:'a'.repeat(64),size_bytes:120,mime_type:'text/plain',expires_at:expires}],document_source_expires_at:expires} as Quote);

describe('honest availability instants and retention',()=>{
 it.each([1,7,30,180])('accepts bounded retention %i',days=>expect(retentionDays(days)).toBe(days));
 it.each([undefined,null,true,'30',0,-1,1.5,181,NaN,Infinity])('does not invent invalid retention %s',days=>expect(retentionDays(days)).toBeNull());
 it('compares equivalent offsets while retaining sub-millisecond differences',()=>{
  expect(availabilityInstant(created)).toBe(availabilityInstant('2030-01-02T04:04:05.123456+01:00'));
  expect(availabilityInstant(created)!-availabilityInstant('2030-01-02T03:04:05.123455Z')!).toBe(1n);
 });
 it.each(['2030-01-02','2030-01-02T03:04:05','2030-02-30T03:04:05Z','2030-01-02T24:00:00Z','2030-01-02T03:60:00Z','2030-01-02T03:04:60Z','2030-01-02T03:04:05+24:00','2030-01-02T03:04:05.1234567Z','0000-01-02T03:04:05Z'])('rejects malformed or unaware timestamp %s',value=>expect(availabilityInstant(value)).toBeNull());
 it('returns the original earliest asset timestamp, not a new now-plus-days estimate',()=>{
  expect(earliestSourceExpiry([asset(),{...asset(),expires_at:'2030-01-03T03:04:05.123456+00:00'}])).toBe('2030-01-03T03:04:05.123456+00:00');
  expect(earliestSourceExpiry([asset(),{...asset(),expires_at:undefined}])).toBeNull();
 });
});

describe('fresh accepted document authority',()=>{
 it('checks the exact selected source metadata and source-limited deadline',()=>{
  expect(quotedDocumentDeadline(quote())).toBe(expires);
  expect(sameDocumentInputs(quote(),[asset()],now)).toBe(true);
  const equivalent={...asset(),expires_at:'2030-01-04T04:04:05.123456+01:00'};
  expect(sameDocumentInputs(quote(),[equivalent],now)).toBe(true);
 });
 it('uses quote-created effective retention when it is earlier than file expiry',()=>{
  const q={...quote(),retention_days:1,document_source_expires_at:'2030-01-03T03:04:05.123456Z'};
  expect(quotedDocumentDeadline(q)).toBe(q.document_source_expires_at);
  expect(sameDocumentInputs(q,[asset()],now)).toBe(true);
 });
 it.each(['2030-01-04T03:04:05.123457Z','2030-01-05T03:04:05.123456Z','not-a-time',undefined])('rejects false deadline %s',deadline=>{
  expect(sameDocumentInputs({...quote(),document_source_expires_at:deadline},[asset()],now)).toBe(false);
 });
 it('rejects an already expired availability boundary before fresh admission',()=>{
  expect(sameDocumentInputs(quote(),[asset()],Date.parse(expires)+1)).toBe(false);
 });
 it.each(['retention','created','duplicate','extra','mime','size','checksum','id','state','expiry','order'])('rejects changed snapshot authority %s',fault=>{
  const q=quote(),a=asset();
  if(fault==='retention')q.retention_days=undefined;
  if(fault==='created')q.created_at=undefined;
  if(fault==='duplicate'){q.document_sources!.push({...q.document_sources![0]});q.input.asset_ids!.push(a.id);}
  if(fault==='extra')Object.assign(q.document_sources![0],{filename:'Private name.txt'});
  if(fault==='mime')q.document_sources![0].mime_type='application/pdf' as any;
  if(fault==='size')q.document_sources![0].size_bytes=0;
  if(fault==='checksum')q.document_sources![0].checksum='f'.repeat(64);
  if(fault==='id')q.document_sources![0].id='bad\u0000id';
  if(fault==='state')a.state='deleted';
  if(fault==='expiry')a.expires_at='2030-01-04T03:04:05.123455Z';
  if(fault==='order')q.input.asset_ids=[];
  expect(sameDocumentInputs(q,[a],now)).toBe(false);
 });
 it('preserves legacy ordinary routes without document metadata',()=>{
  expect(sameDocumentInputs({...quoteFixture,route:'fixture-vllm'} as Quote,[],now)).toBe(true);
 });
});

describe('retention confirmation and delivery recovery',()=>{
 it('stops changed retention terms but keeps an unchanged valid ready quote for the second Create',()=>{
  const q=quote();expect(sameDisplayedTerms(q,cap)).toBe(true);
  const shorter={...q,retention_days:1,document_source_expires_at:'2030-01-03T03:04:05.123456Z'};
  expect(sameDisplayedTerms(shorter,cap)).toBe(false);
  const ready={quote:shorter,key:'stable-delivery-key',phase:'ready' as const};
  expect(preparedAvailabilityValid(shorter,now)).toBe(true);
  expect(preparedNeedsRefresh(ready,now)).toBe(false);expect(ready.quote.id).toBe(shorter.id);expect(ready.key).toBe('stable-delivery-key');
 });
 it.each(['retention','deadline','expired','price-expired'])('refreshes unusable restored ready metadata %s',fault=>{
  const q=quote();
  if(fault==='retention')q.retention_days=undefined;
  if(fault==='deadline')q.document_source_expires_at='2030-01-04T03:04:05.123455Z';
  if(fault==='expired'){q.document_sources![0].expires_at='2029-12-31T00:00:00Z';q.document_source_expires_at=q.document_sources![0].expires_at;}
  if(fault==='price-expired')q.expires_at='2029-12-31T00:00:00Z';
  const uncertain={quote:q,key:'same-key',phase:'uncertain' as const};
  expect(preparedAvailabilityValid(q,now)).toBe(fault==='price-expired');
  expect(preparedNeedsRefresh({...uncertain,phase:'ready'},now)).toBe(true);
  expect(preparedNeedsRefresh(uncertain,now)).toBe(false);expect(uncertain.key).toBe('same-key');
 });
 it('continues comparing legacy absent retention only when neither side advertised it',()=>{
  const q=quote();expect(sameDisplayedTerms({...q,retention_days:undefined},{...cap,retention_days:undefined})).toBe(true);
  expect(sameDisplayedTerms({...q,retention_days:undefined},cap)).toBe(false);
 });
 it('keeps a both-absent ordinary legacy ready quote without a reconfirmation loop',()=>{
  const q={...quote(),route:'fixture-vllm',retention_days:undefined},legacy={...cap,route:q.route,retention_days:undefined};
  const prepared={quote:q,key:'legacy-same-key',phase:'ready' as const};
  expect(sameDisplayedTerms(q,legacy)).toBe(true);
  expect(preparedAvailabilityValid(q,now,legacy)).toBe(true);
  expect(preparedNeedsRefresh(prepared,now,legacy)).toBe(false);
  expect(preparedNeedsRefresh(prepared,now,{...legacy,retention_days:30})).toBe(true);
  expect(preparedNeedsRefresh({...prepared,phase:'uncertain'},now,{...legacy,retention_days:30})).toBe(false);
 });
 it('never applies ordinary legacy retention compatibility to document quotes',()=>{
  const q={...quote(),retention_days:undefined},legacy={...cap,retention_days:undefined};
  expect(preparedNeedsRefresh({quote:q,key:'document-key',phase:'ready'},now,legacy)).toBe(true);
 });
});
