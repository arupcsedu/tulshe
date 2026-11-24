"""Hosted CI safety/user contract; these tests never start Docker or a service."""
import json
from pathlib import Path
import re
import os
from unittest.mock import patch
from types import SimpleNamespace

import pytest
from tools.ci import run as ci

ROOT=Path(__file__).resolve().parents[3]


def test_every_push_and_pr_is_unfiltered_and_cannot_cancel_an_earlier_push():
    value=json.loads((ROOT/'.github/workflows/push-ci.yml').read_text())
    assert value['on']=={'push':None,'pull_request':None,'workflow_dispatch':None}
    assert 'concurrency' not in value
    assert value['permissions']=={'contents':'read'}
    job=value['jobs']['backend-web']
    assert job['runs-on']=='ubuntu-24.04' and 'if' not in job and 'concurrency' not in job
    assert job['timeout-minutes']<=60
    for step in job['steps']:
        if 'uses' in step:assert re.fullmatch(r'actions/[a-z-]+@[a-f0-9]{40}',step['uses'])
    checkout=job['steps'][0]
    assert checkout['with']['persist-credentials'] is False
    upload=job['steps'][-1]
    assert upload['if']=='${{ always() }}' and upload['with']['path']=='.data/ci/reports/'
    assert upload['with']['include-hidden-files'] is True


@pytest.mark.parametrize('value',['0','1023','65536','True','15432;touch /tmp/unsafe','55432','8000'])
def test_malformed_or_privileged_ports_reject_before_service_access(value):
    with pytest.raises(ValueError):ci.port_settings({'TULSHE_CI_API_PORT':value})


def test_duplicate_ports_cannot_target_another_ci_service():
    with pytest.raises(ValueError):ci.port_settings({'TULSHE_CI_API_PORT':'15432'})


def test_host_tokens_live_flags_and_service_paths_do_not_cross_ci_boundary():
    ports=ci.port_settings({})
    source={'PATH':'/usr/bin','TULSHE_TEXT_ENABLED':'1','TULSHE_VERIFY_LIVE_NATIVE':'1',
            'TULSHE_PRIVATE_REGISTRY_ROOT':'/private/app/models','TULSHE_PROVIDER_TOKEN':'private-token',
            'AWS_SESSION_TOKEN':'private-session','S3_BUCKET':'private-bucket','DATABASE_URL':'private-database',
            'PUSH_TEST_DATABASE_URL':'private-push-database',
            'TULSHE_VERIFY_TEMPORAL_ADDRESS':'127.0.0.1:7233',
            'OPENAI_API_KEY':'private-key','HF_TOKEN':'private-hub-token','PYTHONPATH':'/private/app',
            'TULSHE_SGLANG_TEXT_ENABLED':'1','TULSHE_RESEARCH_RUNTIME_FILE':'/private/research.json',
            'TULSHE_FIXED_JSON_FIXTURE_ENABLED':'1','TULSHE_CALCULATOR_FIXTURE_ENABLED':'1'}
    env=ci.environment(source,ports,'tulshe-ci-fake-123')
    assert 'TULSHE_TEXT_ENABLED' not in env and 'TULSHE_VERIFY_LIVE_NATIVE' not in env
    assert 'TULSHE_PROVIDER_TOKEN' not in env and 'AWS_SESSION_TOKEN' not in env
    assert 'OPENAI_API_KEY' not in env and 'HF_TOKEN' not in env and 'PYTHONPATH' not in env
    assert 'TULSHE_PRIVATE_REGISTRY_ROOT' not in env
    assert 'PUSH_TEST_DATABASE_URL' not in env
    assert all(key not in env for key in ['TULSHE_SGLANG_TEXT_ENABLED','TULSHE_RESEARCH_RUNTIME_FILE','TULSHE_FIXED_JSON_FIXTURE_ENABLED','TULSHE_CALCULATOR_FIXTURE_ENABLED'])
    assert env['DATABASE_URL'].startswith('postgresql://tulshe:tulshe_ci_only@127.0.0.1:15432/')
    assert env['S3_BUCKET']=='tulshe-ci'
    assert env['NVIDIA_VISIBLE_DEVICES']=='void' and env['CUDA_VISIBLE_DEVICES']==''
    assert env['TULSHE_VERIFY_TEMPORAL_ADDRESS']==env['TULSHE_TEMPORAL_ADDRESS']==env['TEMPORAL_ADDRESS']=='127.0.0.1:17233'


@pytest.mark.parametrize('project',['tulshe','production','tulshe-ci-','tulshe-ci-foreign;exit','../tulshe-ci-owned'])
def test_unscoped_compose_project_rejects_before_any_command(project):
    with pytest.raises(ValueError):ci.compose({'TULSHE_CI_PROJECT':project},'down','--volumes')


@pytest.mark.parametrize('kind',['configured-app','shared-venv','shared-data','shared-tools','shared-node-modules'])
def test_bootstrap_refuses_to_adopt_current_app_before_docker_or_port_access(tmp_path,kind,monkeypatch):
    monkeypatch.setattr(ci,'ROOT',tmp_path)
    if kind=='configured-app':
        (tmp_path/'.data').mkdir();(tmp_path/'.data/runtime-env.json').write_text('{}')
    else:
        name={'shared-venv':'.venv','shared-data':'.data','shared-tools':'.tools',
              'shared-node-modules':'apps/web/node_modules'}[kind]
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.symlink_to('/other/app/shared')
    with patch.object(ci.subprocess,'check_output',side_effect=AssertionError('Docker must not run')):
        with pytest.raises(ValueError):ci.check_clean_checkout(ci.port_settings({}),'tulshe-ci-fake-123')


