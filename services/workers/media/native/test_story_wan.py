"""CPU controls for the new WAN story binding; no model/GPU side effects."""
import copy,hashlib,json,os,stat,wave
from pathlib import Path
import pytest
from . import story_wan as binding,story_wan_worker as worker
from .validation import MediaError

PROMPT='An original blue cube slowly turns in warm studio light.'
def plan(seconds=5,seed=42):
    shots=[];elapsed=0
    while elapsed<seconds:
        length=min(5,seconds-elapsed);index=len(shots)
        shots.append({'index':index,'start_ms':elapsed*1000,'duration_seconds':length,
                      'prompt':PROMPT,'seed':(seed+index)%2147483648});elapsed+=length
    return {'schema_version':'video-scene-plan-v1','method':'source-bound-shot-plan-v1',
            'source_prompt_sha256':hashlib.sha256(PROMPT.encode()).hexdigest(),'duration_seconds':seconds,'shots':shots}

@pytest.mark.parametrize('seconds',[1,4,5,6,10,29,30])
def test_duration_plan_preserves_native_shot_work_and_exact_total(seconds):
    accepted,shots=binding.validate_request(PROMPT,{'duration_seconds':seconds},plan(seconds))
    assert accepted['duration_seconds']==seconds
    assert sum(s['duration_seconds']*24 for s in shots)==seconds*24
    assert len(shots)==(seconds+4)//5
    assert all(1<=s['duration_seconds']<=5 for s in shots)

@pytest.mark.parametrize('parameters',[
 {'duration_seconds':0},{'duration_seconds':31},{'duration_seconds':True},{'duration_seconds':5.5},
 {'width':768},{'height':512},{'frame_rate':25},{'num_inference_steps':4},
 {'seed':-1},{'seed':2147483648},{'unexpected':True}])
def test_unsupported_settings_never_enter_native_dispatch(parameters):
    with pytest.raises(MediaError):binding.validate_request(PROMPT,parameters,plan())

@pytest.mark.parametrize('change',['prompt','duration','index','gap','seed','shot-length','unknown-shot-field','over-six-shots'])
def test_scene_plan_cannot_change_original_identity_or_native_work(change):
    p=plan(10)
    if change=='prompt':p['source_prompt_sha256']='0'*64
    elif change=='duration':p['duration_seconds']=11
    elif change=='index':p['shots'][0]['index']=True
    elif change=='gap':p['shots'][1]['start_ms']=6000
    elif change=='seed':p['shots'][0]['seed']=43
    elif change=='shot-length':p['shots'][0]['duration_seconds']=6
    elif change=='unknown-shot-field':p['shots'][0]['image']='hidden.png'
    else:p['shots']*=4
    with pytest.raises(MediaError):binding.validate_request(PROMPT,{'duration_seconds':10},p)

def test_scene_seed_wrap_is_explicit_and_stable():
    _,shots=binding.validate_request(PROMPT,{'duration_seconds':10,'seed':2147483647},plan(10,2147483647))
    assert [s['seed']for s in shots]==[2147483647,0]

def test_shared_composer_scene_plan_enters_exact_wan_profile_without_rewriting():
    from . import story_video_spec as shared
    prompt='Scene 1: A blue cube rotates.\nScene 2: The cube settles onto the platform.'
    parameters=shared.settings('video-wan22',prompt,{'duration_seconds':30,'seed':2147483647})
    original=shared.scene_plan(prompt,parameters)
    accepted,shots=binding.validate_request(prompt,parameters,original)
    assert accepted['duration_seconds']==30 and len(shots)==6
    assert shots==original['shots']and shots[0]['prompt']=='A blue cube rotates.'
    assert shots[-1]['prompt']=='The cube settles onto the platform.'

