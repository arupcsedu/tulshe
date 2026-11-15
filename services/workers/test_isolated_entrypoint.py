"""Fake Torch/Uvicorn only: private bootstrap ordering, nested locks and custody."""
import io,sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import pytest
from . import isolated_entrypoint as entry
from .media.native import pins
from services.asset_processing import client as decode

@pytest.fixture
def setup(tmp_path,monkeypatch):
    token=tmp_path/'cell.token';token.write_text('synthetic-private-cell-service-key-'*2);token.chmod(0o600)
    monkeypatch.setenv('TULSHE_CELL_TOKEN_FILE',str(token));monkeypatch.setenv('TULSHE_MEDIA_GPU_LOCK',str(tmp_path/'gpu4.lock'));monkeypatch.setenv('TULSHE_DECODE_MODE','broker')
    for key in entry.THREAD_ENV:monkeypatch.setenv(key,'1')
    for key in ['TULSHE_MEDIA_TOKEN_FILE','TULSHE_CONDITIONED_TOKEN_FILE','TULSHE_ENGINE_TOKEN_FILE','TULSHE_TOKENIZER_TOKEN_FILE']:monkeypatch.setenv(key,'unused')
    monkeypatch.setattr(decode,'readiness',lambda:{'ready':True,'mode':'broker'});monkeypatch.setattr(pins,'gpu_serial',pins.gpu_serial)
    return token

def test_model_import_nested_guard_and_server_bind_follow_drain(setup,monkeypatch):
    events=[];held=[];core=Path(pins.__file__).read_bytes();generator=SimpleNamespace(health=lambda:{'ready':True,'model_id':'synthetic'})
    @contextmanager
    def serial(path,**kwargs):
        assert not held,'Initialization recursively acquired the same nonreentrant device mutex'
        held.append(True);events.append('lock')
        try:yield
        finally:events.append('cuda-drain');held.clear();events.append('unlock')
    monkeypatch.setattr(entry.gpu_device,'serial',serial)
    torch=SimpleNamespace(set_num_threads=lambda count:events.append('torch-threads'),set_num_interop_threads=lambda count:events.append('interop-threads'))
    def server(app,*args,**kwargs):assert not held;events.append('http-bind');assert app.state.store.generator.health()['ready']
    uvicorn=SimpleNamespace(run=server)
    def invoke(module,run_name):
        assert held and module==entry.MODULES['media'];events.append('model-import')
        with pins.gpu_serial():events.append('nested-model-load')
        uvicorn.run(SimpleNamespace(state=SimpleNamespace(store=SimpleNamespace(generator=generator))))
    entry.run('media',[],invoke=invoke,uvicorn_module=uvicorn,torch_module=torch)
    assert events==['lock','torch-threads','interop-threads','model-import','nested-model-load','cuda-drain','unlock','http-bind']
    assert Path(pins.__file__).read_bytes()==core,'Bootstrap changed immutable native core file bytes'

def test_health_stays_fenced_without_clearing_marker(setup):
    lock=Path(__import__('os').environ['TULSHE_MEDIA_GPU_LOCK']);generator=SimpleNamespace(health=lambda:{'ready':True});app=SimpleNamespace(state=SimpleNamespace(store=SimpleNamespace(generator=generator)));entry.fence_health(app,str(lock));assert generator.health()['ready']
    poison=Path(str(lock)+'.poison');poison.symlink_to(lock.parent/'absent');assert generator.health()=={'ready':False,'device_fenced':True};assert poison.is_symlink()

def test_poison_refuses_before_torch_import_or_model_work(setup,monkeypatch):
    lock=Path(__import__('os').environ['TULSHE_MEDIA_GPU_LOCK']);Path(str(lock)+'.poison').write_text('synthetic-fault')
    monkeypatch.setattr(entry,'thread_bounds',lambda *_a:pytest.fail('Torch import/work started despite fence'))
    with pytest.raises(entry.BootstrapError,match='FENCED'):entry.run('media',[],invoke=lambda *_a,**_k:pytest.fail('model import'))

def test_secrets_are_file_only_and_redacted_from_module_logs(setup,monkeypatch,capsys):
    secret=setup.read_text();monkeypatch.setenv('TULSHE_DEVICE_LOCK',str(setup.parent/'gpu2.lock'));torch=SimpleNamespace(set_num_threads=lambda _:None,set_num_interop_threads=lambda _:None)
    @contextmanager
    def serial(*args,**kwargs):yield
    monkeypatch.setattr(entry.gpu_device,'serial',serial)
    previous=sys.argv
    def invoke(module,run_name):assert sys.argv[-2:]==['--api-key',secret];print('private='+secret)
    entry.run('sglang',['--model-path','/models'],invoke=invoke,torch_module=torch)
    assert secret not in capsys.readouterr().out and sys.argv is previous

def test_inline_key_and_missing_broker_fail_before_model(setup,monkeypatch):
    with pytest.raises(entry.BootstrapError,match='FIXED_PRIVATE'):entry.run('vllm',['--api-key','forbidden'])
    monkeypatch.setenv('TULSHE_DECODE_MODE','host')
    with pytest.raises(entry.BootstrapError,match='BROKER_REQUIRED'):entry.run('media',[])

def test_engine_exclusive_mutex_is_held_for_entire_runtime(setup,monkeypatch):
    monkeypatch.setenv('TULSHE_DEVICE_LOCK',str(setup.parent/'gpu0.lock'));held=[]
    @contextmanager
    def serial(*args,**kwargs):
        held.append(True)
        try:yield
        finally:held.clear()
    monkeypatch.setattr(entry.gpu_device,'serial',serial);torch=SimpleNamespace(set_num_threads=lambda _:None,set_num_interop_threads=lambda _:None)
    def invoke(*args,**kwargs):assert held;raise InterruptedError('synthetic server stop')
    with pytest.raises(InterruptedError):entry.run('vllm',[],invoke=invoke,torch_module=torch)
    assert not held
