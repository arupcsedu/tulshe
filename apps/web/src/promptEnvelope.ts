import type {Capability} from './types';
const CAPABILITY='text-qwen38-27b-64k-bf16',ROUTE='native-sglang-text-64k-bf16';
export function isLongContext(capability:Capability|undefined):boolean {
 return capability?.id===CAPABILITY&&capability.route===ROUTE&&capability.environment_profile==='gpu-staging-64k-bf16'&&capability.limits?.max_prompt_utf16_units===262144&&capability.limits?.max_prompt_utf8_bytes===262144;
}
export function promptMaxLength(capability:Capability|undefined):number{return isLongContext(capability)?262144:32000;}
export function promptEnvelopeError(capability:Capability|undefined,prompt:string):string|null {
 // textarea.length uses UTF-16 units. Server legacy limits count Unicode codepoints.
 const maximum=promptMaxLength(capability),bytes=new TextEncoder().encode(prompt).byteLength;
 if(prompt.length>maximum||bytes>(isLongContext(capability)?262144:131072))return 'This prompt exceeds the selected model’s text input limit.';
 // TextEncoder replaces lone surrogates; never silently send a different prompt.
 if(Array.from(prompt).some(character=>character.length===1&&character.charCodeAt(0)>=0xd800&&character.charCodeAt(0)<=0xdfff))return 'Enter valid Unicode text.';
 return null;
}
