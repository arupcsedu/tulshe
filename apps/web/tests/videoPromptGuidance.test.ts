import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {describe,expect,it,vi} from 'vitest';
import VideoPromptGuidance from '../src/VideoPromptGuidance';
import {parseVideoPromptGuidance,videoPromptSuggestionError,VIDEO_SUBJECT_PLACEHOLDER,type VideoPromptGuidanceResponse} from '../src/videoPromptGuidance';
import responseVectors from '../../../contracts/video_prompt_guidance_responses.json';
import inputVectors from '../../../contracts/video_prompt_guidance_vectors.json';

const response=():VideoPromptGuidanceResponse=>({
 schema_version:'video-prompt-guidance-v1',analysis_method:'deterministic-cues-v1',sufficient:false,
 missing_cues:['subject_scene','action_motion_or_still'],
 guidelines:['Name the visible subject or setting.','Describe movement or explicitly request a still scene.',
  'Camera and style are optional.','Review or edit the suggestion before approving.'],
 suggested_prompt:'Make a video\n\nA geometric shape fills the scene.\nKeep the scene still.',
 added_defaults:[{cue:'subject_scene',text:'A geometric shape fills the scene.',label:'Suggested subject/scene default'},
  {cue:'action_motion_or_still',text:'Keep the scene still.',label:'Suggested still-scene default'}],
 original_prompt_preserved:true,requires_user_approval:true,selected_sources:{reference:false,master:false},quality_qualified:false,
});

describe('authentic backend/frontend guidance parity',()=>{
 it('covers every shared input vector in the generated response fixture',()=>{
  expect(responseVectors.cases.map(row=>row.id)).toEqual(inputVectors.cases.map(row=>row.id));
 });
 it.each(responseVectors.cases)('accepts the exact backend guidance for $id',row=>{
  const parsed=parseVideoPromptGuidance(row.guidance);
  expect(parsed).not.toBeNull();expect(parsed).toEqual(row.guidance);
  expect(parsed!.selected_sources).toEqual({reference:row.input.has_reference,master:row.input.has_master});
  expect(parsed!.suggested_prompt.startsWith(row.input.prompt)).toBe(true);
  const input=inputVectors.cases.find(value=>value.id===row.id)!;
  expect(parsed!.missing_cues).toEqual(input.missing_cues);
  if('suggestion_requires_edit'in input&&input.suggestion_requires_edit){
   expect(parsed!.sufficient).toBe(false);
   expect(videoPromptSuggestionError(parsed!.suggested_prompt,32768)).toMatch(/Replace the subject placeholder/);
  }
 });
});

