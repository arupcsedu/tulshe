import {createHash} from 'node:crypto';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import type {ResearchReport} from '../../../sdk/typescript';
import vectors from '../../../contracts/fixtures/contract-vectors.json';
import ResearchReportView,{verifiedReportSections} from '../src/ResearchReportView';
import {checkedInterpretation,INTERPRETATION_DISCLOSURE,originalFictionalOrigin,sourceDeclaredPublicationDate,SOURCE_SELECTION_DISCLOSURE,SOURCE_SELECTION_VERSION} from '../src/researchInterpretation';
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
const sha=(value:string)=>createHash('sha256').update(value).digest('hex');
function resign(report:Extra){
 const value=report.reasoning.value as any;
 report.reasoning.model_result_sha256=sha(JSON.stringify(canonical(value)));
 report.summary=(report.reasoning.version===SOURCE_SELECTION_VERSION?SOURCE_SELECTION_DISCLOSURE:INTERPRETATION_DISCLOSURE)+'\n\n'+value.sections.flatMap((s:any)=>s.paragraphs.map((p:any)=>p.text+' [Evidence: '+p.claim_ids.join(', ')+']')).join('\n\n');
}
function sourceQuoted(texts=Array.from({length:10},(_,i)=>`Captured source record ${i}: original evidence, with no independently reviewed context.`)):Extra{
 const report=saved(),source=report.sources[0];
 source.passage=texts.join(' ');source.digest=sha(source.passage);
 report.claims=texts.map((text,i)=>({id:'claim_'+String(i).padStart(2,'0'),text,source_ids:[source.id],supported:true,conflict:false}));
 report.unresolved_questions=[];
 report.sections=[
  {id:'section_executive_summary',kind:'executive_summary',title:'Executive findings',claim_ids:report.claims.slice(0,3).map(c=>c.id),relation_ids:[],notes:[]},
  {id:'section_findings',kind:'findings',title:'Findings',claim_ids:report.claims.map(c=>c.id),relation_ids:[],notes:[]},
  {id:'section_limitations',kind:'limitations',title:'Limitations and open questions',claim_ids:[],relation_ids:[],notes:[]},
 ];
 const selected=[report.claims[1],report.claims[9]],bindings=selected.map(c=>({claim_id:c.id,text:c.text,sha256:sha(c.text)}));
 report.reasoning={...report.reasoning,version:SOURCE_SELECTION_VERSION,citation_check:'exact_model_evidence_quote_equality',evidence_claim_ids:bindings.map(b=>b.claim_id),source_quotation_bindings:bindings,value:{sections:bindings.map((b,i)=>({kind:i?'comparison':'overview',paragraphs:[{text:b.text,claim_ids:[b.claim_id]}]})),open_questions:[]}};
 resign(report);return report;
}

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

