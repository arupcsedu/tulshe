"""Finite fresh-host scope tests; all Docker/SQL/process actions are inert."""
import importlib.util
from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock,patch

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
        self.pg={'Id':'pg','State':{'Running':True,'StartedAt':'2026-12-10T01:00:00Z','Pid':12345},'RestartCount':0,
                 'Config':{'Image':host.cpu.POSTGRES,'Labels':{host.cpu.LABEL:r['owner'],'com.docker.compose.project':r['project'],'com.docker.compose.service':'postgres'}},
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
                      patch.object(host.cpu,'container_init',side_effect=self.keys),
                      patch.object(host,'database_identity',return_value={'database':'tulshe','role':'tulshe','system_id':'123'})]
        self.mocks=[p.start()for p in self.patches]
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.scope.stop();self.tmp.cleanup()
    def keys(self,path):
        path.mkdir(mode=0o700);host.nb.write_new(path/'session.key',b'fixture-session',raw=True)
        host.nb.write_new(path/'objects.json',{'fixture':'new synthetic keyring'})
    def init(self):return host.init_app('native',self.docker,None,check_database=lambda url:{'database':'tulshe','role':'tulshe','system_id':'123'})
    def environment(self,**kwargs):return host.environment(self.docker,**kwargs)
    def enable(self,**kwargs):return host.enable_text(self.docker,None,**kwargs)

    def test_new_postgres_only_and_default_off_app(self):
        result=self.init();self.assertTrue(result['initialized'])
        self.assertEqual(self.mocks[3].call_args.args[2],['up','-d','--wait','--wait-timeout','90','postgres'])
        env,receipt=self.environment()
        self.assertTrue(env['DATABASE_URL'].endswith('@127.0.0.1:55449/tulshe'))
        self.assertEqual(env['TULSHE_OBJECT_ENCRYPTION'],'1')
        self.assertTrue(all(v=='0'for k,v in env.items()if k.endswith('_ENABLED')))
        self.assertEqual(receipt['postgres_id'],'pg')

    def test_ambient_pg_routing_is_refused_before_init_resource_or_key_actions(self):
        for selector in('PGHOSTADDR','PGSERVICE'):
            with self.subTest(selector=selector),patch.dict(host.os.environ,{selector:'PRIVATE_ROUTE'}):
                with self.assertRaisesRegex(host.nb.Error,'AMBIENT_POSTGRES_SELECTORS_REFUSED'):self.init()
                self.mocks[3].assert_not_called();self.mocks[4].assert_not_called()
                self.assertFalse(host.runtime().exists())

    def test_ambient_pg_routing_is_refused_before_launch_identity_query(self):
        self.init();before=host.runtime().read_bytes()
        for selector in('PGHOSTADDR','PGSERVICE'):
            with self.subTest(selector=selector),patch.dict(host.os.environ,{selector:'PRIVATE_ROUTE'}):
                self.mocks[5].reset_mock()
                with self.assertRaisesRegex(host.nb.Error,'AMBIENT_POSTGRES_SELECTORS_REFUSED'):self.environment()
                self.mocks[5].assert_not_called();self.assertEqual(host.runtime().read_bytes(),before)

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
        with self.assertRaises(host.nb.Error):self.environment()

    def test_unapproved_runtime_flag_edit_refused(self):
        self.init();value=host.private(host.runtime());value['TULSHE_MAYA_BN_ENABLED']='1'
        host.runtime().write_bytes(host.nb.packed(value))
        with self.assertRaises(host.nb.Error):self.environment()

    def test_explicit_ready_text_enable_changes_only_text_flag(self):
        self.init();before=host.private(host.runtime())
        evidence={'cell_id':'new-cell','image':'sha256:'+'e'*64,'model_id':'Qwen/Qwen3.5-9B','generation_calls':0,'scope':'inert ready fixture'}
        result=self.enable(ready=lambda *_:evidence)
        after=host.private(host.runtime());self.assertTrue(result['text_engineering_enabled'])
        self.assertEqual({k:v for k,v in after.items()if before.get(k)!=v},{'TULSHE_TEXT_ENABLED':'1'})
        self.assertEqual(self.environment()[0]['TULSHE_TEXT_ENABLED'],'1')
        with self.assertRaises(host.nb.Error):self.enable(ready=lambda *_:evidence)

    def test_failed_text_readiness_cannot_enable(self):
        self.init();before=host.runtime().read_bytes()
        def fail(*_):raise host.nb.Error('TEXT_HEALTH_OR_MODEL_NOT_READY')
        with self.assertRaises(host.nb.Error):self.enable(ready=fail)
        self.assertEqual(host.runtime().read_bytes(),before)

    def test_env_changed_during_readiness_is_not_enabled(self):
        self.init()
        def changed(*_):
            value=host.private(host.runtime());value['DATABASE_URL']='postgresql://foreign'
            host.runtime().write_bytes(host.nb.packed(value)+b'\n')
            return {'scope':'inert fixture','generation_calls':0}
        with self.assertRaises(host.nb.Error):self.enable(ready=changed)
        self.assertEqual(host.private(host.runtime())['TULSHE_TEXT_ENABLED'],'0')

    def test_replaced_stopped_foreign_or_rebound_postgres_refused_before_sql(self):
        self.init()
        mutations=[lambda row:row.update(Id='replacement'),
                   lambda row:row['State'].update(Running=False),
                   lambda row:row['Config']['Labels'].update({host.cpu.LABEL:'foreign'}),
                   lambda row:row['Config']['Labels'].update({'com.docker.compose.project':'foreign'}),
                   lambda row:row['Config']['Labels'].update({'com.docker.compose.service':'api'}),
                   lambda row:row['HostConfig'].update(Runtime='nvidia'),
                   lambda row:row['NetworkSettings']['Ports'].update({'5432/tcp':[{'HostIp':'0.0.0.0','HostPort':'55449'}]}),
                   lambda row:row['NetworkSettings']['Ports'].update({'5432/tcp':[{'HostIp':'127.0.0.1','HostPort':'55450'}]})]
        for mutate in mutations:
            with self.subTest(mutation=mutations.index(mutate)):
                self.docker.up();mutate(self.docker.pg);self.mocks[5].reset_mock()
                with self.assertRaises(host.nb.Error):self.environment()
                self.mocks[5].assert_not_called()

    def test_original_container_and_cluster_may_restart_between_launches(self):
        self.init();self.environment();before=host.runtime().read_bytes()
        self.docker.pg['State'].update(StartedAt='2026-12-10T02:00:00Z',Pid=23456)
        self.docker.pg['RestartCount']=1
        self.assertEqual(self.environment()[1]['postgres_id'],'pg')
        self.assertEqual(host.runtime().read_bytes(),before)

    def test_different_cluster_database_role_or_malformed_identity_cannot_launch(self):
        self.init();before=host.runtime().read_bytes()
        for identity in ({'database':'tulshe','role':'tulshe','system_id':'456'},
                         {'database':'foreign','role':'tulshe','system_id':'123'},
                         {'database':'tulshe','role':'foreign','system_id':'123'},
                         {'database':'tulshe','role':'tulshe','system_id':'123','extra':'unapproved'},None):
            with self.subTest(identity=identity):
                with self.assertRaisesRegex(host.nb.Error,'ORIGINAL_POSTGRES_DATABASE_IDENTITY_REQUIRED'):
                    self.environment(check_database=lambda _:identity)
                self.assertEqual(host.runtime().read_bytes(),before)

    def test_unavailable_database_is_fail_closed_without_private_error_text(self):
        self.init();before=host.runtime().read_bytes()
        def unavailable(_):raise OSError('PRIVATE_DSN_MUST_NOT_BE_EMITTED')
        with self.assertRaises(host.nb.Error)as found:self.environment(check_database=unavailable)
        self.assertEqual(str(found.exception),'OWNED_POSTGRES_IDENTITY_UNAVAILABLE')
        self.assertEqual(host.runtime().read_bytes(),before)

    def test_postgres_replacement_restart_or_mapping_change_during_query_is_refused(self):
        self.init();before=host.runtime().read_bytes()
        mutations=[lambda row:row.update(Id='replacement'),
                   lambda row:row['State'].update(StartedAt='2026-12-10T02:00:00Z'),
                   lambda row:row['State'].update(Pid=23456),
                   lambda row:row.update(RestartCount=1),
                   lambda row:row['State'].update(Running=False),
                   lambda row:row['NetworkSettings']['Ports'].update({'5432/tcp':None}),
                   lambda row:row['Config']['Labels'].update({host.cpu.LABEL:'foreign'})]
        for mutate in mutations:
            with self.subTest(mutation=mutations.index(mutate)):
                self.docker.up()
                def query(_):mutate(self.docker.pg);return {'database':'tulshe','role':'tulshe','system_id':'123'}
                with self.assertRaises(host.nb.Error):self.environment(check_database=query)
                self.assertEqual(host.runtime().read_bytes(),before)

    def test_empty_postgres_scope_is_unavailable_before_query(self):
        self.init();self.docker.rows=[];self.mocks[5].reset_mock()
        with self.assertRaisesRegex(host.nb.Error,'OWNED_POSTGRES_NOT_RUNNING'):self.environment()
        self.mocks[5].assert_not_called()

    def test_disappeared_container_is_unavailable_before_query(self):
        self.init();self.docker.pg=None;self.mocks[5].reset_mock()
        with self.assertRaisesRegex(host.nb.Error,'OWNED_POSTGRES_CONTAINER_UNAVAILABLE'):self.environment()
        self.mocks[5].assert_not_called()

    def test_database_change_during_text_readiness_writes_no_enable_intent(self):
        self.init();before=host.runtime().read_bytes()
        ready=MagicMock(return_value={'scope':'inert readiness','generation_calls':0})
        self.mocks[5].side_effect=[{'database':'tulshe','role':'tulshe','system_id':'123'},
                                   {'database':'tulshe','role':'tulshe','system_id':'456'}]
        with self.assertRaisesRegex(host.nb.Error,'ORIGINAL_POSTGRES_DATABASE_IDENTITY_REQUIRED'):
            self.enable(ready=ready)
        ready.assert_called_once();self.assertEqual(host.runtime().read_bytes(),before)
        self.assertFalse((self.store/'text-engineering-enable-intent.json').exists())
        self.assertFalse((self.store/'text-engineering-enabled.json').exists())

    def test_local_receipt_runtime_keys_and_compose_cannot_change_during_query(self):
        self.init()
        targets=[self.store/'app-setup-receipt.json',host.runtime(),
                 self.root/'.data/native-bootstrap/app-keys/session.key',
                 self.root/'.data/native-bootstrap/app-keys/objects.json',self.path/'compose.json']
        for target in targets:
            original=target.read_bytes()
            with self.subTest(target=target.name):
                def query(_):target.write_bytes(original+b' ');return {'database':'tulshe','role':'tulshe','system_id':'123'}
                with self.assertRaisesRegex(host.nb.Error,'FRESH_APP_STATE_CHANGED_DURING_DATABASE_ATTESTATION'):
                    self.environment(check_database=query)
                self.assertFalse((self.store/'text-engineering-enable-intent.json').exists())
            target.write_bytes(original)

    def test_run_launch_rechecks_original_database_and_closes_observer(self):
        self.init();self.docker.client=MagicMock()
        with patch('infra.gpu.two_a100.Docker',return_value=self.docker),patch.object(host.sys,'argv',['native_host.py','run','--','inert-command']),\
             patch.dict(host.os.environ,{},clear=True),patch.object(host.os,'chdir'),patch.object(host.os,'execvpe')as execute:
            host.main()
        self.mocks[5].assert_called_once();self.docker.client.close.assert_called_once()
        self.assertEqual(execute.call_args.args[:2],('inert-command',['inert-command']))
        self.assertEqual(execute.call_args.args[2]['TULSHE_TEXT_ENABLED'],'0')

    def test_run_cannot_exec_when_database_attestation_fails(self):
        self.init();self.docker.client=MagicMock();self.mocks[5].side_effect=OSError('PRIVATE_DSN')
        with patch('infra.gpu.two_a100.Docker',return_value=self.docker),patch.object(host.sys,'argv',['native_host.py','run','--','inert-command']),\
             patch.dict(host.os.environ,{},clear=True),patch.object(host.os,'execvpe')as execute,redirect_stderr(io.StringIO())as stderr:
            with self.assertRaises(SystemExit)as stopped:host.main()
        self.assertEqual(stopped.exception.code,1);execute.assert_not_called();self.docker.client.close.assert_called_once()
        self.assertIn('OWNED_POSTGRES_IDENTITY_UNAVAILABLE',stderr.getvalue());self.assertNotIn('PRIVATE_DSN',stderr.getvalue())

    def test_cli_refuses_ambient_pgservice_before_docker_cleaning_or_exec(self):
        with patch('infra.gpu.two_a100.Docker')as docker,patch.object(host.sys,'argv',['native_host.py','run','--','inert-command']),\
             patch.dict(host.os.environ,{'PGSERVICE':'PRIVATE_SERVICE'},clear=True),patch.object(host.cpu,'clean_env')as clean,\
             patch.object(host.os,'execvpe')as execute,redirect_stderr(io.StringIO())as stderr:
            with self.assertRaises(SystemExit)as stopped:host.main()
        self.assertEqual(stopped.exception.code,1);docker.assert_not_called();clean.assert_not_called();execute.assert_not_called()
        self.assertIn('AMBIENT_POSTGRES_SELECTORS_REFUSED',stderr.getvalue());self.assertNotIn('PRIVATE_SERVICE',stderr.getvalue())


