import type {Claim,ResearchReport,ResearchSection,Source} from '../../../sdk/typescript';
import {Icon} from './icons';
import {sha256UTF8} from './registeredJSON';
import {validWorkspaceSource} from './workspaceDocuments';
import {checkedInterpretation,originalFictionalOrigin} from './researchInterpretation';

export const RESEARCH_LAYOUT='verified-evidence-sections-v1';
export const SECTION_TITLES={executive_summary:'Executive findings',background:'Background',findings:'Findings',methods:'Methods',applications:'Applications',timeline:'Timeline',risks:'Risks and tradeoffs',discrepancies:'Possible source discrepancies',limitations:'Limitations and open questions'} as const;
const THEMES=new Set(['background','findings','methods','applications','timeline','risks']);
const same=(left:unknown,right:unknown)=>JSON.stringify(left)===JSON.stringify(right);
const boundedText=(value:unknown,limit:number):value is string=>typeof value==='string'&&Array.from(value).length<=limit&&Array.from(value).every(point=>{const code=point.codePointAt(0)!;return code<0xd800||code>0xdfff;});
const refs=(value:unknown,limit:number):value is string[]=>Array.isArray(value)&&value.length<=limit&&value.every(part=>boundedText(part,160)&&part.length>0)&&new Set(value).size===value.length;

export function capturedReportClaims(report:ResearchReport):Claim[]{
 try{
  if(!Array.isArray(report.sources)||report.sources.length>128||!Array.isArray(report.claims)||report.claims.length>200||new TextEncoder().encode(JSON.stringify(report)).length>1048576)return [];
  const counts=new Map<string,number>(),sourceCounts=new Map<string,number>(),sources=new Map<string,Source>();
  for(const claim of report.claims)counts.set(claim.id,(counts.get(claim.id)??0)+1);
  for(const source of report.sources)sourceCounts.set(source.id,(sourceCounts.get(source.id)??0)+1);
  for(const source of report.sources)if(sourceCounts.get(source.id)===1&&boundedText(source.id,160)&&source.id&&boundedText(source.passage,1048576)&&typeof source.digest==='string'&&/^[a-f0-9]{64}$/.test(source.digest)&&sha256UTF8(source.passage)===source.digest&&(source.source_kind!=='workspace_text'||validWorkspaceSource(source)))sources.set(source.id,source);
  return report.claims.filter(claim=>counts.get(claim.id)===1&&boundedText(claim.id,160)&&claim.id&&claim.supported===true&&boundedText(claim.text,1048576)&&claim.text.length>0&&refs(claim.source_ids,128)&&claim.source_ids.length>0&&claim.source_ids.every(id=>sources.has(id))&&claim.source_ids.some(id=>sources.get(id)!.passage.includes(claim.text)));
 }catch{return [];}
}

/** Validate saved organization against the same immutable evidence it displays. */
export function verifiedReportSections(report:ResearchReport):ResearchSection[]|null{
 try{
  if(report.layout_version!==RESEARCH_LAYOUT||!Array.isArray(report.sections)||report.sections.length<1||report.sections.length>10||new TextEncoder().encode(JSON.stringify(report)).length>1048576)return null;
  if(!Array.isArray(report.claims)||report.claims.length>200||!Array.isArray(report.sources)||report.sources.length>128||!Array.isArray(report.unresolved_questions)||report.unresolved_questions.length>64||!report.unresolved_questions.every(note=>boundedText(note,2000)))return null;
  const sources=new Map<string,Source>();
  for(const source of report.sources){
   if(source.source_kind==='workspace_text'&&!validWorkspaceSource(source))return null;
   if(!boundedText(source.id,160)||!source.id||sources.has(source.id)||!boundedText(source.passage,1048576)||typeof source.digest!=='string'||!/^[a-f0-9]{64}$/.test(source.digest)||sha256UTF8(source.passage)!==source.digest)return null;
   sources.set(source.id,source);
  }
  const claims=new Map<string,Claim>();
  for(const claim of report.claims){
   if(!boundedText(claim.id,160)||!claim.id||claims.has(claim.id)||claim.supported!==true||!boundedText(claim.text,1048576)||!claim.text.length||!refs(claim.source_ids,128)||!claim.source_ids.length||claim.source_ids.some(id=>!sources.has(id))||!claim.source_ids.some(id=>sources.get(id)!.passage.includes(claim.text)))return null;
   claims.set(claim.id,claim);
  }
  const expectedClaims=[...claims.keys()],conflicted=report.claims.filter(claim=>claim.conflict===true).map(claim=>claim.id);
  const relations=Array.isArray(report.evidence_relations)?report.evidence_relations:[];
  const conflictedRelations=relations.filter(row=>row?.kind==='possible_conflict').map(row=>row.id);
  if(!refs(conflictedRelations,128))return null;
  const order=Object.keys(SECTION_TITLES),seen=new Set<string>(),themed=new Set<string>();let previous=-1;
  for(const section of report.sections){
   if(!section||Object.keys(section).sort().join(',')!=='claim_ids,id,kind,notes,relation_ids,title'||!Object.hasOwn(SECTION_TITLES,section.kind)||section.id!=='section_'+section.kind||section.title!==SECTION_TITLES[section.kind]||seen.has(section.kind)||!refs(section.claim_ids,200)||!refs(section.relation_ids,128)||!Array.isArray(section.notes)||section.notes.length>64||!section.notes.every(note=>boundedText(note,2000)))return null;
   const position=order.indexOf(section.kind);if(position<=previous)return null;previous=position;seen.add(section.kind);
   if(section.claim_ids.some(id=>!claims.has(id)))return null;
   if(section.kind==='executive_summary'){
    if(!expectedClaims.length||!same(section.claim_ids,expectedClaims.slice(0,3))||section.relation_ids.length||section.notes.length)return null;
   }else if(THEMES.has(section.kind)){
    if(!section.claim_ids.length||section.relation_ids.length||section.notes.length||!same(section.claim_ids,expectedClaims.filter(id=>section.claim_ids.includes(id))))return null;
    for(const id of section.claim_ids){if(themed.has(id))return null;themed.add(id);}
   }else if(section.kind==='discrepancies'){
    if(!same(section.claim_ids,conflicted)||!same(section.relation_ids,conflictedRelations)||section.notes.length||!conflicted.length&&!conflictedRelations.length)return null;
   }else if(section.kind==='limitations'){
    if(section.claim_ids.length||section.relation_ids.length||!same(section.notes,report.unresolved_questions))return null;
   }
  }
  if(!seen.has('limitations')||seen.has('executive_summary')!==!!expectedClaims.length||seen.has('discrepancies')!==!!(conflicted.length||conflictedRelations.length)||themed.size!==claims.size)return null;
  return report.sections;
 }catch{return null;}
}

