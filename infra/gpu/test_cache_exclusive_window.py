"""No GPU calls: future cache windows must explicitly drain every GPU1 model."""
import subprocess
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from infra.gpu import qualify_cache
from services.workers import text_cache_entrypoint as wrapper

@pytest.fixture(autouse=True)
def historical_gpu1_fixture(monkeypatch):
    # This no-GPU suite tests the saved exclusive GPU1 cache protocol.
    monkeypatch.setenv('TULSHE_GPU_PROFILE', 'legacy-four-a100')

def test_busy_device_refused_before_snapshot_credentials_or_docker(tmp_path,monkeypatch):
    monkeypatch.setattr(qualify_cache,'ROOT',tmp_path)
    with patch.object(wrapper.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='12345\n')),patch.object(qualify_cache,'run') as docker,pytest.raises(RuntimeError,match='EXCLUSIVE_DRAINED'):
        qualify_cache.launch('vllm','cache-future','workspace_future',18320)
    docker.assert_not_called()

def test_poison_refuses_window_even_without_visible_compute(tmp_path,monkeypatch):
    monkeypatch.setattr(qualify_cache,'ROOT',tmp_path);p=tmp_path/'.data/gpu1-shared/gpu1.lock.poison';p.parent.mkdir(parents=True);p.symlink_to(tmp_path/'absent')
    with patch.object(qualify_cache,'assert_empty_device') as query,pytest.raises(ValueError,match='FENCED'):qualify_cache.launch('sglang','cache-future','workspace_future',18320)
    query.assert_not_called()

def test_unknown_nvml_result_and_missing_identity_fail_closed(monkeypatch):
    with patch.object(wrapper.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')),pytest.raises(RuntimeError):wrapper.assert_empty_device(1)
    monkeypatch.delenv('TULSHE_CACHE_GPU_UUID',raising=False)
    with pytest.raises(RuntimeError,match='PHYSICAL_DEVICE_POLICY'):wrapper.main()

def test_lifetime_mutex_covers_recheck_threads_and_complete_engine_run(monkeypatch):
    from contextlib import contextmanager
    from services.workers import isolated_entrypoint,text_cache_runtime
    events=[];active=[]
    @contextmanager
    def serial(path):
        events.append('lock');active.append(True)
        try:yield
        finally:active.clear();events.append('unlock')
    def empty(identity):assert active;events.append('empty')
    def serve():assert active;events.append('serve');raise InterruptedError('synthetic engine exit')
    monkeypatch.setenv('TULSHE_CACHE_GPU_LOCK','/shared/gpu1.lock');monkeypatch.setenv('TULSHE_CACHE_GPU_UUID','GPU-'+'1'*8+'-'+'1'*4+'-'+'1'*4+'-'+'1'*4+'-'+'1'*12)
    monkeypatch.setattr(wrapper,'serial',serial);monkeypatch.setattr(wrapper,'fenced',lambda path:False);monkeypatch.setattr(wrapper,'assert_empty_device',empty);monkeypatch.setattr(isolated_entrypoint,'thread_bounds',lambda:events.append('threads'));monkeypatch.setattr(text_cache_runtime,'main',serve)
    with pytest.raises(InterruptedError):wrapper.main()
    assert events==['lock','empty','threads','serve','unlock'] and not active
