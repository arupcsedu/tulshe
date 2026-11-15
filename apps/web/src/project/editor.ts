import type {Timeline,Asset} from '../../../../sdk/typescript';
export function durationOf(asset:Asset){return asset.technical?.duration_ms??asset.manifest?.duration_ms??0;}
export function normalizedTimeline(value:Timeline):Required<Timeline>{return {clips:value.clips??[],captions:value.captions??[],master_asset_id:value.master_asset_id??null,master_offset_ms:value.master_offset_ms??0,width:value.width??1280,height:value.height??720};}
export function validateTimeline(raw:Timeline,assets:Asset[]):string|null{
 const timeline=normalizedTimeline(raw),total=timeline.clips.reduce((sum,c)=>sum+c.duration_ms,0);
 if(total>180000||timeline.clips.length>16)return 'Keep the timeline within16 clips and three minutes.';
 const valid=(n:number,min:number,max:number)=>Number.isInteger(n)&&n>=min&&n<=max;
 if(!valid(timeline.width,256,1920)||!valid(timeline.height,256,1920)||timeline.width%2||timeline.height%2||timeline.width*timeline.height>2073600)return 'Choose even dimensions within the1080p pixel limit.';
 for(const clip of timeline.clips){const asset=assets.find(a=>a.id===clip.asset_id),offset=clip.offset_ms??0,fadeIn=clip.fade_in_ms??0,fadeOut=clip.fade_out_ms??0;if(!asset||asset.state!=='ready')return 'A source is unavailable. Remove or replace it before saving.';if(!valid(clip.duration_ms,100,180000)||!valid(offset,0,180000))return 'Use a valid trim and duration of at least0.1 seconds.';if(!valid(fadeIn,0,3000)||!valid(fadeOut,0,3000)||fadeIn+fadeOut>clip.duration_ms)return 'Fades must each be at most three seconds and cannot overlap.';if(asset.mime_type.startsWith('image/')?offset!==0:offset+clip.duration_ms>durationOf(asset)+25)return 'A trim exceeds the decoded source duration.';}
 for(const caption of timeline.captions)if(!caption.text.trim()||caption.text.length>500||!valid(caption.start_ms,0,total)||!valid(caption.end_ms,1,total)||caption.start_ms>=caption.end_ms)return 'Caption times and text must fit the timeline.';
 if(timeline.master_asset_id){const source=assets.find(a=>a.id===timeline.master_asset_id);if(!source?.mime_type.startsWith('audio/')||!valid(timeline.master_offset_ms,0,180000)||timeline.master_offset_ms+total>durationOf(source)+25)return 'The selected master audio excerpt must cover the entire timeline.';}
 return null;
}
export function reorder<T>(values:T[],index:number,delta:number):T[]{const next=[...values],target=index+delta;if(index<0||target<0||index>=next.length||target>=next.length)return next;[next[index],next[target]]=[next[target],next[index]];return next;}