describe('exact captured source selection v2 display',()=>{
 it('accepts source-diverse selected IDs after the first eight and distinguishes quotations from interpretation',()=>{
  const report=sourceQuoted();expect(verifiedReportSections(report)).not.toBeNull();expect(checkedInterpretation(report,true)).toEqual(report.reasoning.value);
  const markup=html(report);expect(markup).toContain('aria-label="Source-quoted answer"');expect(markup).toContain('Evidence 10');expect(markup).toContain('The model selected these exact captured quotations. Relevance, context and independent corroboration have not been independently assessed.');
  expect(markup).not.toContain('aria-label="Model interpretation"');expect(markup).not.toMatch(/>Review<|<button[^>]*>Review/);
 });
 it('keeps legacy prose readable for a bounded source-diverse subset instead of assuming the first eight',()=>{
  const report=sourceQuoted();report.reasoning.version='citation-bound-interpretation-v1';report.reasoning.citation_check='existing_verified_claim_ids_only';delete report.reasoning.source_quotation_bindings;
  report.reasoning.evidence_claim_ids=[report.claims[9].id];report.reasoning.value={sections:[{kind:'overview',paragraphs:[{text:'Legacy model prose remains visibly unreviewed.',claim_ids:[report.claims[9].id]}]}],open_questions:['What remains unassessed?']};resign(report);
  expect(checkedInterpretation(report,true)).not.toBeNull();expect(html(report)).toContain('aria-label="Model interpretation"');expect(html(report)).toContain('Evidence 10');
 });
 it('shows source title and declared 2018 publication date beside v2 evidence without implying current truth',()=>{
  const report=sourceQuoted(),source=report.sources[0];source.title='Historical measurement article';source.published_at=null;source.retrieved_at='2026-12-04T10:00:00Z';source.publication_metadata={status:'source_declared',precision:'date',date:'2018-02-22'};
  const answer=html(report).split('aria-label="Source-quoted answer"')[1].split('</section>')[0];
  expect(answer).toContain('Evidence 2</button>');expect(answer).toContain('Historical measurement article');expect(answer).toContain('Published (source declared): <time dateTime="2018-02-22">2018-02-22</time>');expect(answer).not.toContain('2026-12-04');expect(answer).not.toContain('latest');
 });
 it.each([undefined,null,'','2018-02-30','2018-13-01','2018-02-22T25:00:00Z','2018-02-22T00:00:00+24:00','2018-02-22\n','2018-02-22 trailing prose','x'.repeat(65)])('shows publication unknown for missing/invalid date %s despite a later retrieval',value=>{
  const report=sourceQuoted(),source=report.sources[0];source.published_at=value;source.retrieved_at='2026-12-04T10:00:00Z';source.publication_metadata={status:'unknown',date:'2026-12-04'};
  const answer=html(report).split('aria-label="Source-quoted answer"')[1].split('</section>')[0];expect(answer).toContain('Publication date unknown');expect(answer).not.toContain('Published (source declared)');expect(answer).not.toContain('2026-12-04');
 });
 it('uses the source containing the captured claim rather than an earlier unrelated source ID',()=>{
  const report=sourceQuoted(),first=report.sources[0],claim=report.claims[1];first.title='Other source';first.passage=report.claims.filter(c=>c.id!==claim.id).map(c=>c.text).join(' ');first.digest=sha(first.passage);
  report.sources.push({...first,id:'source_historical',title:'Historical quoted source',passage:claim.text,digest:sha(claim.text),published_at:'2018-02-22T00:00:00Z'});claim.source_ids.push('source_historical');
  const answer=html(report).split('aria-label="Source-quoted answer"')[1].split('<h5>Comparison</h5>')[0];expect(answer).toContain('Historical quoted source');expect(answer).toContain('2018-02-22');expect(answer).not.toContain('Other source');
 });
 it('accepts strictly valid source timestamps and leap days but never resolves ambiguous declarations',()=>{
  const source=sourceQuoted().sources[0];source.published_at='2018-02-22T18:30:00.123456+00:00';delete source.publication_metadata;expect(sourceDeclaredPublicationDate(source)).toBe('2018-02-22');
  source.published_at='2024-02-29';expect(sourceDeclaredPublicationDate(source)).toBe('2024-02-29');source.published_at='2023-02-29';expect(sourceDeclaredPublicationDate(source)).toBeNull();
  source.published_at='2018-02-22T00:00:00Z';source.publication_metadata={status:'ambiguous',date:'2018-02-22'};expect(sourceDeclaredPublicationDate(source)).toBeNull();
 });
 it('preserves v1 citation markup without adding publication context',()=>{
  const report=saved();report.sources[0].title='Historical measurement article';report.sources[0].published_at='2018-02-22T00:00:00Z';
  const answer=html(report).split('aria-label="Model interpretation"')[1].split('</section>')[0];expect(answer).toContain('<button>Evidence 1</button>');expect(answer).not.toContain('Historical measurement article');expect(answer).not.toContain('2018-02-22');expect(answer).not.toContain('Publication date');
 });
 it('accepts an exact bounded substring window and escapes literal source markup',()=>{
  const report=sourceQuoted();const binding=(report.reasoning.source_quotation_bindings as any[])[0];const quote='<script>literal captured quotation</script> বাংলা 🎵';
  report.claims[1].text='Captured prefix '+quote+' trailing context.';report.sources[0].passage=report.claims.map(c=>c.text).join(' ');report.sources[0].digest=sha(report.sources[0].passage);binding.text=quote;binding.sha256=sha(quote);(report.reasoning.value as any).sections[0].paragraphs[0].text=quote;resign(report);
  expect(checkedInterpretation(report,true)).not.toBeNull();expect(html(report)).toContain('&lt;script&gt;literal captured quotation&lt;/script&gt;');expect(html(report)).not.toContain('<script>');
 });
 it('uses Unicode codepoints for the 640-character quote window',()=>{
  const texts=Array.from({length:10},(_,i)=>i===1?'🎵'.repeat(640):`Captured record ${i}.`),report=sourceQuoted(texts);
  expect(checkedInterpretation(report,true)).not.toBeNull();texts[1]+='🎵';expect(checkedInterpretation(sourceQuoted(texts),true)).toBeNull();
 });
 it('rejects identical quotations from distinct valid claim IDs while retaining legacy behavior',()=>{
  const texts=Array.from({length:10},(_,i)=>i===1||i===9?'The same exact captured quotation.':`Captured record ${i}.`),report=sourceQuoted(texts);
  expect((report.reasoning.evidence_claim_ids as string[])[0]).not.toBe((report.reasoning.evidence_claim_ids as string[])[1]);
  expect(verifiedReportSections(report)).not.toBeNull();expect(checkedInterpretation(report,true)).toBeNull();expect(html(report)).not.toContain('aria-label="Source-quoted answer"');
  report.reasoning.version='citation-bound-interpretation-v1';report.reasoning.citation_check='existing_verified_claim_ids_only';delete report.reasoning.source_quotation_bindings;resign(report);
  expect(checkedInterpretation(report,true)).not.toBeNull();expect(html(report)).toContain('aria-label="Model interpretation"');
 });
 it.each([
  ['missing bindings',(r:Extra)=>{delete r.reasoning.source_quotation_bindings;}],
  ['non-array bindings',(r:Extra)=>{r.reasoning.source_quotation_bindings={};}],
  ['missing binding',(r:Extra)=>{(r.reasoning.source_quotation_bindings as any[]).pop();}],
  ['extra binding field',(r:Extra)=>{(r.reasoning.source_quotation_bindings as any[])[0].hidden='prose';}],
  ['wrong binding hash',(r:Extra)=>{(r.reasoning.source_quotation_bindings as any[])[0].sha256='0'.repeat(64);}],
  ['binding outside its claim',(r:Extra)=>{const b=(r.reasoning.source_quotation_bindings as any[])[0];b.text='Uncaptured replacement';b.sha256=sha(b.text);(r.reasoning.value as any).sections[0].paragraphs[0].text=b.text;}],
  ['cross-quote paragraph',(r:Extra)=>{(r.reasoning.value as any).sections[0].paragraphs[0].text=(r.reasoning.source_quotation_bindings as any[])[1].text;}],
  ['added prose',(r:Extra)=>{(r.reasoning.value as any).sections[0].paragraphs[0].text+=' Additional model inference.';}],
  ['uncited paragraph',(r:Extra)=>{(r.reasoning.value as any).sections[0].paragraphs[0].claim_ids=[];}],
  ['multiple citations',(r:Extra)=>{(r.reasoning.value as any).sections[0].paragraphs[0].claim_ids.push(r.claims[9].id);}],
  ['repeated ID across sections',(r:Extra)=>{(r.reasoning.value as any).sections[1].paragraphs[0]=clone((r.reasoning.value as any).sections[0].paragraphs[0]);}],
  ['unsorted bindings',(r:Extra)=>{(r.reasoning.source_quotation_bindings as any[]).reverse();}],
  ['unsorted evidence IDs',(r:Extra)=>{(r.reasoning.evidence_claim_ids as string[]).reverse();}],
  ['duplicate evidence IDs',(r:Extra)=>{r.reasoning.evidence_claim_ids=[r.claims[1].id,r.claims[1].id];}],
  ['uncaptured evidence ID',(r:Extra)=>{r.reasoning.evidence_claim_ids=['claim_missing'];}],
  ['open questions',(r:Extra)=>{(r.reasoning.value as any).open_questions=['A new model question?'];}],
  ['legacy citation policy',(r:Extra)=>{r.reasoning.citation_check='existing_verified_claim_ids_only';}],
  ['semantic verification claim',(r:Extra)=>{r.reasoning.semantic_verification='verified';}],
  ['non-string version',(r:Extra)=>{r.reasoning.version=[SOURCE_SELECTION_VERSION];}],
 ] as const)('rejects %s even with a recomputed model hash and summary',(_name,mutate)=>{
  const report=sourceQuoted();mutate(report);resign(report);expect(checkedInterpretation(report,true)).toBeNull();expect(html(report)).not.toContain('aria-label="Source-quoted answer"');
 });
 it('rejects invalid captured source proof even when a caller supplies true',()=>{
  const report=sourceQuoted();report.sources[0].digest='0'.repeat(64);expect(checkedInterpretation(report,true)).toBeNull();
 });
 it('requires the v2 summary disclosure and at most four unique selected paragraphs',()=>{
  const report=sourceQuoted();report.summary=report.summary.replace(SOURCE_SELECTION_DISCLOSURE,INTERPRETATION_DISCLOSURE);expect(checkedInterpretation(report,true)).toBeNull();
  const many=sourceQuoted(),selected=many.claims.slice(0,5);many.reasoning.evidence_claim_ids=selected.map(c=>c.id);many.reasoning.source_quotation_bindings=selected.map(c=>({claim_id:c.id,text:c.text,sha256:sha(c.text)}));many.reasoning.value={sections:[{kind:'overview',paragraphs:selected.slice(0,3).map(c=>({text:c.text,claim_ids:[c.id]}))},{kind:'comparison',paragraphs:selected.slice(3).map(c=>({text:c.text,claim_ids:[c.id]}))}],open_questions:[]};resign(many);expect(checkedInterpretation(many,true)).toBeNull();
 });
 it.each(['https://unapproved.test/path','www.unapproved.test','line\nbreak','C0\u0001','DEL\u007f','\ud800'])('rejects unsafe source-window scalars %s',quote=>{
  const texts=Array.from({length:10},(_,i)=>i===1?quote:`Captured record ${i}.`);expect(checkedInterpretation(sourceQuoted(texts),true)).toBeNull();
 });
});
