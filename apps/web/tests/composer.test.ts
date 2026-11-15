import {describe,it,expect} from 'vitest';
import {composerModel,restoreCreation,sameDisplayedTerms} from '../src/composer';
import type {Capabilities,Quote} from '../src/types';
import feed from '../../../contracts/fixtures/capabilities.json';
import quoteFixture from '../../../contracts/fixtures/quote.json';

const catalog=feed as Capabilities;
describe('task-based creation',()=>{
 it('takes automatic choices from server task and difficulty policy',()=>{
  expect(composerModel(catalog,'text','standard','auto').capability?.id).toBe('text-standard');
  expect(composerModel(catalog,'music','advanced','auto').capability?.id).toBe('song-standard');
  expect(composerModel(catalog,'video','simple','auto').capability?.id).toBe('video-draft');
  expect(composerModel(catalog,'video','advanced','auto').capability?.id).toBe('video-quality');
  expect(composerModel(catalog,'research','advanced','auto').capability?.id).toBe('research-deep');
 });
 it('keeps an explicit compatible model when difficulty changes',()=>{
  expect(composerModel(catalog,'research','advanced','research-brief').capability?.id).toBe('research-brief');
 });
 it('never substitutes a missing or incompatible explicit model',()=>{
  expect(composerModel(catalog,'text','standard','retired-model').capability).toBeUndefined();
  expect(composerModel(catalog,'text','standard','video-draft').capability).toBeUndefined();
 });
 it('does not guess Auto policy if the server has not supplied it',()=>{
  expect(composerModel({...catalog,routing:undefined},'text','standard','auto').capability).toBeUndefined();
 });
 it('stops before admission when visible model or credit terms change',()=>{
  const cap=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms} as Quote;
  expect(sameDisplayedTerms(quote,cap,quote.price_version)).toBe(true);
  for(const change of [{max_credits:999},{model_id:'other-model'},{release_id:'changed'},{route:'other'},{price_version:'other'},{cancel_terms:'different'}])
   expect(sameDisplayedTerms({...quote,...change},cap,quote.price_version)).toBe(false);
 });
 it('recovers an interrupted dispatched request with its original key',()=>{
  const attempt={quote:quoteFixture,key:'same-submission-key',phase:'submitting'};
  expect(restoreCreation(JSON.stringify(attempt),'workspace_alpha')).toMatchObject({key:'same-submission-key',phase:'uncertain',quote:{id:quoteFixture.id}});
 });
 it('ignores foreign or malformed pending submissions',()=>{
  expect(restoreCreation(JSON.stringify({quote:quoteFixture,key:'k',phase:'ready'}),'workspace_beta')).toBeNull();
  expect(restoreCreation('{bad','workspace_alpha')).toBeNull();
 });
});
