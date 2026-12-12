"""No-resource harness boundary checks; no Docker, SQL or model execution."""
import importlib.util
from pathlib import Path

import pytest

spec=importlib.util.spec_from_file_location('verify_agent_activity',Path(__file__).with_name('verify-agent-activity.py'))
harness=importlib.util.module_from_spec(spec);spec.loader.exec_module(harness)


def test_child_environment_cannot_inherit_main_routes_credentials_models_or_gpu_access(tmp_path):
    ambient={'PATH':'/usr/bin','HOME':'/synthetic-home','DATABASE_URL':'main-database-must-not-survive',
        'PGHOSTADDR':'foreign-host','TULSHE_IMAGE_TOKEN_FILE':'private-main-token',
        'TULSHE_TEXT_ENABLED':'1','TULSHE_MODEL_PREPARATION_REQUESTS_PER_HOUR':'64',
        'HTTPS_PROXY':'private-main-proxy','HF_TOKEN':'private-main-token','CUDA_VISIBLE_DEVICES':'0,4'}
    dsn='host=127.0.0.1 port=55555 user=cpu_qa dbname=cpu_qa password=synthetic-owned-only'
    child=harness.child_environment(dsn,tmp_path,ambient)
    assert child['DATABASE_URL']==child['TULSHE_VERIFY_DATABASE_URL']==dsn
    assert child['TULSHE_VERIFY_PG_CUSTODY_FILE']==str(tmp_path/'postgres/custody.json')
    assert child['TULSHE_JOB_ACTIVITY_OWNED_TEST']==child['TULSHE_MODEL_PREPARATION_OWNED_TEST']=='1'
    assert child['CUDA_VISIBLE_DEVICES']==''and child['NVIDIA_VISIBLE_DEVICES']=='void'
    assert child['TULSHE_TEXT_ENABLED']==child['TULSHE_IMAGE_ENABLED']==child['TULSHE_WAN_PREPARATION_ENABLED']=='0'
    assert not any(k in child for k in('PGHOSTADDR','HTTPS_PROXY','HF_TOKEN','TULSHE_IMAGE_TOKEN_FILE','TULSHE_MODEL_PREPARATION_REQUESTS_PER_HOUR'))


def test_private_output_is_new_canonical_and_never_replaces_evidence(tmp_path,monkeypatch):
    root=tmp_path/'project';root.mkdir();monkeypatch.setattr(harness,'ROOT',root)
    path=root/'.data/agent-checks/run-one'
    assert harness.new_output(path)==path
    assert path.stat().st_mode&0o077==0
    with pytest.raises(FileExistsError):harness.new_output(path)
    with pytest.raises(ValueError):harness.new_output(tmp_path/'outside')
    alias=root/'.data/alias';alias.symlink_to(path,target_is_directory=True)
    with pytest.raises(ValueError):harness.new_output(alias/'child')


def test_remote_docker_host_is_rejected_before_any_command(monkeypatch):
    monkeypatch.setenv('DOCKER_HOST','tcp://foreign.example:2376')
    monkeypatch.setattr(harness.subprocess,'run',lambda *a,**k:pytest.fail('No remote Docker command may run'))
    with pytest.raises(ValueError):harness.local_docker_only()


def test_selected_docker_context_cannot_override_a_local_host_with_remote_daemon(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv('DOCKER_HOST','unix:///var/run/docker.sock')
    monkeypatch.setenv('DOCKER_CONTEXT','remote-context')
    monkeypatch.setattr(harness.subprocess,'run',lambda *a,**k:SimpleNamespace(stdout='[{"Endpoints":{"docker":{"Host":"tcp://foreign.example:2376"}}}]'))
    with pytest.raises(ValueError):harness.local_docker_only()


def test_junit_summary_distinguishes_execution_from_skipped_or_failed_cases(tmp_path):
    path=tmp_path/'pytest.xml'
    path.write_text('<testsuites><testsuite><testcase name="passed"/><testcase name="skipped"><skipped/></testcase><testcase name="failed"><failure/></testcase><testcase name="error"><error/></testcase></testsuite></testsuites>')
    assert harness.junit_summary(path)=={'tests':4,'failures':1,'errors':1,'skipped':1}
    path.write_text('<testsuites><testsuite/></testsuites>')
    assert harness.junit_summary(path)['tests']==0
