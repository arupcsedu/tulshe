import {isSingleReferenceImage} from './composer';
import type {Asset,Capability,JobInput} from '../../../sdk/typescript';

export interface ConditionedDraft {reference:string;master:string;offset:number;subject:string;evidence:string;acceptedAt:string}
export const emptyConditioning=():ConditionedDraft=>({reference:'',master:'',offset:0,subject:'',evidence:'',acceptedAt:''});

export const storyReferenceModel=(capability:Capability|undefined):boolean=>capability?.route==='native-story-video'&&['video-ltx25','video-wan22'].includes(capability.id)&&capability.conditioning?.reference_image!=='unsupported';
export function referenceDimensions(asset:Asset):{width:number;height:number}|null {
 const width=asset.technical?.width??asset.manifest?.width,height=asset.technical?.height??asset.manifest?.height;
 return typeof width==='number'&&typeof height==='number'&&Number.isSafeInteger(width)&&Number.isSafeInteger(height)&&width>0&&height>0?{width,height}:null;
}
export function storyReferenceError(capability:Capability|undefined,asset:Asset):string|null {
 if(!storyReferenceModel(capability))return null;
 const dimensions=referenceDimensions(asset);
 if(!dimensions)return 'Choose a reference image with validated dimensions. Refresh source files if its dimensions are unavailable.';
 if(dimensions.width<32||dimensions.height<32||dimensions.width>2048||dimensions.height>2048||dimensions.width*dimensions.height>4194304)return `This reference is ${dimensions.width} × ${dimensions.height} pixels. Compatible uploads are resized automatically to 32–2048 pixels per side and at most 4,194,304 pixels. If it cannot be prepared, choose a smaller PNG or JPEG.`;
 if(!Number.isSafeInteger(asset.size_bytes)||asset.size_bytes<1||asset.size_bytes>20971520)return 'Video references must be no larger than 20 MiB. Choose a smaller validated PNG or JPEG.';
 return null;
}
export function canCreateReferenceCopy(capability:Capability|undefined,asset:Asset|undefined,projectID:string,workspaceID:string):boolean {
 const image=isSingleReferenceImage(capability);
 if(!asset||!image&&!storyReferenceModel(capability)||(asset as Asset&{reference_copy_eligible?:boolean}).reference_copy_eligible!==true||asset.manifest||(asset as Asset&{reference_copy?:unknown}).reference_copy||asset.state!=='ready'||asset.project_id!==projectID||asset.workspace_id!==workspaceID||!['image/png','image/jpeg'].includes(asset.mime_type))return false;
 if(!asset.expires_at||!Number.isFinite(Date.parse(asset.expires_at))||Date.parse(asset.expires_at)<=Date.now())return false;
 const dimensions=referenceDimensions(asset),maximum=image?1024:2048;
 const needed=asset.mime_type==='image/jpeg'||!!(image?imageEditReferenceError(capability!,asset):storyReferenceError(capability,asset));
 return !!dimensions&&dimensions.width>=32&&dimensions.height>=32&&dimensions.width<=4096&&dimensions.height<=4096&&dimensions.width*dimensions.height<=16000000&&Math.floor(Math.min(dimensions.width,dimensions.height)*Math.min(maximum,Math.max(dimensions.width,dimensions.height))/Math.max(dimensions.width,dimensions.height))>=32&&Number.isSafeInteger(asset.size_bytes)&&asset.size_bytes>0&&asset.size_bytes<=20971520&&needed;
}
export function compatibleReferenceCopy(capability:Capability|undefined,original:Asset,copy:Asset):boolean {
 const manifest=(copy as Asset&{reference_copy?:{purpose?:string;policy_version?:string;original_sources_unchanged?:boolean;no_crop?:boolean;source_assets?:Array<{asset_id?:string;workspace_id?:string;project_id?:string;sha256?:string;mime_type?:string;size_bytes?:number}>}}).reference_copy;
 const parent=manifest?.source_assets,image=isSingleReferenceImage(capability),purpose=image?'image-reference-copy-v1':'video-reference-copy-v1';
 return copy.id!==original.id&&copy.workspace_id===original.workspace_id&&copy.project_id===original.project_id&&copy.mime_type==='image/png'&&manifest?.purpose===purpose&&manifest.policy_version===purpose&&manifest.original_sources_unchanged===true&&manifest.no_crop===!image&&copy.manifest==null&&parent?.length===1&&parent[0].asset_id===original.id&&parent[0].workspace_id===original.workspace_id&&parent[0].project_id===original.project_id&&parent[0].sha256===original.sha256&&parent[0].mime_type===original.mime_type&&parent[0].size_bytes===original.size_bytes&&!!copy.expires_at&&!!original.expires_at&&Number.isFinite(Date.parse(copy.expires_at))&&Date.parse(copy.expires_at)>Date.now()&&Date.parse(copy.expires_at)<=Date.parse(original.expires_at)&&['ready','scanning','rejected'].includes(copy.state)&&(copy.state!=='ready'||!(image?imageEditReferenceError(capability!,copy):storyReferenceError(capability,copy)));
}

