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
