"""CPU boundary tests; no model load or physical GPU calls."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import base64,hashlib,json,wave
import pytest
from . import story_video_spec as spec,story_video_runtime as runtime
from .validation import MediaError

@pytest.mark.parametrize('capability',list(spec.PROFILES))
@pytest.mark.parametrize('duration',range(1,31))
def test_each_accepted_duration_has_complete_source_bound_timeline(capability,duration):
 p=spec.settings(capability,'Scene 1: A blue cube turns.\nScene 2: A red sphere rises.',{'duration_seconds':duration,'seed':2147483647})
 plan=spec.scene_plan('Scene 1: A blue cube turns.\nScene 2: A red sphere rises.',p)
 assert sum(s['duration_seconds']for s in plan['shots'])==duration
 assert all(1<=s['duration_seconds']<=5 for s in plan['shots'])
 assert plan['shots'][0]['start_ms']==0 and plan['shots'][-1]['start_ms']+plan['shots'][-1]['duration_seconds']*1000==duration*1000
 assert plan['model_calls']==0 and plan['invented_scene_details']is False
 rendered='\n'.join(s['prompt']for s in plan['shots'])
 assert 'A blue cube turns.'in rendered and 'A red sphere rises.'in rendered


@pytest.mark.parametrize('source_scenes',[0,1,2,3,5,6,7,8,12,20])
@pytest.mark.parametrize('duration',range(1,31))
def test_all_explicit_source_scenes_reach_shots_in_order_with_shared_context(source_scenes,duration):
 context='No people or text. Keep the camera static.\nUse a watercolor palette.'
 contents=[f'Original source item {index:02d}: object {index:02d} moves.'for index in range(source_scenes)]
 lines=[f'{"Scene"if index%2==0 else"Shot"} {index+1}: {text}'for index,text in enumerate(contents)]
 prompt=context+'\n'+'\n'.join(lines)if lines else'\n'+context+'\n'
 seed=2147483646
 parameters=spec.settings('video-wan22',prompt,{'duration_seconds':duration,'seed':seed})
 plan=spec.scene_plan(prompt,parameters);shots=plan['shots'];count=(duration+4)//5
 assert len(shots)==count and plan['source_scenes']==source_scenes
 assert plan['model_calls']==0 and plan['invented_scene_details']is False
 assert plan['method']=='source-bound-shot-plan-v1'
 assert set(plan)=={'schema_version','method','source_prompt_sha256','duration_seconds','shots','model_calls','source_scenes','invented_scene_details'}
 assert plan['source_prompt_sha256']==hashlib.sha256(prompt.encode()).hexdigest()
 observed=[];elapsed=0
 for index,shot in enumerate(shots):
  assert shot['index']==index and shot['start_ms']==elapsed*1000
  assert shot['duration_seconds']==min(5,duration-elapsed)
  assert shot['seed']==(seed+index)%2147483648
  elapsed+=shot['duration_seconds']
  if not source_scenes:assert shot['prompt']==prompt
  else:assert shot['prompt'].startswith(context+'\n')
  positions=sorted((shot['prompt'].index(text),number)for number,text in enumerate(contents)if text in shot['prompt'])
  assigned=[number for _position,number in positions]
  assert assigned==sorted(assigned)
  assert shot['prompt']=='\n'.join([context]+[contents[number]for number in assigned])if source_scenes else shot['prompt']==prompt
  observed.extend(assigned)
 assert elapsed==duration
 assert observed==sorted(observed)and sorted(set(observed))==list(range(source_scenes))
 if source_scenes>count:assert observed==list(range(source_scenes))
 elif source_scenes:assert observed==[min(index*source_scenes//count,source_scenes-1)for index in range(count)]

@pytest.mark.parametrize('duration',[0,31,1.5,True,None,'30'])
def test_duration_cannot_escape_integer_bounds(duration):
 with pytest.raises(MediaError):spec.settings('video-ltx25','An original scene',{'duration_seconds':duration})

def test_plain_scene_remains_original_and_unknown_native_controls_rejected():
 prompt='A scene without cuts; do not add a person.'
 p=spec.settings('video-ltx25',prompt,{'duration_seconds':30})
 assert all(s['prompt']==prompt for s in spec.scene_plan(prompt,p)['shots'])
 for values in({'width':1024},{'num_inference_steps':1},{'duration_seconds':5,'random_control':1}):
  with pytest.raises(MediaError):spec.settings('video-ltx25',prompt,values)
 with pytest.raises(MediaError):spec.settings('video-ltx25','Invalid \ud800 text',{})

def test_scene_specific_prompts_keep_global_negation_camera_and_style():
 prompt='No people or text. Keep a static wide camera.\nWatercolor style.\nScene 1: A cube turns.\nScene 2: A sphere rises.'
 plan=spec.scene_plan(prompt,spec.settings('video-wan22',prompt,{'duration_seconds':10}))
 assert [s['prompt']for s in plan['shots']]==[
  'No people or text. Keep a static wide camera.\nWatercolor style.\nA cube turns.',
  'No people or text. Keep a static wide camera.\nWatercolor style.\nA sphere rises.']

def ref(**patch):
 return {'asset_id':'asset_original','workspace_id':'workspace_a','project_id':'project_a','mime_type':'audio/wav','sha256':'a'*64,'size_bytes':1000,'expires_at':(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat(),**patch}

def test_prompt_only_refs_do_not_require_fabricated_sources():
 runtime.validate_refs({'duration_ms':30000,'master_offset_ms':0},workspace_id='workspace_a',duration_seconds=30,master_offset_ms=0)
 with pytest.raises(MediaError):runtime.validate_refs({'duration_ms':30000,'master_offset_ms':1},workspace_id='workspace_a',duration_seconds=30,master_offset_ms=1)

@pytest.mark.parametrize('patch',[{'workspace_id':'workspace_b'},{'sha256':'z'*64},{'expires_at':'2000-01-01T00:00:00+00:00'},{'mime_type':'audio/mpeg'},{'size_bytes':True},{'asset_id':'../../source'},{'private_path':'/private'}])
def test_source_scope_expiry_hash_and_type_are_closed(patch):
 with pytest.raises(MediaError):runtime.validate_refs({'master':ref(**patch),'duration_ms':10000,'master_offset_ms':0},workspace_id='workspace_a',duration_seconds=10,master_offset_ms=0)

def test_actual_wav_must_contain_the_entire_selected_excerpt(tmp_path):
 p=tmp_path/'source.wav'
 with wave.open(str(p),'wb')as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(b'\0\0'*24000*6)
 runtime.validate_local_source(p,'master',5,1000)
 for duration,offset in[(5,1001),(30,0)]:
  with pytest.raises(MediaError):runtime.validate_local_source(p,'master',duration,offset)
 p.write_bytes(p.read_bytes()[:-2])
 with pytest.raises(MediaError):runtime.validate_local_source(p,'master',5,0)

def probe_data(capability,duration,audio):
 p=spec.PROFILES[capability];streams=[{'codec_type':'video','codec_name':'h264','width':p['width'],'height':p['height'],'avg_frame_rate':'24/1','nb_read_frames':duration*24,'duration':str(duration)}]
 if audio:streams.append({'codec_type':'audio','codec_name':'aac','duration':str(duration)})
 return {'format':{'duration':str(duration)},'streams':streams,'_sandbox':{'full_decode':True}}

@pytest.mark.parametrize('capability,master,audio',[('video-ltx25',False,True),('video-ltx25',True,True),('video-wan22',False,False),('video-wan22',True,True)])
def test_full_decoder_matches_real_audio_policy(monkeypatch,tmp_path,capability,master,audio):
 from services.asset_processing import client
 path=tmp_path/'clip.mp4';path.write_bytes(b'x'*2048);seen={}
 def probe(*args,**kwargs):seen.update(kwargs);return probe_data(capability,30,audio)
 monkeypatch.setattr(client,'probe',probe)
 result=runtime.validate_output(path,capability,spec.settings(capability,'An original scene',{'duration_seconds':30}),has_master=master)
 assert result['frame_count']==720 and result['duration_ms']==30000 and result['audio_present']is audio
 assert seen['count_frames']is True and seen['max_frames']==720 and seen['max_duration_seconds']>30

@pytest.mark.parametrize('bad',['missing_audio','extra_audio','short_video','wrong_frame_count','wrong_geometry','nan_duration','not_full_decode','wrong_codec'])
def test_invalid_complete_output_never_publishes(monkeypatch,tmp_path,bad):
 from services.asset_processing import client
 cap='video-wan22'if bad=='extra_audio'else'video-ltx25';data=probe_data(cap,30,True)
 if bad=='missing_audio':data['streams'].pop()
 if bad=='short_video':data['streams'][0]['duration']='5'
 if bad=='wrong_frame_count':data['streams'][0]['nb_read_frames']=121
 if bad=='wrong_geometry':data['streams'][0]['height']=480
 if bad=='nan_duration':data['streams'][0]['duration']='nan'
 if bad=='not_full_decode':data['_sandbox']['full_decode']=False
 if bad=='wrong_codec':data['streams'][0]['codec_name']='rawvideo'
 monkeypatch.setattr(client,'probe',lambda *a,**k:data)
 path=tmp_path/'clip.mp4';path.write_bytes(b'x'*2048)
 with pytest.raises(MediaError):runtime.validate_output(path,cap,spec.settings(cap,'Scene',{'duration_seconds':30}),has_master=False)

@pytest.mark.parametrize('visible',['all','0','0,4','3',''])
def test_runtime_rejects_other_or_multiple_physical_devices(monkeypatch,visible):
 for key,value in {'TULSHE_GPU_PROFILE':'two-a100','TULSHE_STORY_PHYSICAL_DEVICE':'4','CUDA_VISIBLE_DEVICES':'0','NVIDIA_VISIBLE_DEVICES':visible,'TULSHE_STORY_RESOURCE_POOL_ID':'gpu-media','TULSHE_MEDIA_GPU_LOCK':'/shared/gpu4.lock','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}.items():monkeypatch.setenv(key,value)
 with pytest.raises(MediaError):runtime.placement()


@pytest.mark.parametrize('capability', ['video-ltx25', 'video-wan22'])
@pytest.mark.parametrize('resolution,aspect', [(r,a)for r in('480p','720p','1080p')for a in('16:9','9:16')])
def test_full_decoder_requires_selected_output_dimensions_and_frame_count(monkeypatch,tmp_path,capability,resolution,aspect):
 from services.asset_processing import client
 parameters=spec.settings(capability,'An original scene',{'resolution':resolution,'aspect_ratio':aspect,'duration_seconds':30})
 geometry=spec.geometry(capability,parameters);audio=capability=='video-ltx25';data=probe_data(capability,30,audio);seen={}
 data['streams'][0].update(width=geometry['width'],height=geometry['height'])
 def probe(*args,**kwargs):seen.update(kwargs);return data
 monkeypatch.setattr(client,'probe',probe)
 path=tmp_path/'selected.mp4';path.write_bytes(b'x'*2048)
 result=runtime.validate_output(path,capability,parameters)
 assert (result['width'],result['height'])==(geometry['width'],geometry['height'])
 assert result['frame_count']==720 and result['audio_present']is audio
 assert (seen['max_width'],seen['max_height'])==(geometry['width'],geometry['height'])
 # A complete native-grid video must still fail: the selected crop is the published contract.
 data['streams'][0].update(width=geometry['native_width'],height=geometry['native_height'])
 with pytest.raises(MediaError):runtime.validate_output(path,capability,parameters)
 data['streams'][0].update(width=geometry['width'],height=geometry['height'],nb_read_frames=721)
 with pytest.raises(MediaError):runtime.validate_output(path,capability,parameters)


@pytest.mark.parametrize('capability', ['video-ltx25', 'video-wan22'])
@pytest.mark.parametrize('resolution,aspect', [(r,a)for r in('480p','720p','1080p')for a in('16:9','9:16')])
def test_v2_native_request_boundary_requires_explicit_format_without_legacy_render_bypass(capability,resolution,aspect):
 # Construct only the request validator; no model initialization, files, GPU or runtime service.
 generator=object.__new__(runtime.StoryVideoGenerator);generator.capability_id=capability
 profile=spec.profile(capability)
 health={**profile,'runtime_image_digest':'sha256:'+'1'*64,'adapter_digest':'a'*64}
 generator.health=lambda:health
 prompt='An original blue cube turns in warm light.'
 parameters=spec.settings(capability,prompt,{'resolution':resolution,'aspect_ratio':aspect,'duration_seconds':1})
 body={'schema_version':'1.0.0','request_id':'request_format','workspace_id':'workspace_format','job_id':'job_format',
       **{key:health[key]for key in('capability_id','target','model_id','release_id','checkpoint_digest','runtime_image_digest','adapter_digest')},
       'prompt':prompt,'parameters':parameters,'conditioning_refs':{'duration_ms':1000,'master_offset_ms':0},
       'assets':{},'master_offset_ms':0,'scene_plan':spec.scene_plan(prompt,parameters)}
 assert generator.validate(body)==parameters
 legacy=spec.settings(capability,prompt,{'duration_seconds':1})
 body.update(parameters=legacy,scene_plan=spec.scene_plan(prompt,legacy))
 with pytest.raises(MediaError)as error:generator.validate(body)
 assert error.value.code=='VIDEO_FORMAT_REQUIRED'
