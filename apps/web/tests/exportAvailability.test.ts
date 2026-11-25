import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {afterEach,describe,expect,it,vi} from 'vitest';
import type {Quote} from '../../../sdk/typescript';
import quoteFixture from '../../../contracts/fixtures/quote.json';
import ExportAvailability from '../src/ExportAvailability';

const price='2030-01-02T03:09:05.123456+00:00',source='2030-01-04T03:04:05.654321+00:00';
const quote=(patch:Partial<Quote>={}):Quote=>({...quoteFixture,route:'editor-export',capability_id:'export-pdf',mode:'export',
 created_at:'2030-01-02T03:04:05.123456+00:00',expires_at:price,retention_days:30,export_source_expires_at:source,...patch} as Quote);
function render(value=quote()){
 const fetch=vi.fn();vi.stubGlobal('fetch',fetch);
 const html=renderToStaticMarkup(createElement(ExportAvailability,{quote:value}));
 expect(fetch).not.toHaveBeenCalled();return html;
}
afterEach(()=>vi.unstubAllGlobals());

describe('export upstream availability disclosure',()=>{
 it('separates price validity, hosted retention and the exact server source limit',()=>{
  const html=render();
  expect(html).toContain('aria-label="Export availability"');expect(html).toContain('Price available until');
  expect(html).toContain('dateTime="'+price+'"');expect(html).toContain('2030-01-02 03:09:05 UTC');
  expect(html).toContain('Hosted export retention: up to');expect(html).toContain('30 days');expect(html).toContain('after publication');
  expect(html).toContain('Upstream source availability limit:');expect(html).toContain('dateTime="'+source+'"');
  expect(html).toContain('2030-01-04 03:04:05 UTC');expect(html).toContain('cannot extend past its sources');
 });
 it('shows the source upper bound without manufacturing a quote-created output expiry',()=>{
  const html=render();
  expect((html.match(/<time /g)??[])).toHaveLength(2);expect(html).not.toContain('2030-02-01');
  expect(html).not.toContain('Report and exports available no later than');expect(html).not.toContain('guaranteed');
 });
 it('keeps the price deadline separate when the upstream limit occurs first',()=>{
  const earlier='2030-01-02T03:05:05.654321+00:00',html=render(quote({export_source_expires_at:earlier}));
  expect(html).toContain('dateTime="'+price+'"');expect(html).toContain('dateTime="'+earlier+'"');
  expect(html).toContain('Price available until');expect(html).toContain('Upstream source availability limit:');
 });
 it('discloses the quote retention itself when the accepted period is shorter',()=>{
  const html=render(quote({retention_days:1}));
  expect(html).toContain('1 day');expect(html).not.toContain('30 days');expect(html).toContain(source);
 });
 it('keeps a legacy source limit explicitly unspecified without borrowing another timestamp',()=>{
  const html=render(quote({export_source_expires_at:undefined}));
  expect(html).toContain('Source availability limit is not specified for this saved price.');
  expect(html).toContain('Price available until');expect(html).toContain('30 days');expect((html.match(/<time /g)??[])).toHaveLength(1);
  expect(html).not.toContain('fresh price');expect(html).not.toContain('refresh');
 });
 it('keeps missing legacy retention separate from the known source and price dates',()=>{
  const html=render(quote({retention_days:undefined}));
  expect(html).toContain('Hosted export retention is not specified for this saved price.');
  expect(html).toContain(source);expect(html).toContain(price);expect(html).not.toContain('after publication');
 });
 it('retains historical dates without promising renewed access or a replacement quote',()=>{
  const old='2020-01-04T03:04:05.654321+00:00',html=render(quote({export_source_expires_at:old,expires_at:'2020-01-02T03:09:05Z'}));
  expect(html).toContain(old);expect(html).toContain('2020-01-04 03:04:05 UTC');
  expect(html).toContain('Source deletion or expiry can make the export unavailable sooner.');
  expect(html).not.toContain('fresh');expect(html).not.toContain('Create');expect(html).not.toContain('Retry');
 });
 it('does not turn malformed source text into an active timestamp or markup',()=>{
  const attack='<img src=x onerror=alert(1)>',html=render(quote({export_source_expires_at:attack}));
  expect(html).toContain('Source availability limit is not specified');expect(html).not.toContain(attack);
  expect(html).not.toContain('<img');expect(html).not.toContain('onerror');expect((html.match(/<time /g)??[])).toHaveLength(1);
 });
 it('does not substitute a source date for malformed price validity',()=>{
  const html=render(quote({expires_at:'invalid'}));
  expect(html).toContain('Price validity is not specified');expect(html).toContain(source);
  expect(html).not.toContain('Price available until');expect((html.match(/<time /g)??[])).toHaveLength(1);
 });
 it('does not present export source terms on an unrelated ordinary quote',()=>{
  expect(render(quote({route:'fixture-vllm',mode:'text'}))).toBe('');
 });
});
