import {createHash} from 'node:crypto';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import type {ResearchReport} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import ResearchReportView,{verifiedReportSections} from '../src/ResearchReportView';
import {checkedInterpretation,INTERPRETATION_DISCLOSURE,originalFictionalOrigin} from '../src/researchInterpretation';
type Extra=ResearchReport&{reasoning:Record<string,unknown>;source_origin?:Record<string,unknown>};
const canonical=(v:unknown):unknown=>Array.isArray(v)?v.map(canonical):v!==null&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical((v as Record<string,unknown>)[k])])):v;
const clone=<T>(v:T):T=>JSON.parse(JSON.stringify(v));
function saved():Extra{
 const report=clone(vectors.snapshots.find(r=>r.id==='structured-research-report')!.value)as unknown as Extra;
 const value={sections:[{kind:'overview',paragraphs:[{text:'A model interpretation of the captured synthetic record. <script>not executable</script> বাংলা 🎵',claim_ids:[report.claims[0].id]}]}],open_questions:['What remains unassessed?']};
 report.qualification={llm_synthesis:true,qualified:false,human_audited:false,independent_corroboration:false};
 report.reasoning={version:'citation-bound-interpretation-v1',status:'completed',semantic_verification:'not_independently_assessed',citation_check:'existing_verified_claim_ids_only',value,evidence_claim_ids:report.claims.slice(0,8).map(c=>c.id).sort(),model_result_sha256:createHash('sha256').update(JSON.stringify(canonical(value))).digest('hex'),request_sha256:'1'.repeat(64),schema_sha256:'2'.repeat(64),captured_evidence_sha256:'3'.repeat(64)};
 report.summary=INTERPRETATION_DISCLOSURE+'\n\n'+value.sections.flatMap(s=>s.paragraphs.map(p=>p.text+' [Evidence: '+p.claim_ids.join(', ')+']')).join('\n\n');return report;
}
const html=(report:ResearchReport)=>renderToStaticMarkup(createElement(ResearchReportView,{report,partial:true,onSource:()=>{},onExport:()=>{}}));

describe('optional bounded research interpretation display',()=>{
 it('shows the actual model prose for sectioned reports while keeping captured quotations',()=>{
  const report=saved();expect(verifiedReportSections(report)).not.toBeNull();expect(checkedInterpretation(report,true)).not.toBeNull();
  const markup=html(report);expect(markup).toContain('aria-label="Model interpretation"');expect(markup).toContain('A model interpretation of the captured synthetic record.');expect(markup).toContain('Evidence 1');expect(markup).toContain(report.claims[0].text);expect(markup).toContain('Semantic support and independent corroboration have not been independently assessed');
  expect(markup).toContain('&lt;script&gt;');expect(markup).not.toContain('<script>');expect(markup).toContain('বাংলা 🎵');
 });
 it('keeps legacy report markup unchanged without optional interpretation or origin',()=>{
  const report=clone(vectors.snapshots.find(r=>r.id==='structured-research-report')!.value)as unknown as ResearchReport;
  expect(html(report)).not.toContain('Model interpretation');expect(html(report)).not.toContain('Original fictional records');expect(html(report)).not.toContain('role="alert"');
 });
 it('refuses altered model hashes, source evidence and fabricated references',()=>{
  for(const mutate of [
   (r:Extra)=>{r.reasoning.model_result_sha256='0'.repeat(64);},
   (r:Extra)=>{r.summary='Unbound summary';},
   (r:Extra)=>{r.sources[0].digest='0'.repeat(64);},
   (r:Extra)=>{r.claims[0].text='A quotation not in the captured source';},
   (r:Extra)=>{((r.reasoning.value as any).sections[0].paragraphs[0]).claim_ids=['unknown'];},
   (r:Extra)=>{r.reasoning.evidence_claim_ids=['unknown'];},
   (r:Extra)=>{r.reasoning.status='rejected';},
   (r:Extra)=>{r.qualification!.human_audited=true;},
  ]){const report=saved();mutate(report);expect(html(report)).not.toContain('aria-label="Model interpretation"');expect(html(report)).toContain('The saved interpretation could not be matched');}
 });
 it('enforces closed bounded prose schema rather than treating arbitrary model text as authority',()=>{
  for(const mutate of [
   (v:any)=>{v.hidden_tool='fetch';},(v:any)=>{v.sections[0].kind='Verified truth';},
   (v:any)=>{v.sections.push(clone(v.sections[0]));},(v:any)=>{v.sections[0].paragraphs[0].text='See https://unapproved.test/path';},
   (v:any)=>{v.sections[0].paragraphs[0].text='x'.repeat(501);},(v:any)=>{v.sections[0].paragraphs[0].text='\ud800';},
   (v:any)=>{v.sections[0].paragraphs[0].claim_ids.push(v.sections[0].paragraphs[0].claim_ids[0]);},
  ]){const report=saved();mutate(report.reasoning.value);report.reasoning.model_result_sha256=createHash('sha256').update(JSON.stringify(canonical(report.reasoning.value))).digest('hex');expect(checkedInterpretation(report,true)).toBeNull();}
 });
 it('shows original fictional origin only for the exact declared original source contract',()=>{
  const report=saved();report.qualification={...report.qualification,synthetic_corpus:true,live_search:false};
  report.source_origin={kind:'original_synthetic_corpus',id:'tulshe-original-amber-archive-v1',sha256:'0b68aa0840ae6e063e7dcf6b1e3583d03b2b1ffec17e9dadfc2e89358a069420',license:'CC0-1.0',external_fetches:0};
  expect(originalFictionalOrigin(report)).toBe(true);expect(html(report)).toContain('Original fictional records · CC0 · no live web search.');
  report.source_origin.sha256='0'.repeat(64);expect(originalFictionalOrigin(report)).toBe(false);
  report.source_origin.sha256='0b68aa0840ae6e063e7dcf6b1e3583d03b2b1ffec17e9dadfc2e89358a069420';report.qualification.live_search=true;expect(originalFictionalOrigin(report)).toBe(false);
 });
});