class ReadOnlyIdentityTests(unittest.TestCase):
    def test_initial_empty_database_query_is_also_bounded_and_read_only(self):
        connection=MagicMock();connection.__enter__.return_value=connection
        identity=MagicMock();identity.fetchone.return_value={'database':'tulshe','role':'tulshe','system_id':'123'}
        count=MagicMock();count.fetchone.return_value={'count':0}
        connection.execute.side_effect=[None,identity,count]
        with patch('psycopg.connect',return_value=connection)as connect:
            self.assertEqual(host.empty_database('inert-dsn')['system_id'],'123')
        self.assertEqual(connect.call_args.kwargs['connect_timeout'],5)
        self.assertEqual(connect.call_args.kwargs['options'],'-c statement_timeout=5000 -c default_transaction_read_only=on')
        self.assertEqual(connection.execute.call_args_list[0].args[0],'SET TRANSACTION READ ONLY')
        self.assertEqual(len(connection.execute.call_args_list),3)
        self.assertTrue(all(c.args[0].startswith(('SET TRANSACTION READ ONLY','SELECT '))for c in connection.execute.call_args_list))

    def test_sql_entrypoints_refuse_ambient_libpq_routes_before_connect(self):
        for reader in(host.database_identity,host.empty_database):
            for selector in('PGHOSTADDR','PGSERVICE'):
                with self.subTest(reader=reader.__name__,selector=selector),patch.dict(host.os.environ,{selector:'PRIVATE_ROUTE'}),\
                     patch('psycopg.connect')as connect:
                    with self.assertRaisesRegex(host.nb.Error,'AMBIENT_POSTGRES_SELECTORS_REFUSED'):reader('inert-dsn')
                    connect.assert_not_called()

    def test_identity_query_is_bounded_and_read_only(self):
        connection=MagicMock();connection.__enter__.return_value=connection
        connection.execute.return_value.fetchone.return_value={'database':'tulshe','role':'tulshe','system_id':'123'}
        with patch('psycopg.connect',return_value=connection)as connect:
            self.assertEqual(host.database_identity('inert-dsn')['system_id'],'123')
        connect.assert_called_once()
        self.assertEqual(connect.call_args.kwargs['connect_timeout'],5)
        self.assertEqual(connect.call_args.kwargs['options'],'-c statement_timeout=5000 -c default_transaction_read_only=on')
        self.assertTrue(connect.call_args.kwargs['autocommit'])
        self.assertEqual([c.args[0]for c in connection.execute.call_args_list],['SET TRANSACTION READ ONLY',
            'SELECT current_database() AS database,current_user AS role,(SELECT system_identifier::text FROM pg_control_system()) AS system_id'])
        connection.transaction.assert_called_once_with()

    def test_psycopg_failure_never_exposes_connection_details(self):
        import psycopg
        with patch('psycopg.connect',side_effect=psycopg.OperationalError('PRIVATE_DSN')):
            with self.assertRaises(host.nb.Error)as found:host.database_identity('inert-dsn')
        self.assertEqual(str(found.exception),'OWNED_POSTGRES_IDENTITY_UNAVAILABLE')


