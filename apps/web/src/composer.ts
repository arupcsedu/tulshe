import type {Capabilities, Capability, Quote} from '../../../sdk/typescript';
import {DOCUMENT_ROUTE,documentAttachmentError} from './workspaceDocuments';
import {retentionDays,availabilityInstant,quotedDocumentDeadline} from './availability';
import {quoteExpired} from './state';

export type CreationType = 'text' | 'music' | 'image' | 'video' | 'research';
export type Difficulty = 'simple' | 'standard' | 'advanced';

export function creationType(mode: string): CreationType {
  if (['song', 'speech', 'effects'].includes(mode)) return 'music';
  if (['research_brief', 'deep_research'].includes(mode)) return 'research';
  return mode === 'image' ? 'image' : mode === 'video' ? 'video' : 'text';
}

export function composerModel(feed: Capabilities | null, type: CreationType, difficulty: Difficulty, choice: string,hasResearchFiles=false) {
  const task = type === 'music' ? 'song' : type;
  const routes=type==='research'&&hasResearchFiles?feed?.routing?.document_auto_routes:feed?.routing?.auto_routes;
  const route = routes?.find(item => item.mode_group === type && item.task_type === task && item.difficulty === difficulty);
  const id = choice === 'auto' ? route?.capability_id : choice;
  const candidate = feed?.capabilities.find(item => item.id === id && creationType(item.mode) === type);
  const capability = choice === 'auto' && (route?.available !== true || candidate?.external === true || candidate?.available === false || candidate?.readiness === 'blocked') ? undefined : candidate;
  return {capability, route: choice === 'auto' ? route : undefined};
}

function canonicalValue(value:unknown):unknown {
  if (Array.isArray(value)) return value.map(canonicalValue);
  if (value && typeof value==='object') return Object.fromEntries(Object.entries(value).sort(([left],[right])=>left.localeCompare(right)).map(([key,item])=>[key,canonicalValue(item)]));
  return value;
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
    sameSourcePolicy && sameDocuments && sameRetention && quote.max_credits === capability.price_credits && (!priceVersion || quote.price_version === priceVersion) &&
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

export function supportsImageReferences(capability?: Capability): boolean {
  return capability?.supports_reference_images === true && capability.inputs?.includes('image') === true;
}
export function supportsPromptFiles(capability?:Capability,parameters:Record<string,unknown>={}):boolean {
  if(parameters.tool_preset!==undefined)return false;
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
    if(key==='output_preset'||key==='tool_preset'||parameters[key]!==undefined&&parameters[key]!==null)continue;
    const spec=value&&typeof value==='object'?value as Record<string,unknown>:{};
    const displayed=spec.default??(Array.isArray(spec.enum)?spec.enum[0]:undefined);
    if(displayed!==undefined&&displayed!==null)resolved[key]=displayed;
  }
  return resolved;
}
export function validateCreationParameters(capability: Capability | undefined, parameters: Record<string,unknown>): string | null {
  if (!capability) return 'Choose an available model.';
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
export function imageInputError(capability: Capability | undefined, assets: {mime_type:string;state:string}[]): string | null {
  if (!assets.length) return null;
  if (!supportsImageReferences(capability)) return 'This image model supports text prompts only. Remove attached files to create an image.';
  if (assets.some(asset=>!['image/png','image/jpeg'].includes(asset.mime_type))) return 'Choose a supported PNG or JPEG reference image.';
  if (assets.some(asset=>asset.state!=='ready')) return 'Wait until reference images pass validation.';
  return null;
}
