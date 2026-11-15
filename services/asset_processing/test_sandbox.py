"""Actual Docker integration tests; these never mock the decoder boundary."""
import hashlib,json,os,struct,subprocess,tempfile,time,unittest,zlib
from pathlib import Path
from unittest.mock import patch
from services.asset_processing import client

class DecodeSandboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # An absent decoder is a failed prerequisite, never a passing skip.
        cls.pin=client.configuration();cls.temp=tempfile.TemporaryDirectory();cls.folder=Path(cls.temp.name)
        cls.wav=cls.folder/'original.wav'
        client.run_ffmpeg(['-f','lavfi','-i','sine=frequency=440:sample_rate=48000','-t','0.5','-c:a','pcm_s16le',str(cls.wav)])
        cls.mp3=cls.folder/'original.mp3'
        client.run_ffmpeg(['-i',str(cls.wav),'-c:a','libmp3lame',str(cls.mp3)])
        cls.mp4=cls.folder/'original.mp4'
        client.run_ffmpeg(['-f','lavfi','-i','color=c=blue:s=128x96:r=24','-i',str(cls.wav),'-t','0.5','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-c:a','aac',str(cls.mp4)])
        cls.png=cls.folder/'original.png';cls.jpg=cls.folder/'original.jpg'
        for target in [cls.png,cls.jpg]:client.run_ffmpeg(['-f','lavfi','-i','color=c=red:s=64x32','-frames:v','1','-threads','1',str(target)])
    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()
    def reservation(self,path,mime):return {'mime_type':mime,'size_bytes':path.stat().st_size,'checksum':hashlib.sha256(path.read_bytes()).hexdigest()}
    def test_kernel_boundary_and_no_credentials(self):
        with patch.dict(os.environ,{'TULSHE_SENTINEL_SECRET':'never-forward-this'}):meta=client._execute({'action':'isolation-test'},{},test_policy=True)
        self.assertFalse(meta['network_connected']);self.assertFalse(meta['gpu_visible']);self.assertNotEqual(meta['uid'],0)
        self.assertTrue(meta['root_read_only']);self.assertTrue(meta['input_read_only']);self.assertEqual(meta['seccomp'],2);self.assertTrue(meta['no_new_privileges'])
        self.assertFalse(any(key.startswith('TULSHE') or key.startswith('AWS_') or key.startswith('DATABASE') for key in meta['environment_keys']))
        self.assertEqual(meta['cgroups']['pids'],64);self.assertEqual(meta['cgroups']['cpu_quota'],meta['cgroups']['cpu_period'])
        self.assertEqual(meta['work_inode_limit'],128);self.assertIn('noexec',meta['work_mount'])
    def test_actual_full_decode_all_allowed_media(self):
        for path,mime in [(self.wav,'audio/wav'),(self.mp3,'audio/mpeg'),(self.mp4,'video/mp4'),(self.png,'image/png'),(self.jpg,'image/jpeg')]:
            with self.subTest(mime=mime):
                result=client.validate_content(self.reservation(path,mime),path)
                self.assertTrue(result['full_decode']);self.assertTrue(result['_sandbox']['full_decode']);self.assertEqual(result['_sandbox']['image_id'],self.pin['image_id'])
        meta=client.probe(self.mp4,count_frames=True,max_width=128,max_height=96,max_duration_seconds=.6,max_frames=12,max_frame_rate=24)
        self.assertEqual(int(next(s for s in meta['streams'] if s['codec_type']=='video')['nb_read_frames']),12)
        self.assertNotIn('filename',meta['format']);self.assertNotIn('tags',meta['format'])
    def test_malformed_bomb_integrity_and_policy_rejection(self):
        bad=self.folder/'bad.mp4';bad.write_bytes(b'\x00\x00\x00\x18ftypisom'+b'\0'*300)
        bomb=self.folder/'bomb.png'
        def chunk(kind,data):return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data)&0xffffffff)
        bomb.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',80000,80000,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b'\0'))+chunk(b'IEND',b''))
        corrupt=self.folder/'corrupt.png';data=bytearray(self.png.read_bytes());data[len(data)//2]^=255;corrupt.write_bytes(data)
        cases=[(bad,'video/mp4'),(bomb,'image/png'),(corrupt,'image/png'),(self.png,'image/jpeg'),(self.wav,'audio/mpeg')]
        for path,mime in cases:
            with self.subTest(path=path.name,mime=mime),self.assertRaises(client.SandboxError):client.validate_content(self.reservation(path,mime),path)
        row=self.reservation(self.wav,'audio/wav');row['checksum']='0'*64
        with self.assertRaises(client.SandboxError):client.validate_content(row,self.wav)
        for options in [{'max_width':64},{'max_frame_rate':12},{'max_frames':10},{'max_duration_seconds':.2},{'max_tracks':1}]:
            with self.subTest(options=options),self.assertRaises(client.SandboxError):client.probe(self.mp4,**options)
        # Valid decode still works immediately after all parser rejections.
        self.assertTrue(client.probe(self.wav)['full_decode'])
    def test_actual_memory_disk_inode_caps_and_recovery(self):
        for kind in ['memory','disk','inodes']:
            with self.subTest(kind=kind),self.assertRaises(client.SandboxError):
                client._execute({'action':'resource-test','kind':kind},{},test_policy=True,timeout=10,memory_bytes=134217728,max_output_bytes=1048576,work_bytes=2097152)
        self.assertTrue(client.probe(self.wav)['full_decode'])
    def test_cancellation_deadline_and_no_orphan_container(self):
        def names():return set(subprocess.check_output(['docker','ps','--all','--filter','name=tulshe-decode-','--format','{{.Names}}'],text=True).split())
        before=names();started=time.monotonic()
        with self.assertRaises(InterruptedError):client._execute({'action':'resource-test','kind':'sleep'},{},test_policy=True,cancelled=lambda:time.monotonic()-started>.6,timeout=10)
        self.assertLess(time.monotonic()-started,4)
        with self.assertRaises(client.SandboxError) as caught:client._execute({'action':'resource-test','kind':'sleep'},{},test_policy=True,timeout=.6)
        self.assertEqual(caught.exception.code,'sandbox_deadline');self.assertFalse(names()-before)
        self.assertTrue(client.probe(self.wav)['full_decode'])
    def test_concat_subtitles_and_unmodified_master_pcm(self):
        folder=self.folder/'editor';folder.mkdir(exist_ok=True)
        for index in [0,1]:client.run_ffmpeg(['-i',str(self.wav),'-c:a','copy',str(folder/f'clip-{index}.wav')])
        listing=folder/'clips.txt';listing.write_text("file 'clip-0.wav'\nfile 'clip-1.wav'\n")
        joined=folder/'joined.wav';client.run_ffmpeg(['-f','concat','-safe','1','-i',str(listing),'-c','copy',str(joined)])
        import wave
        with wave.open(str(self.wav)) as a,wave.open(str(joined)) as b:self.assertEqual(b.readframes(b.getnframes()),a.readframes(a.getnframes())*2)
        caption=folder/'captions.srt';caption.write_text('1\n00:00:00,000 --> 00:00:00,450\nSandbox caption\n')
        final=folder/'captioned.mp4';client.run_ffmpeg(['-i',str(self.mp4),'-vf',f'subtitles={caption}','-c:v','libx264','-threads','2','-c:a','copy',str(final)])
        self.assertTrue(client.probe(final)['full_decode'])
        listing.write_text("file '../../private.wav'\n")
        with self.assertRaises(client.SandboxError):client.run_ffmpeg(['-f','concat','-safe','1','-i',str(listing),'-c','copy',str(joined)])
    def test_no_host_fallback_on_missing_or_changed_pin(self):
        with patch.dict(os.environ,{'TULSHE_DECODE_RUNTIME_FILE':str(self.folder/'missing.json')}),self.assertRaises(client.SandboxUnavailable):client.probe(self.wav)
        bad=json.loads(json.dumps(self.pin));bad['source_sha256']['services/asset_processing/worker.py']='0'*64
        pin=self.folder/'invalid-pin.json';pin.write_text(json.dumps(bad))
        with patch.dict(os.environ,{'TULSHE_DECODE_RUNTIME_FILE':str(pin)}),self.assertRaises(client.SandboxUnavailable):client.probe(self.wav)
    def test_asset_and_editor_entrypoints_delegate(self):
        from services.api import assets
        from services.workers.media import editor
        self.assertTrue(assets.probe(self.wav)['_sandbox']['full_decode'])
        self.assertTrue(assets.validate_content(self.reservation(self.png,'image/png'),self.png)['_sandbox']['full_decode'])
        output=self.folder/'delegated.wav';result=editor.run(['-i',str(self.wav),'-c','copy',str(output)],lambda:False)
        self.assertEqual(result['_sandbox']['network'],'none');self.assertTrue(output.is_file())

if __name__=='__main__':unittest.main()
