import {expect,it} from 'vitest';
import type {Asset,Capability} from '../../../sdk/typescript';
import {conditioningError,conditioningInput,conditioningDescription,conditioningClipMilliseconds,emptyConditioning} from '../src/conditioning';
const capability={conditioning:{target:'performer',reference_image:'required',master_audio:'required',performer_consent_required:true,model_conditions_on_audio:true}} as Capability;
const source=(id:string,mime_type:string,project_id='project_a')=>({id,project_id,mime_type,state:'ready',technical:{duration_ms:10000,width:1024,height:768},size_bytes:1024} as Asset);
it('keeps normal routes free of conditioning or performer permission fields',()=>{expect(conditioningInput({} as Capability,{...emptyConditioning(),reference:'image',master:'audio',acceptedAt:new Date().toISOString()})).toEqual({});});
it('requires explicit source roles, a complete excerpt and scoped consent',()=>{const assets=[source('image','image/png'),source('audio','audio/wav')],draft={...emptyConditioning(),reference:'image',master:'audio'};expect(conditioningError(capability,draft,assets,'project_a')).toContain('performer');draft.subject='subject';draft.evidence='actual-permission-record';draft.acceptedAt=new Date().toISOString();expect(conditioningError(capability,draft,assets,'project_a')).toBe(null);expect(conditioningInput(capability,draft)).toMatchObject({reference_asset_id:'image',master_asset_id:'audio',master_offset_ms:0,performer_consent:{reference_asset_id:'image',subject_id:'subject',evidence_id:'actual-permission-record',purpose:'performer-animation',version:'performer-animation-v1',accepted:true}});expect(conditioningError(capability,{...draft,offset:5001},assets,'project_a')).toContain('five-second');});
it('rejects a wrong-project, revoked or expired conditioning source',()=>{const draft={...emptyConditioning(),reference:'image',master:'audio',subject:'subject',evidence:'evidence',acceptedAt:new Date().toISOString()};for(const patch of [{project_id:'project_b'},{state:'deleted'},{expires_at:'2000-01-01'}])expect(conditioningError(capability,draft,[{...source('image','image/png'),...patch} as Asset,source('audio','audio/wav')],'project_a')).toContain('not available');});
it('preserves editor-only master lineage without claiming native audio conditioning',()=>{const cap={conditioning:{target:'image',reference_image:'required',master_audio:'editor-only',performer_consent_required:false,model_conditions_on_audio:false}} as Capability;const draft={...emptyConditioning(),reference:'image',master:'audio'};expect(conditioningInput(cap,draft)).toEqual({reference_asset_id:'image',master_asset_id:'audio',master_offset_ms:0});expect(conditioningError(cap,draft,[source('image','image/jpeg'),source('audio','audio/wav')],'project_a')).toBe(null);});

const audioDriven={conditioning:{target:'ltx25-audio',reference_image:'unsupported',master_audio:'required',performer_consent_required:false,model_conditions_on_audio:true}}as Capability;
const generatedMaster=(duration:unknown)=>({...source('generated-song','audio/wav'),technical:{},manifest:{duration_ms:duration}}as Asset);
it('uses validated generated-song duration when uploaded technical metadata is absent',()=>{
 const master=generatedMaster(10000),draft={...emptyConditioning(),master:master.id,offset:5000};
 expect(conditioningError(audioDriven,draft,[master],'project_a')).toBe(null);
 expect(conditioningInput(audioDriven,draft)).toEqual({master_asset_id:'generated-song',master_offset_ms:5000});
 expect(conditioningError(audioDriven,{...draft,offset:5001},[master],'project_a')).toContain('five-second');
});
it('rejects missing, corrupt, unsafe and out-of-bounds generated durations',()=>{
 for(const duration of[undefined,null,0,-1,4999,120001,Number.NaN,Number.POSITIVE_INFINITY,Number.MAX_SAFE_INTEGER+1,'10000']){
  const master=generatedMaster(duration),draft={...emptyConditioning(),master:master.id};
  expect(conditioningError(audioDriven,draft,[master],'project_a')).toContain('five-second');
 }
 for(const offset of[-1,0.5,5001,120001,Number.NaN,Number.POSITIVE_INFINITY]){
  const master=generatedMaster(10000);
  expect(conditioningError(audioDriven,{...emptyConditioning(),master:master.id,offset},[master],'project_a')).toContain('five-second');
 }
});
it('does not replace explicitly invalid technical duration with an otherwise valid manifest',()=>{
 for(const duration of[0,-1,Number.NaN,Number.POSITIVE_INFINITY,'10000']){
  const master={...generatedMaster(10000),technical:{duration_ms:duration}}as Asset;
  expect(conditioningError(audioDriven,{...emptyConditioning(),master:master.id},[master],'project_a')).toContain('five-second');
 }
 const master={...generatedMaster(10000),technical:{duration_ms:6000}}as Asset;
 expect(conditioningError(audioDriven,{...emptyConditioning(),master:master.id,offset:1001},[master],'project_a')).toContain('five-second');
});


