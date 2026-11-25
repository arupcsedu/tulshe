import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import type {Capabilities,Capability,Quote,ResearchReport,Source} from '../../../sdk/typescript';
import fixture from '../../../contracts/fixtures/workspace-documents.json';
import capsFixture from '../../../contracts/fixtures/capabilities.json';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import {composerModel,promptFileError,sameDisplayedTerms,supportsPromptFiles} from '../src/composer';
import {DOCUMENT_ROUTE,documentAttachmentError,sameDocumentInputs,validWorkspaceSource} from '../src/workspaceDocuments';
import WorkspaceSourceRecord from '../src/WorkspaceSourceRecord';
import {verifiedReportSections} from '../src/ResearchReportView';

const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
const source=()=>clone(fixture.source) as unknown as Source;
const feed=()=>clone(capsFixture) as unknown as Capabilities;
const capability=()=>feed().capabilities.find(cap=>cap.id==='research-documents-brief')!;
const quoted=()=>clone(vectors.snapshots.find(row=>row.id==='workspace-document-quote')!.value) as unknown as Quote;
const ready=(size=100)=>({id:'asset_1',state:'ready',mime_type:'text/plain',size_bytes:size});

describe('workspace text research composer and citations',()=>{
 it('switches Auto to local selected files while preserving ordinary research without attachments',()=>{
  expect(composerModel(feed(),'research','standard','auto').capability?.id).toBe('research-brief');
  expect(composerModel(feed(),'research','standard','auto',true).capability?.id).toBe('research-documents-brief');
  expect(composerModel(feed(),'research','advanced','auto',true).capability?.id).toBe('research-documents-deep');
  expect(composerModel(feed(),'research','advanced','research-brief',true).capability?.id).toBe('research-brief');
  const unavailable=feed();unavailable.capabilities.find(row=>row.id==='research-documents-brief')!.available=false;
  expect(composerModel(unavailable,'research','standard','auto',true).capability).toBeUndefined();
 });
 it('does not admit files to research routes that cannot consume them',()=>{
  expect(supportsPromptFiles(capability())).toBe(true);
  const frozen=feed().capabilities.find(cap=>cap.id==='research-brief')!;
  expect(supportsPromptFiles(frozen)).toBe(false);expect(promptFileError(frozen,[ready()])).toMatch(/text prompts only/);
  expect(promptFileError(capability(),[])).toMatch(/at least one/);
  expect(promptFileError(capability(),[ready()])).toBeNull();
 });
 it('bounds file count, MIME, readiness, individual and aggregate size before creating',()=>{
  const cap=capability();expect(documentAttachmentError(cap,[ready(262144),ready(262144),ready(262144),ready(262144)])).toBeNull();
  for(const assets of [[...Array(9)].map(()=>ready()),[ready(262145)],[ready(0)],[ready(1.5)],[{...ready(),mime_type:'application/pdf'}],[{...ready(),state:'scanning'}],[ready(262144),ready(262144),ready(262144),ready(262144),ready(1)]])expect(documentAttachmentError(cap,assets)).not.toBeNull();
 });
 it('checks current file-route terms and pipeline pins before admission',()=>{
  const quote=quoted(),cap=capability();expect(sameDisplayedTerms(quote,cap)).toBe(true);
  expect(sameDisplayedTerms({...quote,research_document_pins:{...quote.research_document_pins!,pipeline_digest:'f'.repeat(64)}},cap)).toBe(false);
  expect(sameDisplayedTerms({...quote,data_handling_terms:'Transfer to another service'},cap)).toBe(false);
  expect(sameDisplayedTerms({...quote,partial_terms:'Unexpected charge'},cap)).toBe(false);
 });
 it('requires quote snapshots to match the exact selected uploaded hashes and scope',()=>{
  const quote=quoted(),snapshot=quote.document_sources![0];
  const now=Date.parse(quote.created_at!);
  const assets=[{...ready(snapshot.size_bytes),id:snapshot.id,sha256:snapshot.checksum,project_id:quote.project_id,expires_at:snapshot.expires_at}] as any;
  expect(sameDocumentInputs(quote,assets,now)).toBe(true);
  const changed=clone(quote);changed.document_sources![0].checksum='f'.repeat(64);expect(sameDocumentInputs(changed,assets,now)).toBe(false);
  const scope=clone(assets);scope[0].project_id='foreign_project';expect(sameDocumentInputs(quote,scope,now)).toBe(false);
  expect(sameDocumentInputs({...quote,input:{...quote.input,asset_ids:[]}},assets,now)).toBe(false);
 });
 it('verifies UTF-8 byte ranges and identity without normalizing CRLF or Unicode',()=>{
  const value=source();expect(validWorkspaceSource(value)).toBe(true);
  expect(value.passage).toContain('\r\n');expect(value.passage).toContain('বাংলা');
  expect(new TextEncoder().encode(value.passage).length).toBe(value.end_byte);
  const report=clone(vectors.snapshots.find(row=>row.id==='workspace-document-report')!.value) as unknown as ResearchReport;
  expect(verifiedReportSections(report)).not.toBeNull();
 });
 it('rejects swapped asset/range/hash identity, external links and malformed local metadata',()=>{
  for(const patch of [{asset_id:'asset_other'},{full_asset_sha256:'0'.repeat(64)},{start_byte:1},{end_byte:262145},{end_byte:1.5},{filename:'different.txt'},{url:'https://example.test/forged'},{expires_at:'not-a-date'},{conflict:undefined},{passage:'\ud800'},{passage:'\0'}])expect(validWorkspaceSource(Object.assign(source(),patch))).toBe(false);
 });
 it('withholds a local source filename and passage until current job/file authorization completes',()=>{
  const value=source(),markup=renderToStaticMarkup(createElement(WorkspaceSourceRecord,{source:value,jobID:'job_fixture'}));
  expect(markup).toContain('Checking workspace source');expect(markup).not.toContain(value.filename!);expect(markup).not.toContain(value.passage);
  expect(capability().route).toBe(DOCUMENT_ROUTE);
 });
});
