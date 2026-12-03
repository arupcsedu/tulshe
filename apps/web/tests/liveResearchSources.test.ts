import {createHash} from 'node:crypto';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it} from 'vitest';
import type {ResearchReport,Source} from '../../../sdk/typescript';
import {capturedReportRelations} from '../src/ResearchReportView';
import SourceMetadata from '../src/SourceMetadata';

const hash=(value:string)=>createHash('sha256').update(value).digest('hex');
const stable=(value:any):any=>Array.isArray(value)?value.map(stable):value&&typeof value==='object'?Object.fromEntries(Object.keys(value).sort().map(key=>[key,stable(value[key])])):value;
const identify=(row:any)=>({...row,id:'relation_'+hash(JSON.stringify(stable(row))).slice(0,20)});
function report():ResearchReport{
 const a='Space telescope measurements find a Hubble Constant of around 70-76 kilometers per second per megaparsec.';
 const b='But CMB measurements provide a Hubble Constant of about 67-68 kilometers per second per megaparsec.';
 const passage='The two measurements do not agree. '+a+' '+b+' Scientists call this discrepancy the Hubble Tension.';
 const source={id:'s',title:'Synthetic measurement control',url:'https://example.test/source',retrieved_at:'2026-12-03T00:00:00Z',passage,digest:hash(passage)};
 const evidence=[{quote:a,lower:'70',upper:'76',value:'70–76'},{quote:b,lower:'67',upper:'68',value:'67–68'}].map(value=>({...value,source_id:'s',source_digest:source.digest,entity:'hubble constant',attribute:'reported_expansion_rate',unit:'km/s/Mpc',as_of:null}));
 const relation=identify({kind:'possible_conflict',method:'explicit-source-facts-v2',entity:'hubble constant',attribute:'reported_expansion_rate',unit:'km/s/Mpc',as_of:null,evidence,independent:false,status:'source-reported-measurement-tension'});
 return {title:'Synthetic mechanical control',summary:passage,claims:[{id:'c',text:passage,source_ids:['s'],supported:true}],sources:[source],coverage:'partial',completion_reason:'control',unresolved_questions:[],evidence_relations:[relation]};
}

describe('captured live source comparisons',()=>{
 it('retains a hash-bound source-reported range disagreement without choosing a winning estimate',()=>{
  const value=report();expect(capturedReportRelations(value)).toHaveLength(1);
  const changed=structuredClone(value);changed.evidence_relations![0].evidence[0].lower='75';expect(capturedReportRelations(changed)).toEqual([]);
 });
 it('rejects a recomputed status over unrelated real quotations and negated source context',()=>{
  const value=report();const row=value.evidence_relations![0];const {id,...body}=row;
  body.evidence=body.evidence.map((fact:any)=>({...fact,quote:'The two measurements do not agree.'}));value.evidence_relations=[identify(body)];expect(capturedReportRelations(value)).toEqual([]);
  const negative=report();negative.sources[0].passage+=' There is no tension.';negative.sources[0].digest=hash(negative.sources[0].passage);
  const {id:old,...data}=negative.evidence_relations![0];data.evidence=data.evidence.map((fact:any)=>({...fact,source_digest:negative.sources[0].digest}));negative.evidence_relations=[identify(data)];expect(capturedReportRelations(negative)).toEqual([]);
 });
 it('rejects duplicate source identities and an uncaptured quotation',()=>{
  const duplicate=report();duplicate.sources.push({...duplicate.sources[0]});expect(capturedReportRelations(duplicate)).toEqual([]);
  const changed=report();changed.evidence_relations![0].evidence[0].quote='A different uncaptured statement.';expect(capturedReportRelations(changed)).toEqual([]);
 });
});

describe('source use and retention disclosure',()=>{
 it('shows source licensing, attribution and expiry while keeping date-only publication distinct from retrieval',()=>{
  const source:Source={...report().sources[0],license:'Public-domain editorial text',attribution:'Public agency',expires_at:'2026-12-10T10:00:00Z',publication_metadata:{status:'source_declared',precision:'date',date:'2018-02-22'}};
  const html=renderToStaticMarkup(createElement(SourceMetadata,{source}));
  for(const text of ['Public-domain editorial text','Public agency','Capture retention limit','Workspace or report retention may end sooner','2018-02-22','Published (source declared)','retrieval','freshness'])expect(html.toLowerCase()).toContain(text.toLowerCase());
 });
 it('does not promote unknown publication time into a publication date',()=>{
  const html=renderToStaticMarkup(createElement(SourceMetadata,{source:report().sources[0]}));expect(html).toContain('Not supplied by the source');expect(html).not.toContain('Published (source declared)');
 });
});
