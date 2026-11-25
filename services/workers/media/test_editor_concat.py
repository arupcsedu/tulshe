"""Real strict-container regression for AAC joins and immutable master audio."""
from array import array
import hashlib,math,os,secrets,tempfile,unittest,wave
from pathlib import Path
from unittest.mock import patch
from services.api import config
from services.asset_processing.client import run_ffmpeg,probe
from . import editor

class EditorConcatTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name);cls.sources={}
  for index,(color,frequency) in enumerate([('blue',440),('red',880)]):
   path=cls.root/f'still-{index}.png'
   run_ffmpeg(['-f','lavfi','-i',f'color=c={color}:s=320x256:r=24','-frames:v','1','-threads','1',str(path)])
   cls.sources[f'image{index}']=(path,{'id':f'image{index}','mime_type':'image/png','checksum':hashlib.sha256(path.read_bytes()).hexdigest(),'metadata':{}})
   path=cls.root/f'aac-{index}.mp4'
   run_ffmpeg(['-f','lavfi','-i',f'color=c={color}:s=320x256:r=24','-f','lavfi','-i',f'sine=frequency={frequency}:sample_rate=48000','-t','0.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac','-ac','2',str(path)])
   cls.sources[f'video{index}']=(path,{'id':f'video{index}','mime_type':'video/mp4','checksum':hashlib.sha256(path.read_bytes()).hexdigest(),'metadata':{'probe':probe(path)}})
  cls.pcm=array('h')
  for index in range(3*48000):
   value=round(10000*math.sin(2*math.pi*317*index/48000));cls.pcm.extend([value,-value])
  if __import__('sys').byteorder!='little':cls.pcm.byteswap()
  path=cls.root/'master.wav'
  with wave.open(str(path),'wb') as output:output.setnchannels(2);output.setsampwidth(2);output.setframerate(48000);output.writeframes(cls.pcm.tobytes())
  cls.sources['master']=(path,{'id':'master','mime_type':'audio/wav','checksum':hashlib.sha256(path.read_bytes()).hexdigest(),'metadata':{'probe':probe(path)}})
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def render(self,ids,*,master=None,fmt='mp4',caption=False):
  timeline={'clips':[{'asset_id':ident,'offset_ms':0,'duration_ms':500,'fade_in_ms':0,'fade_out_ms':0} for ident in ids],'width':320,'height':256,'captions':[{'start_ms':0,'end_ms':800,'text':'Strict decoder caption'}] if caption else [],'master_asset_id':master,'master_offset_ms':500 if master else 0}
  job={'id':'join_'+secrets.token_hex(8),'workspace_id':'synthetic_workspace','project_id':'synthetic_project','payload':{'project_id':'synthetic_project','capability_id':'export-'+fmt,'input':{'timeline':timeline,'timeline_revision':2},'limits':{'max_output_bytes':134217728}}}
  with patch.object(config,'DATA_ROOT',self.root),patch.object(editor,'materialize',side_effect=lambda workspace,project,ident,stack:self.sources[ident]):result=editor.export(job)
  return result
 def unchanged(self):
  self.assertTrue(all(hashlib.sha256(path.read_bytes()).hexdigest()==row['checksum'] for path,row in self.sources.values()))
 def test_aac_bearing_segments_concat_video_only_under_strict_decoder(self):
  sources=[self.sources[name][0] for name in ['video0','video1']];joined=self.root/'aac-video-join.mp4'
  editor._concat_segments(sources,joined,lambda:False,video=True)
  meta=probe(joined,count_frames=True);self.assertTrue(meta['_sandbox']['full_decode']);self.assertEqual([s['codec_type'] for s in meta['streams']],['video']);self.assertEqual(int(meta['streams'][0]['nb_read_frames']),24);self.unchanged()
 def test_q13_stills_caption_and_master_plus_exact_wav_excerpt(self):
  path,mime,manifest=self.render(['image0','image1'],master='master',caption=True)
  self.assertEqual((mime,manifest['duration_ms'],manifest['width'],manifest['height'],manifest['caption_mode']),('video/mp4',1000,320,256,'burned_in'))
  self.assertEqual(manifest['master']['offset_ms'],500);self.assertEqual([s['asset_id'] for s in manifest['source_assets']],['image0','image1']);self.assertTrue(probe(path)['_sandbox']['full_decode'])
  wav,_,_=self.render(['image0','image1'],master='master',fmt='wav')
  with wave.open(str(wav),'rb') as decoded:self.assertEqual(decoded.readframes(decoded.getnframes()),self.pcm.tobytes()[24000*4:72000*4])
  self.unchanged()
 def test_without_master_preserves_each_aac_clip_audio_and_exact_pcm_boundaries(self):
  path,_,manifest=self.render(['video0','video1']);self.assertIsNone(manifest['master']);self.assertEqual(manifest['duration_ms'],1000);self.assertTrue(manifest['audio_present'])
  folder=path.parent;parts=[]
  for index in range(2):
   with wave.open(str(folder/f'clip-{index:02}.wav'),'rb') as source:self.assertEqual(source.getnframes(),24000);parts.append(source.readframes(source.getnframes()))
  with wave.open(str(folder/'joined-audio.wav'),'rb') as joined:self.assertEqual(joined.getnframes(),48000);self.assertEqual(joined.readframes(joined.getnframes()),b''.join(parts))
  decoded=folder/'decoded.wav';run_ffmpeg(['-i',str(path),'-map','0:a:0','-ar','48000','-ac','2','-c:a','pcm_s16le',str(decoded)])
  with wave.open(str(decoded),'rb') as source:samples=array('h',source.readframes(source.getnframes()))
  if __import__('sys').byteorder!='little':samples.byteswap()
  for start,frequency in [(4800,440),(31200,880)]:
   window=samples[start*2:(start+9600)*2:2];crossings=sum(a<=0<b for a,b in zip(window,window[1:]));self.assertAlmostEqual(crossings/.2,frequency,delta=10);self.assertGreater(sum(v*v for v in window)/len(window),100000)
  self.assertTrue(probe(path)['_sandbox']['full_decode']);self.unchanged()
 def test_without_master_stills_have_exact_duration_silent_pcm(self):
  path,_,manifest=self.render(['image0','image1']);self.assertTrue(manifest['audio_present']);self.assertEqual(manifest['duration_ms'],1000)
  with wave.open(str(path.parent/'joined-audio.wav'),'rb') as source:self.assertEqual(source.getnframes(),48000);self.assertFalse(any(source.readframes(source.getnframes())))
  self.unchanged()
 def test_audio_clip_without_master_keeps_audio_with_generated_black_video(self):
  path,_,manifest=self.render(['master']);self.assertEqual(manifest['duration_ms'],500);self.assertTrue(manifest['audio_present']);self.assertIsNone(manifest['master']);self.assertTrue(probe(path)['_sandbox']['full_decode']);self.unchanged()
 def test_private_broker_still_audio_recipe_and_exact_duration(self):
  from services.asset_processing.test_broker import BrokerTests
  BrokerTests.setUpClass()
  try:
   with patch.dict(os.environ,BrokerTests.env):path,_,manifest=self.render(['image0','image1'])
   self.assertEqual(manifest['duration_ms'],1000);self.assertTrue(manifest['audio_present'])
   with wave.open(str(path.parent/'joined-audio.wav'),'rb') as source:self.assertEqual(source.getnframes(),48000);self.assertFalse(any(source.readframes(source.getnframes())))
  finally:BrokerTests.tearDownClass()


 def test_private_broker_lease_scratch_symlink_keeps_canonical_paths_and_master(self):
  from services.asset_processing.test_broker import BrokerTests
  data=self.root/'symlink-broker-data';data.mkdir()
  worker=self.root/'symlink-broker-worker';worker.mkdir()
  (data/'scratch').symlink_to(worker,target_is_directory=True)
  timeline={'clips':[{'asset_id':ident,'offset_ms':0,'duration_ms':500,'fade_in_ms':0,'fade_out_ms':0} for ident in ['video0','video1']],
    'width':320,'height':256,'captions':[{'start_ms':0,'end_ms':800,'text':'Lease scratch caption'}],
    'master_asset_id':'master','master_offset_ms':500}
  BrokerTests.setUpClass()
  try:
   with patch.dict(os.environ,BrokerTests.env),patch.object(config,'DATA_ROOT',data),patch.object(editor,'materialize',side_effect=lambda workspace,project,ident,stack:self.sources[ident]):
    for fmt in ['mp4','wav','mp3']:
     ident='join_symlink_'+secrets.token_hex(8);token='lease_'+secrets.token_hex(16)
     job={'id':ident,'_lease_token':token,'workspace_id':'synthetic_workspace','project_id':'synthetic_project',
       'payload':{'project_id':'synthetic_project','capability_id':'export-'+fmt,'input':{'timeline':timeline,'timeline_revision':3},'limits':{'max_output_bytes':134217728}}}
     path,mime,manifest=editor.export(job)
     self.assertEqual(path.parent,worker/ident/token)
     self.assertEqual(manifest['master'],{'asset_id':'master','sha256':self.sources['master'][1]['checksum'],'offset_ms':500,'duration_ms':1000})
     self.assertEqual([row['asset_id'] for row in manifest['source_assets']],['video0','video1'])
     self.assertEqual(manifest['captions'],timeline['captions']);self.assertTrue(manifest['originals_immutable'])
     actual=probe(path,count_frames=True);self.assertTrue(actual['_sandbox']['full_decode']);self.assertEqual(actual['_sandbox']['network'],'none')
     audio=[stream for stream in actual['streams'] if stream['codec_type']=='audio'];video=[stream for stream in actual['streams'] if stream['codec_type']=='video']
     self.assertEqual(len(audio),1);self.assertEqual(int(audio[0]['sample_rate']),48000);self.assertEqual(audio[0]['channels'],2)
     if fmt=='mp4':
      self.assertEqual(mime,'video/mp4');self.assertEqual(manifest['caption_mode'],'burned_in')
      self.assertEqual(len(video),1);self.assertEqual((video[0]['width'],video[0]['height'],int(video[0]['nb_read_frames'])),(320,256,24))
      self.assertEqual((video[0]['codec_name'],audio[0]['codec_name']),('h264','aac'))
     else:
      self.assertEqual(video,[]);self.assertEqual(audio[0]['codec_name'],'pcm_s16le' if fmt=='wav' else 'mp3')
     if fmt=='wav':
      with wave.open(str(path),'rb') as decoded:
       self.assertEqual((decoded.getnchannels(),decoded.getframerate(),decoded.getsampwidth(),decoded.getnframes()),(2,48000,2,48000))
       self.assertEqual(decoded.readframes(decoded.getnframes()),self.pcm.tobytes()[24000*4:72000*4])
   self.unchanged()
  finally:BrokerTests.tearDownClass()

if __name__=='__main__':unittest.main()
