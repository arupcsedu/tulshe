import {describe,it,expect} from 'vitest';
import {composerModel,restoreCreation,sameDisplayedTerms,imageInputError,supportsImageReferences,creationParameters,videoDurationOptions,preparationParameterTerms,validateCreationParameters,supportsPromptFiles,promptFileError} from '../src/composer';
import type {Capabilities,Quote} from '../src/types';
import feed from '../../../contracts/fixtures/capabilities.json';
import quoteFixture from '../../../contracts/fixtures/quote.json';

const catalog=feed as Capabilities;
describe('task-based creation',()=>{
 it('takes automatic choices from server task and difficulty policy',()=>{
  expect(composerModel(catalog,'text','standard','auto').capability?.id).toBe('text-standard');
  expect(composerModel(catalog,'music','advanced','auto').capability?.id).toBe('song-standard');
  expect(composerModel(catalog,'video','simple','auto').capability?.id).toBe('video-draft');
  expect(composerModel(catalog,'video','advanced','auto').capability?.id).toBe('video-quality');
  expect(composerModel(catalog,'research','advanced','auto').capability?.id).toBe('research-deep');
 });
 it('keeps an explicit compatible model when difficulty changes',()=>{
  expect(composerModel(catalog,'research','advanced','research-brief').capability?.id).toBe('research-brief');
 });
 it('never substitutes a missing or incompatible explicit model',()=>{
  expect(composerModel(catalog,'text','standard','retired-model').capability).toBeUndefined();
  expect(composerModel(catalog,'text','standard','video-draft').capability).toBeUndefined();
 });
 it('does not guess Auto policy if the server has not supplied it',()=>{
  expect(composerModel({...catalog,routing:undefined},'text','standard','auto').capability).toBeUndefined();
 });
 it('retains only the advertised compatible cold Auto model for preparation',()=>{
  const base=catalog.capabilities[0];
  const cold={...base,id:'text-qwen35-9b',available:false,readiness:'blocked',environment_profile:'gpu-staging',route:'native-vllm-text',inputs:['text'],outputs:['text'],preparation:{available:true,profile_id:'qwen35-9b-plain-v1'}};
  const route={mode_group:'text',task_type:'text',difficulty:'standard',capability_id:cold.id,available:false,reason:'Load first',limitation:null};
  const feed={...catalog,capabilities:[cold],routing:{...catalog.routing!,auto_routes:[route]}} as Capabilities;
  expect(composerModel(feed,'text','standard','auto').capability?.id).toBe(cold.id);
  for(const change of [{preparation:undefined},{preparation:{available:true,profile_id:'wrong-profile'}},{outputs:['audio']},{external:true},{auto_eligible:false},{mode:'unrecognized'}]){
   expect(composerModel({...feed,capabilities:[{...cold,...change}]} as Capabilities,'text','standard','auto').capability).toBeUndefined();
  }
 });
 it('uses active native720 supplied by policy and refuses a song-to-speech substitution',()=>{
  const base=catalog.capabilities[0];
  const video={...base,id:'video-kandinsky-native720',mode:'video',outputs:['video'],inputs:['text'],auto_eligible:true};
  const route={mode_group:'video',task_type:'video',difficulty:'standard',capability_id:video.id,available:true,reason:'Native720',limitation:null};
  const feed={...catalog,capabilities:[video],routing:{...catalog.routing!,auto_routes:[route]}} as Capabilities;
  expect(composerModel(feed,'video','standard','auto').capability?.id).toBe(video.id);
  const speech={...base,id:'speech-qwen3-06b',mode:'speech',outputs:['audio']};
  const bad={...feed,capabilities:[speech],routing:{...feed.routing!,auto_routes:[{...route,mode_group:'music',task_type:'song',capability_id:speech.id}]}} as Capabilities;
  expect(composerModel(bad,'music','standard','auto').capability).toBeUndefined();
  expect(composerModel(bad,'music','standard',speech.id).capability?.id).toBe(speech.id);
 });
 it('stops before admission when visible model or credit terms change',()=>{
  const cap=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms} as Quote;
  expect(sameDisplayedTerms(quote,cap,quote.price_version)).toBe(true);
  for(const change of [{max_credits:999},{model_id:'other-model'},{release_id:'changed'},{route:'other'},{price_version:'other'},{cancel_terms:'different'},{data_handling_terms:'Changed data destination'}])
   expect(sameDisplayedTerms({...quote,...change},cap,quote.price_version)).toBe(false);
 });
 it('stops before admission when a dedicated cache namespace or signed profile changes',()=>{
  const base=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const cap={...base,cache_profile_id:'cache-a',cache_profile_digest:'a'.repeat(64),deployment_cell_id:'cell-a'};
  const quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,cache_profile_id:cap.cache_profile_id,cache_profile_digest:cap.cache_profile_digest,deployment_cell_id:cap.deployment_cell_id} as Quote;
  expect(sameDisplayedTerms(quote,cap,quote.price_version)).toBe(true);
  for(const key of ['cache_profile_id','cache_profile_digest','deployment_cell_id'])expect(sameDisplayedTerms({...quote,[key]:'changed'},cap,quote.price_version)).toBe(false);
 });
 it.each(['native-vllm-text','native-sglang-text','native-dedicated-text','trained-smollm-cpu','trained-private-smollm-cpu'])('keeps files out of the prompt-only text route %s',route=>{
  const base=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const model={...base,route};
  expect(supportsPromptFiles(model)).toBe(false);
  expect(promptFileError(model,[])).toBeNull();
  expect(promptFileError(model,[{id:'retained-file'}])).toContain('Remove attached files');
  expect(supportsPromptFiles(base)).toBe(true);
 });
 it('requires the displayed composite video components and output envelope to match the quote',()=>{
  const base=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const pins={base_checkpoint_digest:'a'.repeat(64),sr_checkpoint_digest:'b'.repeat(64),output_geometry:[1280,720]};
  const limits={max_execution_seconds:900,width:1280,height:720,component_pins:pins};
  const cap={...base,limits};
  const quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,limits:{component_pins:{output_geometry:[1280,720],sr_checkpoint_digest:pins.sr_checkpoint_digest,base_checkpoint_digest:pins.base_checkpoint_digest},height:720,width:1280,max_execution_seconds:900}} as Quote;
  expect(sameDisplayedTerms(quote,cap)).toBe(true);
  for(const changed of [
   {...limits,component_pins:{...pins,sr_checkpoint_digest:'c'.repeat(64)}},
   {...limits,component_pins:{...pins,extra_component:'d'.repeat(64)}},
   {...limits,component_pins:{base_checkpoint_digest:pins.base_checkpoint_digest}},
   {...limits,component_pins:undefined},
   {...limits,width:1920},
   {...limits,max_execution_seconds:901},
  ])expect(sameDisplayedTerms({...quote,limits:changed},cap)).toBe(false);
 });
 it('requires the displayed public text profile to remain bound to the quote',()=>{
  const base=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const cap={...base,text_profile_sha256:'a'.repeat(64)};
  const quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,text_profile_sha256:cap.text_profile_sha256} as Quote;
  expect(sameDisplayedTerms(quote,cap,quote.price_version)).toBe(true);
  expect(sameDisplayedTerms({...quote,text_profile_sha256:'b'.repeat(64)},cap)).toBe(false);
  expect(sameDisplayedTerms({...quote,text_profile_sha256:undefined},cap)).toBe(false);
  expect(sameDisplayedTerms(quote,{...cap,text_profile_sha256:undefined})).toBe(false);
 });
 it('blocks prompt files for a declared text-only video while preserving conditioned references and other tasks',()=>{
  const base=catalog.capabilities.find(item=>item.id==='video-draft')!;
  const textOnly={...base,mode:'video' as const,inputs:['text'],conditioning:undefined};
  expect(supportsPromptFiles(textOnly)).toBe(false);
  expect(promptFileError(textOnly,[])).toBeNull();
  expect(promptFileError(textOnly,[{id:'retained-file'}])).toContain('Remove attached files');
  expect(supportsPromptFiles({...textOnly,inputs:['text','image']})).toBe(true);
  expect(supportsPromptFiles({...textOnly,conditioning:{profile_id:'conditioned',reference_image:'required',master_audio:'optional',performer_consent_required:true,model_conditions_on_audio:false}} as typeof base)).toBe(true);
  expect(supportsPromptFiles(catalog.capabilities.find(item=>item.id==='text-standard'))).toBe(true);
 });
 it('recovers an interrupted dispatched request with its original key',()=>{
  const attempt={quote:quoteFixture,key:'same-submission-key',phase:'submitting'};
  expect(restoreCreation(JSON.stringify(attempt),'workspace_alpha')).toMatchObject({key:'same-submission-key',phase:'uncertain',quote:{id:quoteFixture.id}});
 });
 it('requires the displayed research source policy and verifier to match the quote',()=>{
  const base=catalog.capabilities.find(item=>item.id==='text-standard')!;
  const pins={pipeline_release_id:'approved-web-extractive-v1',pipeline_digest:'a'.repeat(64),profile_id:'synthetic-source-policy',profile_sha256:'b'.repeat(64),verifier:'exact-source-substring-sha256-v1',source_relation_policy:'explicit-source-facts-v1'} as const;
  const cap={...base,research_web_pins:pins};
  const quote={...quoteFixture,model_id:cap.model_id,cancel_terms:cap.cancel_terms,partial_terms:cap.partial_terms,research_web_pins:{...pins}} as Quote;
  expect(sameDisplayedTerms(quote,cap,quote.price_version)).toBe(true);
  expect(sameDisplayedTerms({...quote,research_web_pins:{...pins,profile_sha256:'c'.repeat(64)}},cap)).toBe(false);
  expect(sameDisplayedTerms({...quote,research_web_pins:{...pins,pipeline_digest:'c'.repeat(64)}},cap)).toBe(false);
  expect(sameDisplayedTerms({...quote,research_web_pins:undefined},cap)).toBe(false);
  expect(sameDisplayedTerms(quote,{...cap,research_web_pins:undefined})).toBe(false);
 });
 it('ignores foreign or malformed pending submissions',()=>{
  expect(restoreCreation(JSON.stringify({quote:quoteFixture,key:'k',phase:'ready'}),'workspace_beta')).toBeNull();
  expect(restoreCreation('{bad','workspace_alpha')).toBeNull();
 });
});