def test_only_named_real_model_fixture_cases_are_excluded_from_hosted_lane():
    assert set(ci.EXCLUSIONS)=={'tests/verification/q10/test_image_api.py',
                               'tests/verification/q15/test_native_text.py',
                               'tests/verification/q20/test_pretrained_release.py',
                               'tests/verification/q22/test_native_artifact_evidence.py'}
    assert len(ci.DESELECTIONS)==4
    assert len(ci.LIVE_PROFILE_DESELECTIONS)==2
    assert len(ci.PUBLIC_JOURNEYS)==2
    for name in ci.DESELECTIONS:
        assert name.startswith('tests/verification/q26/test_rights_and_imports.py::')
    assert not any('services/' in name or 'q0/' in name or 'test_video720' in name for name in ci.EXCLUSIONS)


@pytest.mark.parametrize('changed',['DATABASE_URL','DATA_ROOT','ROOT'])
def test_import_time_configuration_cannot_fall_back_to_host_app(changed):
    env=ci.environment({'PATH':'/usr/bin'},ci.port_settings({}),'tulshe-ci-fake-123')
    config=SimpleNamespace(DATABASE_URL=env['DATABASE_URL'],DATA_ROOT=ci.RUNTIME/'data',ROOT=ci.ROOT)
    ci.assert_configured_custody(config,env)
    setattr(config,changed,'host-value')
    with pytest.raises(ValueError,match='imported before'):ci.assert_configured_custody(config,env)
    with pytest.raises(ValueError,match='imported before'):ci.database_test_environment(config,env)


def test_filtered_environment_replaces_inherited_values_before_application_import():
    poisoned={'TULSHE_TEXT_RUNTIME_FILE':'/private/runtime.json','TULSHE_STORAGE_BACKEND':'s3','HF_TOKEN':'secret',
              'PUSH_TEST_DATABASE_URL':'private-push-database'}
    with patch.dict(os.environ,poisoned,clear=True):
        env=ci.environment({'PATH':'/usr/bin'},ci.port_settings({}),'tulshe-ci-fake-123')
        ci.configure_process_environment(env)
        assert dict(os.environ)==env
        assert all(name not in os.environ for name in poisoned)


def test_push_postgres_opt_in_uses_only_confirmed_disposable_database_after_environment_replacement():
    with patch.dict(os.environ,{'PUSH_TEST_DATABASE_URL':'private-push-database'},clear=True):
        env=ci.environment(os.environ,ci.port_settings({}),'tulshe-ci-fake-123')
        ci.configure_process_environment(env)
        assert 'PUSH_TEST_DATABASE_URL' not in os.environ
        config=SimpleNamespace(DATABASE_URL=env['DATABASE_URL'],DATA_ROOT=ci.RUNTIME/'data',ROOT=ci.ROOT)
        child_env=ci.database_test_environment(config,env)
        assert child_env['PUSH_TEST_DATABASE_URL']==child_env['DATABASE_URL']==config.DATABASE_URL
        assert 'private-push-database' not in child_env.values()
        assert 'PUSH_TEST_DATABASE_URL' not in env and 'PUSH_TEST_DATABASE_URL' not in os.environ


def test_diagnostic_failure_cannot_prevent_owned_compose_teardown(monkeypatch):
    calls=[]
    def run(args,env,name,**kwargs):
        calls.append((args,name))
        if name=='dependency-logs':raise TimeoutError('Synthetic failed log capture')
        return {'name':name,'exit_code':0}
    monkeypatch.setattr(ci,'run',run)
    report={'passed':False,'steps':[],'docker_cleanup':False}
    ci.cleanup_dependencies({'TULSHE_CI_PROJECT':'tulshe-ci-fake-123'},report)
    assert [name for _args,name in calls]==['dependency-logs','cleanup']
    assert calls[1][0][-5:]==['down','--volumes','--remove-orphans','--timeout','10']
    assert report['docker_cleanup'] is True and report['diagnostic_error_class']=='TimeoutError'


@pytest.fixture
def fixed_json_campaign(tmp_path,monkeypatch):
    monkeypatch.setattr(ci,'ROOT',tmp_path)
    monkeypatch.setattr(ci,'REPORTS',tmp_path/'.data/ci/reports')
    ci.REPORTS.mkdir(parents=True)
    folder=tmp_path/'artifacts/verification/fixed-json';folder.mkdir(parents=True)
    historical=folder/'browser-20260101T000000Z-000000.json';historical.write_text('{"historical":true}\n')
    before={'source.py':'a'*64}
    monkeypatch.setattr(ci,'source_snapshot',lambda:before)
    monkeypatch.setattr(ci.subprocess,'check_output',lambda *args,**kwargs:'b'*40+'\n')
    env=ci.environment({'PATH':'/usr/bin'},ci.port_settings({}),'tulshe-ci-fake-123')
    config=SimpleNamespace(DATABASE_URL=env['DATABASE_URL'],DATA_ROOT=ci.RUNTIME/'data',ROOT=tmp_path)
    receipt={'passed':True,'disposable_schema_removed':True,'owned_processes_stopped':True,
        'source_unchanged':True,'main_application_rows_modified':False,'browser_exit_code':0,
        'source_commit':'b'*40,'source_before':before,'source_after':before,
        'browser_stats':{'expected':1,'unexpected':0,'skipped':0,'flaky':0},
        'checks':[{'passed':True} for _ in range(5)],
        'canonical':{'held_credits':0,'result_events':1,'token_events':0,'fixture_calls':3,
                     'fixture_returns':3,'native_calls':0,'external_commands':0},
        'schema':'qa_json_browser_'+'a'*24,'ports':{'api':40001,'web':40002}}
    calls=[]
    def run(args,child_env,name,**kwargs):
        calls.append((args,child_env,name,kwargs))
        (folder/'browser-20260102T000000Z-111111.json').write_text(json.dumps(receipt))
        return {'name':name,'exit_code':0,'log_sha256':'c'*64}
    monkeypatch.setattr(ci,'run',run)
    monkeypatch.setattr(ci,'confirm_fixed_json_cleanup',lambda value,child_env:{'schema_absent':True,'owned_ports_released':True})
    return SimpleNamespace(env=env,config=config,receipt=receipt,folder=folder,historical=historical,calls=calls)


