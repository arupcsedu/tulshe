"""Conditioning source boundaries; synthetic media and injected native invocations only."""
import dataclasses,hashlib,json,os,subprocess,sys,tempfile,time,unittest,wave
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from .conditioned import *

def sample_video(path,width=1024,height=704,fps=16,frames=80):
 subprocess.run([codec_binary('ffmpeg'),'-nostdin','-v','error','-f','lavfi','-i',f'color=c=blue:s={width}x{height}:r={fps}:d={frames/fps}','-f','lavfi','-i',f'sine=frequency=440:sample_rate=48000:duration={frames/fps}','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac','-shortest','-y',str(path)],check=True,timeout=15)
class ConditionedTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.image=self.root/'performer.png';Image.new('RGB',(64,64),(20,30,40)).save(self.image)
  self.audio=self.root/'master.wav'
  with wave.open(str(self.audio),'wb') as output:output.setnchannels(1);output.setsampwidth(2);output.setframerate(24000);output.writeframes(b'\x00\x10'*24000*10)
  self.reference=LocalAsset('asset_reference','workspace_alpha',self.image,'image/png',digest(self.image));self.master=LocalAsset('asset_master','workspace_alpha',self.audio,'audio/wav',digest(self.audio))
  self.consent=ConditioningConsent('asset_reference','subject_test',True,evidence_id='consent_test');self.calls=[]
 def tearDown(self):self.temp.cleanup()
 def adapter(self,target='wan22-performer',runner=None):
  profile=ConditionedProfile(target,self.root,self.root,'a'*64,'sha256:'+'b'*64)
  return NativeConditionedAdapter(profile,asset_root=self.root,runner=runner)
 def test_all_targets_block_by_default_before_any_model_import_or_dispatch(self):
  for target,spec in TARGETS.items():
   adapter=self.adapter(target,runner=lambda *a,**kw:self.fail('not authorized'));self.assertFalse(adapter.readiness()['available'])
   with self.assertRaises(MediaError) as caught:adapter.generate('A person speaks.',self.root/'blocked.mp4',workspace_id='workspace_alpha',job_id='job_test',master=self.master if spec['needs_audio'] else None,reference=self.reference if spec['needs_image'] else None,performer_consent=self.consent)
   self.assertEqual(caught.exception.code,'CONDITIONING_DISABLED')
 def test_performer_consent_is_exact_and_bound_to_the_reference_before_loading(self):
  adapter=self.adapter()
  for consent in [None,dataclasses.replace(self.consent,accepted=1),dataclasses.replace(self.consent,reference_asset_id='other'),dataclasses.replace(self.consent,purpose='training'),dataclasses.replace(self.consent,evidence_id='')]:
   with self.assertRaises(MediaError) as caught:adapter.generate('A person speaks.',self.root/'x.mp4',workspace_id='workspace_alpha',job_id='job_test',master=self.master,reference=self.reference,performer_consent=consent)
   self.assertEqual(caught.exception.code,'PERFORMER_CONSENT_REQUIRED')
 def test_cross_tenant_changed_hash_mime_and_symlink_assets_rejected(self):
  adapter=self.adapter();target=self.root/'sanitized.png'
  for asset in [dataclasses.replace(self.reference,workspace_id='workspace_beta'),dataclasses.replace(self.reference,sha256='0'*64),dataclasses.replace(self.reference,mime_type='image/jpeg')]:
   with self.assertRaises(MediaError):adapter._image(asset,'workspace_alpha',target)
  link=self.root/'link.png';link.symlink_to(self.image)
  with self.assertRaises(MediaError):adapter._image(dataclasses.replace(self.reference,path=link),'workspace_alpha',target)
 def test_audio_excerpt_exact_offset_bytes_and_original_preserved(self):
  adapter=self.adapter();before=self.audio.read_bytes();excerpt=adapter._excerpt(self.master,'workspace_alpha',self.root/'excerpt.wav',2000,5000)
  with wave.open(str(excerpt),'rb') as output:self.assertEqual(output.getnframes(),120000);self.assertEqual(output.readframes(120000),b'\x00\x10'*120000)
  self.assertEqual(self.audio.read_bytes(),before)
  for offset in [-1,6000,True]:
   with self.assertRaises(MediaError):adapter._excerpt(self.master,'workspace_alpha',self.root/'bad.wav',offset,5000)
 def test_missing_incompatible_inputs_fail_instead_of_unconditioned_fallback(self):
  for target in TARGETS:
   with self.assertRaises(MediaError):self.adapter(target).generate('Original prompt',self.root/'out.mp4',workspace_id='workspace_alpha',job_id='job_test')
 def test_wan_uses_original_audio_image_and_no_tts_or_cloud_prompt_extension(self):
  adapter=self.adapter();command=adapter.command('Original prompt',Path('/private/master.wav'),Path('/private/reference.png'),Path('/private/output.mp4'),42)
  self.assertEqual(command[1],str(self.root/'generate.py'));self.assertEqual(command[command.index('--task')+1],'s2v-14B');self.assertEqual(command[command.index('--audio')+1],'/private/master.wav');self.assertEqual(command[command.index('--image')+1],'/private/reference.png');self.assertNotIn('--enable_tts',command);self.assertNotIn('--use_prompt_extend',command)
 def test_ltx_uses_actual_a2vid_module_and_all_exact_components(self):
  adapter=self.adapter('ltx25-audio');files=[];components={}
  for key in ['transformer','text_encoder','video_vae','audio_vae','spatial_upsampler','distilled_lora']:
   name=key+'.safetensors';(self.root/name).write_bytes(b'synthetic-not-model');components[key]=name;files.append({'path':name})
  (self.root/'snapshot-manifest.json').write_text(json.dumps({'files':files}));adapter.profile=dataclasses.replace(adapter.profile,component_files=components)
  command=adapter.command('Original prompt',self.audio,None,self.root/'out.mp4',11);self.assertEqual(command[1:3],['-m','ltx_pipelines.a2vid_two_stage']);self.assertIn('--audio-path',command);self.assertIn('--distilled-lora',command);self.assertNotIn('--enhance-prompt',command);self.assertNotIn('--audio-max-duration',command)
  adapter.profile=dataclasses.replace(adapter.profile,component_files={})
  with self.assertRaises(MediaError):adapter.command('Original',self.audio,None,self.root/'out.mp4',11)
 def test_mocked_wan_dispatch_full_decode_returns_original_master_lineage(self):
  def runner(command,**kw):
   self.calls.append(command);sample_video(command[command.index('--save_file')+1]);self.assertTrue(Path(command[command.index('--audio')+1]).exists());self.assertTrue(Path(command[command.index('--image')+1]).exists())
  adapter=self.adapter(runner=runner);before=digest(self.audio)
  with patch.object(adapter,'_gate'):
   metadata=adapter.generate('Original prompt',self.root/'out.mp4',workspace_id='workspace_alpha',job_id='job_test',master=self.master,reference=self.reference,performer_consent=self.consent,master_offset_ms=2000)
  self.assertEqual(metadata['master_asset_id'],'asset_master');self.assertEqual(metadata['master_offset_ms'],2000);self.assertEqual(metadata['master_source_sha256'],before);self.assertEqual(digest(self.audio),before);self.assertEqual(metadata['validation_state'],'quarantined');self.assertTrue(metadata['master_source_unchanged']);self.assertFalse(metadata['master_audio_preserved']);self.assertNotIn('master_preserved',metadata);self.assertFalse(metadata['qualified']);self.assertEqual(metadata['frame_count'],80);self.assertEqual(len(self.calls),1);self.assertFalse(list(self.root.glob('conditioned-*')))
 def test_mocked_kandinsky_native_audio_receives_real_excerpt_not_posthoc_mux(self):
  adapter=self.adapter('kandinsky6-master-audio');calls=[]
  def pipe(**kw):
   calls.append(kw);self.assertTrue(Path(kw['audio']).exists());sample_video(kw['save_path'],864,480,24,121)
  adapter.kandinsky_factory=lambda profile:pipe
  with patch.object(adapter,'_gate'):
   result=adapter.generate('Original',self.root/'audio-shot.mp4',workspace_id='workspace_alpha',job_id='job_test',master=self.master,master_offset_ms=1000)
  self.assertEqual(calls[0]['text'],'Original');self.assertIn('audio',calls[0]);self.assertNotIn('image',calls[0]);self.assertEqual(result['master_asset_id'],'asset_master');self.assertEqual(result['frame_count'],121)
 def test_mocked_kandinsky_diffusers_receives_sanitized_image_and_stop_callback(self):
  adapter=self.adapter('kandinsky6-image');calls=[]
  class Generator:
   def __init__(self,device):self.device=device
   def manual_seed(self,seed):self.seed=seed;return self
  class Audio:
   def __getitem__(self,key):return self
  class Pipe:
   audio_sample_rate=44100
   def __call__(self,**kw):calls.append(kw);return SimpleNamespace(frames=[[None]],audio=[Audio()])
  adapter.kandinsky_factory=lambda profile:Pipe()
  def encode(frames,**kw):sample_video(kw['output_path'],864,480,24,121)
  with patch.object(adapter,'_gate'),patch.dict(sys.modules,{'torch':SimpleNamespace(Generator=Generator),'diffusers.utils':SimpleNamespace(encode_video=encode)}):
   result=adapter.generate('Original',self.root/'image-shot.mp4',workspace_id='workspace_alpha',job_id='job_test',reference=self.reference)
  self.assertEqual(calls[0]['image'].size,(64,64));self.assertIn('callback_on_step_end',calls[0]);self.assertNotIn('audio',calls[0]);self.assertEqual(result['reference_asset_id'],'asset_reference');self.assertIsNone(result['master_asset_id'])
 def test_cancel_before_dispatch_and_after_native_output_removes_all_payloads(self):
  def runner(command,**kw):sample_video(command[command.index('--save_file')+1]);stopped[0]=True
  adapter=self.adapter(runner=runner);stopped=[False]
  with patch.object(adapter,'_gate'):
   with self.assertRaises(InterruptedError):adapter.generate('Original',self.root/'out.mp4',workspace_id='workspace_alpha',job_id='job_test',master=self.master,reference=self.reference,performer_consent=self.consent,cancelled=lambda:stopped[0])
  self.assertFalse((self.root/'out.mp4').exists());self.assertFalse(list(self.root.glob('conditioned-*')))
 def test_private_process_timeout_and_cancel_kill_without_retries(self):
  start=time.monotonic()
  with self.assertRaises(MediaError):run_private_command([sys.executable,'-c','import time;time.sleep(30)'],cwd=self.root,cancelled=lambda:False,timeout_seconds=.05)
  self.assertLess(time.monotonic()-start,1)
  with self.assertRaises(InterruptedError):run_private_command([sys.executable,'-c','import time;time.sleep(30)'],cwd=self.root,cancelled=lambda:True,timeout_seconds=30)
 def test_wrong_geometry_rejected_by_independent_full_cpu_decode(self):
  output=self.root/'wrong.mp4';sample_video(output,320,240)
  with self.assertRaises(MediaError):validate_conditioned_video(output,TARGETS['wan22-performer'])
if __name__=='__main__':unittest.main()