describe('image creation controls',()=>{
 const image={...catalog.capabilities[0],id:'image-flux-klein',model_id:'FLUX.2-klein-4B',mode:'image',supports_reference_images:false,inputs:['text'],outputs:['image'],parameters:{width:{type:'integer',title:'Width',minimum:256,maximum:1024,multipleOf:32,default:512},seed:{type:'integer',title:'Seed',minimum:0,maximum:2147483647,default:0}}} as Capabilities['capabilities'][number];
 const feed={...catalog,capabilities:[...catalog.capabilities.filter(c=>c.id!==image.id),image],routing:{...catalog.routing!,auto_routes:[...catalog.routing!.auto_routes.filter(r=>r.mode_group!=='image'),{mode_group:'image',task_type:'image',difficulty:'standard',capability_id:image.id,available:true,reason:'Declared image route',limitation:null}]}} as Capabilities;
 it('finds a compatible image model using server Auto policy and explicit selection',()=>{
  expect(composerModel(feed,'image','standard','auto').capability?.id).toBe(image.id);
  expect(composerModel(feed,'image','advanced',image.id).capability?.id).toBe(image.id);
  expect(composerModel(feed,'image','standard','text-standard').capability).toBeUndefined();
 });
 it('blocks invalid dimensions, seed and unknown parameters before dispatch',()=>{
  expect(validateCreationParameters(image,{width:512,seed:0})).toBeNull();
  for(const params of [{width:513},{width:64},{width:2048},{seed:-1},{seed:2147483648},{width:'512'},{arbitrary:true}])expect(validateCreationParameters(image,params)).not.toBeNull();
 });
 it('keeps image conditioning disabled unless the model explicitly supports it',()=>{
  expect(supportsImageReferences(image)).toBe(false);
  expect(imageInputError(image,[{mime_type:'image/png',state:'ready'}])).toContain('text prompts only');
  const qualified={...image,supports_reference_images:true,inputs:['text','image']};
  expect(imageInputError(qualified,[{mime_type:'audio/wav',state:'ready'}])).toContain('PNG or JPEG');
  expect(imageInputError(qualified,[{mime_type:'image/png',state:'scanning'}])).toContain('validation');
  expect(imageInputError(qualified,[{mime_type:'image/png',state:'ready'}])).toBeNull();
 });
});

