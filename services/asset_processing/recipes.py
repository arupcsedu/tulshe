"""Fixed transcode schema for the private broker; never accept caller argv."""
import math,re

class RecipeError(ValueError):pass
FILE=r'/inputs/f[0-9]+(?:\.[a-z0-9]{1,8})?'
NUMBER=r'(?:0|[1-9][0-9]*)(?:\.[0-9]{1,8})?'
OPTIONS={
 '-ss':('start_seconds',NUMBER),'-t':('duration_seconds',NUMBER),
 '-f':('input_format',r'(?:concat|lavfi|mov)'),'-safe':('safe_concat',r'1'),'-loop':('loop_image',r'1'),
 '-i':('source',FILE+r'|sine=frequency=[0-9]{1,5}:sample_rate=(?:24000|44100|48000)|color=c=[a-z]+:s=[0-9]{1,4}x[0-9]{1,4}(?::r=[0-9]{1,2})?|anullsrc=r=48000:cl=stereo'),
 '-map':('track',r'[0-9]{1,2}:[av]:0\??'),'-c':('codec',r'copy'),'-c:v':('video_codec',r'(?:copy|libx264|png|mjpeg)'),
 '-c:a':('audio_codec',r'(?:copy|aac|libmp3lame|pcm_s16le)'),'-preset':('quality_preset',r'(?:ultrafast|veryfast)'),
 '-tune':('encoder_tune',r'zerolatency'),'-pix_fmt':('pixel_format',r'(?:yuv420p|rgb24)'),
 '-ar':('sample_rate',r'(?:16000|24000|44100|48000)'),'-ac':('audio_channels',r'[12]'),
 '-movflags':('container_flags',r'\+faststart'),'-frames:v':('output_frames',r'1'),
 '-map_metadata':('strip_metadata',r'-1'),'-map_chapters':('strip_chapters',r'-1'),
 '-threads':('codec_threads',r'[12]'),'-filter_threads':('filter_threads',r'1'),
 '-enable_drefs':('external_references',r'0'),'-max_alloc':('allocation_limit',r'67108864'),
 '-protocol_whitelist':('file_protocol',r'(?:file|file,pipe|file,pipe,crypto)'),'-v':('verbosity',r'error'),
}
FLAGS={'-vn':'without_video','-sn':'without_subtitles','-dn':'without_data','-nostdin':'no_stdin','-xerror':'strict_decode'}
FILTERS={
 'scale':r'[0-9]{1,4}:[0-9]{1,4}:force_original_aspect_ratio=increase',
 'crop':r'[0-9]{1,4}:[0-9]{1,4}(?::2\*floor\(\(iw-ow\)\*(?:0|[1-9][0-9]{0,3})/2000\):2\*floor\(\(ih-oh\)\*(?:0|[1-9][0-9]{0,3})/2000\))?','setsar':r'1','fps':r'(?:24|25|30)','format':r'(?:yuv420p|rgb24)',
 'fade':r't=(?:in|out):st='+NUMBER+r':d='+NUMBER,
 'afade':r't=(?:in|out):st='+NUMBER+r':d='+NUMBER,'aresample':r'(?:16000|24000|44100|48000)',
 'apad':r'whole_len=[1-9][0-9]{0,6}','atrim':r'end_sample=[1-9][0-9]{0,6}',
 'subtitles':FILE+r':fontsdir=/opt/fonts',
}
def _filters(value):
 result=[]
 for item in value.split(','):
  kind,separator,parameters=item.partition('=')
  if not separator or kind not in FILTERS or not re.fullmatch(FILTERS[kind],parameters):raise RecipeError('Unsupported filter recipe')
  if kind=='crop' and parameters.count(':')==3:
   if any(int(anchor)>1000 for anchor in re.findall(r'\*([0-9]+)/2000',parameters)):raise RecipeError('Crop anchor exceeds bound')
  if kind in {'apad','atrim'} and int(parameters.split('=')[1])>8640000:raise RecipeError('Audio sample bound exceeded')
  result.append({'kind':kind,'parameters':parameters})
 if not 1<=len(result)<=12:raise RecipeError('Filter count exceeded')
 return result
def plan_from_arguments(arguments,output):
 if not isinstance(arguments,list) or not 1<=len(arguments)<=256 or arguments[-1]!=output:raise RecipeError('Unsupported transcode recipe')
 steps=[];index=0
 while index<len(arguments)-1:
  key=arguments[index]
  if key in FLAGS:steps.append({'operation':FLAGS[key]});index+=1;continue
  if index+1>=len(arguments)-1:raise RecipeError('Incomplete transcode recipe')
  value=str(arguments[index+1]);index+=2
  if key in {'-vf','-af'}:steps.append({'operation':'video_filters' if key=='-vf' else 'audio_filters','filters':_filters(value)});continue
  if key not in OPTIONS or not re.fullmatch(OPTIONS[key][1],value):raise RecipeError('Unsupported transcode option')
  if key in {'-ss','-t'} and not 0<=float(value)<=180:raise RecipeError('Transcode duration exceeds bound')
  steps.append({'operation':OPTIONS[key][0],'value':value})
 if not any(s['operation']=='source' for s in steps):raise RecipeError('A scoped source is required')
 return {'version':1,'steps':steps,'output_format':output.removeprefix('/work/output')}
def arguments_from_plan(plan):
 if not isinstance(plan,dict) or set(plan)!={'version','steps','output_format'} or plan['version']!=1 or plan['output_format'] not in {'.mp4','.wav','.mp3','.png','.jpg','.jpeg','.m4a'}:raise RecipeError('Unsupported transcode schema')
 if not isinstance(plan['steps'],list) or not 1<=len(plan['steps'])<=128:raise RecipeError('Invalid transcode steps')
 options={value[0]:(key,value[1]) for key,value in OPTIONS.items()};flags={value:key for key,value in FLAGS.items()};args=[]
 for step in plan['steps']:
  if not isinstance(step,dict):raise RecipeError('Invalid transcode step')
  op=step.get('operation')
  if op in flags:
   if set(step)!={'operation'}:raise RecipeError('Invalid transcode flag')
   args.append(flags[op]);continue
  if op in {'video_filters','audio_filters'}:
   if set(step)!={'operation','filters'} or not isinstance(step['filters'],list):raise RecipeError('Invalid filters')
   value=','.join(item['kind']+'='+item['parameters'] for item in step['filters'] if isinstance(item,dict) and set(item)=={'kind','parameters'})
   if len(_filters(value))!=len(step['filters']):raise RecipeError('Invalid filters')
   args+=['-vf' if op=='video_filters' else '-af',value];continue
  if op not in options or set(step)!={'operation','value'} or not isinstance(step['value'],str) or not re.fullmatch(options[op][1],step['value']):raise RecipeError('Invalid transcode option')
  if op in {'start_seconds','duration_seconds'} and not 0<=float(step['value'])<=180:raise RecipeError('Transcode duration exceeds bound')
  args += [options[op][0],step['value']]
 args.append('/work/output'+plan['output_format'])
 # Round-trip also requires a source and provides one shared semantic validator.
 if plan_from_arguments(args,args[-1])!=plan:raise RecipeError('Noncanonical transcode plan')
 return args
