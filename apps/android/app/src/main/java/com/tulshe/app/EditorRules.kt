package com.tulshe.app

import com.tulshe.sdk.Asset
import com.tulshe.sdk.Timeline

object EditorRules {
 fun duration(asset:Asset)=asset.technical?.duration_ms?:asset.manifest?.duration_ms?:0L
 fun error(timeline:Timeline,assets:List<Asset>):String?{
  val clips=timeline.clips.orEmpty();val total=clips.sumOf{it.duration_ms};val width=timeline.width?:1280;val height=timeline.height?:720
  if(clips.size>16||total>180000)return "Keep the timeline within16 clips and three minutes."
  if(width !in 256..1920||height !in 256..1920||width%2!=0L||height%2!=0L||width*height>2073600)return "Choose even canvas dimensions within the1080p pixel limit."
  for(clip in clips){val asset=assets.find{it.id==clip.asset_id&&it.state=="ready"}?:return "A source is unavailable. Remove or replace it.";val offset=clip.offset_ms?:0;val fadeIn=clip.fade_in_ms?:0;val fadeOut=clip.fade_out_ms?:0;if(clip.duration_ms !in 100..180000||offset !in 0..180000)return "Choose a valid trim and duration of at least0.1 seconds.";if(fadeIn !in 0..3000||fadeOut !in 0..3000||fadeIn+fadeOut>clip.duration_ms)return "Fades cannot overlap or exceed three seconds.";if(if(asset.mime_type.startsWith("image/"))offset!=0L else offset+clip.duration_ms>duration(asset)+25)return "A trim exceeds the decoded source duration."}
  for(caption in timeline.captions.orEmpty())if(caption.text.isBlank()||caption.text.length>500||caption.start_ms<0||caption.start_ms>=caption.end_ms||caption.end_ms>total)return "Caption text and times must fit the timeline."
  timeline.master_asset_id?.let{id->val asset=assets.find{it.id==id};val offset=timeline.master_offset_ms?:0;if(asset==null||!asset.mime_type.startsWith("audio/")||offset<0||offset+total>duration(asset)+25)return "The master audio excerpt must cover the entire timeline."}
  return null
 }
}