def test_new_json_browser_receipt_is_uploaded_without_changing_source_history(fixed_json_campaign):
    case=fixed_json_campaign
    result=ci.fixed_json_browser(case.env,case.config)
    assert result['name']=='fixed-json-browser' and re.fullmatch('[a-f0-9]{64}',result['receipt_sha256'])
    report=json.loads((ci.REPORTS/'fixed-json-browser.json').read_text())
    assert report['ci_validation']['passed'] is True
    assert report['ci_validation']['schema_absent'] is True and report['ci_validation']['owned_ports_released'] is True
    assert list(case.folder.iterdir())==[case.historical]
    assert case.historical.read_text()=='{"historical":true}\n'
    args,env,name,options=case.calls[0]
    assert args==[ci.sys.executable,'tests/verification/fixed_json/browser.py','run']
    assert env is case.env and name=='fixed-json-browser'
    assert options=={'timeout':300,'graceful_timeout':True}


def test_failed_browser_retains_owned_diagnostics_before_raising(fixed_json_campaign,monkeypatch):
    case=fixed_json_campaign
    historical=case.historical.read_bytes()
    folder=ci.ROOT/'.data/fixed-json-browser/20260102T000000Z-111111';folder.mkdir(parents=True)
    (folder/'report.json').write_text('{"error":"specific browser failure"}\n')
    (folder/'browser.log').write_text('actual assertion and stack\n')
    case.receipt.update(passed=False,private_logs=str(folder))
    reports=ci.ROOT/'.data/reports';reports.mkdir();monkeypatch.setattr(ci,'REPORTS',reports)
    with pytest.raises(RuntimeError):ci.fixed_json_browser(case.env,case.config)
    report=json.loads((reports/'fixed-json-browser.json').read_text())
    assert report['ci_validation']['passed'] is False
    assert report['ci_validation']['diagnostics']['available'] is True
    assert (reports/'fixed-json-browser-diagnostics/browser.log').read_text()=='actual assertion and stack\n'
    assert case.historical.read_bytes()==historical


def test_source_mismatch_cannot_authorize_diagnostic_reads(fixed_json_campaign,monkeypatch):
    from tools.ci import browser_diagnostics
    case=fixed_json_campaign;case.receipt['source_commit']='wrong'
    monkeypatch.setattr(browser_diagnostics,'capture',lambda *a,**k:pytest.fail('Source custody must precede private reads'))
    with pytest.raises(RuntimeError):ci.fixed_json_browser(case.env,case.config)


def test_failed_browser_cannot_adopt_private_application_logs(fixed_json_campaign):
    case=fixed_json_campaign;folder=ci.ROOT/'.data/runtime';folder.mkdir(parents=True)
    case.receipt.update(passed=False,private_logs=str(folder))
    with pytest.raises(ValueError):ci.fixed_json_browser(case.env,case.config)


@pytest.mark.parametrize('field,value',[
    ('passed',False),('owned_processes_stopped',False),('disposable_schema_removed',False),
    ('source_unchanged',False),('source_commit','wrong'),('source_after',{'changed':'d'*64}),
    ('main_application_rows_modified',True),('browser_exit_code',1),
    ('browser_stats',{'expected':0,'unexpected':0,'skipped':1,'flaky':0}),
    ('checks',[{'passed':True}]*4),('canonical',{'native_calls':1}),
])
def test_json_campaign_failure_or_missing_cleanup_cannot_be_accepted(fixed_json_campaign,field,value):
    case=fixed_json_campaign;case.receipt[field]=value
    with pytest.raises(RuntimeError):ci.fixed_json_browser(case.env,case.config)
    report=json.loads((ci.REPORTS/'fixed-json-browser.json').read_text())
    assert report['ci_validation']['passed'] is False
    assert list(case.folder.iterdir())==[case.historical]


@pytest.mark.parametrize('number',[0,2])
def test_json_campaign_requires_exactly_one_new_receipt(fixed_json_campaign,monkeypatch,number):
    case=fixed_json_campaign
    def run(*args,**kwargs):
        for n in range(number):(case.folder/f'browser-20260102T000000Z-{n:06x}.json').write_text(json.dumps(case.receipt))
        return {'name':'fixed-json-browser','exit_code':0}
    monkeypatch.setattr(ci,'run',run)
    with pytest.raises(RuntimeError,match='exactly one'):ci.fixed_json_browser(case.env,case.config)
    assert case.historical.exists()
    report=json.loads((ci.REPORTS/'fixed-json-browser.json').read_text())
    assert report['passed'] is False and report['ci_validation']['owned_cleanup_verified'] is False


def test_json_campaign_cannot_use_an_inherited_verification_database(fixed_json_campaign):
    case=fixed_json_campaign;case.env['TULSHE_VERIFY_DATABASE_URL']='private-database'
    with pytest.raises(ValueError,match='guarded CI database'):ci.fixed_json_browser(case.env,case.config)
    assert case.calls==[]