const story={id:'video-ltx25',route:'native-story-video',mode:'video',parameters:{duration_seconds:{type:'integer',minimum:1,maximum:30,default:5}},limits:{master_clip_duration_parameter:'duration_seconds',master_max_duration_seconds:120,master_max_offset_ms:120000},conditioning:{target:'ltx25-story',reference_image:'optional',master_audio:'optional',performer_consent_required:false,model_conditions_on_audio:true}}as Capability;
it('optional story sources allow text-only input and exclude hidden unsupported drafts',()=>{
 const draft={...emptyConditioning()};expect(conditioningError(story,draft,[],'project_a',{duration_seconds:30})).toBe(null);expect(conditioningInput(story,draft)).toEqual({});
 const hidden={...draft,reference:'old-image',master:'old-audio',subject:'old-subject',evidence:'old-evidence',acceptedAt:new Date().toISOString()};
 const unsupported={...story,conditioning:{...story.conditioning,reference_image:'unsupported',master_audio:'unsupported'}}as Capability;
 expect(conditioningInput(unsupported,hidden)).toEqual({});expect(conditioningError(unsupported,hidden,[],'project_a')).toBe(null);
});
it('optional story sources retain explicit roles and validate selected source permissions',()=>{
 const assets=[source('image','image/png'),source('audio','audio/wav')],draft={...emptyConditioning(),reference:'image',master:'audio'};
 expect(conditioningError(story,draft,assets,'project_a')).toBe(null);expect(conditioningInput(story,draft)).toEqual({reference_asset_id:'image',master_asset_id:'audio',master_offset_ms:0});
 for(const change of[{reference:'missing'},{master:'missing'}])expect(conditioningError(story,{...draft,...change},assets,'project_a')).toContain('not available');
 for(const patch of[{state:'deleted'},{project_id:'foreign'},{expires_at:'2000-01-01'}])expect(conditioningError(story,draft,[{...assets[0],...patch}as Asset,assets[1]],'project_a')).toContain('not available');
 expect(conditioningInput(story,{...draft,acceptedAt:new Date().toISOString(),subject:'saved subject',evidence:'saved evidence'})).not.toHaveProperty('performer_consent');
});
it('master excerpt follows selected 1 through30 second duration and exact remaining bounds',()=>{
 const master={...generatedMaster(40000)},draft={...emptyConditioning(),master:master.id,offset:10000};
 for(const seconds of[1,5,12,30]){expect(conditioningClipMilliseconds(story,{duration_seconds:seconds})).toBe(seconds*1000);expect(conditioningError(story,draft,[master],'project_a',{duration_seconds:seconds})).toBe(null);}
 expect(conditioningError(story,{...draft,offset:10001},[master],'project_a',{duration_seconds:30})).toContain('30-second');
 for(const duration of[0,31,2.5,'30',Number.NaN,Number.POSITIVE_INFINITY])expect(conditioningError(story,draft,[master],'project_a',{duration_seconds:duration})).toContain('valid video duration');
 expect(conditioningClipMilliseconds(audioDriven,{duration_seconds:30})).toBe(5000);
});
it('source descriptions distinguish native audio conditioning from final composition',()=>{
 expect(conditioningDescription(story)).toContain('audio conditions the video');
 expect(conditioningDescription({...story,conditioning:{...story.conditioning,model_conditions_on_audio:false}}as Capability)).toContain('final composition only');
});
