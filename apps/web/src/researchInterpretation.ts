/** Display checks for optional source-bound interpretation, never semantic proof. */
import type {Claim,ResearchReport,Source} from '../../../sdk/typescript';
import {sha256UTF8} from './registeredJSON';
import {validWorkspaceSource} from './workspaceDocuments';

export const INTERPRETATION_DISCLOSURE='Model interpretation — citations refer to the exact source quotations below. Semantic support and independent corroboration have not been independently assessed.';
export const SOURCE_SELECTION_VERSION='citation-bound-source-selection-v2';
export const SOURCE_SELECTION_DISCLOSURE='Model-selected source quotations — wording is copied exactly from the captured evidence below. Relevance, context and independent corroboration have not been independently assessed.';
const record=(value:unknown):value is Record<string,unknown>=>!!value&&typeof value==='object'&&!Array.isArray(value);
const fields=(value:Record<string,unknown>,keys:string[])=>Object.keys(value).sort().join(',')===keys.sort().join(',');
const text=(value:unknown,max:number):value is string=>typeof value==='string'&&!!value.trim()&&Array.from(value).length<=max&&Array.from(value).every(c=>{const x=c.codePointAt(0)!;return x>=32&&x!==127&&(x<0xd800||x>0xdfff);})&&!/https?:\/\/|www\./i.test(value);
const hash=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
// Interpretation values contain strings, arrays and fixed ASCII object keys.
function canonical(value:unknown):unknown{return Array.isArray(value)?value.map(canonical):record(value)?Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])])):value;}
export interface InterpretationParagraph {text:string;claim_ids:string[]}
export interface InterpretationSection {kind:'overview'|'comparison'|'limitations';paragraphs:InterpretationParagraph[]}
export interface Interpretation {sections:InterpretationSection[];open_questions:string[]}

function isoPublicationDate(value:unknown):string|null{
 if(typeof value!=='string'||value.length>64)return null;
 const match=/^([0-9]{4})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]{1,6})?(Z|[+-][0-9]{2}:[0-9]{2}))?$/.exec(value);
 if(!match||match[0]!==value)return null;
 const year=Number(match[1]),month=Number(match[2]),day=Number(match[3]),leap=year%4===0&&(year%100!==0||year%400===0);
 if(year<1||month<1||month>12||day<1||day>[31,leap?29:28,31,30,31,30,31,31,30,31,30,31][month-1])return null;
 if(match[4]!==undefined&&(Number(match[4])>23||Number(match[5])>59||Number(match[6])>59))return null;
 const zone=match[7];if(zone&&zone!=='Z'&&(Number(zone.slice(1,3))>23||Number(zone.slice(4,6))>59))return null;
 return value.slice(0,10);
}

/** Source-declared calendar context only; retrieval is never publication proof. */
export function sourceDeclaredPublicationDate(source:Source):string|null{
 const declared=source.publication_metadata;
 if(record(declared)&&declared.status==='ambiguous')return null;
 if(record(declared)&&declared.status==='source_declared'){
  const date=isoPublicationDate(declared.date);if(date)return date;
  const stamp=isoPublicationDate(declared.published_at);if(stamp)return stamp;
 }
 return isoPublicationDate(source.published_at);
}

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

