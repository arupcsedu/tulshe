import {expect,it} from 'vitest';
import type {Capabilities,Capability,Quote} from '../../../sdk/typescript';
import feed from '../../../contracts/fixtures/capabilities.json';
import baseQuote from '../../../contracts/fixtures/quote.json';
import {HOSTED_TEXT_PROVIDERS,setupTextProvider,hostedTextChoices,hostedTextProvider} from '../src/externalTextModels';
import {composerModel,providerConsentTerms,sameProviderTransferTerms,sameDisplayedTerms,promptFileError} from '../src/composer';
import {modelChoices} from '../src/modelChoices';

const local={...feed.capabilities[0],id:'local-text',mode:'text',route:'native-vllm-text',environment_profile:'gpu-staging',available:true,readiness:'dev_ready',inputs:['text'],outputs:['text']} as Capability;
const capability=(provider='openai'):Capability=>({...local,id:'operator-'+provider,model_id:'synthetic-approved-'+provider,route:'live-provider-text-'+(provider==='google'?'gemini':provider),external:true,auto_eligible:false,provider,provider_profile_id:'profile-'+provider,provider_profile_digest:'a'.repeat(64),provider_details:{id:provider,name:provider,region:'reviewed-region',policy_version:'reviewed-v1',retention:'reviewed-retention',retention_policy:'reviewed-retention',currency:'USD',max_spend_minor:10},environment_profile:'provider-staging',paid_only:true});
const quote=(cap:Capability):Quote=>({...baseQuote,capability_id:cap.id,model_id:cap.model_id,route:cap.route,mode:cap.mode,release_id:cap.release_id,max_credits:cap.price_credits,limits:cap.limits??{},retention_days:cap.retention_days,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,provider_profile_id:cap.provider_profile_id,provider_profile_digest:cap.provider_profile_digest,provider_details:cap.provider_details,consent:{accepted:true,provider:cap.provider!,region:String(cap.provider_details!.region),policy_version:String(cap.provider_details!.policy_version),retention_policy:String(cap.provider_details!.retention)}} as Quote);
const catalog=(caps:Capability[]):Capabilities=>({...feed,deployment_profile:'two-a100',capabilities:caps,routing:{...feed.routing,auto_routes:feed.routing.auto_routes.map(route=>route.mode_group==='text'?{...route,capability_id:local.id,available:true}:route)}}) as Capabilities;

it('exposes only three provider setup actions and never invents a model ID',()=>{
 expect(HOSTED_TEXT_PROVIDERS.map(provider=>provider.id)).toEqual(['openai','anthropic','google']);
 expect(hostedTextChoices(catalog([local]),[local])).toEqual([]);
 for(const provider of HOSTED_TEXT_PROVIDERS)expect(setupTextProvider('setup-provider:'+provider.id)).toBe(provider.id);
 for(const value of ['openai','setup-provider:unknown','setup-provider:google:extra','setup-provider:OpenAI'])expect(setupTextProvider(value)).toBeNull();
});
it('keeps configured hosted text visible in a two-A100 catalog while keeping Auto local',()=>{
 const hosted=HOSTED_TEXT_PROVIDERS.map(provider=>capability(provider.id)),payload=catalog([local,...hosted]);
 expect(modelChoices(payload,'text').map(cap=>cap.id)).toEqual([local.id,...hosted.map(cap=>cap.id)]);
 expect(composerModel(payload,'text','standard','auto').capability?.id).toBe(local.id);
 const bad={...payload,routing:{...payload.routing!,auto_routes:payload.routing!.auto_routes.map(route=>route.mode_group==='text'?{...route,capability_id:hosted[0].id}:route)}};
 expect(composerModel(bad,'text','standard','auto').capability).toBeUndefined();
 expect(hostedTextChoices(payload,modelChoices(payload,'text'))).toEqual(hosted);
 expect(hostedTextProvider({...hosted[0],mode:'video'})).toBeNull();
 expect(hostedTextChoices(catalog([local,{...hosted[0],mode:'video'}]),[local])).toEqual([]);
});
it('shows a configured unavailable provider for its disclosed reason without pretending it can prepare locally',()=>{
 const blocked={...capability('anthropic'),available:false,readiness:'blocked' as const,unavailable_reason:'Purchased workspace credits are required.'};
 expect(modelChoices(catalog([local,blocked]),'text')).toEqual([local]);
 expect(hostedTextChoices(catalog([local,blocked]),[local])).toEqual([blocked]);
});
it('binds provider profile, destination, retention, ceiling and explicit consent to displayed terms',()=>{
 const cap=capability(),accepted=quote(cap);
 expect(sameDisplayedTerms(accepted,cap)).toBe(true);
 for(const change of [{provider_profile_id:'other'},{provider_profile_digest:'b'.repeat(64)},{provider_details:{...cap.provider_details,region:'other'}},{provider_details:{...cap.provider_details,retention:'other'}},{provider_details:{...cap.provider_details,max_spend_minor:20}},{consent:{...accepted.consent!,accepted:false}},{consent:{...accepted.consent!,provider:'anthropic'}},{consent:{...accepted.consent!,region:'other'}},{consent:{...accepted.consent!,retention_policy:'other'}}])expect(sameDisplayedTerms({...accepted,...change},cap)).toBe(false);
 expect(sameProviderTransferTerms({...accepted,max_credits:accepted.max_credits+1},cap)).toBe(true);
 const reordered={...cap,provider_details:Object.fromEntries(Object.entries(cap.provider_details!).reverse())};
 expect(providerConsentTerms(reordered)).toBe(providerConsentTerms(cap));
 expect(providerConsentTerms({...cap,provider_profile_digest:'b'.repeat(64)})).not.toBe(providerConsentTerms(cap));
});
it('blocks retained attachments for hosted text and preserves conventional live media consent terms',()=>{
 const cap=capability();expect(promptFileError(cap,[{id:'retained-file'}])).toContain('Remove attached files');
 expect(promptFileError(cap,[])).toBeNull();
 const media={...cap,mode:'video' as const,route:'live-provider-runway',provider:'runway'};
 expect(sameProviderTransferTerms(quote(media),media)).toBe(true);
});
