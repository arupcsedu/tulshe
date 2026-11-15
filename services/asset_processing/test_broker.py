"""Actual authenticated Unix-socket broker and pinned decoder integration."""
import hashlib,json,os,secrets,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from services.asset_processing import client

class BrokerTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory();cls.folder=Path(cls.temp.name);cls.socket=cls.folder/'broker.sock';cls.key=cls.folder/'token'
  cls.key.write_text(secrets.token_hex(32));cls.key.chmod(0o600)
  cls.env={'TULSHE_DECODE_MODE':'broker','TULSHE_DECODE_BROKER_SOCKET':str(cls.socket),'TULSHE_DECODE_BROKER_TOKEN_FILE':str(cls.key)}
  cls.process=subprocess.Popen([sys.executable,'-m','services.asset_processing.broker','--socket',str(cls.socket)],env={**os.environ,**cls.env},stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
  deadline=time.monotonic()+5
  while not cls.socket.exists():
   if cls.process.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Private broker failed to start')
   time.sleep(.05)
  cls.wav=cls.folder/'source.wav'
  client._execute_local({'action':'ffmpeg','arguments':['-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','0.5','-c:a','pcm_s16le','/work/output.wav'],'output':'/work/output.wav'},{},output=cls.wav)
 @classmethod
 def tearDownClass(cls):cls.process.terminate();cls.process.wait(5);cls.temp.cleanup()
 def test_remote_full_decode_and_semantic_transcode(self):
  with patch.dict(os.environ,self.env):
   self.assertTrue(client.readiness()['ready'])
   self.assertTrue(client.probe(self.wav)['full_decode'])
   meta=client.validate_content({'mime_type':'audio/wav','size_bytes':self.wav.stat().st_size,'checksum':hashlib.sha256(self.wav.read_bytes()).hexdigest()},self.wav)
   self.assertTrue(meta['_sandbox']['full_decode'])
   output=self.folder/'out.mp3';client.run_ffmpeg(['-i',str(self.wav),'-t','0.5','-c:a','libmp3lame',str(output)])
   self.assertEqual(client.probe(output)['streams'][0]['codec_name'],'mp3')
 def test_unauthorized_and_raw_argv_host_path_rejected(self):
  import httpx
  with httpx.Client(transport=httpx.HTTPTransport(uds=str(self.socket)),base_url='http://decode.internal',trust_env=False) as connection:
   self.assertEqual(connection.get('/internal/readiness').status_code,401)
  with patch.dict(os.environ,self.env),client._broker_client() as connection:
   for operation in [{'action':'ffmpeg','arguments':['-i','/etc/passwd']},{'action':'probe','input':'/etc/passwd','options':{}},{'action':'resource-test','kind':'memory'}]:
    raw=b'abc';header={'version':1,'task_id':secrets.token_hex(16),'operation':operation,'files':[{'name':'f0','size':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}],'timeout':5,'max_output_bytes':1024}
    body=json.dumps(header).encode()+b'\n'+raw
    self.assertEqual(connection.post('/v1/process',content=body).status_code,422)
   self.assertEqual(connection.post('/v1/process',content=b'x'*65538).status_code,422)
 def test_remote_cancellation_and_recovery(self):
  # Loop an admitted finite input and cap time while processing a long output.
  with patch.dict(os.environ,self.env):
   started=time.monotonic();output=self.folder/'cancelled.wav'
   with self.assertRaises(InterruptedError):
    client.run_ffmpeg(['-i',str(self.wav),'-c:a','pcm_s16le',str(output)],cancelled=lambda:time.monotonic()-started>.05)
   self.assertFalse(output.exists());self.assertTrue(client.probe(self.wav)['full_decode'])
 def test_qualified_profile_never_uses_host_fallback(self):
  with patch.dict(os.environ,{'TULSHE_PROFILE':'stage','TULSHE_DECODE_MODE':'host'}):
   self.assertFalse(client.readiness()['ready'])
   with self.assertRaises(client.SandboxUnavailable):client.probe(self.wav)
  with patch.dict(os.environ,{**self.env,'TULSHE_PROFILE':'stage'}):self.assertTrue(client.probe(self.wav)['full_decode'])

if __name__=='__main__':unittest.main()