export function checkedInterpretation(report:ResearchReport,validEvidence:boolean):Interpretation|null{
 try{
  const value=(report as ResearchReport&{reasoning?:unknown}).reasoning;
  if(!validEvidence||!record(value)||typeof value.version!=='string'||!['citation-bound-interpretation-v1',SOURCE_SELECTION_VERSION].includes(value.version)||value.status!=='completed'
   ||value.semantic_verification!=='not_independently_assessed'
   ||report.qualification?.llm_synthesis!==true||report.qualification?.qualified!==false
   ||report.qualification?.human_audited!==false||report.qualification?.independent_corroboration!==false
   ||!hash(value.model_result_sha256)||!hash(value.request_sha256)||!hash(value.schema_sha256)||!hash(value.captured_evidence_sha256))return null;
  const quoted=value.version===SOURCE_SELECTION_VERSION;
  if(value.citation_check!==(quoted?'exact_model_evidence_quote_equality':'existing_verified_claim_ids_only'))return null;
  const model=value.value;if(!record(model)||!fields(model,['sections','open_questions'])||!Array.isArray(model.sections)||model.sections.length<1||model.sections.length>3||!Array.isArray(model.open_questions)||model.open_questions.length>4||!model.open_questions.every(q=>text(q,300)))return null;
  if(quoted&&model.open_questions.length!==0)return null;
  const captured=capturedReportClaims(report);if(captured.length!==report.claims.length)return null;
  const claims=new Map(captured.map(c=>[c.id,c])),ids=value.evidence_claim_ids;
  if(!Array.isArray(ids)||ids.length<1||ids.length>8||ids.some(id=>typeof id!=='string'||!claims.has(id))||new Set(ids).size!==ids.length||JSON.stringify(ids)!==JSON.stringify([...ids].sort()))return null;
  const allowed=new Set<string>(ids),bindings=new Map<string,string>(),seen=new Set<string>(),paragraphIDs=new Set<string>(),paragraphTexts=new Set<string>();let count=0;
  if(quoted){
   const rows=value.source_quotation_bindings;
   if(!Array.isArray(rows)||rows.length!==ids.length||rows.some((row,index)=>!record(row)||!fields(row,['claim_id','text','sha256'])||row.claim_id!==ids[index]||!text(row.text,640)||!hash(row.sha256)||sha256UTF8(row.text)!==row.sha256||!claims.get(ids[index])!.text.includes(row.text)))return null;
   for(const row of rows)bindings.set(row.claim_id,row.text);
  }
  for(const section of model.sections){
   if(!record(section)||!fields(section,['kind','paragraphs'])||typeof section.kind!=='string'||!['overview','comparison','limitations'].includes(section.kind)||seen.has(section.kind)||!Array.isArray(section.paragraphs)||section.paragraphs.length<1||section.paragraphs.length>4)return null;
   seen.add(section.kind);
   for(const p of section.paragraphs){
    if(++count>4||!record(p)||!fields(p,['text','claim_ids'])||!text(p.text,quoted?640:500)||!Array.isArray(p.claim_ids)||p.claim_ids.length<1||p.claim_ids.length>(quoted?1:8)||p.claim_ids.some(id=>typeof id!=='string'||!allowed.has(id))||new Set(p.claim_ids).size!==p.claim_ids.length)return null;
    if(quoted){const id=p.claim_ids[0];if(paragraphIDs.has(id)||paragraphTexts.has(p.text)||p.text!==bindings.get(id))return null;paragraphIDs.add(id);paragraphTexts.add(p.text);}
   }
  }
  if(new TextEncoder().encode(JSON.stringify(model)).length>12000||sha256UTF8(JSON.stringify(canonical(model)))!==value.model_result_sha256)return null;
  const checked=model as unknown as Interpretation;
  if(report.summary!==(quoted?SOURCE_SELECTION_DISCLOSURE:INTERPRETATION_DISCLOSURE)+'\n\n'+checked.sections.flatMap(s=>s.paragraphs.map(p=>p.text+' [Evidence: '+p.claim_ids.join(', ')+']')).join('\n\n'))return null;
  return checked;
 }catch{return null;}
}

export function originalFictionalOrigin(report:ResearchReport):boolean{
 const value=(report as ResearchReport&{source_origin?:unknown}).source_origin;
 return record(value)&&value.kind==='original_synthetic_corpus'&&value.id==='tulshe-original-amber-archive-v1'
  &&value.sha256==='0b68aa0840ae6e063e7dcf6b1e3583d03b2b1ffec17e9dadfc2e89358a069420'&&value.license==='CC0-1.0'
  &&value.external_fetches===0&&report.qualification?.synthetic_corpus===true&&report.qualification?.live_search===false;
}