describe('strict video prompt guidance display boundary',()=>{
 it('accepts complete advisory guidance and clones mutable arrays/source flags',()=>{
  const original=response(),parsed=parseVideoPromptGuidance(original)!;
  expect(parsed).toEqual(original);original.added_defaults[0].text='changed';original.guidelines[0]='changed';original.selected_sources.reference=true;
  expect(parsed.added_defaults[0].text).toBe('A geometric shape fills the scene.');expect(parsed.selected_sources.reference).toBe(false);
  expect(parsed.guidelines[0]).toBe('Name the visible subject or setting.');
 });
 it('accepts a sufficient original prompt and reference-only action suggestions without inferring anything from audio',()=>{
  const complete={...response(),sufficient:true,missing_cues:[],added_defaults:[],suggested_prompt:'A cube remains still.',requires_user_approval:false};
  expect(parseVideoPromptGuidance(complete)).not.toBeNull();
  const reference=response();reference.missing_cues=['action_motion_or_still'];reference.added_defaults=reference.added_defaults.slice(1);
  reference.suggested_prompt='video\n\nKeep the scene still.';reference.selected_sources={reference:true,master:true};
  expect(parseVideoPromptGuidance(reference)).not.toBeNull();
  expect(parseVideoPromptGuidance({...response(),selected_sources:{reference:false,master:true}})).not.toBeNull();
 });
 it.each([
  null,[],{},true,{...response(),extra:'not approved'},{...response(),schema_version:'other'},
  {...response(),analysis_method:'unverified-model'},{...response(),sufficient:1},{...response(),requires_user_approval:1},
  {...response(),original_prompt_preserved:false},{...response(),quality_qualified:true},
  {...response(),selected_sources:{reference:1,master:false}},{...response(),selected_sources:{reference:false}},
  {...response(),selected_sources:{reference:false,master:false,token:'private'}},
 ])('rejects malformed, expanded or falsely qualified guidance %j',value=>{expect(parseVideoPromptGuidance(value)).toBeNull();});
 it.each([
  {sufficient:true},{requires_user_approval:false},{missing_cues:[]},
  {missing_cues:['subject_scene','subject_scene']},{missing_cues:['action_motion_or_still','subject_scene']},
  {missing_cues:['camera']},{added_defaults:[]},{added_defaults:[response().added_defaults[1],response().added_defaults[0]]},
  {selected_sources:{reference:true,master:false}},
 ])('rejects sufficiency, source and default-cue contradictions %j',change=>{
  expect(parseVideoPromptGuidance({...response(),...change})).toBeNull();
 });
 it('rejects unshown or inconsistent additions and extra default fields',()=>{
  expect(parseVideoPromptGuidance({...response(),suggested_prompt:'An unlabelled invented story.'})).toBeNull();
  const unexpected=response();Object.assign(unexpected.added_defaults[0],{quality:true});expect(parseVideoPromptGuidance(unexpected)).toBeNull();
  const empty=response();empty.suggested_prompt=empty.added_defaults.map(row=>row.text).join('\n');expect(parseVideoPromptGuidance(empty)).not.toBeNull();
  empty.suggested_prompt='\n\n'+empty.suggested_prompt;expect(parseVideoPromptGuidance(empty)).toBeNull();
 });
 it('accepts authentic reference guidance only when its original prefix still contains the known unfilled subject marker',()=>{
  const guidance=response();guidance.missing_cues=['subject_scene'];guidance.added_defaults=guidance.added_defaults.slice(0,1);
  guidance.selected_sources.reference=true;
  guidance.suggested_prompt=VIDEO_SUBJECT_PLACEHOLDER+' Keep the scene still.\n\n'+guidance.added_defaults[0].text;
  expect(parseVideoPromptGuidance(guidance)).toEqual(guidance);
  expect(videoPromptSuggestionError(guidance.suggested_prompt,2000)).toMatch(/Replace the subject placeholder/);
  const falseException={...guidance,suggested_prompt:'Keep the scene still.\n\n'+VIDEO_SUBJECT_PLACEHOLDER,
   added_defaults:[{...guidance.added_defaults[0],text:VIDEO_SUBJECT_PLACEHOLDER}]};
  expect(parseVideoPromptGuidance(falseException)).toBeNull();
  expect(parseVideoPromptGuidance({...guidance,sufficient:true,missing_cues:[],added_defaults:[],requires_user_approval:false})).toBeNull();
 });
 it('requires editing the unfilled subject marker even with case or format variations and extra text',()=>{
  for(const marker of [VIDEO_SUBJECT_PLACEHOLDER,VIDEO_SUBJECT_PLACEHOLDER.toLowerCase(),'[Describe a permitted sub\u200bject or scene here.]']){
   expect(videoPromptSuggestionError(marker+' Keep the scene still. A reference is selected.',2000)).toMatch(/Replace the subject placeholder/);
  }
  expect(videoPromptSuggestionError('A permitted abstract sculpture remains still.',2000)).toBeNull();
 });
 it('enforces string/count bounds and well-formed Unicode without truncating',()=>{
  for(const change of [{guidelines:response().guidelines.slice(1)},{guidelines:['x'.repeat(257),...response().guidelines.slice(1)]},
   {suggested_prompt:'x'.repeat(32769)},{suggested_prompt:'bad\ud800'},{suggested_prompt:'bad\0text'}]){
   expect(parseVideoPromptGuidance({...response(),...change})).toBeNull();
  }
  for(const key of ['text','label'] as const){const value=response();value.added_defaults[0][key]='x'.repeat(key==='text'?257:81);expect(parseVideoPromptGuidance(value)).toBeNull();}
 });
 it('measures Unicode characters and leaves overlong or empty proposals visibly invalid',()=>{
  expect(videoPromptSuggestionError('বাংলা দৃশ্য স্থির আছে।',100)).toBeNull();
  expect(videoPromptSuggestionError('🟦'.repeat(10),10)).toBeNull();
  expect(videoPromptSuggestionError('🟦'.repeat(11),10)).toMatch(/10 characters/);
  for(const text of ['', '  ', '\n'])expect(videoPromptSuggestionError(text,2000)).toMatch(/Enter/);
  for(const max of [0,NaN,Infinity,1.5])expect(videoPromptSuggestionError('A cube stays still.',max)).toMatch(/unavailable/);
 });
});