class HistoricalNativePlanTests(unittest.TestCase):
    def test_frozen_21_cell_plan_survives_optional_controller_cell_without_adoption(self):
        with tempfile.TemporaryDirectory()as temporary:
            root=Path(temporary);control=root/'.data/native-bootstrap/control';control.mkdir(parents=True)
            layout=root/'infra/gpu/two-a100.json';layout.parent.mkdir(parents=True);layout.write_bytes(b'fixture-layout')
            baseline={'cell-'+str(i)for i in range(21)};known=baseline|{'research64k-bf16'}
            plan={'root':str(root),'template_sha256':'d'*64,'nonce':'n'*32,'source_files':{},'pins':{},
                  'cells':{key:{'Image':'fixture-image'}for key in baseline}}
            preparation={'template_sha256':plan['template_sha256']}
            applied={'fresh_deployment_nonce':plan['nonce'],'layout_sha256':host.nb.digest(layout),
                     'cells':{key:{'id':key,'image':'fixture-image'}for key in baseline}}
            docker=SimpleNamespace(inspect=lambda _: {'Config':{'Labels':{host.nb.OWNER:plan['nonce']}},'State':{'Running':False}})
            ctl=SimpleNamespace(CELLS=dict.fromkeys(known),REBUILD_V1_CELLS=baseline,REBUILD_V2_CELLS=known,applied=lambda _:applied)
            with patch.object(host,'ROOT',root):
                host.nb.write_new(control/'plan.json',plan);host.nb.write_new(control/'preparation.json',preparation)
                host.nb.write_new(control/'plan-seal.json',{'plan_sha256':host.nb.digest(control/'plan.json'),
                                                        'preparation_sha256':host.nb.digest(control/'preparation.json')})
                self.assertEqual(set(host.native_authority(docker,ctl,stopped=True)[1]['cells']),baseline)
                applied['cells']['research64k-bf16']={'id':'optional','image':'fixture-image'}
                with self.assertRaisesRegex(host.nb.Error,'FRESH_NATIVE_CONTROLLER_REQUIRED'):
                    host.native_authority(docker,ctl,stopped=True)
                plan['cells']['research64k-bf16']={'Image':'fixture-image'}
                (control/'plan.json').write_bytes(host.nb.packed(plan)+b'\n')
                (control/'plan-seal.json').write_bytes(host.nb.packed({'plan_sha256':host.nb.digest(control/'plan.json'),
                    'preparation_sha256':host.nb.digest(control/'preparation.json')})+b'\n')
                self.assertEqual(set(host.native_authority(docker,ctl,stopped=True)[1]['cells']),known)
                plan['cells']['unknown-cell']={'Image':'fixture-image'}
                applied['cells']['unknown-cell']={'id':'unknown','image':'fixture-image'}
                (control/'plan.json').write_bytes(host.nb.packed(plan)+b'\n')
                (control/'plan-seal.json').write_bytes(host.nb.packed({'plan_sha256':host.nb.digest(control/'plan.json'),
                    'preparation_sha256':host.nb.digest(control/'preparation.json')})+b'\n')
                with self.assertRaisesRegex(host.nb.Error,'FRESH_NATIVE_CONTROLLER_REQUIRED'):
                    host.native_authority(docker,ctl,stopped=True)


if __name__=='__main__':unittest.main()
