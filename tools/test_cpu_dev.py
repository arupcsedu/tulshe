"""Pure CPU/tempFS tests; Docker, sockets, downloads and databases are mocked."""
import contextlib
import importlib.util
import io
import json
from email.message import Message
from pathlib import Path
import tempfile
import os
import subprocess
import types
import unittest
from unittest.mock import patch


def module(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod


dev = module('cpu_dev'); web = module('cpu_web')


class StackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.scope = patch.object(dev, 'ROOT', self.root); self.scope.start()
    def tearDown(self): self.scope.stop(); self.tmp.cleanup()

    def init(self): return dev.init('smoke', dict(dev.DEFAULT_PORTS))

    def test_fresh_private_random_owned_stack(self):
        record = self.init(); path, loaded = dev.load('smoke')
        self.assertEqual(record, loaded)
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertEqual((path / 'compose.json').stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError): self.init()
        other = dev.init('second', {'web':5189, 'api':8019, 'postgres':55449})
        self.assertNotEqual(other['project'], record['project'])
        self.assertNotEqual(other['owner'], record['owner'])

    def test_config_drift_refuses_before_any_action(self):
        self.init(); path = dev.stack_path('smoke'); spec = json.loads((path/'compose.json').read_bytes())
        spec['services']['api']['ports'] = ['0.0.0.0:8000:8000']
        (path/'compose.json').write_bytes(dev.packed(spec))
        with patch.object(dev, 'run') as run, self.assertRaises(dev.Error): dev.load('smoke')
        run.assert_not_called()

    def test_consistently_rehashed_foreign_config_still_refused(self):
        self.init(); path = dev.stack_path('smoke'); spec = json.loads((path/'compose.json').read_bytes())
        spec['services']['api']['volumes'].append('/secret:/data/secret')
        raw = dev.packed(spec); (path/'compose.json').write_bytes(raw)
        record = json.loads((path/'stack.json').read_bytes()); record['compose_sha256'] = dev.hashlib.sha256(raw).hexdigest()
        (path/'stack.json').write_bytes(dev.packed(record))
        with self.assertRaises(dev.Error): dev.load('smoke')

    def test_symlinked_parent_and_private_files_refused(self):
        outside = self.root/'outside'; outside.mkdir(); (self.root/'.data').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(dev.Error): self.init()
        (self.root/'.data').unlink(); self.init(); path = dev.stack_path('smoke')
        saved = path/'saved'; (path/'stack.json').rename(saved); (path/'stack.json').symlink_to(saved)
        with self.assertRaises(dev.Error): dev.load('smoke')

    def test_readable_secrets_refused(self):
        self.init(); (dev.stack_path('smoke')/'compose.json').chmod(0o644)
        with self.assertRaises(dev.Error): dev.load('smoke')

    def test_names_and_default_main_ports_refused(self):
        for name in ('../main', '/tmp/a', '-x', 'a b', 'a'*25):
            with self.subTest(name=name), self.assertRaises(dev.Error): dev.stack_path(name)
        for port in (5173,8000,55432,80,65536,True):
            with self.subTest(port=port), self.assertRaises(dev.Error): dev.validate_ports({'web':port,'api':8018,'postgres':55448})
        with self.assertRaises(dev.Error): dev.validate_ports({'web':8018,'api':8018,'postgres':55448})

    def test_render_has_only_owned_cpu_services_and_loopback_ports(self):
        spec = dev.render(self.root, 'project', 'owner', dev.DEFAULT_PORTS, 'a'*48,'b'*64)
        self.assertEqual(set(spec['services']), {'postgres','keys','api','worker','web'})
        self.assertEqual(spec['services']['worker']['command'], ['python','-m','services.api.worker'])
        self.assertFalse(spec['networks']['default']['internal'])
        text = json.dumps(spec)
        self.assertNotIn('/raid/', text); self.assertNotIn('runtime-env', text)
        self.assertNotIn('devices', text); self.assertNotIn('gpus', text)
        for service in spec['services'].values():
            self.assertEqual(service['labels'][dev.LABEL], 'owner')
            for port in service.get('ports',[]): self.assertTrue(port.startswith('127.0.0.1:'))
        env = spec['services']['api']['environment']
        self.assertEqual(env['TULSHE_OBJECT_ENCRYPTION'],'1')
        self.assertEqual(env['TULSHE_PROVIDER_ENABLED'],'0')
        self.assertEqual(env['TULSHE_MODEL_PREPARATION_ENABLED'],'0')
        self.assertEqual(env['TULSHE_ASSET_KEY_CUTOVER_ENABLED'],'0')
        self.assertEqual(env['TULSHE_DECODE_MODE'],'broker')
        self.assertEqual(spec['services']['web']['volumes'][0]['read_only'], True)

    def test_media_bridge_gives_app_only_socket_not_docker(self):
        record=self.init();path,_=dev.load('smoke');spec=json.loads((path/'compose.json').read_bytes())
        for name in('api','worker'):
            raw=json.dumps(spec['services'][name]);self.assertNotIn('docker.sock',raw)
            self.assertNotIn('TULSHE_CPU_DECODE_TOKEN',raw)
            mount=spec['services'][name]['volumes'][-1]
            self.assertEqual(mount,{'type':'bind','source':str(path/'decode-socket'),'target':'/run/cpu-decoder','read_only':True})
        self.assertEqual(record['schema'],dev.BROKER_SCHEMA)
        self.assertEqual((path/'decode-socket').stat().st_mode&0o777,0o711)
        self.assertEqual((path/'decode-host.token').stat().st_mode&0o777,0o600)

    def test_legacy_sealed_record_can_be_loaded_for_own_stop(self):
        record=self.init();path=dev.stack_path('smoke')
        raw=dev.packed(dev.render_legacy(self.root,record['project'],record['owner'],record['ports'],'a'*48))
        (path/'compose.json').write_bytes(raw);record.update(schema=dev.SCHEMA,compose_sha256=dev.hashlib.sha256(raw).hexdigest())
        (path/'stack.json').write_bytes(dev.packed(record));self.assertEqual(dev.load('smoke')[1],record)

    def test_ambient_production_environment_excluded(self):
        with patch.dict(dev.os.environ, {'DATABASE_URL':'secret','TULSHE_DATA_ROOT':'/production','DOCKER_HOST':'ssh://remote','DOCKER_CONTEXT':'remote','COMPOSE_PROJECT_NAME':'main','VITE_API_URL':'https://external','NODE_OPTIONS':'--require=untrusted','PATH':'/usr/bin'},clear=True):
            env = dev.clean_env()
        self.assertEqual(env, {'PATH':'/usr/bin','COMPOSE_DISABLE_ENV_FILE':'1','DOCKER_CONTEXT':'default'})

    def test_foreign_project_container_refused(self):
        record = self.init()
        with patch.object(dev, 'run', side_effect=['abc', json.dumps([{'Config':{'Labels':{dev.LABEL:'foreign'}}}])]) as run:
            with self.assertRaises(dev.Error): dev.assert_owned(record)
        self.assertEqual(run.call_count,2)

    def test_foreign_project_volume_refused(self):
        record = self.init()
        with patch.object(dev,'run',side_effect=['','vol',json.dumps([{'Labels':{dev.LABEL:'foreign'}}])]):
            with self.assertRaises(dev.Error): dev.assert_owned(record)

    def test_compose_scoped_down_never_removes_volumes(self):
        record=self.init(); path=dev.stack_path('smoke')
        with patch.object(dev,'run') as run: dev.compose(path,record,['down','--timeout','30'])
        args=run.call_args.args[0]
        self.assertIn(record['project'],args); self.assertIn(path/'compose.json',args)
        self.assertNotIn('-v',args); self.assertNotIn('--volumes',args)
        self.assertEqual(run.call_args.kwargs['env']['DOCKER_CONTEXT'],'default')

    def test_dist_digest_detects_changed_file_and_symlink(self):
        root=self.root/'dist'; root.mkdir(); (root/'index.html').write_text('first')
        first=dev.dist_digest(root); (root/'index.html').write_text('second')
        self.assertNotEqual(first,dev.dist_digest(root))
        (root/'escape').symlink_to(self.root)
        with self.assertRaises(dev.Error): dev.dist_digest(root)

    def test_node_exact_pin_required(self):
        with patch.object(dev,'run',return_value='v20.1.0'),self.assertRaises(dev.Error):dev.node_env()
        with patch.object(dev,'run',return_value='v22.23.5'):self.assertIn('PATH',dev.node_env())

    def test_no_secret_diagnostic_on_failure(self):
        output=io.StringIO()
        with patch.object(dev.sys,'argv',['cpu_dev.py','up']),patch.object(dev,'load',side_effect=OSError('secret-dsn')),contextlib.redirect_stderr(output),self.assertRaises(SystemExit):dev.main()
        self.assertNotIn('secret-dsn',output.getvalue())

    def installer(self, version):
        tools=self.root/'tools';tools.mkdir();script=tools/'install-local-tools.sh'
        script.write_bytes(Path(__file__).with_name('install-local-tools.sh').read_bytes())
        fake=self.root/'bin';fake.mkdir()
        for name,body in {'node':f'echo {version}', 'docker':'exit 0', 'ffmpeg':'exit 0', 'curl':'echo "download requested"; exit 77'}.items():
            path=fake/name;path.write_text('#!/bin/bash\n'+body+'\n');path.chmod(0o755)
        env={'PATH':str(fake)+':/usr/bin:/bin'}
        return subprocess.run(['/bin/bash',str(script)],env=env,capture_output=True,text=True)

    def test_installer_old_global_node_triggers_pinned_download(self):
        result=self.installer('v20.1.0')
        self.assertEqual(result.returncode,77);self.assertIn('download requested',result.stdout)

    def test_installer_exact_global_node_avoids_download(self):
        result=self.installer('v22.23.5')
        self.assertEqual(result.returncode,0);self.assertNotIn('download requested',result.stdout)

    def local_keys(self):
        class Ring:
            def __init__(self,path):self.path=path
            def read(self):
                value=json.loads(self.path.read_bytes())
                assert value['version']==1 and value['active'] in value['keys']
                assert len(dev.base64.b64decode(value['keys'][value['active']]))==32
        return patch.dict(dev.sys.modules,{'services.api.crypto':types.SimpleNamespace(Keyring=Ring)})

    def test_generated_keys_survive_initializer_retry_exactly(self):
        root=self.root/'keys'
        with self.local_keys():dev.container_init(root)
        before={p.name:p.read_bytes() for p in root.iterdir()}
        with self.local_keys():dev.container_init(root)
        self.assertEqual(before,{p.name:p.read_bytes() for p in root.iterdir()})
        self.assertEqual((root/'objects.json').stat().st_mode & 0o777,0o600)

    def test_key_loss_does_not_regenerate_over_existing_data(self):
        root=self.root/'keys'
        with self.local_keys():dev.container_init(root)
        (root/'objects.json').unlink()
        with self.local_keys(),self.assertRaises(OSError):dev.container_init(root)
        self.assertFalse((root/'objects.json').exists())

    def test_changed_existing_key_refuses_initializer_retry(self):
        root=self.root/'keys'
        with self.local_keys():dev.container_init(root)
        (root/'session.key').write_text('x'*48)
        with self.local_keys(),self.assertRaises(dev.Error):dev.container_init(root)


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);(self.root/'index.html').write_text('app')
    def tearDown(self):self.tmp.cleanup()

    def request(self,method='POST',path='/v1/jobs?signature=private',body=b'{}'):
        obj=web.handler(self.root,'http://api:8000').__new__(web.handler(self.root,'http://api:8000'))
        obj.command=method;obj.path=path;obj.headers=Message()
        for key,value in [('Host','localhost:5188'),('Origin','http://localhost:5188'),('Cookie','tulshe_session=fixture'),('X-CSRF-Token','fixture-csrf'),('Content-Length',str(len(body)))]:obj.headers[key]=value
        obj.rfile=io.BytesIO(body);obj.wfile=io.BytesIO();obj.responses=[];obj.sent_headers=[]
        obj.send_response=lambda value:obj.responses.append(value)
        obj.send_header=lambda key,value:obj.sent_headers.append((key,value))
        obj.end_headers=lambda:None;obj.send_error=lambda value:obj.responses.append(value)
        return obj

    def test_proxy_preserves_cookie_origin_csrf_and_binary_response(self):
        obj=self.request();chunks=[b'\x89PNG',b'\x00\xff',b'']
        with patch.object(web.http.client,'HTTPConnection') as ctor:
            connection=ctor.return_value;response=connection.getresponse.return_value
            response.status=202;response.getheader.return_value=None
            response.getheaders.return_value=[('Set-Cookie','session=fixture; HttpOnly'),('Set-Cookie','second=fixture'),('Transfer-Encoding','chunked'),('Content-Type','image/png')]
            response.read1.side_effect=chunks;obj.proxy()
        self.assertEqual(obj.responses,[202]);self.assertEqual(obj.wfile.getvalue(),b'\x89PNG\x00\xff')
        headers=connection.putheader.call_args_list
        for key,value in [('Host','localhost:5188'),('Origin','http://localhost:5188'),('Cookie','tulshe_session=fixture'),('X-CSRF-Token','fixture-csrf')]:self.assertIn(unittest.mock.call(key,value),headers)
        self.assertEqual(sum(k=='Set-Cookie' for k,v in obj.sent_headers),2)
        self.assertNotIn('Transfer-Encoding',dict(obj.sent_headers));connection.close.assert_called_once()

    def test_proxy_streams_large_upload_in_bounded_chunks(self):
        obj=self.request(body=b'x'*150000)
        with patch.object(web.http.client,'HTTPConnection') as ctor:
            response=ctor.return_value.getresponse.return_value;response.status=200;response.getheader.return_value=None;response.getheaders.return_value=[];response.read1.return_value=b''
            obj.proxy()
        chunks=[call.args[0] for call in ctor.return_value.send.call_args_list]
        self.assertEqual(sum(map(len,chunks)),150000);self.assertLessEqual(max(map(len,chunks)),65536)

    def test_bad_framing_does_not_contact_api(self):
        for length in ('-1',str(web.MAX_BODY+1),'nan'):
            obj=self.request();obj.headers.replace_header('Content-Length',length)
            with patch.object(web.http.client,'HTTPConnection') as ctor:obj.proxy()
            self.assertEqual(obj.responses,[413]);ctor.assert_not_called()
        obj=self.request();obj.headers['Transfer-Encoding']='chunked'
        with patch.object(web.http.client,'HTTPConnection') as ctor:obj.proxy()
        self.assertEqual(obj.responses,[411]);ctor.assert_not_called()

    def test_incomplete_upload_returns_gateway_failure(self):
        obj=self.request();obj.headers.replace_header('Content-Length','99')
        with patch.object(web.http.client,'HTTPConnection') as ctor:obj.proxy()
        self.assertEqual(obj.responses,[502]);ctor.return_value.close.assert_called_once()

    def test_static_traversal_and_symlink_escape_refused(self):
        for path in ('/../secret','/%2e%2e/secret','/a\\secret','/%00'):
            with self.subTest(path=path),self.assertRaises(ValueError):web.static_path(self.root,path)
        (self.root/'outside').symlink_to(self.root.parent)
        with self.assertRaises(ValueError):web.static_path(self.root,'/outside/secret')
        self.assertEqual(web.static_path(self.root,'/#/projects/test'),self.root/'index.html')

    def test_upstream_credentials_and_external_path_refused(self):
        for api in ('https://api','http://user:pass@api','http://api/path','http://api?query'):
            with self.subTest(api=api),self.assertRaises(ValueError):web.handler(self.root,api)


if __name__=='__main__':unittest.main()