export function conditioningInput(capability:Capability|undefined,draft:ConditionedDraft):Omit<JobInput,'prompt'|'asset_ids'> {
 const policy=capability?.conditioning;
 if(!policy)return {};
 return {...(policy.reference_image!=='unsupported'&&draft.reference?{reference_asset_id:draft.reference}:{}),
  ...(policy.master_audio!=='unsupported'&&draft.master?{master_asset_id:draft.master,master_offset_ms:draft.offset}:{}),
  ...(policy.performer_consent_required&&draft.acceptedAt?{performer_consent:{accepted:true,purpose:'performer-animation',version:'performer-animation-v1',subject_id:draft.subject.trim(),reference_asset_id:draft.reference,evidence_id:draft.evidence.trim(),accepted_at:draft.acceptedAt}}:{})};
}

export function conditioningDescription(capability:Capability|undefined):string {
 const policy=capability?.conditioning;
 if(!policy)return '';
 if(policy.reference_image==='optional'&&policy.master_audio==='optional')return policy.model_conditions_on_audio
  ?'Create a video from your prompt. An optional reference image guides the scene, and optional master audio conditions the video.'
  :'Create a video from your prompt. An optional reference image guides the scene. Optional master audio is used for final composition only.';
 if(capability?.mode==='image'&&policy.reference_image==='required')return 'This model edits the selected reference using your prompt. The original file is kept unchanged.';
 if(policy.model_conditions_on_audio)return 'This model uses the selected audio excerpt as conditioning.';
 if(policy.master_audio==='editor-only')return 'The reference image guides the video. An optional master is retained for final composition with the original source.';
 return 'Use the selected validated reference image for this model.';
}

function imageEditReferenceError(capability:Capability,asset:Asset):string|null {
 if(capability.conditioning?.target!=='flux2-klein-reference')return null;
 const limits=capability.limits??{};
 const bound=(name:string,fallback:number)=>{
  const value=limits[name];
  return typeof value==='number'&&Number.isSafeInteger(value)&&value>0?value:fallback;
 };
 const width=asset.technical?.width??asset.manifest?.width,height=asset.technical?.height??asset.manifest?.height;
 const minimum=Math.max(32,bound('min_reference_dimension',32)),maximumWidth=Math.min(1024,bound('max_reference_width',1024)),maximumHeight=Math.min(1024,bound('max_reference_height',1024));
 const multiple=bound('reference_dimension_multiple',32),pixels=Math.min(1048576,bound('max_reference_image_pixels',1048576));
 if(typeof width!=='number'||typeof height!=='number'||!Number.isSafeInteger(width)||!Number.isSafeInteger(height))return 'Choose a reference image with validated dimensions.';
 if(width<minimum||height<minimum||width>maximumWidth||height>maximumHeight||width%multiple||height%multiple||width*height>pixels)return `Choose a reference image from ${minimum} to ${maximumWidth} × ${maximumHeight} pixels in multiples of ${multiple}.`;
 const bytes=Math.min(20971520,bound('max_reference_bytes',20971520));
 if(!Number.isSafeInteger(asset.size_bytes)||asset.size_bytes<1||asset.size_bytes>bytes)return 'Choose a reference image within the displayed file-size limit.';
 if(!asset.expires_at||!Number.isFinite(Date.parse(asset.expires_at)))return 'The reference expiry is unavailable. Refresh source files and choose an accepted image.';
 return null;
}