def test_failed_json_campaign_retains_its_new_diagnostic_receipt(fixed_json_campaign,monkeypatch):
    case=fixed_json_campaign;original=ci.run
    def run(*args,**kwargs):
        original(*args,**kwargs)
        raise TimeoutError('Synthetic campaign timeout after cleanup')
    monkeypatch.setattr(ci,'run',run)
    with pytest.raises(TimeoutError):ci.fixed_json_browser(case.env,case.config)
    report=json.loads((ci.REPORTS/'fixed-json-browser.json').read_text())
    assert report['ci_validation']=={'passed':False,'original_receipt_sha256':report['ci_validation']['original_receipt_sha256'],
        'diagnostics':{'available':False,'reason':'fixture_did_not_report_logs','files':[]},
        'schema_absent':True,'owned_ports_released':True,'error_class':'TimeoutError'}
    assert list(case.folder.iterdir())==[case.historical]


@pytest.mark.parametrize('no_browser',[True,False])
def test_browser_lane_keeps_existing_checks_and_adds_mcp_only_when_enabled(monkeypatch,no_browser):
    calls=[]
    monkeypatch.setattr(ci,'browser_actor',lambda env:calls.append('actor') or {'actor':'fixture'})
    monkeypatch.setattr(ci,'run',lambda args,env,name,**kwargs:calls.append((name,args,env)) or {'name':name})
    monkeypatch.setattr(ci,'fixed_json_browser',lambda env,config:calls.append(('json',env,config)) or {'name':'fixed-json-browser'})
    monkeypatch.setattr(ci,'sglang_browser',lambda env,config:calls.append(('sglang',env,config)) or {'name':'sglang-browser'})
    monkeypatch.setattr(ci,'execution_browser',lambda env,config:calls.append(('execution',env,config)) or {'name':'execution-leases-browser'})
    monkeypatch.setattr(ci,'outline_browser',lambda env,config:calls.append(('outline',env,config)) or {'name':'outline-json-browser'})
    monkeypatch.setattr(ci,'calculator_browser',lambda env,config:calls.append(('calculator',env,config)) or {'name':'calculator-browser'})
    monkeypatch.setattr(ci,'mcp_sessions_browser',lambda env,config:calls.append(('mcp',env,config)) or {'name':'mcp-sessions-browser'})
    env={'DATABASE_URL':'guarded'};config=object()
    steps=list(ci.browser_checks(env,config,no_browser=no_browser))
    if no_browser:assert steps==[] and calls==[]
    else:
        assert [step['name'] for step in steps]==['browser','fixed-json-browser','sglang-browser','execution-leases-browser','outline-json-browser','calculator-browser','mcp-sessions-browser']
        assert calls==['actor',('browser',['npx','playwright','test','--config','playwright.ci.config.ts'],{'actor':'fixture'}),('json',env,config),('sglang',env,config),('execution',env,config),('outline',env,config),('calculator',env,config),('mcp',env,config)]


def test_json_timeout_interrupts_campaign_before_forced_kill(tmp_path,monkeypatch):
    monkeypatch.setattr(ci,'REPORTS',tmp_path);events=[]
    class Process:
        returncode=0
        def wait(self,timeout):
            events.append(('wait',timeout))
            if len(events)==1:raise ci.subprocess.TimeoutExpired(['fixture'],300)
        def send_signal(self,value):events.append(('signal',value))
        def kill(self):events.append(('kill',))
    monkeypatch.setattr(ci.subprocess,'Popen',lambda *args,**kwargs:Process())
    with pytest.raises(ci.subprocess.TimeoutExpired):ci.run(['fixture'],{},'fixed-json-browser',timeout=300,graceful_timeout=True)
    assert events==[('wait',300),('signal',ci.signal.SIGINT),('wait',60)]


@pytest.fixture
def sglang_campaign(fixed_json_campaign,monkeypatch):
    case=fixed_json_campaign
    folder=ci.ROOT/'artifacts/verification/public-sglang';folder.mkdir(parents=True)
    historical=folder/'browser-20260101T000000Z-000000.json';historical.write_text('{"historical":true}\n')
    states=['completed','completed','partial','cancelled','cancelled','failed','failed']
    case.receipt.update(schema='qa_sglang_browser_'+'a'*24,
        ports={'api':40001,'web':40002,'engine':40003},checks=[{'passed':True} for _ in range(10)],
        canonical={'held_credits':0,'total_charge':40,'engine_requests':7,'forbidden_http':0,
            'external_commands':0,'interactive_requests':0,'research_profile_only':True,'json_token_events':0,
            'jobs':[{'state':state,'charged_credits':20 if state=='completed' else 0,
                'released_credits':0 if state=='completed' else 20} for state in states]})
    calls=[]
    def run(args,env,name,**options):
        calls.append((args,env,name,options))
        (folder/'browser-20260102T000000Z-111111.json').write_text(json.dumps(case.receipt))
        return {'name':name,'exit_code':0,'log_sha256':'c'*64}
    monkeypatch.setattr(ci,'run',run)
    monkeypatch.setattr(ci,'confirm_sglang_cleanup',lambda receipt,env:{'schema_absent':True,'owned_ports_released':True})
    return SimpleNamespace(env=case.env,config=case.config,receipt=case.receipt,folder=folder,historical=historical,calls=calls)


def test_sglang_campaign_keeps_source_history_and_uploads_owned_evidence(sglang_campaign):
    case=sglang_campaign
    step=ci.sglang_browser(case.env,case.config)
    assert step['name']=='sglang-browser'
    report=json.loads((ci.REPORTS/'sglang-browser.json').read_text())
    assert report['ci_validation']['passed'] is True
    assert report['ci_validation']['schema_absent'] and report['ci_validation']['owned_ports_released']
    assert list(case.folder.iterdir())==[case.historical]
    args,env,name,options=case.calls[0]
    assert args==[ci.sys.executable,'tests/verification/public_sglang/browser.py','run']
    assert env is case.env and name=='sglang-browser'
    assert options=={'timeout':300,'graceful_timeout':True}