describe('explicit editable guidance approval',()=>{
 it('renders stable accessible labels, visibly labelled proposals, original-input and brief-specific no-generation notices',()=>{
  const guidance=response(),onApprove=vi.fn(),onEditOriginal=vi.fn(),onChange=vi.fn();
  const markup=renderToStaticMarkup(createElement(VideoPromptGuidance,{guidance,value:guidance.suggested_prompt,maxLength:2000,onApprove,onEditOriginal,onChange}));
  expect(markup).toContain('aria-label="Video prompt guidance"');expect(markup).toContain('Suggested video prompt');expect(markup).toContain('dir="auto"');
  expect(markup).toContain('Suggested additions');expect(markup).toContain('Suggested subject/scene default');
  expect(markup).toContain('Your original prompt is unchanged.');expect(markup).toContain('No video generation has started for this brief.');
  expect(markup).toContain('Camera and style are optional.');expect(markup).not.toContain('<details');
  expect(markup).toContain('Approve and create');expect(markup).toContain('Edit original prompt');expect(markup).not.toContain('maxLength=');
  expect(onApprove).not.toHaveBeenCalled();expect(onEditOriginal).not.toHaveBeenCalled();expect(onChange).not.toHaveBeenCalled();
 });
 it.each(['',' '.repeat(5),'x'.repeat(31)])('disables approval for invalid editable text %j while preserving it',value=>{
  const markup=renderToStaticMarkup(createElement(VideoPromptGuidance,{guidance:response(),value,maxLength:30,onApprove:()=>{},onEditOriginal:()=>{},onChange:()=>{}}));
  expect(markup).toContain('aria-invalid="true"');expect(markup).toContain('role="alert"');
  expect(markup).toContain('class="primary-button" disabled=""');
  if(value.length===31)expect(markup).toContain(value);
 });
 it('locks editing and both actions during parent work without any autonomous action',()=>{
  const markup=renderToStaticMarkup(createElement(VideoPromptGuidance,{guidance:response(),value:'A cube stays still.',maxLength:2000,disabled:true,onApprove:()=>{},onEditOriginal:()=>{},onChange:()=>{}}));
  expect(markup.match(/disabled=""/g)).toHaveLength(3);
 });
 it('keeps an unfilled subject placeholder visibly invalid and cannot approve it despite a selected reference',()=>{
  const guidance=response();guidance.selected_sources.reference=true;guidance.missing_cues=['subject_scene'];
  guidance.added_defaults=guidance.added_defaults.slice(0,1);guidance.suggested_prompt=VIDEO_SUBJECT_PLACEHOLDER+' Keep still.\n\n'+guidance.added_defaults[0].text;
  const parsed=parseVideoPromptGuidance(guidance)!;expect(parsed).not.toBeNull();
  const onApprove=vi.fn();
  const markup=renderToStaticMarkup(createElement(VideoPromptGuidance,{guidance:parsed,value:parsed.suggested_prompt,maxLength:2000,onApprove,onChange:()=>{},onEditOriginal:()=>{}}));
  expect(markup).toContain('class="primary-button" disabled=""');expect(markup).toContain('Replace the subject placeholder');
  expect(markup).toContain('aria-invalid="true"');expect(onApprove).not.toHaveBeenCalled();
 });
 it('renders markup-looking suggestions and guidelines as escaped text',()=>{
  const guidance=response();guidance.added_defaults[0].text='<img src=x onerror="alert(1)">';guidance.added_defaults[0].label='<script>proposed</script>';
  guidance.guidelines[0]='<svg onload="alert(1)">';guidance.suggested_prompt=guidance.added_defaults.map(row=>row.text).join('\n');
  const parsed=parseVideoPromptGuidance(guidance)!;expect(parsed).not.toBeNull();
  const markup=renderToStaticMarkup(createElement(VideoPromptGuidance,{guidance:parsed,value:parsed.suggested_prompt,maxLength:2000,onApprove:()=>{},onEditOriginal:()=>{},onChange:()=>{}}));
  expect(markup).not.toContain('<img');expect(markup).not.toContain('<script>');expect(markup).not.toContain('<svg');
  expect(markup).toContain('&lt;img');expect(markup).toContain('&lt;script&gt;');
 });
});
