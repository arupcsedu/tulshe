import {createHash} from 'node:crypto';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import type {ResearchReport,ResearchSection} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import ResearchReportView,{RESEARCH_LAYOUT,SECTION_TITLES,verifiedReportSections} from '../src/ResearchReportView';

const clone=<T>(value:T):T=>JSON.parse(JSON.stringify(value));
const saved=()=>clone(vectors.snapshots.find(row=>row.id==='structured-research-report')!.value) as unknown as ResearchReport;
const section=(kind:ResearchSection['kind'],claim_ids:string[]=[],notes:string[]=[]):ResearchSection=>({id:'section_'+kind,kind,title:SECTION_TITLES[kind],claim_ids,relation_ids:[],notes});
const html=(report:ResearchReport)=>renderToStaticMarkup(createElement(ResearchReportView,{report,partial:true,onSource:()=>{},onExport:()=>{}}));

describe('verified evidence report organization',()=>{
 it('renders executive findings, thematic evidence and limitations from saved references',()=>{
  const report=saved();expect(report.layout_version).toBe(RESEARCH_LAYOUT);expect(verifiedReportSections(report)).toEqual(report.sections);
  const markup=html(report);expect(markup).toContain('Executive findings');expect(markup).toContain('Limitations and open questions');
  expect(markup).toContain('Synthetic observatory record');expect(markup).toContain('Who funded the observatory?');expect(markup).not.toContain('role="alert"');
  const ids=[...markup.matchAll(/id="([^"]+)"/g)].map(match=>match[1]);expect(new Set(ids).size).toBe(ids.length);
 });
 it('retains all six neutral themes, stable claim order and source attribution',()=>{
  const report=saved(),themes=['background','findings','methods','applications','timeline','risks'] as const;
  const source=report.sources[0];report.claims=[];report.sources=[];
  for(const [i,kind] of themes.entries()){
   const text='Captured evidence '+i+' বাংলা · Café · 🎵 <script>safe</script>.';
   report.sources.push({...source,id:'source_'+i,passage:text,digest:createHash('sha256').update(text).digest('hex')});
   report.claims.push({id:'claim_'+i,text,source_ids:['source_'+i],supported:true,conflict:false});
  }
  report.sections=[section('executive_summary',report.claims.slice(0,3).map(claim=>claim.id)),...themes.map((kind,i)=>section(kind,['claim_'+i])),section('limitations',[],report.unresolved_questions)];
  expect(verifiedReportSections(report)).not.toBeNull();const markup=html(report);
  for(const kind of themes)expect(markup).toContain(SECTION_TITLES[kind]);
  expect(markup).toContain('বাংলা');expect(markup).not.toContain('<script>');expect(markup).toContain('&lt;script&gt;');
 });
 it('rejects unknown, duplicate, reordered or missing claim references and arbitrary headings',()=>{
  for(const mutate of [
   (report:ResearchReport)=>{report.sections![1].claim_ids=['fabricated'];},
   (report:ResearchReport)=>{report.sections![1].claim_ids.push(report.claims[0].id);},
   (report:ResearchReport)=>{report.sections![1].claim_ids=[];},
   (report:ResearchReport)=>{report.sections![1].title='Unverified factual heading <script>';},
   (report:ResearchReport)=>{report.sections![1].id='section_other';},
   (report:ResearchReport)=>{report.sections!.reverse();},
   (report:ResearchReport)=>{report.sections!.splice(0,1);},
   (report:ResearchReport)=>{report.sections!.pop();},
   (report:ResearchReport)=>{report.sections![1].notes=['Unsupported narrative'];},
   (report:ResearchReport)=>{report.sections![2].notes=['Changed limitation'];},
   (report:ResearchReport)=>{Object.assign(report.sections![1],{extra:'authority'});},
  ]){const report=saved();mutate(report);expect(verifiedReportSections(report)).toBeNull();expect(html(report)).toContain('Report sections could not be verified');}
 });
 it('checks exact source digest and quote support before presenting sections',()=>{
  for(const mutate of [
   (report:ResearchReport)=>{report.sources[0].digest='0'.repeat(64);},
   (report:ResearchReport)=>{report.claims[0].text='A fact not captured in the evidence';},
   (report:ResearchReport)=>{report.claims[0].source_ids=['unknown_source'];},
   (report:ResearchReport)=>{report.claims[0].supported=false;},
   (report:ResearchReport)=>{report.claims.push(clone(report.claims[0]));},
   (report:ResearchReport)=>{report.sources.push(clone(report.sources[0]));},
  ]){const report=saved();mutate(report);expect(verifiedReportSections(report)).toBeNull();}
 });
 it('shows only captured canonical evidence when malformed organization includes a fabricated claim',()=>{
  const report=saved();report.sections![1].title='Injected heading';report.sections![1].notes=['Injected narrative'];
  report.claims.push({id:'injected',text:'Injected unsupported factual claim.',source_ids:[report.sources[0].id],supported:true});
  const markup=html(report);expect(markup).toContain('Report sections could not be verified');
  expect(markup).toContain(report.claims[0].text);expect(markup).not.toContain('Injected');
 });
 it('links discrepancy claims and relation references without asserting semantic disagreement',()=>{
  const report=saved();report.claims[0].conflict=true;
  report.evidence_relations=[{id:'relation_1',kind:'possible_conflict'}];
  const discrepancies=section('discrepancies',[report.claims[0].id]);discrepancies.relation_ids=['relation_1'];
  report.sections!.splice(2,0,discrepancies);expect(verifiedReportSections(report)).not.toBeNull();
  expect(html(report)).toContain('Human interpretation is needed');
  report.sections![2].relation_ids=['unrelated'];expect(verifiedReportSections(report)).toBeNull();
 });
 it('supports no-findings reports without implying complete coverage',()=>{
  const report=saved();report.claims=[];report.sources=[];report.coverage='none';report.sections=[section('limitations',[],report.unresolved_questions)];
  expect(verifiedReportSections(report)).not.toBeNull();expect(html(report)).not.toContain('Executive findings');
  report.unresolved_questions=[];report.sections[0].notes=[];expect(html(report)).toContain('does not establish complete coverage');
 });
 it('keeps legacy reports readable while refusing partially missing layout fields',()=>{
  const report=saved();delete report.layout_version;delete report.sections;
  expect(verifiedReportSections(report)).toBeNull();expect(html(report)).not.toContain('role="alert"');expect(html(report)).toContain('Who funded the observatory?');
  report.layout_version=RESEARCH_LAYOUT;expect(html(report)).toContain('Report sections could not be verified');
 });
 it('uses Unicode codepoint bounds for limitations and rejects invalid Unicode',()=>{
  const report=saved();report.unresolved_questions=['🎵'.repeat(2000)];report.sections![2].notes=clone(report.unresolved_questions);
  expect(verifiedReportSections(report)).not.toBeNull();report.unresolved_questions[0]+='🎵';report.sections![2].notes=clone(report.unresolved_questions);
  expect(verifiedReportSections(report)).toBeNull();report.unresolved_questions=['\ud800'];report.sections![2].notes=['\ud800'];expect(verifiedReportSections(report)).toBeNull();
 });
});