describe('displayed creation parameters',()=>{
 const native={...catalog.capabilities[0],id:'text-qwen35-9b',parameters:{
  max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:512},
  seed:{type:'integer',minimum:0,maximum:2147483647,default:0},
  language:{type:'string',enum:['en','bn']},
 }} as Capabilities['capabilities'][number];
 it('allows newly advertised unused formats/tools while binding the effective request and its parameter bounds',()=>{
  const cold={...native,parameters:{max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:512}}};
  const ready={...cold,parameters:{...cold.parameters,output_preset:{type:'string',enum:['json-object-v1']},tool_preset:{type:'string',enum:['calculator-v1']}},output_presets:[{preset_id:'json-object-v1',label:'JSON'}],tool_presets:[{preset_id:'calculator-v1',label:'Calculator'}]} as typeof native;
  expect(preparationParameterTerms(cold,{})).toEqual(preparationParameterTerms(ready,{}));
  expect(preparationParameterTerms(cold,{max_output_tokens:32})).toEqual(preparationParameterTerms(ready,{max_output_tokens:32}));
  for(const change of [{default:1024},{maximum:1000},{minimum:64}]){
   const changed={...ready,parameters:{...ready.parameters,max_output_tokens:{...cold.parameters.max_output_tokens,...change}}};
   expect(preparationParameterTerms(cold,{})).not.toEqual(preparationParameterTerms(changed,{}));
  }
  expect(preparationParameterTerms(ready,{})).not.toEqual(preparationParameterTerms(ready,{output_preset:'json-object-v1'}));
  const altered={...ready,output_presets:[{...ready.output_presets![0],label:'Changed selected format'}]};
  expect(preparationParameterTerms(ready,{output_preset:'json-object-v1'})).not.toEqual(preparationParameterTerms(altered,{output_preset:'json-object-v1'}));
 });
 it('binds untouched visible defaults into a fresh quote without changing the draft',()=>{
  const draft={};
  const parameters=creationParameters(native,draft);
  expect(parameters).toEqual({max_output_tokens:512,seed:0,language:'en'});
  expect(validateCreationParameters(native,parameters)).toBeNull();
  expect(draft).toEqual({});
 });
 it('keeps explicit token and enum choices instead of replacing them with defaults',()=>{
  const draft={max_output_tokens:128,seed:42,language:'bn'};
  expect(creationParameters(native,draft)).toEqual(draft);
  expect(creationParameters(native,draft)).not.toBe(draft);
 });
 it('preserves valid falsy defaults and explicit values',()=>{
  const cap={...native,parameters:{seed:{type:'integer',default:42},enabled:{enum:[true,false],default:true},label:{type:'string',default:'untitled'},zero:{type:'integer',default:0},off:{enum:[false,true],default:false}}};
  expect(creationParameters(cap,{seed:0,enabled:false,label:''})).toEqual({seed:0,enabled:false,label:'',zero:0,off:false});
 });
 it('uses the currently selected model defaults after model or automatic-route changes',()=>{
  const other={...native,id:'text-other',parameters:{max_output_tokens:{type:'integer',default:32}}};
  const feed={...catalog,capabilities:[native,other],routing:{...catalog.routing!,auto_routes:[
   {mode_group:'text',task_type:'text',difficulty:'standard',capability_id:native.id,available:true,reason:'Standard native route',limitation:null},
   {mode_group:'text',task_type:'text',difficulty:'advanced',capability_id:other.id,available:true,reason:'Advanced native route',limitation:null},
  ]}} as Capabilities;
  expect(creationParameters(composerModel(feed,'text','standard',native.id).capability,{}).max_output_tokens).toBe(512);
  expect(creationParameters(composerModel(feed,'text','advanced',other.id).capability,{})).toEqual({max_output_tokens:32});
  expect(creationParameters(composerModel(feed,'text','standard','auto').capability,{}).max_output_tokens).toBe(512);
  expect(creationParameters(composerModel(feed,'text','advanced','auto').capability,{})).toEqual({max_output_tokens:32});
  expect(creationParameters(other,{max_output_tokens:16})).toEqual({max_output_tokens:16});
 });
 it('leaves optional empty inputs and the separate JSON/tool opt-ins omitted',()=>{
  const cap={...native,parameters:{style:{type:'string'},empty:{enum:[]},output_preset:{enum:['answer-json-v1'],default:'answer-json-v1'},tool_preset:{enum:['calculator-v1'],default:'calculator-v1'}}};
  expect(creationParameters(cap,{})).toEqual({});
  expect(creationParameters(cap,{output_preset:'answer-json-v1'})).toEqual({output_preset:'answer-json-v1'});
 });
 it('validates displayed defaults and retains unsupported explicit values for rejection',()=>{
  const invalid={...native,parameters:{max_output_tokens:{type:'integer',minimum:1,maximum:2000,default:2001}}};
  expect(validateCreationParameters(invalid,creationParameters(invalid,{}))).toMatch(/at most 2000/);
  expect(validateCreationParameters(native,creationParameters(native,{arbitrary:true}))).toMatch(/does not support/);
 });
 it('keeps an accepted quote and recovery key unchanged when discovery defaults change',()=>{
  const accepted={...quoteFixture,parameters:{max_output_tokens:128}} as Quote;
  const restored=restoreCreation(JSON.stringify({quote:accepted,key:'original-key',phase:'submitting'}),'workspace_alpha')!;
  expect(creationParameters(native,{}).max_output_tokens).toBe(512);
  expect(restored).toEqual({quote:accepted,key:'original-key',phase:'uncertain'});
  expect(restored.quote.parameters).toEqual({max_output_tokens:128});
 });
});