@pytest.mark.parametrize('key,value',[
    ('held_credits',1),('total_charge',60),('engine_requests',8),('forbidden_http',1),
    ('external_commands',1),('interactive_requests',1),('research_profile_only',False),
    ('json_token_events',1),('interactive_requests',False),('engine_requests',True),('research_profile_only',1),
    ('jobs',[{'state':'completed','charged_credits':20,'released_credits':0}]*7),
])
def test_sglang_inference_accounting_or_profile_escape_fails_ci(sglang_campaign,key,value):
    case=sglang_campaign;case.receipt['canonical'][key]=value
    with pytest.raises(RuntimeError):ci.sglang_browser(case.env,case.config)
    assert json.loads((ci.REPORTS/'sglang-browser.json').read_text())['ci_validation']['passed'] is False


def test_sglang_partial_cannot_gain_an_undisclosed_charge(sglang_campaign):
    case=sglang_campaign;case.receipt['canonical']['jobs'][2].update(charged_credits=20,released_credits=0)
    with pytest.raises(RuntimeError,match='settlement'):ci.sglang_browser(case.env,case.config)


@pytest.mark.parametrize('receipt',[
    {'schema':'public','ports':{'api':40001,'web':40002,'engine':40003}},
    {'schema':'qa_sglang_browser_'+'a'*24,'ports':{'api':40001,'web':40002}},
    {'schema':'qa_sglang_browser_'+'a'*24,'ports':{'api':40001,'web':40002,'engine':8000}},
    {'schema':'qa_sglang_browser_'+'a'*24,'ports':{'api':40001,'web':40001,'engine':40003}},
])
def test_sglang_cleanup_rejects_unknown_scope_before_database_access(monkeypatch,receipt):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *args,**kwargs:pytest.fail('No database access before scope validation'))
    with pytest.raises(ValueError):ci.confirm_sglang_cleanup(receipt,{'DATABASE_URL':'not-authorized'})


@pytest.fixture
def execution_campaign(fixed_json_campaign,monkeypatch):
    case=fixed_json_campaign
    folder=ci.ROOT/'artifacts/verification/execution-leases';folder.mkdir(parents=True)
    historical=folder/'browser-20260101T000000Z-000000.json';historical.write_text('{"historical":true}\n')
    case.receipt.update(schema='qa_execution_browser_'+'a'*24,ports={'api':40001,'web':40002},
        checks=[{'passed':True} for _ in range(10)],canonical={
            'jobs':7,'completed_jobs':7,'charged_credits':140,'held_credits':0,
            'execution_leases':7,'closed_execution_leases':7,'open_execution_leases':0,
            'report_actions':1,'completed_report_actions':1,'snapshot_rows':6,
            'snapshot_unchanged_after_new_job':True,'credits_unchanged_by_reporting':True,
            'kernel_gpu_seconds':None,'actual_fiat_usd':None,'rate_statuses':['not_applicable'],
            'external_commands':0,'external_http':0,'model_starts':0,'gpu_calls':0})
    calls=[]
    def run(args,env,name,**options):
        calls.append((args,env,name,options))
        (folder/'browser-20260102T000000Z-111111.json').write_text(json.dumps(case.receipt))
        return {'name':name,'exit_code':0,'log_sha256':'c'*64}
    monkeypatch.setattr(ci,'run',run)
    monkeypatch.setattr(ci,'confirm_execution_cleanup',lambda receipt,env:{'schema_absent':True,'owned_ports_released':True})
    return SimpleNamespace(env=case.env,config=case.config,receipt=case.receipt,folder=folder,historical=historical,calls=calls)


def test_execution_campaign_uploads_only_its_new_receipt(execution_campaign):
    case=execution_campaign
    assert ci.execution_browser(case.env,case.config)['name']=='execution-leases-browser'
    report=json.loads((ci.REPORTS/'execution-leases-browser.json').read_text())
    assert report['ci_validation']['passed'] and report['ci_validation']['schema_absent']
    assert list(case.folder.iterdir())==[case.historical]
    args,env,name,options=case.calls[0]
    assert args==[ci.sys.executable,'tests/verification/execution_leases/browser.py','run']
    assert env is case.env and options=={'timeout':300,'graceful_timeout':True}


@pytest.mark.parametrize('key,value',[
    ('held_credits',1),('charged_credits',141),('jobs',8),('completed_jobs',6),
    ('execution_leases',6),('closed_execution_leases',6),('open_execution_leases',1),
    ('report_actions',2),('snapshot_rows',7),('snapshot_unchanged_after_new_job',False),
    ('credits_unchanged_by_reporting',False),('kernel_gpu_seconds',0),('actual_fiat_usd','0'),
    ('rate_statuses',['configured']),('external_commands',1),('external_http',1),
    ('model_starts',1),('gpu_calls',1),('held_credits',False),('snapshot_unchanged_after_new_job',1),
])
def test_execution_campaign_cannot_hide_missing_history_or_escape_cpu_boundary(execution_campaign,key,value):
    case=execution_campaign;case.receipt['canonical'][key]=value
    with pytest.raises(RuntimeError):ci.execution_browser(case.env,case.config)
    assert json.loads((ci.REPORTS/'execution-leases-browser.json').read_text())['ci_validation']['passed'] is False


def test_execution_campaign_requires_explicit_unknown_measurements(execution_campaign):
    case=execution_campaign;del case.receipt['canonical']['kernel_gpu_seconds']
    with pytest.raises(RuntimeError):ci.execution_browser(case.env,case.config)


