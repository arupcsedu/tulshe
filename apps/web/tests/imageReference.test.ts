import {expect,it} from 'vitest';
import type {Asset,Capability} from '../../../sdk/typescript';
import {conditioningInput,conditioningError,conditioningDescription,emptyConditioning} from '../src/conditioning';
import {supportsImageReferences} from '../src/composer';

const capability:Capability={id:'image-flux-klein-edit',model_id:'black-forest-labs/FLUX.2-klein-4B',name:'Reference image editing',mode:'image',route:'native-diffusers-image',release_id:'flux2-klein-e7b7dc27-d037-reference-v1',readiness:'dev_ready',qualified:false,environment_profile:'gpu-staging',price_credits:20,parameters:{},inputs:['text','image'],supports_reference_images:true,
 conditioning:{target:'flux2-klein-reference',reference_image:'required',master_audio:'unsupported',performer_consent_required:false,model_conditions_on_audio:false},
 limits:{min_reference_dimension:32,max_reference_width:1024,max_reference_height:1024,reference_dimension_multiple:32,max_reference_image_pixels:1048576,max_reference_bytes:20971520}};
const source=(extra:Partial<Asset>={})=>({id:'reference',workspace_id:'alpha',project_id:'project',mime_type:'image/png',state:'ready',size_bytes:1024,expires_at:'2099-01-01T00:00:00Z',technical:{width:512,height:512},...extra} as Asset);

it('uses one explicit image reference without carrying saved audio or performer fields',()=>{
 const draft={...emptyConditioning(),reference:'reference',master:'old-audio',offset:8000,subject:'old-subject',evidence:'old-permission',acceptedAt:'2026-01-01T00:00:00Z'};
 expect(supportsImageReferences(capability)).toBe(true);
 expect(conditioningInput(capability,draft)).toEqual({reference_asset_id:'reference'});
 expect(conditioningError(capability,draft,[source(),source({id:'old-audio',state:'deleted',mime_type:'audio/wav',expires_at:'2000-01-01'})],'project')).toBeNull();
 expect(conditioningDescription(capability)).toContain('edits the selected reference');
 expect(conditioningDescription(capability)).not.toMatch(/audio|master/i);
});

it('requires the selected ready same-project reference with valid expiry',()=>{
 const draft={...emptyConditioning(),reference:'reference'};
 expect(conditioningError(capability,emptyConditioning(),[source()],'project')).toContain('Choose an accepted reference');
 for(const extra of [{project_id:'other'},{state:'scanning'},{state:'deleted'},{expires_at:'2000-01-01'},{expires_at:'invalid'}]as Partial<Asset>[])
  expect(conditioningError(capability,draft,[source(extra)],'project')).toContain('not available');
 expect(conditioningError(capability,draft,[source({mime_type:'audio/wav'})],'project')).toContain('PNG or JPEG');
});

it('rejects reference dimensions and sizes that would force implicit cropping or exceed bounds',()=>{
 const draft={...emptyConditioning(),reference:'reference'};
 for(const technical of [{width:511,height:512},{width:2048,height:512},{width:16,height:512},{width:512,height:0}])
  expect(conditioningError(capability,draft,[source({technical})],'project')).toContain('multiples of 32');
 expect(conditioningError(capability,draft,[source({technical:{}})],'project')).toContain('validated dimensions');
 for(const size_bytes of [0,20971521])expect(conditioningError(capability,draft,[source({size_bytes})],'project')).toContain('file-size limit');
});

it('can select generated project images whose validated dimensions live in their manifest',()=>{
 const draft={...emptyConditioning(),reference:'reference'};
 const asset=source({technical:{},manifest:{width:768,height:512}as Asset['manifest']});
 expect(conditioningError(capability,draft,[asset],'project')).toBeNull();
 expect(conditioningError(capability,draft,[source({expires_at:undefined})],'project')).toContain('expiry');
});

it('retains existing video editorial and native-audio explanations',()=>{
 expect(conditioningDescription({...capability,mode:'video',conditioning:{...capability.conditioning!,master_audio:'editor-only'}})).toContain('final composition');
 expect(conditioningDescription({...capability,mode:'video',conditioning:{...capability.conditioning!,model_conditions_on_audio:true,master_audio:'required'}})).toContain('audio excerpt');
});

