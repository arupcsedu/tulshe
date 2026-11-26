/** Display checks for optional source-bound interpretation, never semantic proof. */
import type {ResearchReport} from '../../../sdk/typescript';
import {sha256UTF8} from './registeredJSON';

export const INTERPRETATION_DISCLOSURE='Model interpretation — citations refer to the exact source quotations below. Semantic support and independent corroboration have not been independently assessed.';
const record=(value:unknown):value is Record<string,unknown>=>!!value&&typeof value==='object'&&!Array.isArray(value);
const fields=(value:Record<string,unknown>,keys:string[])=>Object.keys(value).sort().join(',')===keys.sort().join(',');
const text=(value:unknown,max:number):value is string=>typeof value==='string'&&!!value.trim()&&Array.from(value).length<=max&&Array.from(value).every(c=>{const x=c.codePointAt(0)!;return x>=32&&x!==127&&(x<0xd800||x>0xdfff);})&&!/https?:\/\/|www\./i.test(value);
const hash=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
// Interpretation values contain strings, arrays and fixed ASCII object keys.
function canonical(value:unknown):unknown{return Array.isArray(value)?value.map(canonical):record(value)?Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])])):value;}
export interface InterpretationParagraph {text:string;claim_ids:string[]}
export interface InterpretationSection {kind:'overview'|'comparison'|'limitations';paragraphs:InterpretationParagraph[]}
export interface Interpretation {sections:InterpretationSection[];open_questions:string[]}

export function checkedInterpretation(report:ResearchReport,validEvidence:boolean):Interpretation|null{
 try{
  const value=(report as ResearchReport&{reasoning?:unknown}).reasoning;
  if(!validEvidence||!record(value)||value.version!=='citation-bound-interpretation-v1'||value.status!=='completed'
   ||value.semantic_verification!=='not_independently_assessed'||value.citation_check!=='existing_verified_claim_ids_only'
   ||report.qualification?.llm_synthesis!==true||report.qualification?.qualified!==false
   ||report.qualification?.human_audited!==false||report.qualification?.independent_corroboration!==false
   ||!hash(value.model_result_sha256)||!hash(value.request_sha256)||!hash(value.schema_sha256)||!hash(value.captured_evidence_sha256))return null;
  const model=value.value;if(!record(model)||!fields(model,['sections','open_questions'])||!Array.isArray(model.sections)||model.sections.length<1||model.sections.length>3||!Array.isArray(model.open_questions)||model.open_questions.length>4||!model.open_questions.every(q=>text(q,300)))return null;
  const allowed=new Set(report.claims.slice(0,8).map(c=>c.id)),seen=new Set<string>();let count=0;
  if(JSON.stringify(value.evidence_claim_ids)!==JSON.stringify([...allowed].sort()))return null;
  for(const section of model.sections){
   if(!record(section)||!fields(section,['kind','paragraphs'])||typeof section.kind!=='string'||!['overview','comparison','limitations'].includes(section.kind)||seen.has(section.kind)||!Array.isArray(section.paragraphs)||section.paragraphs.length<1||section.paragraphs.length>4)return null;
   seen.add(section.kind);
   for(const p of section.paragraphs){
    if(++count>4||!record(p)||!fields(p,['text','claim_ids'])||!text(p.text,500)||!Array.isArray(p.claim_ids)||p.claim_ids.length<1||p.claim_ids.length>8||p.claim_ids.some(id=>typeof id!=='string'||!allowed.has(id))||new Set(p.claim_ids).size!==p.claim_ids.length)return null;
   }
  }
  if(new TextEncoder().encode(JSON.stringify(model)).length>12000||sha256UTF8(JSON.stringify(canonical(model)))!==value.model_result_sha256)return null;
  const checked=model as unknown as Interpretation;
  if(report.summary!==INTERPRETATION_DISCLOSURE+'\n\n'+checked.sections.flatMap(s=>s.paragraphs.map(p=>p.text+' [Evidence: '+p.claim_ids.join(', ')+']')).join('\n\n'))return null;
  return checked;
 }catch{return null;}
}

export function originalFictionalOrigin(report:ResearchReport):boolean{
 const value=(report as ResearchReport&{source_origin?:unknown}).source_origin;
 return record(value)&&value.kind==='original_synthetic_corpus'&&value.id==='tulshe-original-amber-archive-v1'
  &&value.sha256==='0b68aa0840ae6e063e7dcf6b1e3583d03b2b1ffec17e9dadfc2e89358a069420'&&value.license==='CC0-1.0'
  &&value.external_fetches===0&&report.qualification?.synthetic_corpus===true&&report.qualification?.live_search===false;
}