export default function ResearchReportView({report,partial,onSource,onExport}:{report:ResearchReport;partial:boolean;onSource:(source:Source)=>void;onExport:()=>void}){
 const sections=verifiedReportSections(report),hasLayout=report.layout_version!==undefined||report.sections!==undefined;
 const savedClaims=Array.isArray(report.claims)?report.claims:[],captured=capturedReportClaims(report);
 const interpretation=checkedInterpretation(report,sections!==null&&captured.length===savedClaims.length);
 const claims=new Map(savedClaims.map((claim,index)=>[claim.id,{claim,index}]));
 const renderClaim=(claim:Claim,index:number,prefix='claim')=><div className="claim" key={claim.id} id={`${prefix}-${claim.id}`}><span className="claim-number">{String(index+1).padStart(2,'0')}</span><div><p>{claim.text}</p>{claim.conflict&&<span className="inline-error">Possible source disagreement</span>}<div className="claim-sources">{(claim.source_ids??[]).map(id=>{const source=report.sources.find(row=>row.id===id);return source?<button key={id} onClick={()=>onSource(source)}><Icon name="research" size={12}/>{source.title}</button>:<span key={id}>Evidence unavailable</span>;})}</div></div></div>;
 return <article className="research-report" aria-label="Research report"><div className="eyebrow">{partial?'PARTIAL REPORT':'SOURCE-BACKED REPORT'}</div><h3>{report.title??'Research findings'}</h3>
  <p className="fine-print">Coverage: {report.coverage}. Findings link to captured source passages; grouping does not establish independent corroboration.</p>
  {originalFictionalOrigin(report)&&<p className="fine-print">Original fictional records · CC0 · no live web search.</p>}
  {interpretation&&<section aria-label="Model interpretation" className="research-section"><h4>Model interpretation</h4>
   <p className="fine-print">This interpretation cites captured quotations. Semantic support and independent corroboration have not been independently assessed.</p>
   {interpretation.sections.map(section=><div key={section.kind}><h5>{{overview:'Overview',comparison:'Comparison',limitations:'Interpretation limitations'}[section.kind]}</h5>
    {section.paragraphs.map((paragraph,index)=><div key={index}><p>{paragraph.text}</p><div className="claim-sources">{paragraph.claim_ids.map(id=>{const row=claims.get(id)!;const source=report.sources.find(s=>s.id===row.claim.source_ids[0])!;return <button key={id} onClick={()=>onSource(source)}>Evidence {row.index+1}</button>;})}</div></div>)}
   </div>)}
  </section>}
  {(report as ResearchReport&{reasoning?:unknown}).reasoning!==undefined&&!interpretation&&(report.qualification?.llm_synthesis===true)&&<p role="alert">The saved interpretation could not be matched to its captured evidence. Source quotations remain below.</p>}
  {hasLayout&&!sections&&<p role="alert">Report sections could not be verified. Showing the saved evidence instead.</p>}
  {!hasLayout&&captured.length!==savedClaims.length&&<p role="alert">Some saved findings could not be matched to the captured evidence.</p>}
  {sections?sections.map(section=><section key={section.id} aria-label={section.title} className="research-section"><h4>{section.title}</h4>
   {section.claim_ids.map(id=>{const row=claims.get(id)!;return renderClaim(row.claim,row.index,section.id);})}
   {section.kind==='discrepancies'&&<p className="fine-print">These flags identify possible source discrepancies. Human interpretation is needed.</p>}
   {section.notes.map((note,index)=><p key={index}>{note}</p>)}
   {section.kind==='limitations'&&!section.notes.length&&<p>No additional open questions were recorded. This does not establish complete coverage.</p>}
  </section>):<>{!hasLayout&&report.summary&&<p>{report.summary}</p>}{captured.map((claim,index)=>renderClaim(claim,index))}
   {!!report.unresolved_questions?.length&&<div className="unresolved"><h4>Still an open question</h4>{report.unresolved_questions.map((note,index)=><p key={index}>{note}</p>)}</div>}</>}
  {report.completion_reason&&<p className="fine-print">Completion: {report.completion_reason.replaceAll('_',' ')}</p>}
  <button className="secondary-button" onClick={onExport}><Icon name="download" size={16}/> Export evidence report</button>
 </article>;
}
