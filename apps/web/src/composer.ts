import type {Asset, Capabilities, Capability, Quote} from '../../../sdk/typescript';
import {DOCUMENT_ROUTE,documentAttachmentError} from './workspaceDocuments';
import {retentionDays,availabilityInstant,quotedDocumentDeadline} from './availability';
import {quoteExpired} from './state';
import {canPrepare} from './modelPreparation';
import {hasVideoFormats,videoFormatParameters,videoFormatError} from './videoFormats';

export type CreationType = 'text' | 'music' | 'image' | 'video' | 'research';
export type Difficulty = 'simple' | 'standard' | 'advanced';
export function creationTask(mode:string) {
 if(['research_brief','deep_research'].includes(mode))return 'research' as const;
 return ['text','image','song','speech','effects','video'].includes(mode)?mode as 'text'|'image'|'song'|'speech'|'effects'|'video':undefined;
}
export const defaultTask=(type:CreationType)=>type==='music'?'song' as const:type;

export function creationType(mode: string): CreationType {
  if (['song', 'speech', 'effects'].includes(mode)) return 'music';
  if (['research_brief', 'deep_research'].includes(mode)) return 'research';
  return mode === 'image' ? 'image' : mode === 'video' ? 'video' : 'text';
}

export function composerModel(feed: Capabilities | null, type: CreationType, difficulty: Difficulty, choice: string,hasResearchFiles=false,hasImageReference=false) {
  const task = defaultTask(type);
  const routes=type==='image'&&hasImageReference?feed?.routing?.image_reference_auto_routes:type==='research'&&hasResearchFiles?feed?.routing?.document_auto_routes:feed?.routing?.auto_routes;
  const route = routes?.find(item => item.mode_group === type && item.task_type === task && item.difficulty === difficulty);
  const id = choice === 'auto' ? route?.capability_id : choice;
  const candidate = feed?.capabilities.find(item => item.id === id && creationTask(item.mode)!==undefined && creationType(item.mode) === type);
  const output={text:'text',image:'image',song:'audio',speech:'audio',effects:'audio',video:'video',research:'report'}[task];
  const policy=candidate?.conditioning;
  const story=task==='video'&&candidate?.route==='native-story-video'&&['video-ltx25','video-wan22'].includes(candidate.id)
    &&policy?.target===(candidate.id==='video-ltx25'?'ltx25-story':'wan22-ti2v')&&policy.reference_image==='optional'&&policy.master_audio==='optional'&&policy.performer_consent_required===false;
  const compatible=candidate&&creationTask(candidate.mode)===task&&(candidate.outputs?.includes(output)||candidate.outputs===undefined&&candidate.environment_profile==='cpu-dev')
    &&candidate.external!==true&&(type==='image'&&hasImageReference?isSingleReferenceImage(candidate):candidate.auto_eligible!==false&&(story||!candidate.conditioning&&!candidate.supports_reference_images));
  const ready=route?.available===true&&candidate?.available===true&&['dev_ready','staging_qualified','production_eligible'].includes(candidate.readiness??'');
  const cold=route?.available===false&&canPrepare(candidate);
  const sourceCompatible=type!=='image'||!hasImageReference||isSingleReferenceImage(candidate)||isPairImage(candidate);
  const capability = !sourceCompatible||choice === 'auto' && (!compatible||!ready&&!cold) ? undefined : candidate;
  return {capability, route: choice === 'auto' ? route : undefined};
}

function canonicalValue(value:unknown):unknown {
  if (Array.isArray(value)) return value.map(canonicalValue);
  if (value && typeof value==='object') return Object.fromEntries(Object.entries(value).sort(([left],[right])=>left.localeCompare(right)).map(([key,item])=>[key,canonicalValue(item)]));
  return value;
}

