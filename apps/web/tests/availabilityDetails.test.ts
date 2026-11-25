import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import type {Asset,Capability,Quote} from '../../../sdk/typescript';
import AvailabilityDetails from '../src/AvailabilityDetails';

const expiry='2030-01-04T03:04:05.123456+00:00';
const cap={route:'workspace-documents-readonly',retention_days:30} as Capability;
const asset={expires_at:expiry} as Asset;
const quote={route:cap.route,retention_days:1,created_at:'2030-01-02T03:04:05.123456+00:00',
 document_sources:[{expires_at:expiry}],document_source_expires_at:'2030-01-03T03:04:05.123456+00:00'} as Quote;

describe('compact content availability disclosure',()=>{
 it('shows effective catalog retention and the original earliest source boundary before Create',()=>{
  const html=renderToStaticMarkup(createElement(AvailabilityDetails,{capability:cap,assets:[asset]}));
  expect(html).toContain('Content availability');expect(html).toContain('30 days');
  expect(html).toContain('Earliest selected source expiry');expect(html).toContain(expiry);
  expect(html).toContain('2030-01-04 03:04:05 UTC');expect(html).not.toContain('Report and exports available no later');
 });
 it('shows retained quote terms instead of the catalog and preserves exact server dateTime',()=>{
  const html=renderToStaticMarkup(createElement(AvailabilityDetails,{capability:cap,quote,assets:[asset]}));
  expect(html).toContain('1 day');expect(html).not.toContain('30 days');expect(html).toContain('Report and exports available no later than');
  expect(html).toContain(quote.document_source_expires_at!);expect(html).not.toContain('Earliest selected');
 });
 it('renders accepted history deadline even in the past without inventing a job-created retention date',()=>{
  const deadline='2020-01-04T03:04:05.123456+00:00';
  const html=renderToStaticMarkup(createElement(AvailabilityDetails,{acceptedDeadline:deadline}));
  expect(html).toContain(deadline);expect(html).toContain('2020-01-04 03:04:05 UTC');
  expect(html).toContain('Deleting or expiring a source');expect(html).not.toContain('up to');
 });
 it('does not borrow catalog retention or invent a deadline for legacy history',()=>{
  expect(renderToStaticMarkup(createElement(AvailabilityDetails,{}))).toBe('');
  expect(renderToStaticMarkup(createElement(AvailabilityDetails,{acceptedDeadline:'bad'}))).toBe('');
 });
 it('keeps ordinary retention disclosure separate from workspace source policy',()=>{
  const html=renderToStaticMarkup(createElement(AvailabilityDetails,{capability:{...cap,route:'fixture-vllm'}}));
  expect(html).toContain('30 days');expect(html).not.toContain('source');expect(html).not.toContain('<time');
 });
 it('does not present a malformed saved quote as accepted availability',()=>{
  const html=renderToStaticMarkup(createElement(AvailabilityDetails,{capability:cap,quote:{...quote,retention_days:undefined}}));
  expect(html).toContain('Saved availability terms are unavailable');expect(html).not.toContain('30 days');expect(html).not.toContain('<time');
 });
 it('keeps ordinary legacy retention visibly unknown without promising a new quote',()=>{
  const legacyCap={id:'legacy-text',route:'fixture-vllm'} as Capability;
  const legacyQuote={...quote,route:legacyCap.route,capability_id:legacyCap.id,retention_days:undefined};
  const html=renderToStaticMarkup(createElement(AvailabilityDetails,{capability:legacyCap,quote:legacyQuote}));
  expect(html).toContain('Hosted retention is not specified');expect(html).not.toContain('fresh price');expect(html).not.toContain('<time');
 });
});
