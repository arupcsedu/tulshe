"""CPU-only regression against Wan's immutable FFmpeg4.4 runtime binary.

The original failed model output was removed. These are synthetic H264 frames
and an original tone, proving the source mux bug without loading any model.
"""
import hashlib,math,os,struct,subprocess,wave
import pytest
from .conditioned import codec_binary,validate_conditioned_video,TARGETS
from .conditioned_wan import mux_arguments
from .validation import MediaError
from services.asset_processing.client import probe

IMAGE='sha256:5836d58ce84de96b2881d0595c170223ba412953f910e5d9a98d827fbe119db1'

def test_runtime_ffmpeg_shortest_truncates_aac_but_exact_bound_preserves_sync(tmp_path):
 if subprocess.run(['docker','image','inspect',IMAGE],capture_output=True).returncode:
  pytest.skip('Exact locally staged FFmpeg4.4 CPU runtime image is required; no pull or GPU permitted')
 silent=tmp_path/'silent.mp4';audio=tmp_path/'tone.wav'
 subprocess.run([codec_binary('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i','color=c=gray:s=1024x704:r=16','-frames:v','80','-c:v','libx264','-pix_fmt','yuv420p','-threads','2',str(silent)],check=True,timeout=20)
 with wave.open(str(audio),'wb') as f:
  f.setnchannels(1);f.setsampwidth(2);f.setframerate(24000)
  f.writeframes(b''.join(struct.pack('<h',round(10000*math.sin(2*math.pi*330*n/24000))) for n in range(120000)))
 checksum=hashlib.sha256(audio.read_bytes()).hexdigest()
 def mux(name,legacy=False):
  args=mux_arguments('/work/silent.mp4','/work/tone.wav','/work/'+name+'.mp4')
  if legacy:args=args[:-3]+['-shortest',args[-1]]
  command=['docker','run','--rm','--pull','never','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','--cpus','2','--memory','512m','--pids-limit','64','--tmpfs','/tmp:rw,size=32m','-e','CUDA_VISIBLE_DEVICES=','-v',str(tmp_path)+':/work:rw','--entrypoint',args[0],IMAGE,*args[1:]]
  subprocess.run(command,check=True,timeout=20,capture_output=True)
  return tmp_path/(name+'.mp4')
 old=mux('old',legacy=True);fixed=mux('fixed')
 before=probe(old,count_frames=True,max_duration_seconds=5.1,max_width=1024,max_height=704,max_tracks=2,max_frame_rate=16,max_frames=80)
 video,aac=sorted(before['streams'],key=lambda s:s['codec_type'],reverse=True)
 assert video['codec_type']=='video' and aac['codec_type']=='audio'
 assert (video['width'],video['height'],video['nb_read_frames'],video['avg_frame_rate'])==(1024,704,'80','16/1')
 assert float(video['duration'])==5 and float(aac['duration'])==4.864
 with pytest.raises(MediaError) as rejected:validate_conditioned_video(old,TARGETS['wan22-performer'])
 assert rejected.value.code=='OUTPUT_DECODE'
 accepted=validate_conditioned_video(fixed,TARGETS['wan22-performer'])
 assert (accepted['width'],accepted['height'],accepted['frame_count'],accepted['duration_ms'],accepted['av_drift_ms'])==(1024,704,80,5000,0)
 assert accepted['codec']=='h264+aac' and accepted['decode_sandbox']['full_decode'] is True
 assert hashlib.sha256(audio.read_bytes()).hexdigest()==checksum
