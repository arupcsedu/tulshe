import type {Asset,Capability,Quote,Source} from '../../../sdk/typescript';
import {sha256UTF8} from './registeredJSON';
import {availabilityInstant,quotedDocumentDeadline} from './availability';

export const DOCUMENT_ROUTE='workspace-documents-readonly';
export type WorkspaceTextSource=Source&{source_kind:'workspace_text';asset_id:string;full_asset_sha256:string;start_byte:number;end_byte:number;filename:string;expires_at:string;conflict:boolean};
const text=(value:unknown,maximum:number):value is string=>typeof value==='string'&&Array.from(value).length>=1&&Array.from(value).length<=maximum&&Array.from(value).every(point=>{const code=point.codePointAt(0)!;return code!==0&&(code<0xd800||code>0xdfff);});
export function validWorkspaceSource(source:Source):source is WorkspaceTextSource{
 if(source.source_kind!=='workspace_text'||!text(source.asset_id,160)||!/^[A-Za-z0-9_-]+$/.test(source.asset_id)||!text(source.filename,255)||source.title!==source.filename||!text(source.full_asset_sha256,64)||!/^[a-f0-9]{64}$/.test(source.full_asset_sha256)||typeof source.conflict!=='boolean')return false;
 const start=source.start_byte,end=source.end_byte;
 if(typeof start!=='number'||typeof end!=='number'||!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||end<=start||end>262144||!text(source.passage,1600)||!source.passage.trim()||new TextEncoder().encode(source.passage).length!==end-start)return false;
 const identity=JSON.stringify({asset_id:source.asset_id,end_byte:end,full_asset_sha256:source.full_asset_sha256,start_byte:start});
 if(source.id!=='document_'+sha256UTF8(identity))return false;
 return source.url===`workspace-text:${source.asset_id}#bytes=${start}-${end}`&&typeof source.expires_at==='string'&&Number.isFinite(Date.parse(source.expires_at));
}

export function documentAttachmentError(capability:Capability|undefined,assets:unknown[]):string|null{
 if(capability?.route!==DOCUMENT_ROUTE)return null;
 if(!assets.length)return 'Add at least one ready UTF-8 text file for workspace research.';
 if(assets.length>8)return 'Choose at most eight workspace text files.';
 let total=0;
 for(const raw of assets){
  const asset=raw as Partial<Asset>|null;
  if(!asset||asset.state!=='ready'||asset.mime_type!=='text/plain')return 'Choose ready UTF-8 text files for workspace research.';
  if(typeof asset.size_bytes!=='number'||!Number.isSafeInteger(asset.size_bytes)||asset.size_bytes<1||asset.size_bytes>262144)return 'Each workspace text file must be at most 256 KiB.';
  total+=asset.size_bytes;
 }
 return total>1048576?'Selected workspace text files must total at most 1 MiB.':null;
}

export function sameDocumentInputs(quote:Quote,assets:Asset[],now=Date.now()):boolean{
 if(quote.route!==DOCUMENT_ROUTE)return true;
 const sources=quote.document_sources;
 if(!Array.isArray(sources)||sources.length<1||sources.length>8||sources.some(source=>!source||typeof source!=='object'||Array.isArray(source))||sources.length!==assets.length||new Set(sources.map(source=>source.id)).size!==sources.length||JSON.stringify(quote.input.asset_ids)!==JSON.stringify(assets.map(asset=>asset.id)))return false;
 const deadline=quotedDocumentDeadline(quote),instant=availabilityInstant(deadline);
 if(instant===null||!Number.isSafeInteger(now)||instant<=BigInt(now)*1000n)return false;
 let total=0;
 return sources.every((source,index)=>{
  const asset=assets[index];
  if(Object.keys(source).sort().join(',')!=='checksum,expires_at,id,mime_type,size_bytes'||typeof source.id!=='string'||!/^[A-Za-z0-9_-]{1,160}$/.test(source.id)||typeof source.checksum!=='string'||!/^[a-f0-9]{64}$/.test(source.checksum)||!Number.isSafeInteger(source.size_bytes)||source.size_bytes<1||source.size_bytes>262144||source.mime_type!=='text/plain')return false;
  total+=source.size_bytes;
  return total<=1048576&&source.id===asset.id&&source.checksum===asset.sha256&&source.size_bytes===asset.size_bytes&&source.mime_type===asset.mime_type&&asset.state==='ready'&&asset.project_id===quote.project_id&&availabilityInstant(source.expires_at)===availabilityInstant(asset.expires_at);
 });
}
