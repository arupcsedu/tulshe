"""Finite fresh-host scope tests; all Docker/SQL/process actions are inert."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).parent))
import native_host as host


class Docker:
    def __init__(self,record):
        self.record=record;self.rows=[];self.volumes=[];self.networks=[];self.pg=None
    def call(self,method,path,**kwargs):
        assert method=='GET'
        if path=='/containers/json':return self.rows
        if path=='/volumes':return {'Volumes':self.volumes}
        if path=='/networks':return self.networks
        raise AssertionError('no other resource call permitted')
    def inspect(self,ident):assert ident=='pg';return self.pg
    def up(self):
        r=self.record;self.rows=[{'Id':'pg'}]
        self.pg={'Id':'pg','State':{'Running':True},'Config':{'Image':host.cpu.POSTGRES,'Labels':{host.cpu.LABEL:r['owner'],'com.docker.compose.service':'postgres'}},
                 'HostConfig':{'Runtime':'runc','DeviceRequests':[],'Devices':[]},
                 'NetworkSettings':{'Ports':{'5432/tcp':[{'HostIp':'127.0.0.1','HostPort':str(r['ports']['postgres'])}]}}}
        self.volumes=[{'Name':r['project']+'_postgres','Labels':{host.cpu.LABEL:r['owner']}}]
        self.networks=[{'Labels':{host.cpu.LABEL:r['owner']},'Driver':'bridge','Internal':False}]


class HostTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.scope=patch.object(host,'ROOT',self.root);self.scope.start()
        self.store=self.root/'.data/native-bootstrap/control';self.store.mkdir(parents=True,mode=0o700)
        self.envpath=self.root/'.data/native-bootstrap/runtime-env.json'
        host.nb.write_new(self.envpath,{'TULSHE_GPU_PROFILE':'two-a100','TULSHE_TEXT_ENABLED':'0','TULSHE_MAYA_BN_ENABLED':'0',
                                      'TULSHE_MODEL_PREPARATION_ENABLED':'0','TULSHE_PROVIDER_ENABLED':'0'})
        self.plan={'nonce':'a'*32,'runtime_environment_path':str(self.envpath)}
        self.record={'project':'tulshe-cpu-native-owned','owner':'b'*32,'compose_sha256':'c'*64,'ports':{'postgres':55449}}
        self.path=self.root/'.data/cpu-dev/native';self.path.mkdir(parents=True,mode=0o700)
        host.nb.write_new(self.path/'compose.json',{'services':{'postgres':{'environment':{'POSTGRES_PASSWORD':'d'*48}}}})
        self.docker=Docker(self.record)
        self.patches=[patch.object(host,'native_authority',return_value=(self.plan,{})),
                      patch.object(host.cpu,'load',return_value=(self.path,self.record)),
                      patch.object(host.cpu,'assert_owned'),
                      patch.object(host.cpu,'compose',side_effect=lambda *args:self.docker.up()),
                      patch.object(host.cpu,'container_init',side_effect=self.keys)]
        self.mocks=[p.start()for p in self.patches]
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.scope.stop();self.tmp.cleanup()
    def keys(self,path):
        path.mkdir(mode=0o700);host.nb.write_new(path/'session.key',b'fixture-session',raw=True)
        host.nb.write_new(path/'objects.json',{'fixture':'new synthetic keyring'})
    def init(self):return host.init_app('native',self.docker,None,check_database=lambda url:{'database':'tulshe','role':'tulshe','system_id':'123'})

    def test_new_postgres_only_and_default_off_app(self):
        result=self.init();self.assertTrue(result['initialized'])
        self.assertEqual(self.mocks[3].call_args.args[2],['up','-d','--wait','--wait-timeout','90','postgres'])
        env,receipt=host.environment()
        self.assertTrue(env['DATABASE_URL'].endswith('@127.0.0.1:55449/tulshe'))
        self.assertEqual(env['TULSHE_OBJECT_ENCRYPTION'],'1')
        self.assertTrue(all(v=='0'for k,v in env.items()if k.endswith('_ENABLED')))
        self.assertEqual(receipt['postgres_id'],'pg')

    def test_existing_root_env_never_overwritten(self):
        original=b'private old state must not be parsed';host.nb.write_new(host.runtime(),original,raw=True)
        with self.assertRaises(host.nb.Error):self.init()
        self.assertEqual(host.runtime().read_bytes(),original);self.mocks[3].assert_not_called();self.mocks[4].assert_not_called()

    def test_existing_cpu_app_build_history_refused(self):
        (self.path/'web-build.sha256').write_text('old')
        with self.assertRaises(host.nb.Error):self.init()
        self.mocks[3].assert_not_called();self.mocks[4].assert_not_called()

    def test_nonempty_database_refused_before_keys(self):
        def nonempty(_):raise host.nb.Error('NEW_EMPTY_APPLICATION_DATABASE_REQUIRED')
        with self.assertRaises(host.nb.Error):host.init_app('native',self.docker,None,check_database=nonempty)
        self.mocks[4].assert_not_called();self.assertFalse(host.runtime().exists())

    def test_demo_project_name_refused(self):
        with self.assertRaises(host.nb.Error):host.init_app('local',self.docker,None)
        self.mocks[3].assert_not_called()

    def test_cpu_api_or_keys_container_refused(self):
        self.docker.up();self.docker.pg['Config']['Labels']['com.docker.compose.service']='keys'
        with self.assertRaises(host.nb.Error):self.init()
        self.mocks[4].assert_not_called()

    def test_cpu_artifacts_volume_refused_even_without_app(self):
        self.docker.volumes=[{'Name':self.record['project']+'_artifacts','Labels':{host.cpu.LABEL:self.record['owner']}}]
        with self.assertRaises(host.nb.Error):self.init()
        self.mocks[4].assert_not_called()

    def test_internal_cpu_bridge_refused(self):
        self.docker.networks=[{'Labels':{host.cpu.LABEL:self.record['owner']},'Driver':'bridge','Internal':True}]
        with self.assertRaises(host.nb.Error):self.init()
        self.mocks[3].assert_not_called()

    def test_postgres_unpublished_port_refused_before_sql_or_keys(self):
        self.mocks[3].side_effect=lambda *args:(self.docker.up(),self.docker.pg['NetworkSettings']['Ports'].update({'5432/tcp':None}))
        with self.assertRaises(host.nb.Error):self.init()
        self.mocks[4].assert_not_called()

    def test_changed_app_key_or_database_env_refused(self):
        self.init();(self.root/'.data/native-bootstrap/app-keys/session.key').write_bytes(b'changed')
        with self.assertRaises(host.nb.Error):host.environment()

    def test_unapproved_runtime_flag_edit_refused(self):
        self.init();value=host.private(host.runtime());value['TULSHE_MAYA_BN_ENABLED']='1'
        host.runtime().write_bytes(host.nb.packed(value))
        with self.assertRaises(host.nb.Error):host.environment()

    def test_explicit_ready_text_enable_changes_only_text_flag(self):
        self.init();before=host.private(host.runtime())
        evidence={'cell_id':'new-cell','image':'sha256:'+'e'*64,'model_id':'Qwen/Qwen3.5-9B','generation_calls':0,'scope':'inert ready fixture'}
        result=host.enable_text(None,None,ready=lambda *_:evidence)
        after=host.private(host.runtime());self.assertTrue(result['text_engineering_enabled'])
        self.assertEqual({k:v for k,v in after.items()if before.get(k)!=v},{'TULSHE_TEXT_ENABLED':'1'})
        self.assertEqual(host.environment()[0]['TULSHE_TEXT_ENABLED'],'1')
        with self.assertRaises(host.nb.Error):host.enable_text(None,None,ready=lambda *_:evidence)

    def test_failed_text_readiness_cannot_enable(self):
        self.init();before=host.runtime().read_bytes()
        def fail(*_):raise host.nb.Error('TEXT_HEALTH_OR_MODEL_NOT_READY')
        with self.assertRaises(host.nb.Error):host.enable_text(None,None,ready=fail)
        self.assertEqual(host.runtime().read_bytes(),before)

    def test_env_changed_during_readiness_is_not_enabled(self):
        self.init()
        def changed(*_):
            value=host.private(host.runtime());value['DATABASE_URL']='postgresql://foreign'
            host.runtime().write_bytes(host.nb.packed(value)+b'\n')
            return {'scope':'inert fixture','generation_calls':0}
        with self.assertRaises(host.nb.Error):host.enable_text(None,None,ready=changed)
        self.assertEqual(host.private(host.runtime())['TULSHE_TEXT_ENABLED'],'0')


if __name__=='__main__':unittest.main()