@pytest.fixture
def snapshot(tmp_path,monkeypatch):
    root=tmp_path/'models';root.mkdir();rows=[]
    for name in sorted(binding.FILE_NAMES):
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(name.encode())
        rows.append({'path':name,'size_bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    value={'model_id':binding.MODEL_ID,'upstream_revision':binding.REVISION,'files':rows,
           'checkpoint_digest':hashlib.sha256(json.dumps(rows,sort_keys=True,separators=(',',':')).encode()).hexdigest()}
    authority=tmp_path/'authority.json';authority.write_text(json.dumps(value));monkeypatch.setattr(binding,'MANIFEST',authority)
    (root/'snapshot-manifest.json').write_text(json.dumps(value));source=tmp_path/'source';source.mkdir()
    def output(command,**kwargs):return binding.NATIVE_SOURCE+'\n'if command[-1]=='HEAD'else''
    monkeypatch.setattr(binding.subprocess,'check_output',output)
    profile={'model_path':str(root),'source_path':str(source),'checkpoint_digest':value['checkpoint_digest'],
             'component_files':binding.COMPONENT_FILES,'max_execution_seconds':10800,'python_path':'/opt/wan/bin/python'}
    return root,source,value,profile

@pytest.mark.parametrize('change',['weight','symlink','hardlink','source','roles','budget','authority'])
def test_snapshot_and_source_changes_are_refused_before_native_process(snapshot,tmp_path,monkeypatch,change):
    root,source,m,profile=snapshot;adapter=binding.NativeWANStoryBinding(profile,asset_root=tmp_path/'work')
    adapter._gate()
    if change=='weight':(root/'config.json').write_text('different')
    elif change=='symlink':
        p=root/'config.json';p.unlink();p.symlink_to(root/'configuration.json')
    elif change=='hardlink':os.link(root/'config.json',root/'linked')
    elif change=='source':monkeypatch.setattr(binding.subprocess,'check_output',lambda *a,**k:'changed\n')
    elif change=='roles':profile['component_files']={}
    elif change=='budget':profile['max_execution_seconds']=600
    else:
        m['files'][0]['path']='../outside';binding.MANIFEST.write_text(json.dumps(m))
    with pytest.raises(MediaError):adapter._gate()

def test_private_request_contains_original_scene_and_never_puts_prompt_on_argv(snapshot,tmp_path,monkeypatch):
    _,_,_,profile=snapshot;adapter=binding.NativeWANStoryBinding(profile,asset_root=tmp_path/'work');output=tmp_path/'out.mp4';captured={}
    def run(path,*,cancelled):
        info=path.stat();assert stat.S_IMODE(info.st_mode)==0o600
        captured.update(json.loads(path.read_text()));output.write_bytes(b'native-test-output')
    monkeypatch.setattr(adapter,'_run',run)
    metadata=adapter.generate(PROMPT,{'duration_seconds':10},output,scene_plan=plan(10))
    assert captured['prompt']==PROMPT and captured['scene_plan']==plan(10)
    assert captured['reference_path']is None and captured['master_path']is None
    assert metadata['generated_segments']==2 and metadata['native_generation_frames']==[121,121]
    assert metadata['output_frames_per_segment']==[120,120]and metadata['audio_generated']is False and metadata['audio_present']is False
    assert metadata['model_conditions_on_audio']is False
    assert not list((tmp_path/'work').iterdir())

def test_cancel_before_native_does_not_create_output_or_request(snapshot,tmp_path,monkeypatch):
    _,_,_,profile=snapshot;adapter=binding.NativeWANStoryBinding(profile,asset_root=tmp_path/'work')
    monkeypatch.setattr(adapter,'_run',lambda *a,**k:pytest.fail('No native process allowed'))
    with pytest.raises(InterruptedError):adapter.generate(PROMPT,{},tmp_path/'out.mp4',scene_plan=plan(),cancelled=lambda:True)
    assert not list((tmp_path/'work').iterdir())

def test_assembly_without_audio_has_no_silence_source_or_hidden_loop(tmp_path):
    segments=[tmp_path/'shot-0.mp4',tmp_path/'shot-1.mp4']
    command=worker.assembly_command(segments,{'work_directory':str(tmp_path),'master_path':None,'output':str(tmp_path/'final.mp4')},{'duration_seconds':10})
    assert '-an'in command and command.count('-i')==1 and '-stream_loop'not in command and '-shortest'not in command
    assert command[command.index('-t')+1]=='10'
    assert (tmp_path/'segments.ffconcat').read_text()=="ffconcat version 1.0\nfile 'shot-0.mp4'\nfile 'shot-1.mp4'\n"

def test_native_encoder_bounds_bitrate_without_frame_interpolation(tmp_path):
    command=worker.video_encode_command(tmp_path/'shot-0.mp4',120)
    assert command[command.index('-framerate')+1]=='24'and command[command.index('-frames:v')+1]=='120'
    assert command[command.index('-maxrate')+1]=='3500k'and command[command.index('-bufsize')+1]=='3500k'
    assert '-vf'not in command and '-r'not in command and '-stream_loop'not in command

def test_assembly_uses_only_selected_audio_excerpt_and_preserves_full_video(tmp_path):
    command=worker.assembly_command([tmp_path/'shot-0.mp4'],{'work_directory':str(tmp_path),'master_path':'/private/master.wav','master_offset_ms':1250,'output':str(tmp_path/'final.mp4')},{'duration_seconds':5})
    assert command[command.index('-ss')+1]=='1.25'and '-an'not in command
    assert command.count('-i')==2 and '1:a:0'in command and '-shortest'not in command
    assert command[command.index('-t')+1]=='5'

def test_native_diagnostic_cannot_publish_prompt_messages_or_paths():
    try:raise ValueError('secret prompt /private/master.wav and credentials')
    except ValueError as error:result=worker.safe_diagnostic(error)
    text=json.dumps(result)
    assert 'secret prompt'not in text and '/private'not in text and 'credentials'not in text
    assert result['error_class']=='ValueError'and all(set(f)=={'file','function','line'}for f in result['frames'])

def native_request(snapshot,tmp_path,seconds=5,master=None,offset=0):
    models,source,m,profile=snapshot;work=tmp_path/'request';work.mkdir();path=work/'native-request.json'
    body={'schema_version':'wan-story-native-v1','model_path':str(models),'source_path':str(source),
          'checkpoint_digest':m['checkpoint_digest'],'parameters':{'duration_seconds':seconds},
          'prompt':PROMPT,'scene_plan':plan(seconds),'output':str(tmp_path/'output.mp4'),'work_directory':str(work),
          'reference_path':None,'master_path':str(master)if master else None,'master_offset_ms':offset}
    path.write_text(json.dumps(body));path.chmod(0o600);return path

def test_native_reader_requires_owner_private_request_and_new_output(snapshot,tmp_path):
    path=native_request(snapshot,tmp_path);body,settings,shots=worker.read_request(path)
    assert len(shots)==1 and settings['duration_seconds']==5
    path.chmod(0o644)
    with pytest.raises(MediaError):worker.read_request(path)
    path.chmod(0o600);Path(body['output']).write_bytes(b'existing-output')
    with pytest.raises(MediaError):worker.read_request(path)

def test_native_audio_excerpt_must_cover_actual_requested_duration(snapshot,tmp_path):
    master=tmp_path/'master.wav'
    with wave.open(str(master),'wb')as out:
        out.setnchannels(1);out.setsampwidth(2);out.setframerate(24000);out.writeframes(b'\0\0'*24000*10)
    path=native_request(snapshot,tmp_path,seconds=10,master=master)
    assert worker.read_request(path)[1]['duration_seconds']==10
    body=json.loads(path.read_text());body['master_offset_ms']=1;path.write_text(json.dumps(body))
    with pytest.raises(MediaError):worker.read_request(path)