export function conditioningClipMilliseconds(capability:Capability|undefined,parameters:Record<string,unknown>={}):number {
 const parameter=capability?.limits?.master_clip_duration_parameter;
 if(typeof parameter!=='string')return 5000;
 const spec=capability?.parameters?.[parameter]as Record<string,unknown>|undefined;
 const duration=parameters[parameter]??spec?.default;
 return typeof duration==='number'&&Number.isSafeInteger(duration)&&duration>=1&&duration<=30?duration*1000:Number.NaN;
}

export function conditioningError(capability:Capability|undefined,draft:ConditionedDraft,assets:Asset[],projectID:string,parameters:Record<string,unknown>={}):string|null {
 const policy=capability?.conditioning;
 if(!policy)return null;
 // Inputs hidden by the selected model are excluded from both the canonical
 // request and validation; a saved audio draft cannot block an image-only edit.
 const reference=policy.reference_image!=='unsupported'?assets.find(asset=>asset.id===draft.reference):undefined;
 const master=policy.master_audio!=='unsupported'?assets.find(asset=>asset.id===draft.master):undefined;
 if(policy.reference_image==='required'&&!reference)return 'Choose an accepted reference image from this project.';
 if(policy.master_audio==='required'&&!master)return 'Choose an accepted master audio file from this project.';
 if(policy.reference_image!=='unsupported'&&draft.reference&&!reference||policy.master_audio!=='unsupported'&&draft.master&&!master)return 'The selected source is not available in this project. Upload or choose an accepted source.';
 for(const asset of [reference,master])if(asset&&(asset.project_id!==projectID||asset.state!=='ready'||(asset.expires_at&&(!Number.isFinite(Date.parse(asset.expires_at))||Date.parse(asset.expires_at)<=Date.now()))))return 'The selected source is not available in this project. Upload or choose an accepted source.';
 if(reference&&!['image/png','image/jpeg'].includes(reference.mime_type))return 'Use a validated PNG or JPEG reference image.';
 if(reference&&capability){const error=imageEditReferenceError(capability,reference)??storyReferenceError(capability,reference);if(error)return error;}
 if(master&&master.mime_type!=='audio/wav')return 'Use a validated PCM WAV master audio file.';
 const masterDuration=master?.technical?.duration_ms??master?.manifest?.duration_ms;
 const clipDuration=conditioningClipMilliseconds(capability,parameters);
 const maximumSeconds=capability?.limits?.master_max_duration_seconds,maximumOffset=capability?.limits?.master_max_offset_ms;
 const maxDuration=typeof maximumSeconds==='number'&&Number.isSafeInteger(maximumSeconds)&&maximumSeconds>0?Math.min(120,maximumSeconds)*1000:120000;
 const maxOffset=typeof maximumOffset==='number'&&Number.isSafeInteger(maximumOffset)&&maximumOffset>=0?Math.min(120000,maximumOffset):120000;
 if(master&&!Number.isFinite(clipDuration))return 'Choose a valid video duration before selecting the master excerpt.';
 if(master&&(typeof masterDuration!=='number'||!Number.isSafeInteger(masterDuration)||masterDuration<=0||masterDuration>maxDuration||!Number.isSafeInteger(draft.offset)||draft.offset<0||draft.offset>maxOffset||draft.offset+clipDuration>masterDuration))return clipDuration===5000?'Choose a complete five-second excerpt within the master audio file.':`Choose a complete ${clipDuration/1000}-second excerpt within the master audio file.`;
 if(policy.performer_consent_required&&(!draft.acceptedAt||!draft.subject.trim()||!draft.evidence.trim()))return 'Record the performer identity, permission evidence and explicit permission before creating.';
 return null;
}
