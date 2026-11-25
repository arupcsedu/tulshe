"""Original color corpus and real pinned host/broker rendering of crop anchors."""
from array import array
import hashlib,json,math,os,secrets,tempfile,unittest,wave
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from services.api import config
from services.asset_processing.client import probe,run_ffmpeg
from . import editor


class CropFilterTests(unittest.TestCase):
 def test_absent_keeps_exact_legacy_crop(self):
  self.assertEqual(editor._crop_filter(320,256,{}),'crop=320:256')
 def test_explicit_center_is_fixed_chroma_expression(self):
  self.assertEqual(editor._crop_filter(320,256,{'framing':{'x':500,'y':500}}),'crop=320:256:2*floor((iw-ow)*500/2000):2*floor((ih-oh)*500/2000)')
 def test_malformed_frozen_framing_fails_closed(self):
  for value in [None,{},True,{'x':True,'y':0},{'x':0.0,'y':0},{'x':0,'y':1001},{'x':0,'y':0,'zoom':1}]:
   with self.subTest(value=value),self.assertRaises(ValueError):editor._crop_filter(320,256,{'framing':value})


class EditorFramingTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory(prefix='tulshe-framing-component-');cls.root=Path(cls.temp.name);cls.sources={};cls.observations=[]
  cls.colors=[(240,24,24),(24,224,24),(24,24,240)]
  for orientation,size in [('wide',(768,256)),('tall',(256,768))]:
   image=Image.new('RGB',size)
   for index,color in enumerate(cls.colors):
    box=(index*256,0,(index+1)*256,256) if orientation=='wide' else (0,index*256,256,(index+1)*256)
    image.paste(color,box)
   path=cls.root/f'{orientation}.png';image.save(path)
   cls.sources[orientation]=(path,{'id':orientation,'mime_type':'image/png','checksum':hashlib.sha256(path.read_bytes()).hexdigest(),'metadata':{}})
  video=cls.root/'wide-video.mp4'
  run_ffmpeg(['-loop','1','-i',str(cls.sources['wide'][0]),'-t','0.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p',str(video)])
  cls.sources['video']=(video,{'id':'video','mime_type':'video/mp4','checksum':hashlib.sha256(video.read_bytes()).hexdigest(),'metadata':{'probe':probe(video)}})
  cls.pcm=array('h')
  for index in range(2*48000):
   value=round(11000*math.sin(2*math.pi*317*index/48000));cls.pcm.extend([value,-value])
  if __import__('sys').byteorder!='little':cls.pcm.byteswap()
  path=cls.root/'master.wav'
  with wave.open(str(path),'wb') as target:target.setnchannels(2);target.setsampwidth(2);target.setframerate(48000);target.writeframes(cls.pcm.tobytes())
  cls.sources['master']=(path,{'id':'master','mime_type':'audio/wav','checksum':hashlib.sha256(path.read_bytes()).hexdigest(),'metadata':{'probe':probe(path)}})
 @classmethod
 def tearDownClass(cls):
  evidence=os.getenv('TULSHE_FRAMING_COMPONENT_EVIDENCE')
  if evidence:Path(evidence).write_text(json.dumps({'observations':cls.observations,'source_checksums':{key:row['checksum'] for key,(_,row) in cls.sources.items()},'source_files_unchanged':all(hashlib.sha256(path.read_bytes()).hexdigest()==row['checksum'] for path,row in cls.sources.values()),'temporary_root':str(cls.root)},indent=2)+'\n')
  cls.temp.cleanup()
 def render(self,source,framing=...,fmt='mp4'):
  clip={'asset_id':source,'offset_ms':0,'duration_ms':500,'fade_in_ms':0,'fade_out_ms':0}
  if framing is not ...:clip['framing']=framing
  timeline={'clips':[clip],'width':256,'height':256,'captions':[],'master_asset_id':'master','master_offset_ms':500}
  job={'id':'framing_'+secrets.token_hex(8),'workspace_id':'original_workspace','project_id':'original_project','payload':{'project_id':'original_project','capability_id':'export-'+fmt,'input':{'timeline':timeline,'timeline_revision':7},'limits':{'max_output_bytes':134217728}}}
  with patch.object(config,'DATA_ROOT',self.root),patch.object(editor,'materialize',side_effect=lambda workspace,project,ident,stack:self.sources[ident]):path,mime,manifest=editor.export(job)
  self.assertTrue(all(hashlib.sha256(path.read_bytes()).hexdigest()==row['checksum'] for path,row in self.sources.values()))
  self.assertEqual(manifest['duration_ms'],500);self.assertEqual(manifest['timeline_revision'],7);self.assertEqual(manifest['source_assets'][0]['sha256'],self.sources[source][1]['checksum'])
  self.assertEqual(manifest['master']['offset_ms'],500)
  if framing is ...:self.assertNotIn('framing',manifest['source_assets'][0])
  else:self.assertEqual(manifest['source_assets'][0]['framing'],framing)
  return path,manifest
 def inspect(self,path,expected,*,label):
  metadata=probe(path,count_frames=True);video=next(stream for stream in metadata['streams'] if stream['codec_type']=='video')
  self.assertTrue(metadata['_sandbox']['full_decode']);self.assertEqual((video['width'],video['height'],int(video['nb_read_frames'])),(256,256,12))
  frame=path.with_name('independent-frame.png');run_ffmpeg(['-i',str(path),'-map','0:v:0','-frames:v','1','-c:v','png','-threads','1','-pix_fmt','rgb24',str(frame)])
  with Image.open(frame) as image:
   pixels=[image.getpixel(point) for point in [(16,16),(128,128),(239,239),(16,239),(239,16)]]
  self.assertTrue(all(max(abs(a-b) for a,b in zip(pixel,expected))<=12 for pixel in pixels),(label,pixels,expected))
  self.observations.append({'label':label,'pixels':pixels,'expected_rgb':expected,'maximum_rgb_error':max(abs(a-b) for pixel in pixels for a,b in zip(pixel,expected)),'width':256,'height':256,'frames':12,'duration_ms':500,'full_decode':metadata['_sandbox']['full_decode'],'image_id':metadata['_sandbox']['image_id']})
  return pixels
 def test_near_center_far_still_anchors_on_both_axes(self):
  for source in ['wide','tall']:
   for index,anchor in enumerate([0,500,1000]):
    framing={'x':anchor if source=='wide' else 500,'y':anchor if source=='tall' else 500}
    with self.subTest(source=source,anchor=anchor):
     path,_=self.render(source,framing);self.inspect(path,self.colors[index],label=f'host-{source}-{anchor}')
 def test_video_anchors_and_legacy_center_pixel_parity(self):
  centered=None
  for index,anchor in enumerate([0,500,1000]):
   path,_=self.render('video',{'x':anchor,'y':500});pixels=self.inspect(path,self.colors[index],label=f'host-video-{anchor}')
   if anchor==500:centered=pixels
  path,_=self.render('video');self.assertEqual(self.inspect(path,self.colors[1],label='host-video-legacy-center'),centered)
 def test_framing_does_not_modify_exact_master_wav(self):
  for framing in [...,{'x':0,'y':1000}]:
   path,_=self.render('wide',framing,fmt='wav')
   with wave.open(str(path),'rb') as audio:
    self.assertEqual((audio.getframerate(),audio.getnchannels(),audio.getnframes()),(48000,2,24000))
    self.assertEqual(audio.readframes(audio.getnframes()),self.pcm.tobytes()[24000*4:48000*4])
 def test_authenticated_broker_executes_new_recipe_on_same_pinned_decoder(self):
  from services.asset_processing.test_broker import BrokerTests
  BrokerTests.setUpClass()
  try:
   with patch.dict(os.environ,BrokerTests.env):
    path,_=self.render('wide',{'x':1000,'y':500});self.inspect(path,self.colors[2],label='authenticated-broker-wide-far')
  finally:BrokerTests.tearDownClass()
  self.assertIsNotNone(BrokerTests.process.returncode);self.assertFalse(BrokerTests.socket.exists())


if __name__=='__main__':unittest.main()