@pytest.mark.parametrize('receipt',[
    {'schema':'public','ports':{'api':40001,'web':40002}},
    {'schema':'qa_execution_browser_'+'a'*24,'ports':{'api':40001,'web':40002,'engine':40003}},
    {'schema':'qa_execution_browser_'+'a'*24,'ports':{'api':8000,'web':40002}},
    {'schema':'qa_execution_browser_'+'a'*24,'ports':{'api':40001,'web':40001}},
])
def test_execution_cleanup_rejects_foreign_scope_before_connect(monkeypatch,receipt):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *args,**kwargs:pytest.fail('No database access before scope validation'))
    with pytest.raises(ValueError):ci.confirm_execution_cleanup(receipt,{'DATABASE_URL':'not-authorized'})


@pytest.fixture
def outline_campaign(fixed_json_campaign,monkeypatch):
    case=fixed_json_campaign
    folder=ci.ROOT/'artifacts/verification/outline-json';folder.mkdir(parents=True)
    historical=folder/'browser-20260101T000000Z-000000.json';historical.write_text('{"historical":true}\n')
    pairs=[('answer-json-v1','completed'),('outline-json-v1','completed'),('outline-json-v1','cancelled'),
        ('outline-json-v1','failed'),('outline-json-v1','failed'),('answer-json-v1','completed'),('plain','completed')]
    jobs=[{'id':'job_fixture_'+str(n),'preset_id':preset,'state':state,'charged_credits':20 if state=='completed' else 0,
        'released_credits':0 if state=='completed' else 20,'output_text':'complete' if state=='completed' else '',
        'result':{'text':'complete'} if state=='completed' else None} for n,(preset,state) in enumerate(pairs)]
    case.receipt.update(schema='qa_outline_browser_'+'a'*24,ports={'api':40001,'web':40002},
        checks=[{'passed':True} for _ in range(13)],canonical={
            'total_charge':80,'total_released':60,'held_credits':0,'structured_token_events':0,
            'structured_result_events':3,'result_events':4,'native_calls':0,'provider_calls':0,
            'external_http':0,'external_commands':0,'gpu_calls':0,'model_starts':0,'jobs':jobs})
    calls=[]
    def run(args,env,name,**options):
        calls.append((args,env,name,options))
        (folder/'browser-20260102T000000Z-111111.json').write_text(json.dumps(case.receipt))
        return {'name':name,'exit_code':0,'log_sha256':'c'*64}
    monkeypatch.setattr(ci,'run',run)
    monkeypatch.setattr(ci,'confirm_outline_cleanup',lambda receipt,env:{'schema_absent':True,'owned_ports_released':True})
    return SimpleNamespace(env=case.env,config=case.config,receipt=case.receipt,folder=folder,historical=historical,calls=calls)


def test_outline_campaign_preserves_source_history_and_uploads_owned_receipt(outline_campaign):
    case=outline_campaign
    assert ci.outline_browser(case.env,case.config)['name']=='outline-json-browser'
    value=json.loads((ci.REPORTS/'outline-json-browser.json').read_text())
    assert value['ci_validation']['passed'] and value['ci_validation']['schema_absent']
    assert list(case.folder.iterdir())==[case.historical]
    args,env,name,options=case.calls[0]
    assert args==[ci.sys.executable,'tests/verification/outline_json/browser.py','run']
    assert env is case.env and name=='outline-json-browser' and options=={'timeout':300,'graceful_timeout':True}


@pytest.mark.parametrize('key,value',[
    ('total_charge',100),('total_released',40),('held_credits',1),('structured_token_events',1),
    ('structured_result_events',4),('result_events',5),('native_calls',1),('provider_calls',1),
    ('external_http',1),('external_commands',1),('gpu_calls',1),('model_starts',1),
    ('held_credits',False),('total_charge',80.0),
])
def test_outline_campaign_accounting_or_native_escape_cannot_pass(outline_campaign,key,value):
    case=outline_campaign;case.receipt['canonical'][key]=value
    with pytest.raises(RuntimeError):ci.outline_browser(case.env,case.config)
    assert json.loads((ci.REPORTS/'outline-json-browser.json').read_text())['ci_validation']['passed'] is False


@pytest.mark.parametrize('change',['cross_preset','duplicate','fragment','missing_result','charge'])
def test_outline_campaign_preserves_preset_outcomes_and_suppresses_fragments(outline_campaign,change):
    case=outline_campaign;jobs=case.receipt['canonical']['jobs']
    if change=='cross_preset':jobs[5]['preset_id']='outline-json-v1'
    elif change=='duplicate':jobs[5]['id']=jobs[0]['id']
    elif change=='fragment':jobs[3]['output_text']='{"answer":"fragment'
    elif change=='missing_result':del jobs[3]['result']
    else:jobs[2].update(charged_credits=20,released_credits=0)
    with pytest.raises(RuntimeError):ci.outline_browser(case.env,case.config)


@pytest.mark.parametrize('receipt',[
    {'schema':'public','ports':{'api':40001,'web':40002}},
    {'schema':'qa_outline_browser_'+'a'*24,'ports':{'api':40001,'web':40002,'engine':40003}},
    {'schema':'qa_outline_browser_'+'a'*24,'ports':{'api':8000,'web':40002}},
    {'schema':'qa_outline_browser_'+'a'*24,'ports':{'api':40001,'web':40001}},
])
def test_outline_cleanup_rejects_foreign_resources_before_connect(monkeypatch,receipt):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *args,**kwargs:pytest.fail('No database access before scope validation'))
    with pytest.raises(ValueError):ci.confirm_outline_cleanup(receipt,{'DATABASE_URL':'not-authorized'})


