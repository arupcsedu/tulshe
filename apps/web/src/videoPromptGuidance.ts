export type VideoPromptCue='subject_scene'|'action_motion_or_still';
export type VideoPromptGuidanceResponse={
 schema_version:'video-prompt-guidance-v1';
 analysis_method:'deterministic-cues-v1';
 sufficient:boolean;
 missing_cues:VideoPromptCue[];
 guidelines:string[];
 suggested_prompt:string;
 added_defaults:{cue:VideoPromptCue;text:string;label:string}[];
 original_prompt_preserved:true;
 requires_user_approval:boolean;
 selected_sources:{reference:boolean;master:boolean};
 quality_qualified:false;
};

const cues:VideoPromptCue[]=['subject_scene','action_motion_or_still'];
export const VIDEO_SUBJECT_PLACEHOLDER='[Describe a permitted subject or scene here.]';
export const hasUnfilledVideoSubject=(value:string)=>value.normalize('NFKC').toLowerCase().replace(/\p{Cf}/gu,'')
 .includes(VIDEO_SUBJECT_PLACEHOLDER.toLowerCase());
const record=(value:unknown):value is Record<string,unknown>=>value!==null&&typeof value==='object'&&!Array.isArray(value);
const exact=(value:Record<string,unknown>,keys:string[])=>Object.keys(value).length===keys.length&&keys.every(key=>Object.hasOwn(value,key));
const validUnicode=(value:string)=>Array.from(value).every(point=>{const code=point.codePointAt(0)!;return code<0xd800||code>0xdfff;});
const text=(value:unknown,minimum:number,maximum:number):value is string=>typeof value==='string'&&value.length<=maximum*2&&
 !value.includes('\0')&&validUnicode(value)&&Array.from(value).length>=minimum&&Array.from(value).length<=maximum;

/** Validate display data only. The parent must also bind it to the original analysis request. */
export function parseVideoPromptGuidance(value:unknown):VideoPromptGuidanceResponse|null{
 if(!record(value)||!exact(value,['schema_version','analysis_method','sufficient','missing_cues','guidelines','suggested_prompt',
  'added_defaults','original_prompt_preserved','requires_user_approval','selected_sources','quality_qualified']))return null;
 if(value.schema_version!=='video-prompt-guidance-v1'||value.analysis_method!=='deterministic-cues-v1'||
  typeof value.sufficient!=='boolean'||typeof value.requires_user_approval!=='boolean'||
  value.original_prompt_preserved!==true||value.quality_qualified!==false)return null;
 if(!Array.isArray(value.missing_cues)||value.missing_cues.length>2||
  value.missing_cues.some(cue=>!cues.includes(cue as VideoPromptCue))||new Set(value.missing_cues).size!==value.missing_cues.length)return null;
 const missing=value.missing_cues as VideoPromptCue[];
 if(cues.filter(cue=>missing.includes(cue)).join(',')!==missing.join(',')||
  value.sufficient!==(missing.length===0)||value.requires_user_approval!==(missing.length>0))return null;
 if(!Array.isArray(value.guidelines)||value.guidelines.length!==4||value.guidelines.some(line=>!text(line,1,256))||
  !text(value.suggested_prompt,0,32768)||!Array.isArray(value.added_defaults)||value.added_defaults.length!==missing.length)return null;
 if(!record(value.selected_sources)||!exact(value.selected_sources,['reference','master'])||
  typeof value.selected_sources.reference!=='boolean'||typeof value.selected_sources.master!=='boolean')return null;
 const defaults:VideoPromptGuidanceResponse['added_defaults']=[];
 for(const [index,row]of value.added_defaults.entries()){
  if(!record(row)||!exact(row,['cue','text','label'])||row.cue!==missing[index]||!text(row.text,1,256)||!text(row.label,1,80))return null;
  defaults.push({cue:missing[index],text:row.text,label:row.label});
 }
 let original=value.suggested_prompt;
 if(defaults.length){
  const suffix=defaults.map(row=>row.text).join('\n');
  if(!value.suggested_prompt.endsWith(suffix))return null;
  const prefix=value.suggested_prompt.slice(0,-suffix.length);
  if(prefix!==''&&(!prefix.endsWith('\n\n')||prefix.length===2))return null;
  original=prefix===''?'':prefix.slice(0,-2);
 }else if(!value.suggested_prompt.trim())return null;
 const unfilledOriginal=hasUnfilledVideoSubject(original);
 if(unfilledOriginal&&!missing.includes('subject_scene')||
  value.selected_sources.reference&&missing.includes('subject_scene')&&!unfilledOriginal)return null;
 return {schema_version:'video-prompt-guidance-v1',analysis_method:'deterministic-cues-v1',sufficient:value.sufficient,
  missing_cues:[...missing],guidelines:[...value.guidelines] as string[],suggested_prompt:value.suggested_prompt,added_defaults:defaults,
  original_prompt_preserved:true,requires_user_approval:value.requires_user_approval,
  selected_sources:{reference:value.selected_sources.reference,master:value.selected_sources.master},quality_qualified:false};
}

export function videoPromptSuggestionError(value:string,maxLength:number):string|null{
 if(!Number.isSafeInteger(maxLength)||maxLength<1)return 'The selected model’s prompt limit is unavailable.';
 if(!validUnicode(value)||value.includes('\0'))return 'Use valid text without null characters in the suggested prompt.';
 if(!value.trim())return 'Enter a suggested video prompt before approving.';
 if(hasUnfilledVideoSubject(value))return 'Replace the subject placeholder with a permitted scene before approving.';
 if(Array.from(value).length>maxLength)return `Shorten the suggested prompt to ${maxLength} characters or fewer before approving.`;
 return null;
}