import {composerModel,isSingleReferenceImage,singleReferenceImageModel} from '../src/composer';
import {canCreateReferenceCopy,compatibleReferenceCopy} from '../src/conditioning';
import {canPrepare} from '../src/modelPreparation';
import type {Capabilities} from '../../../sdk/typescript';
const readySingle={...capability,available:true,outputs:['image'],inputs:['text','image'],auto_eligible:false};
function referenceFeed(single:Capability=readySingle):Capabilities {
 const base={...readySingle,id:'image-flux-klein',conditioning:undefined,supports_reference_images:false,inputs:['text'],auto_eligible:true};
 const route=(id:string)=>({mode_group:'image',task_type:'image',difficulty:'standard',capability_id:id,available:single.available===true,reason:'Fixture policy',limitation:null});
 return {capabilities:[base,single],routing:{version:'test',difficulty_levels:[],auto_routes:[route(base.id)],image_reference_auto_routes:[route(single.id)]}} as unknown as Capabilities;
}
it('selects the server single-reference Auto policy only when a reference is present',()=>{
 const feed=referenceFeed();
 expect(composerModel(feed,'image','standard','auto').capability?.id).toBe('image-flux-klein');
 expect(composerModel(feed,'image','standard','auto',false,true).capability?.id).toBe('image-flux-klein-edit');
 expect(isSingleReferenceImage(readySingle)).toBe(true);
 expect(singleReferenceImageModel(feed)?.id).toBe(readySingle.id);
 const bad={...readySingle,conditioning:{...readySingle.conditioning!,master_audio:'optional' as const}};
 expect(composerModel(referenceFeed(bad),'image','standard','auto',false,true).capability).toBeUndefined();
 expect(composerModel({...feed,routing:{...feed.routing!,image_reference_auto_routes:undefined}},'image','standard','auto',false,true).capability).toBeUndefined();
});
it('loads only the exact image reference profile without losing Auto source selection',()=>{
 const cold={...readySingle,available:false,readiness:'blocked',preparation:{available:true,profile_id:'flux-klein-reference-v1',estimated_wait_seconds:600,max_wait_seconds:900}};
 expect(canPrepare(cold)).toBe(true);
 expect(composerModel(referenceFeed(cold),'image','standard','auto',false,true).capability?.id).toBe(cold.id);
 expect(canPrepare({...cold,preparation:{...cold.preparation,profile_id:'flux-klein-base-v1'}})).toBe(false);
});
it('automatically normalizes single-image EXIF and unaligned dimensions with immutable lineage',()=>{
 const original={...source(),id:'original',sha256:'a'.repeat(64),mime_type:'image/jpeg',reference_copy_eligible:true};
 expect(canCreateReferenceCopy(readySingle,original,'project','alpha')).toBe(true);
 expect(canCreateReferenceCopy(readySingle,{...original,mime_type:'image/png',technical:{width:513,height:769}},'project','alpha')).toBe(true);
 expect(canCreateReferenceCopy(readySingle,{...original,mime_type:'image/png'},'project','alpha')).toBe(false);
 expect(canCreateReferenceCopy(readySingle,{...original,project_id:'other'},'project','alpha')).toBe(false);
 const copy={...source(),id:'normalized',reference_copy:{purpose:'image-reference-copy-v1',policy_version:'image-reference-copy-v1',original_sources_unchanged:true,no_crop:false,source_assets:[{asset_id:original.id,workspace_id:original.workspace_id,project_id:original.project_id,sha256:original.sha256,mime_type:original.mime_type,size_bytes:original.size_bytes}]}};
 expect(compatibleReferenceCopy(readySingle,original,copy)).toBe(true);
 expect(compatibleReferenceCopy(readySingle,original,{...copy,reference_copy:{...copy.reference_copy,purpose:'video-reference-copy-v1'}})).toBe(false);
 expect(compatibleReferenceCopy(readySingle,original,{...copy,reference_copy:{...copy.reference_copy,source_assets:[{...copy.reference_copy.source_assets[0],sha256:'b'.repeat(64)}]}})).toBe(false);
 expect(canCreateReferenceCopy(readySingle,copy,'project','alpha')).toBe(false);
});

import {singleImageReferenceError} from '../src/composer';
it('blocks a one-reference draft from switching or restoring to text-only image generation',()=>{
 const feed=referenceFeed(),base=feed.capabilities.find(cap=>cap.id==='image-flux-klein')!;
 expect(composerModel(feed,'image','standard',base.id,false,true).capability).toBeUndefined();
 expect(singleImageReferenceError(base,'reference')).toContain('reference image');
 expect(singleImageReferenceError(undefined,'reference')).toContain('remove the reference');
 expect(singleImageReferenceError(readySingle,'reference')).toBeNull();
 expect(singleImageReferenceError(base,'')).toBeNull();
 expect(composerModel(feed,'image','standard',base.id,false,false).capability?.id).toBe(base.id);
});
it('keeps explicit two-reference editing separate from a saved single-reference field',()=>{
 const pair={...readySingle,id:'image-flux-klein-pair-edit',route:'native-diffusers-pair-image',conditioning:undefined};
 const feed={...referenceFeed(),capabilities:[pair]};
 expect(composerModel(feed,'image','standard',pair.id,false,true).capability?.id).toBe(pair.id);
 expect(singleImageReferenceError(pair,'saved-single-source')).toBeNull();
});
