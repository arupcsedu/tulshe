import {describe,expect,it} from 'vitest';
import type {Asset,Capability,Quote} from '../src/types';
import {imageInputError,imageReferenceLabel,isPairImage,pairUploadError,pairSubmissionRecovery,
  restoredPairAssetIDs,restoreCreation,samePairInputs,supportsImageReferences} from '../src/composer';

const cap:Capability={id:'image-flux-klein-pair-edit',model_id:'black-forest-labs/FLUX.2-klein-4B',
 name:'Two reference images',mode:'image',route:'native-diffusers-pair-image',release_id:'pair-v1',
 readiness:'dev_ready',qualified:false,environment_profile:'gpu-staging',price_credits:20,
 parameters:{},inputs:['text','image'],outputs:['image'],supports_reference_images:true,
 limits:{max_images:1,max_reference_images:2,max_reference_bytes:10485760,max_total_reference_bytes:20971520,max_total_reference_pixels:1048576}};
const source=(index:number,extra:Partial<Asset>={}):Asset=>({id:`source-${index}`,workspace_id:'workspace_alpha',
 project_id:'project-alpha',filename:`source-${index}.png`,mime_type:'image/png',state:'ready',size_bytes:1000,
 sha256:String(index+1).repeat(64),expires_at:'2099-01-01T00:00:00.123456Z',technical:{width:512,height:512},...extra});
const scope={workspaceID:'workspace_alpha',projectID:'project-alpha',now:Date.parse('2026-12-04T00:00:00Z')};
const refs=[source(0),source(1)];
function quote(assets=refs):Quote {
 const references=assets.map(asset=>({asset_id:asset.id,workspace_id:asset.workspace_id,project_id:asset.project_id,
  sha256:asset.sha256,mime_type:asset.mime_type,size_bytes:asset.size_bytes,width:asset.technical?.width,
  height:asset.technical?.height,expires_at:asset.expires_at}));
 return {id:'quote-pair',workspace_id:'workspace_alpha',project_id:'project-alpha',capability_id:cap.id,
  mode:'image',route:cap.route,model_id:cap.model_id,input:{prompt:'Use the first shape and second color.',asset_ids:assets.map(asset=>asset.id)},
  parameters:{seed:42},conditioning_refs:{references}} as unknown as Quote;
}

describe('two ordered image references',()=>{
 it('uses normal attachments and a distinct explicit model with one output',()=>{
  expect(isPairImage(cap)).toBe(true);
  expect(supportsImageReferences(cap)).toBe(true);
  expect(cap.conditioning).toBeUndefined();
  expect(cap.limits?.max_images).toBe(1);
  expect(imageInputError(cap,refs,scope)).toBeNull();
  expect(imageReferenceLabel(cap,0,'first.png')).toBe('Reference 1: first.png');
  expect(imageReferenceLabel(cap,1,'second.jpg')).toBe('Reference 2: second.jpg');
 });
 it.each([0,1,3,4])('refuses %i images before Create',count=>{
  expect(imageInputError(cap,Array.from({length:count},(_,index)=>source(index)),scope)).toContain('exactly two');
 });
 it.each(['scanning','uploading','rejected','deleted','expired'] as const)('requires both ready sources: %s',state=>{
  expect(imageInputError(cap,[refs[0],source(1,{state})],scope)).toContain('validation');
 });
 it.each(['audio/wav','image/svg+xml','image/webp','text/plain'])('refuses unsupported %s sources',mime_type=>{
  expect(imageInputError(cap,[refs[0],source(1,{mime_type})],scope)).toContain('PNG or JPEG');
 });
 it.each([{project_id:'different-project'},{workspace_id:'other-workspace'}])('requires current workspace and project: %j',change=>{
  expect(imageInputError(cap,[refs[0],source(1,change)],scope)).toContain('current workspace and project');
 });
 it.each([{id:refs[0].id},{sha256:refs[0].sha256}])('requires different originals: %j',change=>{
  expect(imageInputError(cap,[refs[0],source(1,change)],scope)).toContain('distinct original');
 });
 it.each([0,-1,10*1024**2+1,NaN,1.5])('bounds each original file: %s bytes',size_bytes=>{
  expect(imageInputError(cap,[refs[0],source(1,{size_bytes})],scope)).toContain('10 MiB');
 });
 it('admits the explicit combined byte boundary',()=>{
  expect(imageInputError(cap,[source(0,{size_bytes:10*1024**2}),source(1,{size_bytes:10*1024**2})],scope)).toBeNull();
 });
 it.each([{width:511,height:512},{width:2048,height:512},{width:16,height:512},{width:512,height:0}])('rejects known incompatible dimensions %j',technical=>{
  expect(imageInputError(cap,[refs[0],source(1,{technical})],scope)).toContain('multiples of 32');
 });
 it('enforces aggregate known pixels rather than only per-image limits',()=>{
  expect(imageInputError(cap,[source(0,{technical:{width:1024,height:1024}}),source(1,{technical:{width:32,height:32}})],scope)).toContain('1,048,576');
  expect(imageInputError(cap,[source(0,{technical:{width:1024,height:512}}),source(1,{technical:{width:1024,height:512}})],scope)).toBeNull();
 });
 it('uses validated generated-image dimensions and leaves unknown dimensions to server validation',()=>{
  expect(imageInputError(cap,[source(0,{technical:undefined,manifest:{width:512,height:512} as Asset['manifest']}),refs[1]],scope)).toBeNull();
  expect(imageInputError(cap,[source(0,{technical:undefined}),refs[1]],scope)).toBeNull();
 });
 it.each(['2000-01-01T00:00:00Z','invalid','2026-12-04T00:00:00Z'])('refuses known unavailable source retention %s',expires_at=>{
  expect(imageInputError(cap,[refs[0],source(1,{expires_at})],scope)).toContain('expired');
 });
 it('refuses a changed two-reference route and preserves legacy image/text behavior',()=>{
  expect(imageInputError({...cap,route:'another-route'},refs,scope)).toContain('model changed');
  const single={...cap,id:'image-flux-klein-edit',route:'native-diffusers-image'};
  expect(isPairImage(single)).toBe(false);
  expect(imageInputError(single,[])).toBeNull();
  expect(imageReferenceLabel(single,0,'original.png')).toBe('original.png');
  const textOnly={...cap,id:'image-flux-klein',supports_reference_images:false,inputs:['text']};
  expect(imageInputError(textOnly,[])).toBeNull();
  expect(imageInputError(textOnly,refs)).toContain('text prompts only');
 });
});

