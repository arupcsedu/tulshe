import {describe,expect,it} from 'vitest';
import type {Asset,Capability} from '../../../sdk/typescript';
import {canCreateReferenceCopy,compatibleReferenceCopy,conditioningError,emptyConditioning,referenceDimensions,storyReferenceError} from '../src/conditioning';
const original=()=>({id:'original',workspace_id:'workspace_a',project_id:'project_a',filename:'original.jpg',mime_type:'image/jpeg',sha256:'a'.repeat(64),size_bytes:8421930,state:'ready',technical:{width:4032,height:3024},expires_at:new Date(Date.now()+3600000).toISOString(),manifest:null,reference_copy_eligible:true})as Asset&{reference_copy_eligible:boolean;reference_copy?:unknown};
const capability=(id:string)=>({id,route:'native-story-video',mode:'video',conditioning:{target:id==='video-ltx25'?'ltx25-story':'wan22-ti2v',reference_image:'optional',master_audio:'optional'}})as Capability;
const copy=(source:Asset,state='ready')=>({...original(),id:'copy',expires_at:source.expires_at,filename:'compatible.png',mime_type:'image/png',size_bytes:1024,sha256:'b'.repeat(64),technical:{width:2048,height:1536},state,reference_copy_eligible:false,reference_copy:{purpose:'video-reference-copy-v1',policy_version:'video-reference-copy-v1',original_sources_unchanged:true,no_crop:true,source_assets:[{asset_id:source.id,workspace_id:source.workspace_id,project_id:source.project_id,sha256:source.sha256,mime_type:source.mime_type,size_bytes:source.size_bytes}]}})as Asset;
describe.each(['video-ltx25','video-wan22'])('%s reference envelope',id=>{
 const cap=capability(id);
 it('blocks oversized references before planning, while allowing text-only video',()=>{
  const asset=original();expect(conditioningError(cap,{...emptyConditioning(),reference:asset.id},[asset],'project_a')).toContain('4032 × 3024');
  expect(conditioningError(cap,emptyConditioning(),[],'project_a')).toBeNull();
  expect(canCreateReferenceCopy(cap,asset,'project_a','workspace_a')).toBe(true);
 });
 it('accepts validated technical or generated manifest dimensions within native limits',()=>{
  for(const [width,height]of[[32,32],[2048,2048],[1920,1080]]){
   const asset={...original(),size_bytes:20971520,technical:{width,height}};expect(storyReferenceError(cap,asset)).toBeNull();
   expect(storyReferenceError(cap,{...asset,technical:{},manifest:{width,height}}as Asset)).toBeNull();
  }
 });
 it('rejects missing, malformed, undersized, oversized and invalid byte metadata',()=>{
  for(const value of[undefined,0,-1,31,2049,Number.NaN,Infinity,1.5,'2048'])expect(storyReferenceError(cap,{...original(),technical:{width:value,height:1024}}as Asset)).not.toBeNull();
  for(const size_bytes of[undefined,0,-1,20971521,Number.NaN,Infinity,1.5])expect(storyReferenceError(cap,{...original(),technical:{width:1024,height:768},size_bytes}as Asset)).not.toBeNull();
  expect(referenceDimensions({...original(),technical:{width:0,height:1024},manifest:{width:1024,height:1024}}as Asset)).toBeNull();
 });
 it('offers a copy only for an eligible original upload in the current scope and source bounds',()=>{
  for(const patch of[{reference_copy_eligible:false},{manifest:{width:4032,height:3024}},{reference_copy:{}},{workspace_id:'other'},{project_id:'other'},{state:'scanning'},{state:'rejected'},{expires_at:'2000-01-01'},{mime_type:'image/webp'},{size_bytes:20971521},{technical:{width:4097,height:3024}},{technical:{width:4096,height:4096}},{technical:{width:4096,height:32}}])expect(canCreateReferenceCopy(cap,{...original(),...patch}as Asset,'project_a','workspace_a')).toBe(false);
 });
 it('normalizes every eligible JPEG and leaves already compatible PNGs unchanged',()=>{
  for(const technical of[{width:100,height:100},{width:2048,height:1536}]){
   const asset={...original(),technical};expect(canCreateReferenceCopy(cap,asset,'project_a','workspace_a')).toBe(true);
   expect(canCreateReferenceCopy(cap,{...asset,mime_type:'image/png'},'project_a','workspace_a')).toBe(false);
  }
 });
 it('checks exact parent provenance and selects only a bounded ready image',()=>{
  const source=original(),accepted=copy(source);expect(compatibleReferenceCopy(cap,source,accepted)).toBe(true);
  for(const patch of[{id:source.id},{project_id:'other'},{workspace_id:'other'},{mime_type:'image/jpeg'},{state:'uploading'},{technical:{width:2049,height:1024}},{reference_copy:{purpose:'wrong'}},{reference_copy:{...(accepted as any).reference_copy,source_assets:[{...(accepted as any).reference_copy.source_assets[0],sha256:'c'.repeat(64)}]}}])expect(compatibleReferenceCopy(cap,source,{...accepted,...patch}as Asset)).toBe(false);
  for(const state of['scanning','rejected'])expect(compatibleReferenceCopy(cap,source,copy(source,state))).toBe(true);
 });
});
it('does not impose story bounds or expose a copy action on other conditioning profiles',()=>{
 for(const cap of[undefined,{...capability('video-ltx25'),route:'other'},{...capability('video-ltx25'),id:'video-ltx25-audio'}]as Array<Capability|undefined>){expect(storyReferenceError(cap,original())).toBeNull();expect(canCreateReferenceCopy(cap,original(),'project_a','workspace_a')).toBe(false);}
});
