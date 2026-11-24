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
            'OPENAI_API_KEY':'private-key','HF_TOKEN':'private-hub-token','PYTHONPATH':'/private/app'}
    env=ci.environment(source,ports,'tulshe-ci-fake-123')
    assert 'TULSHE_TEXT_ENABLED' not in env and 'TULSHE_VERIFY_LIVE_NATIVE' not in env
    assert 'TULSHE_PROVIDER_TOKEN' not in env and 'AWS_SESSION_TOKEN' not in env
    assert 'OPENAI_API_KEY' not in env and 'HF_TOKEN' not in env and 'PYTHONPATH' not in env
    assert 'TULSHE_PRIVATE_REGISTRY_ROOT' not in env
    assert 'PUSH_TEST_DATABASE_URL' not in env
    assert env['DATABASE_URL'].startswith('postgresql://tulshe:tulshe_ci_only@127.0.0.1:15432/')
    assert env['S3_BUCKET']=='tulshe-ci'
    assert env['NVIDIA_VISIBLE_DEVICES']=='void' and env['CUDA_VISIBLE_DEVICES']==''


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