export function providerConsentTerms(capability:Capability|undefined):string {
 return JSON.stringify(canonicalValue({id:capability?.id,model_id:capability?.model_id,route:capability?.route,release_id:capability?.release_id,
  provider:capability?.provider,profile_id:capability?.provider_profile_id,profile_digest:capability?.provider_profile_digest,
  details:capability?.provider_details,data_handling_terms:capability?.data_handling_terms}));
}
export function sameProviderTransferTerms(quote:Quote,capability:Capability):boolean {
 if(['provider_profile_id','provider_profile_digest'].some(key=>(quote[key as keyof Quote]??'')!==(capability[key as keyof Capability]??'')))return false;
 if(capability.external!==true)return true;
 if(capability.route.startsWith('live-provider-text-')&&(!capability.provider_profile_id||!/^[a-f0-9]{64}$/.test(capability.provider_profile_digest??'')))return false;
 const details=capability.provider_details??{},consent=quote.consent;
 return quote.model_id===capability.model_id&&quote.route===capability.route&&quote.release_id===capability.release_id
  &&JSON.stringify(canonicalValue(quote.provider_details??{}))===JSON.stringify(canonicalValue(details))
  &&consent?.accepted===true&&consent.provider===capability.provider&&consent.region===String(details.region??'')
  &&consent.policy_version===String(details.policy_version??'')&&consent.retention_policy===String(details.retention??details.retention_policy??'');
}

export function sameDisplayedTerms(quote: Quote, capability: Capability, priceVersion?: string,routingVersion?:string): boolean {
  const sourcePins = ['pipeline_release_id','pipeline_digest','profile_id','profile_sha256','verifier','source_relation_policy'] as const;
  const sameSourcePolicy = sourcePins.every(key => quote.research_web_pins?.[key] === capability.research_web_pins?.[key]);
  const sameDocuments=JSON.stringify(canonicalValue(quote.research_document_pins??null))===JSON.stringify(canonicalValue(capability.research_document_pins??null));
  const actualRetention=retentionDays(quote.retention_days),shownRetention=retentionDays(capability.retention_days);
  const sameRetention=actualRetention!==null&&actualRetention===shownRetention||quote.retention_days===undefined&&capability.retention_days===undefined;
  const outputProfile=quote.output_profile;
  const toolProfile=quote.tool_profile;
  if(toolProfile&&outputProfile)return false;
  if(quote.parameters?.tool_preset!==undefined&&(!toolProfile||quote.parameters.tool_preset!==toolProfile.preset_id))return false;
  if(toolProfile&&(quote.parameters?.tool_preset!==toolProfile.preset_id||quote.parameters?.output_preset!==undefined
    ||toolProfile.model_id!==quote.model_id||toolProfile.release_id!==quote.release_id))return false;
  if(!!toolProfile!==!!quote.tool_profile_sha256)return false;
  const toolPreset=toolProfile?capability.tool_presets?.find(preset=>preset.preset_id===toolProfile.preset_id
    &&preset.tool_profile_sha256===quote.tool_profile_sha256&&preset.tool_name===toolProfile.tool_name
    &&preset.tool_schema_sha256===toolProfile.tool_schema_sha256&&preset.final_schema_sha256===toolProfile.final_schema_sha256
    &&preset.budget_policy_sha256===toolProfile.budget_policy_sha256):undefined;
  if(toolProfile&&!toolPreset)return false;
  if(quote.parameters?.output_preset!==undefined&&(!outputProfile||quote.parameters.output_preset!==outputProfile.preset_id))return false;
  if(outputProfile&&quote.parameters?.output_preset!==outputProfile.preset_id)return false;
  if(outputProfile&&(outputProfile.model_id!==quote.model_id||outputProfile.release_id!==quote.release_id))return false;
  const outputPreset=outputProfile?capability.output_presets?.find(preset=>preset.preset_id===outputProfile.preset_id&&preset.schema_sha256===outputProfile.schema_sha256):undefined;
  if(outputProfile&&!outputPreset)return false;
  const cancelTerms=toolPreset?.cancel_terms??outputPreset?.cancel_terms??capability.cancel_terms;
  const partialTerms=toolPreset?.partial_terms??outputPreset?.partial_terms??capability.partial_terms;
  return quote.capability_id === capability.id && quote.model_id === capability.model_id &&
    quote.route === capability.route && quote.release_id === capability.release_id &&
    JSON.stringify(canonicalValue(quote.limits??{}))===JSON.stringify(canonicalValue(capability.limits??{})) &&
    (quote.conditioning_adapter_digest??'')===(capability.conditioning_adapter_digest??capability.conditioning?.adapter_digest??'') &&
    ['cache_profile_id','cache_profile_digest','deployment_cell_id','text_profile_sha256'].every(key=>(quote[key as keyof Quote]??'')===(capability[key as keyof Capability]??'')) &&
    sameProviderTransferTerms(quote,capability) && sameSourcePolicy && sameDocuments && sameRetention && quote.max_credits === capability.price_credits && (!priceVersion || quote.price_version === priceVersion) &&
    (!cancelTerms || quote.cancel_terms === cancelTerms) &&
    (!partialTerms || quote.partial_terms === partialTerms) && (quote.data_handling_terms??'')===(capability.data_handling_terms??'') && (!routingVersion || quote.routing?.version === routingVersion);
}

