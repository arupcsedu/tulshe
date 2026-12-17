import type {Capabilities,Capability} from '../../../sdk/typescript';
import {HOSTED_TEXT_PROVIDERS,SETUP_PROVIDER_PREFIX,hostedTextChoices,hostedTextProvider,hostedTextOptionLabel,type HostedTextProviderID} from './externalTextModels';
import './ExternalTextModels.css';

export function ExternalTextModelOptions({feed,eligible}:{feed:Capabilities|null;eligible:Capability[]}){
 if(!feed)return null;
 const choices=hostedTextChoices(feed,eligible);
 return <optgroup label="Hosted models">
  {HOSTED_TEXT_PROVIDERS.map(provider=>{
   const models=choices.filter(capability=>hostedTextProvider(capability)===provider.id);
   return models.length?models.map(capability=><option key={capability.id} value={capability.id} title={capability.unavailable_reason??undefined} disabled={capability.available===false||capability.readiness==='blocked'}>{hostedTextOptionLabel(capability)}</option>)
    :<option key={provider.id} value={SETUP_PROVIDER_PREFIX+provider.id}>{provider.label} · setup required</option>;
  })}
  {choices.filter(capability=>hostedTextProvider(capability)===null).map(capability=><option key={capability.id} value={capability.id} title={capability.unavailable_reason??undefined} disabled={capability.available===false||capability.readiness==='blocked'}>{hostedTextOptionLabel(capability)}</option>)}
 </optgroup>;
}
export default function ExternalTextModels({providerID,onClose}:{providerID:HostedTextProviderID;onClose:()=>void}){
 const provider=HOSTED_TEXT_PROVIDERS.find(provider=>provider.id===providerID)!;
 return <div className="external-text-setup">
  <p>This server has no configured {provider.label} text model. Your draft and selected model are preserved.</p>
  <ol>
   <li>Create or sign in to your provider API account and <a href={provider.keyURL} target="_blank" rel="noopener noreferrer">create an API key</a>.</li>
   <li>Ask the server administrator to store the key securely and configure an approved model.</li>
   <li>Refresh this page after configuration. Choose the model and approve sharing before sending.</li>
  </ol>
  <p>Keys stay on the server. Do not paste API keys into a chat prompt.</p>
  <p>A paid chat subscription is not required for API access. API calls may incur separate charges; free tiers, credits and subscription benefits vary by account. <a href={provider.billingURL} target="_blank" rel="noopener noreferrer">Check provider API billing</a>.</p>
  <p className="fine-print">Tulshe workspace credits and provider API billing are separate. Auto continues to use local models.</p>
  <button type="button" className="primary-button" onClick={onClose}>Got it</button>
 </div>;
}
