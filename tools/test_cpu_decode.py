"""CPU/tempFS/fake transport only; no real Docker, broker, GPU or DB."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch


def load(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).with_name(name+'.py'))
    value=importlib.util.module_from_spec(spec);sys.modules[name]=value;spec.loader.exec_module(value);return value
dev=load('cpu_dev');decode=load('cpu_decode')


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.scope=patch.object(dev,'ROOT',self.root);self.scope.start()
        self.record=dev.init('media',dict(dev.DEFAULT_PORTS));self.path=dev.stack_path('media');self.folder=self.path/'decode-socket'
    def tearDown(self):self.scope.stop();self.tmp.cleanup()

    def test_only_new_private_token_is_accepted(self):
        folder,secret=decode.custody(self.path,self.record,dev)
        self.assertEqual(folder,self.folder);self.assertEqual(len(secret),64)
        (self.path/'decode-host.token').write_text('changed')
        with self.assertRaises(decode.Refused):decode.custody(self.path,self.record,dev)

    def test_renamed_socket_directory_refused(self):
        self.folder.rename(self.path/'detached');self.folder.mkdir(mode=0o711);self.folder.chmod(0o711)
        with self.assertRaises(decode.Refused):decode.custody(self.path,self.record,dev)

    def test_socket_directory_permissions_refused(self):
        self.folder.chmod(0o777)
        with self.assertRaises(decode.Refused):decode.custody(self.path,self.record,dev)

    def test_app_token_handoff_idempotent_and_never_overwrites(self):
        target=self.root/'container-keys';target.mkdir()
        secret='x'*64
        with patch.dict(os.environ,{'TULSHE_CPU_DECODE_TOKEN':secret},clear=True):
            decode.container_token(dev,target);before=(target/'decode-broker.token').read_bytes();decode.container_token(dev,target)
            self.assertEqual((target/'decode-broker.token').read_bytes(),before)
        with patch.dict(os.environ,{'TULSHE_CPU_DECODE_TOKEN':'y'*64},clear=True),self.assertRaises(decode.Refused):decode.container_token(dev,target)
        self.assertEqual((target/'decode-broker.token').stat().st_mode&0o777,0o600)

    def test_configured_main_checkout_cannot_build_decoder(self):
        dev.private_write(self.root/'.data/runtime-env.json',b'not parsed',)
        with patch.object(dev,'run')as run,self.assertRaises(decode.Refused):decode.build(self.root,dev)
        run.assert_not_called()

    def runtime_fixture(self):
        from infra.sandbox.build import PINS
        names=['services/asset_processing/worker.py','infra/sandbox/Dockerfile','infra/sandbox/fonts.conf']
        for name in names:
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('synthetic public source '+name)
        value={'version':1,'policy':'decode-cell-v1','source_sha256':{n:decode.hashlib.sha256((self.root/n).read_bytes()).hexdigest()for n in names},
               'tool_sha256':PINS,'network':'none','gpu':False,'image_id':'sha256:'+'a'*64}
        dev.private_write(self.root/'.data/decode-runtime.json',dev.packed(value))
        image={'Id':value['image_id'],'Config':{'User':'65532:65532','WorkingDir':'/work','Entrypoint':['python','/opt/sandbox/worker.py'],
                'Env':['NVIDIA_VISIBLE_DEVICES=void','CUDA_VISIBLE_DEVICES=']}}
        return value,image

    def test_decoder_image_and_actual_source_pins_checked(self):
        value,image=self.runtime_fixture()
        with patch.object(dev,'run',return_value=json.dumps([image])):self.assertEqual(decode.runtime(self.root,dev),value)
        (self.root/'services/asset_processing/worker.py').write_text('changed')
        with patch.object(dev,'run')as run,self.assertRaises(decode.Refused):decode.runtime(self.root,dev)
        run.assert_not_called()

    def test_gpu_decoder_image_rejected(self):
        value,image=self.runtime_fixture();image['Config']['Env']=['NVIDIA_VISIBLE_DEVICES=all','CUDA_VISIBLE_DEVICES=0']
        with patch.object(dev,'run',return_value=json.dumps([image])),self.assertRaises(decode.Refused):decode.runtime(self.root,dev)

    def serve_fixture(self,callback):
        # Fake binding creates a plain fixture inode. Only its S_ISSOCK predicate
        # is simulated; every directory/file ownership and replacement check is real.
        broker=types.SimpleNamespace(app=object(),secret=lambda:None,TASKS={},TASK_LOCK=threading.Lock())
        socket_path=self.folder/'broker.sock';scratch=self.root/'shm';scratch.mkdir()
        original_path=Path
        def path(value):
            if str(value)=='/dev/shm':return scratch
            if str(value)=='/dev/shm/tulshe-decode-broker':return scratch/'receive'
            return original_path(value)
        class FakeSocket:
            def bind(self,address):
                self.address=address
                fd=int(address.split('/')[4]);descriptor=os.open('broker.sock',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600,dir_fd=fd);os.close(descriptor)
            def close(self):pass
        listener=FakeSocket()
        class Server:
            def __init__(self,config):pass
            def run(self,*,sockets):callback(broker,socket_path,sockets[0])
        uvicorn=types.SimpleNamespace(Config=lambda *a,**k:object(),Server=Server)
        import services.asset_processing as package
        with patch.dict(os.environ,{},clear=False),patch.object(decode,'Path',side_effect=path),patch.object(decode,'runtime'),\
             patch.object(decode.socket,'socket',return_value=listener),patch.object(decode.stat,'S_ISSOCK',return_value=True),\
             patch.dict(sys.modules,{'uvicorn':uvicorn,'services.asset_processing.broker':broker}),patch.object(package,'broker',broker,create=True):
            decode.serve(self.root,self.path,self.record,dev)
        return listener

    def test_foreground_uses_public_app_fd_path_and_cleans_only_own_socket(self):
        listener=self.serve_fixture(lambda broker,path,sock:None)
        self.assertTrue(listener.address.startswith('/proc/self/fd/'))
        self.assertFalse((self.folder/'broker.sock').exists())

    def test_active_task_retains_socket_on_unknown_shutdown(self):
        with self.assertRaises(decode.Refused):self.serve_fixture(lambda broker,path,sock:broker.TASKS.update({'fixture':object()}))
        self.assertTrue((self.folder/'broker.sock').exists())

    def test_replaced_socket_is_never_removed(self):
        def replace(broker,path,sock):path.rename(self.folder/'old-owned');path.write_text('foreign')
        with self.assertRaises(decode.Refused):self.serve_fixture(replace)
        self.assertEqual((self.folder/'broker.sock').read_text(),'foreign')

    def test_primary_server_failure_survives_unknown_cleanup(self):
        def failure(broker,path,sock):broker.TASKS['fixture']=object();raise ValueError('primary fixture failure')
        with self.assertRaisesRegex(ValueError,'primary fixture failure'):self.serve_fixture(failure)
        self.assertTrue((self.folder/'broker.sock').exists())


class BuildModeTests(unittest.TestCase):
    def test_public_build_context_remains_readable_under_umask077(self):
        file=Path(__file__).parents[1]/'infra/sandbox/build.py'
        spec=importlib.util.spec_from_file_location('fixture_decoder_build',file);builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory()as directory:
            root=Path(directory);pins={};binary=root/'.tools/ffmpeg-7.0.2-amd64-static';binary.mkdir(parents=True)
            font=root/'services/workers/media/fonts/DejaVuSans.ttf';font.parent.mkdir(parents=True);font.write_bytes(b'font')
            wheel=root/'.data/decode-wheel/pillow-fixture.whl';wheel.parent.mkdir(parents=True);wheel.write_bytes(b'wheel')
            for name,body in [('ffmpeg',b'ffmpeg'),('ffprobe',b'ffprobe')]:
                (binary/name).write_bytes(body);pins[name]=decode.hashlib.sha256(body).hexdigest()
            pins.update({'DejaVuSans.ttf':decode.hashlib.sha256(b'font').hexdigest(),'pillow-fixture.whl':decode.hashlib.sha256(b'wheel').hexdigest()})
            for name in ['infra/sandbox/Dockerfile','infra/sandbox/fonts.conf','services/asset_processing/worker.py']:
                path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('fixture')
            observed={}
            def build(command,**kwargs):
                context=Path(command[-1]);observed.update({p.name:p.stat().st_mode&0o777 for p in context.iterdir()})
            previous=os.umask(0o077)
            try:
                with patch.object(builder,'ROOT',root),patch.object(builder,'PINS',pins),patch.object(builder.subprocess,'run',side_effect=build),\
                     patch.object(builder.subprocess,'check_output',return_value='sha256:'+'a'*64+'\n'),patch('builtins.print'):
                    builder.build()
            finally:os.umask(previous)
            self.assertEqual(observed['worker.py'],0o644);self.assertEqual(observed['fonts.conf'],0o644)
            self.assertEqual(observed['DejaVuSans.ttf'],0o644);self.assertEqual(observed['ffmpeg'],0o755);self.assertEqual(observed['ffprobe'],0o755)


if __name__=='__main__':unittest.main()
