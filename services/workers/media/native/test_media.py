import base64,hashlib,io,json,math,os,struct,tempfile,threading,time,unittest,wave
from pathlib import Path
from unittest.mock import patch
import httpx
from .music import settings,validate_music,MODEL,RELEASE,CHECKPOINT
from .video import settings as video_settings
from .effects import settings as effects_settings
from .validation import MediaError
from .pins import gpu_serial
from .client_media import generate_song
from .server import Store

def stereo():
 out=io.BytesIO()
 with wave.open(out,'wb') as f:
  f.setnchannels(2);f.setsampwidth(2);f.setframerate(48000);f.writeframes(b''.join(struct.pack('<hh',int(1000*math.sin(i/30)),int(1000*math.cos(i/30))) for i in range(4800)))
 return out.getvalue()
class MediaTests(unittest.TestCase):
 def test_music_exact_controls_and_conditioning(self):
  self.assertEqual(settings('An original piano melody',lyrics='')['inference_steps'],8)
  for p in [{'duration_seconds':120},{'seed':True},{'bpm':400},{'inference_steps':10},{'language':'bn'},{'reference_audio':'http://localhost'}]:
   with self.assertRaises(MediaError):settings('Music',p)
  with self.assertRaises(MediaError):settings('x'*501)
  with self.assertRaises(MediaError):settings('Music',lyrics='x'*4097)
 def test_music_full_decode_and_integrity(self):
  data=stereo();meta=validate_music(data,duration_seconds=10);self.assertEqual((meta['channels'],meta['sample_rate']),(2,48000))
  for bad in [data[:-1],b'bad']:
   with self.assertRaises(MediaError):validate_music(bad,duration_seconds=10)
  with self.assertRaises(MediaError):validate_music(data,duration_seconds=10,expected={**meta,'sha256':'changed'})
 def test_video_rejects_unmeasured_presets_and_conditioning(self):
  self.assertEqual(video_settings('A still life')['width'],864)
  for p in [{'width':1280},{'height':720},{'duration_seconds':6},{'num_inference_steps':50},{'seed':True},{'audio':'master.wav'}]:
   with self.assertRaises(MediaError):video_settings('A still life',p)
 def test_effect_caps_do_not_enable_references_or_unmeasured_lengths(self):
  self.assertEqual(effects_settings('Gentle rain')['duration_seconds'],4)
  for p in [{'duration_seconds':30},{'duration_seconds':True},{'seed':-1},{'language':'bn'},{'reference_audio':'private.wav'}]:
   with self.assertRaises(MediaError):effects_settings('Rain',p)
 def test_shared_gpu_queue_cancellation(self):
  with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'TULSHE_MEDIA_GPU_LOCK':tmp+'/gpu.lock'}):
   result=[];cancel=threading.Event()
   def waiting():
    try:
     with gpu_serial(cancel.is_set):result.append('entered')
    except InterruptedError:result.append('cancelled')
   with gpu_serial():
    thread=threading.Thread(target=waiting);thread.start();time.sleep(.1);cancel.set();thread.join(1)
   self.assertEqual(result,['cancelled'])
 def test_unknown_submit_gets_one_post_and_tamper_is_quarantined(self):
  data=stereo();digest='sha256:'+'b'*64;posts=[]
  meta={**validate_music(data,duration_seconds=10),'model_id':MODEL,'release_id':RELEASE,'checkpoint_digest':CHECKPOINT,'runtime_image_digest':digest}
  def handle(req):
   if req.url.path=='/healthz':return httpx.Response(200,json={'ready':True,**{k:meta[k] for k in ['model_id','release_id','checkpoint_digest','runtime_image_digest']}})
   if req.method=='POST':posts.append(req);raise httpx.ReadTimeout('lost ack')
   return httpx.Response(200,json={'state':'completed','metadata':meta,'audio_base64':base64.b64encode(data).decode()})
  with tempfile.TemporaryDirectory() as tmp:
   token=Path(tmp)/'token';token.write_text('s'*64);out=Path(tmp)/'song.wav'
   with patch.dict(os.environ,{'TULSHE_MEDIA_TOKEN_FILE':str(token)}):
    generate_song('Music',{'duration_seconds':10},out,job_id='song1',workspace_id='alpha',_transport=httpx.MockTransport(handle))
    self.assertEqual(out.read_bytes(),data);self.assertEqual(len(posts),1)
    meta['sha256']='bad';out.unlink()
    with self.assertRaises(MediaError):generate_song('Music',{'duration_seconds':10},out,job_id='song2',workspace_id='alpha',_transport=httpx.MockTransport(handle))
    self.assertFalse(out.exists());self.assertFalse(out.with_suffix('.wav.quarantine').exists())
class VideoSandboxTests(unittest.TestCase):
 def test_native_video_has_exact_offline_complete_decode_and_manifest_duration(self):
  from .test_conditioned import sample_video
  from .client_media import _video_check
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'native.mp4';sample_video(path,864,480,24,121);metadata={'duration_ms':5042};_video_check(path,metadata,lambda:False)
   self.assertTrue(metadata['decode_sandbox']['full_decode']);self.assertEqual(metadata['decode_sandbox']['network'],'none')
   with self.assertRaises(MediaError):_video_check(path,{'duration_ms':5000},lambda:False)
 def test_native_video_decode_cancellation_never_uses_host_fallback(self):
  from .test_conditioned import sample_video
  from .client_media import _video_check
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'native.mp4';sample_video(path,864,480,24,121)
   with self.assertRaises(InterruptedError):_video_check(path,{'duration_ms':5042},lambda:True)
if __name__=='__main__':unittest.main()