export interface PreparedCreation {
  quote: Quote;
  key: string;
  phase: 'ready' | 'submitting' | 'uncertain';
}

export function preparedAvailabilityValid(quote:Quote,now=Date.now(),capability?:Capability):boolean{
 if(retentionDays(quote.retention_days)===null)return quote.retention_days===undefined&&quote.route!==DOCUMENT_ROUTE
  &&capability?.id===quote.capability_id&&capability.route===quote.route&&capability.retention_days===undefined;
 if(quote.route!==DOCUMENT_ROUTE)return true;
 const deadline=availabilityInstant(quotedDocumentDeadline(quote));
 return deadline!==null&&Number.isSafeInteger(now)&&deadline>BigInt(now)*1000n;
}

export function preparedNeedsRefresh(prepared:PreparedCreation,now=Date.now(),capability?:Capability):boolean{
 return prepared.phase==='ready'&&(quoteExpired(prepared.quote,now)||!preparedAvailabilityValid(prepared.quote,now,capability));
}

export function restoreCreation(value: string | null, workspace: string): PreparedCreation | null {
  try {
    const stored = JSON.parse(value ?? 'null');
    if (!stored || stored.quote?.workspace_id !== workspace || typeof stored.quote?.id !== 'string' ||
        typeof stored.key !== 'string' || !['ready', 'submitting', 'uncertain'].includes(stored.phase)) return null;
    // A reload after dispatch does not establish whether the server admitted it.
    return {...stored, phase: stored.phase === 'submitting' ? 'uncertain' : stored.phase};
  } catch { return null; }
}