describe('bounded pair uploads',()=>{
 const png={type:'image/png',size:1000};
 it('prevents a third upload while allowing the original paused file to resume',()=>{
  expect(pairUploadError(cap,refs,png)).toContain('already attached');
  expect(pairUploadError(cap,refs,png,refs[0].id)).toBeNull();
  expect(pairUploadError(cap,[refs[0]],png)).toBeNull();
 });
 it.each([{type:'audio/wav',size:1000},{type:'image/png',size:0},{type:'image/png',size:10485761}])('refuses an incompatible new original %j',file=>{
  expect(pairUploadError(cap,[refs[0]],file)).not.toBeNull();
 });
 it('preserves upload behavior of other image models',()=>{
  expect(pairUploadError({...cap,id:'image-flux-klein-edit'},refs,png)).toBeNull();
 });
});

describe('quote source identity and uncertain recovery',()=>{
 it('binds a new quote to the exact source order and complete frozen source metadata',()=>{
  expect(samePairInputs(quote(),refs)).toBe(true);
  expect(samePairInputs(quote(),[refs[1],refs[0]])).toBe(false);
  const q=quote();q.input.asset_ids=[refs[1].id,refs[0].id];
  expect(samePairInputs(q,refs)).toBe(false);
 });
 it.each(['asset_id','sha256','project_id','workspace_id','mime_type','size_bytes','width','height','expires_at'])('refuses changed server source field %s before submit',key=>{
  const q=quote(),binding=q.conditioning_refs as unknown as {references:Record<string,unknown>[]};
  binding.references[1][key]=typeof binding.references[1][key]==='number'?999:'changed';
  expect(samePairInputs(q,refs)).toBe(false);
 });
 it('compares source expiry instants without dropping microsecond precision',()=>{
  const q=quote(),binding=q.conditioning_refs as unknown as {references:Record<string,unknown>[]};
  binding.references[1].expires_at='2099-01-01T00:00:00.123456+00:00';
  expect(samePairInputs(q,refs)).toBe(true);
  binding.references[1].expires_at='2099-01-01T00:00:00.123455Z';
  expect(samePairInputs(q,refs)).toBe(false);
 });
 it('requires exactly two closed original bindings and does not alter other quote types',()=>{
  const q=quote();q.conditioning_refs={references:[]} as unknown as Quote['conditioning_refs'];
  expect(samePairInputs(q,refs)).toBe(false);
  expect(samePairInputs({...q,capability_id:'image-flux-klein',route:'native-diffusers-image'},[])).toBe(true);
 });
 it('restores original accepted order and the same uncertain submission even after attachments disappear',()=>{
  const accepted=quote();
  const restored=restoreCreation(JSON.stringify({quote:accepted,key:'original-pair-key',phase:'submitting'}),'workspace_alpha')!;
  expect(restored).toEqual({quote:accepted,key:'original-pair-key',phase:'uncertain'});
  expect(restoredPairAssetIDs(restored)).toEqual([refs[0].id,refs[1].id]);
  expect(pairSubmissionRecovery(restored)).toBe(true);
  expect(pairSubmissionRecovery({...restored,phase:'ready'})).toBe(false);
  expect(restored.key).toBe('original-pair-key');
  expect(restoredPairAssetIDs({...restored,quote:{...accepted,capability_id:'image-flux-klein',route:'native-diffusers-image'}})).toBeNull();
 });
});