@pytest.fixture
def calculator_campaign(fixed_json_campaign,monkeypatch):
    case=fixed_json_campaign
    folder=ci.ROOT/'artifacts/verification/calculator-tools';folder.mkdir(parents=True)
    historical=folder/'browser-20260101T000000Z-000000.json';historical.write_text('{"historical":true}\n')
    states=['completed','cancelled','failed','failed','failed','failed','completed']
    tool={'preset_id':'calculator-v1','tool_name':'calculate_integer_v1',
        'tool_schema_sha256':'cae1923eb8475938c1ace2485aae1871f74c65ecabb8e8928ab10c21882f4944',
        'tool_profile_sha256':'e'*64,'arguments':{'operation':'multiply','left':999999999,'right':999999999},
        'result':{'numerator':'999999998000000001','denominator':'1'}}
    jobs=[{'id':'job_calculator_'+str(n),'preset_id':'calculator-v1','state':state,
        'charged_credits':20 if state=='completed' else 0,'released_credits':0 if state=='completed' else 20,
        'output_text':'complete' if state=='completed' else '',
        'result':{'text':'complete','tool_result':json.loads(json.dumps(tool))} if state=='completed' else None,
        'tool_profile_sha256':'e'*64} for n,state in enumerate(states)]
    workflows=[{'job_id':job['id'],'workflow_id':'tulshe-'+job['id'],
        'run_id':f'00000000-0000-4000-8000-{n:012x}','status':'COMPLETED','closed':True,
        'recovery_timer_count':int(n==6),'execution_activity_count':2 if n==6 else 1,
        'finalization_activity_count':0,'history_event_count':20,'history_sha256':'c'*64} for n,job in enumerate(jobs)]
    case.receipt.update(schema='qa_calculator_browser_'+'a'*24,ports={'api':40001,'web':40002},
        checks=[{'passed':True} for _ in range(17)],canonical={'total_charge':40,'total_released':100,'held_credits':0,
            'token_events':0,'result_events':2,'inference_intents':7,'settlements':7,'fixture_model_calls':10,'model_phase_rows':10,
            'native_calls':0,'provider_calls':0,'external_http':0,'external_commands':0,'gpu_calls':0,'model_starts':0,'jobs':jobs,
            'temporal':{'used':True,'workflow_count':7,'closed_workflow_count':7,'open_workflow_count':0,
                'recovery_timer_count':1,'execution_activity_count':8,'workflows':workflows}})
    calls=[]
    def run(args,env,name,**options):
        calls.append((args,env,name,options));(folder/'browser-20260102T000000Z-111111.json').write_text(json.dumps(case.receipt))
        return {'name':name,'exit_code':0,'log_sha256':'c'*64}
    monkeypatch.setattr(ci,'run',run)
    monkeypatch.setattr(ci,'confirm_calculator_cleanup',lambda receipt,env:{'schema_absent':True,'owned_ports_released':True})
    return SimpleNamespace(env=case.env,config=case.config,receipt=case.receipt,folder=folder,historical=historical,calls=calls)


def test_calculator_campaign_preserves_history_and_uploads_owned_receipt(calculator_campaign):
    case=calculator_campaign
    assert ci.calculator_browser(case.env,case.config)['name']=='calculator-browser'
    assert json.loads((ci.REPORTS/'calculator-browser.json').read_text())['ci_validation']['passed']
    assert list(case.folder.iterdir())==[case.historical]
    assert case.calls[0][0]==[ci.sys.executable,'tests/verification/calculator_tools/browser.py','run']


def test_calculator_campaign_cannot_omit_new_navigation_and_temporal_checks(calculator_campaign):
    calculator_campaign.receipt['checks']=calculator_campaign.receipt['checks'][:16]
    with pytest.raises(RuntimeError):ci.calculator_browser(calculator_campaign.env,calculator_campaign.config)


@pytest.mark.parametrize('key,value',[
    ('total_charge',60),('total_released',80),('held_credits',1),('token_events',1),('result_events',3),
    ('inference_intents',8),('settlements',6),('fixture_model_calls',11),('model_phase_rows',9),
    ('native_calls',1),('provider_calls',1),('external_http',1),('external_commands',1),('gpu_calls',1),('model_starts',1),
    ('total_charge',40.0),('held_credits',False),
])
def test_calculator_campaign_cannot_hide_repeated_calls_or_escape_cpu_boundary(calculator_campaign,key,value):
    case=calculator_campaign;case.receipt['canonical'][key]=value
    with pytest.raises(RuntimeError):ci.calculator_browser(case.env,case.config)
    assert json.loads((ci.REPORTS/'calculator-browser.json').read_text())['ci_validation']['passed'] is False


@pytest.mark.parametrize('change',['duplicate','wrong_preset','fragment','missing_result','charge','float_product','noncanonical','wrong_profile','empty_final','bool_operand','extra_argument'])
def test_calculator_campaign_requires_exact_bound_complete_receipts(calculator_campaign,change):
    jobs=calculator_campaign.receipt['canonical']['jobs'];tool=jobs[0]['result']['tool_result']
    if change=='duplicate':jobs[6]['id']=jobs[0]['id']
    elif change=='wrong_preset':jobs[6]['preset_id']='answer-json-v1'
    elif change=='fragment':jobs[2]['output_text']='intermediate'
    elif change=='missing_result':del jobs[2]['result']
    elif change=='charge':jobs[1].update(charged_credits=20,released_credits=0)
    elif change=='float_product':tool['result']['numerator']='999999998000000000'
    elif change=='noncanonical':tool['result']={'numerator':'1999999996000000002','denominator':'2'}
    elif change=='wrong_profile':tool['tool_profile_sha256']='f'*64
    elif change=='empty_final':jobs[0]['result']['text']='';jobs[0]['output_text']=''
    elif change=='bool_operand':tool['arguments']['left']=True
    else:tool['arguments']['unsafe']='extra'
    with pytest.raises(RuntimeError):ci.calculator_browser(calculator_campaign.env,calculator_campaign.config)


