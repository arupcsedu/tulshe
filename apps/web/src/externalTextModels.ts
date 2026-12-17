import type {Capabilities,Capability} from '../../../sdk/typescript';

export const HOSTED_TEXT_PROVIDERS=[
 {id:'openai',label:'OpenAI',keyURL:'https://platform.openai.com/api-keys',billingURL:'https://platform.openai.com/settings/organization/billing/overview'},
 {id:'anthropic',label:'Claude (Anthropic)',keyURL:'https://platform.claude.com/settings/keys',billingURL:'https://platform.claude.com/settings/billing'},
 {id:'google',label:'Gemini (Google)',keyURL:'https://aistudio.google.com/api-keys',billingURL:'https://ai.google.dev/gemini-api/docs/billing'},
] as const;
export type HostedTextProviderID=typeof HOSTED_TEXT_PROVIDERS[number]['id'];
export const SETUP_PROVIDER_PREFIX='setup-provider:';
export function setupTextProvider(value:string):HostedTextProviderID|null {
 if(!value.startsWith(SETUP_PROVIDER_PREFIX))return null;
 return HOSTED_TEXT_PROVIDERS.find(provider=>provider.id===value.slice(SETUP_PROVIDER_PREFIX.length))?.id??null;
}
export function hostedTextProvider(capability:Capability):HostedTextProviderID|null {
 return capability.mode==='text'&&capability.external===true
  ?HOSTED_TEXT_PROVIDERS.find(provider=>provider.id===capability.provider)?.id??null:null;
}
export function hostedTextChoices(feed:Capabilities|null,eligible:Capability[]):Capability[] {
 const routes:Record<HostedTextProviderID,string>={openai:'live-provider-text-openai',anthropic:'live-provider-text-anthropic',google:'live-provider-text-gemini'};
 const configured=(feed?.capabilities??[]).filter(capability=>{
  const provider=hostedTextProvider(capability);
  return provider!==null&&capability.route===routes[provider]&&capability.inputs?.includes('text')===true&&capability.outputs?.includes('text')===true;
 });
 return [...new Map([...eligible.filter(capability=>capability.mode==='text'&&capability.external===true),...configured].map(capability=>[capability.id,capability])).values()];
}
export function hostedTextOptionLabel(capability:Capability):string {
 const provider=HOSTED_TEXT_PROVIDERS.find(provider=>provider.id===hostedTextProvider(capability));
 const name=capability.name||capability.model_id;
 const unavailable=capability.available===false||capability.readiness==='blocked';
 return `${provider?provider.label+' · ':''}${name}${unavailable?' · unavailable: '+(capability.unavailable_reason??'Connection unavailable.'):''}`;
}