it('video duration selector uses advertised choices without extending older model limits',()=>{
 const base={...catalog.capabilities[0],mode:'video',parameters:{duration_seconds:{type:'integer',minimum:1,maximum:30,default:5}}}as any;
 expect(videoDurationOptions(base)).toEqual(Array.from({length:30},(_,i)=>i+1));
 expect(videoDurationOptions({...base,parameters:{duration_seconds:{type:'integer',enum:[5],default:5}}})).toEqual([5]);
 expect(videoDurationOptions({...base,parameters:{}})).toEqual([]);
 expect(videoDurationOptions({...base,mode:'image'})).toEqual([]);
 expect(videoDurationOptions({...base,parameters:{duration_seconds:{type:'integer'}}})).toEqual([]);
 expect(videoDurationOptions({...base,parameters:{duration_seconds:{type:'integer',enum:[0,1,5,30,31,'30',2.5]}}})).toEqual([1,5,30]);
});


it('Auto permits only exact optional-source story profiles and retains required-source exclusions',()=>{
 for(const[id,profile,target]of[['video-ltx25','ltx25-formats-v2','ltx25-story'],['video-wan22','wan22-ti2v-formats-v2','wan22-ti2v']]){
  const cap={...catalog.capabilities[0],id,mode:'video',route:'native-story-video',inputs:['text','reference_image','master_audio'],outputs:['video'],supports_reference_images:true,available:false,readiness:'blocked',auto_eligible:true,
   conditioning:{target,reference_image:'optional',master_audio:'optional',performer_consent_required:false},preparation:{available:true,profile_id:profile}}as any;
  const route={mode_group:'video',task_type:'video',difficulty:'standard',capability_id:id,available:false};
  const feed={...catalog,capabilities:[cap],routing:{...catalog.routing,auto_routes:[route]}}as any;
  expect(composerModel(feed,'video','standard','auto').capability?.id).toBe(id);
  for(const patch of[{target:'foreign'},{reference_image:'required'},{master_audio:'required'},{performer_consent_required:true}])expect(composerModel({...feed,capabilities:[{...cap,conditioning:{...cap.conditioning,...patch}}]},'video','standard','auto').capability).toBeUndefined();
 }
});