@pytest.mark.parametrize('receipt',[
    {'schema':'public','ports':{'api':40001,'web':40002}},
    {'schema':'qa_calculator_browser_'+'a'*24,'ports':{'api':40001,'web':40002,'engine':40003}},
    {'schema':'qa_calculator_browser_'+'a'*24,'ports':{'api':8000,'web':40002}},
    {'schema':'qa_calculator_browser_'+'a'*24,'ports':{'api':40001,'web':40001}},
])
def test_calculator_cleanup_rejects_foreign_resources_before_connect(monkeypatch,receipt):
    import psycopg
    monkeypatch.setattr(psycopg,'connect',lambda *args,**kwargs:pytest.fail('No database access before scope validation'))
    env={'DATABASE_URL':'not-authorized',**{key:'127.0.0.1:17233' for key in
        ['TULSHE_VERIFY_TEMPORAL_ADDRESS','TULSHE_TEMPORAL_ADDRESS','TEMPORAL_ADDRESS']}}
    with pytest.raises(ValueError):ci.confirm_calculator_cleanup(receipt,env)


@pytest.mark.parametrize('addresses',[
    {},{'TULSHE_VERIFY_TEMPORAL_ADDRESS':'127.0.0.1:7233'},
    {key:'127.0.0.1:7233' for key in ['TULSHE_VERIFY_TEMPORAL_ADDRESS','TULSHE_TEMPORAL_ADDRESS','TEMPORAL_ADDRESS']},
    {key:'8.8.8.8:17233' for key in ['TULSHE_VERIFY_TEMPORAL_ADDRESS','TULSHE_TEMPORAL_ADDRESS','TEMPORAL_ADDRESS']},
    {key:'127.0.0.1:65536' for key in ['TULSHE_VERIFY_TEMPORAL_ADDRESS','TULSHE_TEMPORAL_ADDRESS','TEMPORAL_ADDRESS']},
    {'TULSHE_VERIFY_TEMPORAL_ADDRESS':'127.0.0.1:17233','TULSHE_TEMPORAL_ADDRESS':'127.0.0.1:7233','TEMPORAL_ADDRESS':'127.0.0.1:17233'},
])
def test_calculator_browser_cannot_fall_back_to_main_temporal(monkeypatch,addresses):
    monkeypatch.setattr(ci,'_verified_browser_campaign',lambda *args,**kwargs:pytest.fail('No campaign starts before Temporal custody'))
    with pytest.raises(ValueError):ci.calculator_browser(addresses,object())


@pytest.mark.parametrize('change',['missing','no_real_server','open_workflow','no_recovery','wrong_job','duplicate_run','unclosed','wrong_history','missing_activity'])
def test_calculator_campaign_requires_closed_real_workflows_and_recovery(calculator_campaign,change):
    value=calculator_campaign.receipt['canonical']['temporal']
    if change=='missing':del calculator_campaign.receipt['canonical']['temporal']
    elif change=='no_real_server':value['used']=False
    elif change=='open_workflow':value['open_workflow_count']=1
    elif change=='no_recovery':value['recovery_timer_count']=0
    elif change=='wrong_job':value['workflows'][0]['job_id']='foreign'
    elif change=='duplicate_run':value['workflows'][1]['run_id']=value['workflows'][0]['run_id']
    elif change=='unclosed':value['workflows'][0]['closed']=False
    elif change=='wrong_history':value['workflows'][0]['history_sha256']='invalid'
    else:value['workflows'][0]['execution_activity_count']=0
    with pytest.raises(RuntimeError):ci.calculator_browser(calculator_campaign.env,calculator_campaign.config)


@pytest.mark.parametrize('change',['valid','digest','run','open','activity_count'])
def test_calculator_cleanup_independently_checks_server_history(monkeypatch,change):
    from temporalio.client import Client
    monkeypatch.setattr(ci,'_confirm_browser_cleanup',lambda *args,**kwargs:{'schema_absent':True,'owned_ports_released':True})
    row={'workflow_id':'tulshe-job_scoped','run_id':'00000000-0000-4000-8000-000000000001',
        'history_sha256':ci.hashlib.sha256(b'').hexdigest(),'history_event_count':0,
        'recovery_timer_count':0,'execution_activity_count':0,'finalization_activity_count':0}
    description=SimpleNamespace(close_time=object(),status=SimpleNamespace(name='COMPLETED'),run_id=row['run_id'])
    if change=='digest':row['history_sha256']='a'*64
    elif change=='run':description.run_id='different'
    elif change=='open':description.close_time=None
    elif change=='activity_count':row['execution_activity_count']=1
    class Handle:
        async def describe(self):return description
        async def fetch_history(self):return SimpleNamespace(events=[])
    class FakeClient:
        def get_workflow_handle(self,identifier):assert identifier==row['workflow_id'];return Handle()
    async def connect(address):assert address=='127.0.0.1:17233';return FakeClient()
    monkeypatch.setattr(Client,'connect',connect)
    env={key:'127.0.0.1:17233' for key in ['TULSHE_VERIFY_TEMPORAL_ADDRESS','TULSHE_TEMPORAL_ADDRESS','TEMPORAL_ADDRESS']}
    receipt={'canonical':{'temporal':{'workflows':[row]}}}
    if change=='valid':assert ci.confirm_calculator_cleanup(receipt,env)['temporal_history_independently_verified'] is True
    else:
        with pytest.raises(RuntimeError):ci.confirm_calculator_cleanup(receipt,env)