export function isSingleReferenceImage(capability?:Capability):boolean {
 const policy=capability?.conditioning;
 return capability?.id==='image-flux-klein-edit'&&capability.route==='native-diffusers-image'&&capability.mode==='image'
  &&capability.external!==true&&capability.inputs?.includes('text')===true&&capability.inputs?.includes('image')===true
  &&capability.outputs?.includes('image')===true&&capability.supports_reference_images===true
  &&policy?.target==='flux2-klein-reference'&&policy.reference_image==='required'&&policy.master_audio==='unsupported'
  &&policy.performer_consent_required===false&&policy.model_conditions_on_audio===false;
}
export function singleReferenceImageModel(feed:Capabilities|null):Capability|undefined {
 return feed?.capabilities.find(cap=>isSingleReferenceImage(cap)&&(cap.available===true&&cap.readiness!=='blocked'||canPrepare(cap)));
}
export function singleImageReferenceError(capability:Capability|undefined,referenceID:string):string|null {
 if(!referenceID||isSingleReferenceImage(capability)||isPairImage(capability))return null;
 return 'This draft includes a reference image. Choose Auto or a compatible reference-image model, or remove the reference before creating.';
}
export function supportsImageReferences(capability?: Capability): boolean {
  return capability?.supports_reference_images === true && capability.inputs?.includes('image') === true;
}
const PAIR_ID='image-flux-klein-pair-edit',PAIR_ROUTE='native-diffusers-pair-image';
export function isPairImage(capability?:Capability):boolean {
  return capability?.id===PAIR_ID&&capability.route===PAIR_ROUTE&&capability.mode==='image'&&!capability.conditioning;
}
function isPairQuote(quote?:Quote):boolean {
  return quote?.capability_id===PAIR_ID&&quote.route===PAIR_ROUTE&&quote.mode==='image';
}
export function pairSubmissionRecovery(prepared:PreparedCreation|null):boolean {
  return prepared?.phase==='uncertain'&&isPairQuote(prepared.quote);
}
export function restoredPairAssetIDs(prepared:PreparedCreation|null):string[]|null {
  if(!prepared||!isPairQuote(prepared.quote))return null;
  const ids=prepared.quote.input?.asset_ids;
  return Array.isArray(ids)?ids.filter((id):id is string=>typeof id==='string').slice(0,20):[];
}
type ImagePromptAsset={mime_type:string;state:string}&Partial<Pick<Asset,'id'|'workspace_id'|'project_id'|'size_bytes'|'sha256'|'expires_at'|'technical'|'manifest'>>;
function referenceDimension(asset:ImagePromptAsset,key:'width'|'height'):unknown {
  return asset.technical?.[key]??asset.manifest?.[key];
}
export function imageReferenceLabel(capability:Capability|undefined,index:number,filename:string):string {
  return isPairImage(capability)?`Reference ${index+1}: ${filename}`:filename;
}
export function pairUploadError(capability:Capability|undefined,assets:ImagePromptAsset[],file:{type:string;size:number},resumeID?:string):string|null {
  if(!isPairImage(capability))return null;
  const other=assets.filter(asset=>!resumeID||asset.id!==resumeID);
  if(other.length>=2)return 'Two reference images are already attached. Remove one before adding another.';
  if(!['image/png','image/jpeg'].includes(file.type))return 'Choose a PNG or JPEG reference image.';
  if(!Number.isSafeInteger(file.size)||file.size<1||file.size>10*1024**2)return 'Each reference image must be at most 10 MiB.';
  if(other.reduce((sum,asset)=>sum+(asset.size_bytes??0),0)+file.size>20*1024**2)return 'The two reference images must total at most 20 MiB.';
  return null;
}
export function samePairInputs(quote:Quote,assets:Asset[]):boolean {
  if(quote.capability_id!==PAIR_ID&&quote.route!==PAIR_ROUTE)return true;
  if(!isPairQuote(quote)||assets.length!==2)return false;
  const refs=quote.conditioning_refs as unknown;
  if(!refs||typeof refs!=='object'||Array.isArray(refs)||Object.keys(refs).length!==1||!('references' in refs))return false;
  const values=refs.references;
  if(!Array.isArray(values)||values.length!==2||!Array.isArray(quote.input.asset_ids)||quote.input.asset_ids.length!==2)return false;
  if(assets[0].id===assets[1].id||assets[0].sha256===assets[1].sha256)return false;
  let pixels=0;
  for(let index=0;index<2;index++) {
    const ref=values[index] as Record<string,unknown>|null,asset=assets[index];
    if(!ref||typeof ref!=='object'||Array.isArray(ref)||Object.keys(ref).sort().join(',')!=='asset_id,expires_at,height,mime_type,project_id,sha256,size_bytes,width,workspace_id')return false;
    if(quote.input.asset_ids[index]!==asset.id||ref.asset_id!==asset.id||ref.sha256!==asset.sha256
      ||ref.workspace_id!==quote.workspace_id||asset.workspace_id!==quote.workspace_id
      ||ref.project_id!==quote.project_id||asset.project_id!==quote.project_id
      ||ref.mime_type!==asset.mime_type||!['image/png','image/jpeg'].includes(asset.mime_type)
      ||ref.size_bytes!==asset.size_bytes||!Number.isSafeInteger(asset.size_bytes)||asset.size_bytes<1||asset.size_bytes>10*1024**2)return false;
    for(const key of ['width','height'] as const) {
      const value=ref[key],known=referenceDimension(asset,key);
      if(typeof value!=='number'||!Number.isSafeInteger(value)||value<32||value>1024||value%32)return false;
      if(known!==undefined&&known!==null&&known!==value)return false;
    }
    const expiry=availabilityInstant(ref.expires_at),shown=availabilityInstant(asset.expires_at);
    if(expiry===null||shown===null||expiry!==shown)return false;
    pixels+=(ref.width as number)*(ref.height as number);
  }
  return pixels<=1048576;
}
export function supportsPromptFiles(capability?:Capability,parameters:Record<string,unknown>={}):boolean {
  if(parameters.tool_preset!==undefined)return false;
 if(capability?.mode==='text'&&capability.external===true&&capability.route.startsWith('live-provider-text-'))return false;
  if(capability&&['research_brief','deep_research'].includes(capability.mode))return capability.route===DOCUMENT_ROUTE;
  if(capability?.mode==='text'&&['native-vllm-text','native-sglang-text','native-dedicated-text','trained-smollm-cpu','trained-private-smollm-cpu','native-sglang-text-64k-bf16'].includes(capability.route))return false;
  return !(capability?.mode==='video' && !capability.conditioning && capability.inputs?.length===1 && capability.inputs[0]==='text');
}
export function promptFileError(capability:Capability|undefined,assets:unknown[],parameters:Record<string,unknown>={}):string|null {
  return documentAttachmentError(capability,assets)??(assets.length&&!supportsPromptFiles(capability,parameters)?'This model accepts text prompts only. Remove attached files before creating.':null);
}
export function creationParameters(capability:Capability|undefined,parameters:Record<string,unknown>):Record<string,unknown> {
  const resolved={...parameters};
  for(const [key,value] of Object.entries(capability?.parameters??{})) {
    // Response formats and tools have separate opt-in controls whose empty
    // choice must remain plain text rather than selecting their first enum.
    if(key==='output_preset'||key==='tool_preset'||hasVideoFormats(capability)&&['width','height'].includes(key)||parameters[key]!==undefined&&parameters[key]!==null)continue;
    const spec=value&&typeof value==='object'?value as Record<string,unknown>:{};
    const displayed=spec.default??(Array.isArray(spec.enum)?spec.enum[0]:undefined);
    if(displayed!==undefined&&displayed!==null)resolved[key]=displayed;
  }
  return videoFormatParameters(capability,resolved);
}
export function videoDurationOptions(capability:Capability|undefined):number[] {
 if(capability?.mode!=='video')return [];
 const spec=capability.parameters?.duration_seconds as Record<string,unknown>|undefined;
 if(spec?.type!=='integer')return [];
 if(Array.isArray(spec.enum))return spec.enum.filter((value):value is number=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=1&&value<=30);
 if(typeof spec.minimum!=='number'||typeof spec.maximum!=='number'||!Number.isSafeInteger(spec.minimum)||!Number.isSafeInteger(spec.maximum)||spec.minimum<1||spec.minimum>spec.maximum)return [];
 const minimum=spec.minimum,maximum=Math.min(30,spec.maximum);
 return Array.from({length:Math.max(0,maximum-minimum+1)},(_,index)=>minimum+index).filter(value=>typeof spec.multipleOf!=='number'||value%spec.multipleOf===0);
}
export function preparationParameterTerms(capability:Capability|undefined,parameters:Record<string,unknown>):unknown {
 const values=creationParameters(capability,parameters);
 // A cold plain-text model can advertise optional formats/tools only after
 // loading. Their appearance does not alter a request that keeps them off.
 // Defaults, bounds and metadata for every parameter actually sent do bind.
 return canonicalValue({values,specifications:Object.fromEntries(Object.keys(values).map(key=>[key,capability?.parameters?.[key]])),
  output_preset:values.output_preset===undefined?undefined:capability?.output_presets?.find(preset=>preset.preset_id===values.output_preset),
  tool_preset:values.tool_preset===undefined?undefined:capability?.tool_presets?.find(preset=>preset.preset_id===values.tool_preset)});
}
export function validateCreationParameters(capability: Capability | undefined, parameters: Record<string,unknown>): string | null {
  if (!capability) return 'Choose an available model.';
  const formatError=videoFormatError(capability,parameters);if(formatError)return formatError;
  if(parameters.tool_preset!==undefined&&parameters.output_preset!==undefined)return 'Choose either a calculator or a response format.';
  if(parameters.tool_preset!==undefined){
    if(!capability.tool_presets?.some(preset=>preset.preset_id===parameters.tool_preset))return 'This calculator is no longer available. Turn it off or choose another compatible model.';
    const limit=parameters.max_output_tokens??512;
    if(typeof limit!=='number'||!Number.isInteger(limit)||limit<512||limit>2000)return 'Calculator output tokens must be a whole number from 512 to 2000.';
  }
  for (const [key,value] of Object.entries(parameters)) {
    if(key==='output_preset'&&!capability.output_presets?.some(preset=>preset.preset_id===value))return 'This output preset is no longer available. Choose plain text or another compatible model.';
    const spec=capability.parameters[key] as Record<string,unknown>|undefined;
    if (!spec) return `The selected model does not support ${key.replaceAll('_',' ')}.`;
    const title=String(spec.title??key.replaceAll('_',' '));
    if (Array.isArray(spec.enum)&&!spec.enum.includes(value)) return `Choose an allowed ${title.toLowerCase()}.`;
    if (spec.type==='integer'||spec.type==='number') {
      if (typeof value!=='number'||!Number.isFinite(value)||(spec.type==='integer'&&!Number.isInteger(value))) return `${title} must be ${spec.type==='integer'?'a whole number':'a number'}.`;
      if (typeof spec.minimum==='number'&&value<spec.minimum) return `${title} must be at least ${spec.minimum}.`;
      if (typeof spec.maximum==='number'&&value>spec.maximum) return `${title} must be at most ${spec.maximum}.`;
      if (typeof spec.multipleOf==='number'&&Math.abs(value/spec.multipleOf-Math.round(value/spec.multipleOf))>1e-8) return `${title} must be a multiple of ${spec.multipleOf}.`;
    }
  }
  return null;
}
export function imageInputError(capability: Capability | undefined, assets: ImagePromptAsset[],scope:{projectID?:string;workspaceID?:string;now?:number}={}): string | null {
  if(capability?.id===PAIR_ID) {
    if(!isPairImage(capability)||!supportsImageReferences(capability))return 'The two-reference model changed. Refresh models before creating.';
    if(assets.length!==2)return 'Attach exactly two reference images, in the order you want the model to use them.';
    if(assets.some(asset=>!['image/png','image/jpeg'].includes(asset.mime_type)))return 'Choose two PNG or JPEG reference images.';
    if(assets.some(asset=>asset.state!=='ready'))return 'Wait until both reference images pass validation.';
    if(assets.some(asset=>typeof asset.id!=='string'||!asset.id||typeof asset.sha256!=='string'||!/^[a-f0-9]{64}$/.test(asset.sha256)))return 'Refresh the two validated reference images before creating.';
    if(assets[0].id===assets[1].id||assets[0].sha256===assets[1].sha256)return 'Choose two distinct original reference images.';
    const project=scope.projectID??assets[0].project_id,workspace=scope.workspaceID??assets[0].workspace_id;
    if(!project||!workspace||assets.some(asset=>asset.project_id!==project||asset.workspace_id!==workspace))return 'Both reference images must belong to the current workspace and project.';
    if(assets.some(asset=>typeof asset.size_bytes!=='number'||!Number.isSafeInteger(asset.size_bytes)||asset.size_bytes<1||asset.size_bytes>10*1024**2))return 'Each reference image must be at most 10 MiB.';
    if(assets.reduce((sum,asset)=>sum+(asset.size_bytes??0),0)>20*1024**2)return 'The two reference images must total at most 20 MiB.';
    let pixels=0;
    for(const asset of assets) {
      const width=referenceDimension(asset,'width'),height=referenceDimension(asset,'height');
      for(const value of [width,height])if(value!==undefined&&value!==null&&(typeof value!=='number'||!Number.isSafeInteger(value)||value<32||value>1024||value%32))return 'Reference sides must be 32–1024 pixels in multiples of 32.';
      if(typeof width==='number'&&typeof height==='number')pixels+=width*height;
      if(asset.expires_at!==undefined&&asset.expires_at!==null) {
        const expiry=availabilityInstant(asset.expires_at),instant=scope.now??Date.now();
        if(expiry===null||!Number.isSafeInteger(instant)||expiry<=BigInt(instant)*1000n)return 'A reference image expired. Choose two current images.';
      }
    }
    return pixels>1048576?'The two references must total at most 1,048,576 pixels.':null;
  }
  if (!assets.length) return null;
  if (!supportsImageReferences(capability)) return 'This image model supports text prompts only. Remove attached files to create an image.';
  if (assets.some(asset=>!['image/png','image/jpeg'].includes(asset.mime_type))) return 'Choose a supported PNG or JPEG reference image.';
  if (assets.some(asset=>asset.state!=='ready')) return 'Wait until reference images pass validation.';
  return null;
}
