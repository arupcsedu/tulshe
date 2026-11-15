"""No CUDA imports: real file locks and synthetic device-drain failures."""
import json,threading
from pathlib import Path
import pytest
from services.workers import gpu_device
from services.workers.image.device import gpu_serial as image_serial
from services.workers.media.native import pins as media_pins

def test_persistent_device_fault_fences_every_gpu1_participant_without_clear(tmp_path,monkeypatch):
    import importlib.util
    if importlib.util.find_spec('services.workers.isolated_entrypoint') is None:pytest.skip('Legacy media remains held until the production poison-aware bootstrap exists')
    from services.workers import isolated_entrypoint
    monkeypatch.setattr(media_pins,'gpu_serial',media_pins.gpu_serial)
    isolated_entrypoint.install_media_serialization()
    lock=tmp_path/'gpu1.lock';monkeypatch.setenv('TULSHE_IMAGE_GPU_LOCK',str(lock));monkeypatch.setenv('TULSHE_MEDIA_GPU_LOCK',str(lock))
    def bad_sync():raise RuntimeError('synthetic private context must not enter poison receipt')
    with pytest.raises(RuntimeError,match='GPU_DEVICE_FENCED'):
        with gpu_device.serial(lock,synchronize=bad_sync):pass
    poison=Path(str(lock)+'.poison');original=poison.read_bytes();value=json.loads(original)
    assert value['error_class']=='RuntimeError' and 'private context' not in original.decode() and poison.stat().st_mode&0o077==0
    for participant in [image_serial,media_pins.gpu_serial]:
        with pytest.raises(RuntimeError,match='GPU_DEVICE_FENCED'):
            with participant():pytest.fail('Fenced participant reached GPU work')
        assert poison.read_bytes()==original,'A new participant cleared/replaced the persistent fault fence'

def test_unpersistable_fault_retains_real_mutex_until_explicit_test_reset(tmp_path,monkeypatch):
    lock=tmp_path/'gpu1.lock';opened=gpu_device.os.open;baseline=len(gpu_device._HELD_FAULT_LOCKS);cancel=threading.Event();outcome=[]
    def fail_poison(path,*args,**kwargs):
        if str(path).endswith('.poison'):raise OSError('synthetic filesystem fault')
        return opened(path,*args,**kwargs)
    monkeypatch.setattr(gpu_device.os,'open',fail_poison)
    def fail_sync():raise ValueError('synthetic CUDA drain failure')
    def waiting():
        try:
            with gpu_device.serial(lock,cancelled=cancel.is_set,synchronize=lambda:None,timeout=1):outcome.append('entered')
        except InterruptedError:outcome.append('cancelled')
    thread=threading.Thread(target=waiting)
    try:
        with pytest.raises(RuntimeError,match='GPU_DEVICE_FENCED'):
            with gpu_device.serial(lock,synchronize=fail_sync):pass
        assert len(gpu_device._HELD_FAULT_LOCKS)==baseline+1 and not gpu_device._HELD_FAULT_LOCKS[-1].closed
        thread.start();assert not cancel.wait(.1);assert not outcome;cancel.set();thread.join(2);assert outcome==['cancelled']
    finally:
        cancel.set()
        if thread.ident:thread.join(2)
        # Explicit cleanup of a test-only temporary lock, never a live fence.
        while len(gpu_device._HELD_FAULT_LOCKS)>baseline:gpu_device._HELD_FAULT_LOCKS.pop().close()

def test_new_image_cell_refuses_model_load_when_device_poisoned(tmp_path,monkeypatch):
    import hashlib,sys
    from types import SimpleNamespace
    from services.workers.image import adapter
    lock=tmp_path/'gpu1.lock';monkeypatch.setenv('TULSHE_IMAGE_GPU_LOCK',str(lock));Path(str(lock)+'.poison').write_text('{"version":1,"error_class":"SyntheticCudaFault"}')
    model={'model_id':'public-synthetic','revision':'a'*40,'pipeline':'SyntheticPipeline','steps':4,'guidance':1.,'release_id':'synthetic-release','license':'CC0-1.0'};monkeypatch.setattr(adapter,'MODELS',{'synthetic-image':model})
    snapshot=tmp_path/'model';snapshot.mkdir();(snapshot/'tulshe-snapshot.json').write_text(json.dumps({'model_id':model['model_id'],'upstream_revision':model['revision'],'gated':False,'files':[],'checkpoint_digest':hashlib.sha256(b'[]').hexdigest()}));calls=[]
    class Pipeline:
        @staticmethod
        def from_pretrained(*args,**kwargs):calls.append('model-load');return SimpleNamespace(to=lambda *_a:calls.append('cuda-transfer'),set_progress_bar_config=lambda **_k:None)
    torch=SimpleNamespace(bfloat16='synthetic-bfloat16',cuda=SimpleNamespace(is_initialized=lambda:False,synchronize=lambda *_a:None))
    monkeypatch.setitem(sys.modules,'torch',torch);monkeypatch.setitem(sys.modules,'diffusers',SimpleNamespace(SyntheticPipeline=Pipeline));monkeypatch.setattr(adapter.importlib.metadata,'version',lambda name:'0.37.0' if name=='diffusers' else 'synthetic')
    try:adapter.NativeImageGenerator(snapshot,capability_id='synthetic-image',runtime_image_digest='sha256:'+'a'*64)
    except (RuntimeError,adapter.ImageError) as failure:assert getattr(failure,'code',None)=='GPU_DEVICE_FENCED' or 'FENCED' in str(failure)
    assert not calls,'A poisoned physical device still admitted model loading/CUDA transfer during startup'

def test_image_startup_waits_for_prior_native_gpu_owner_before_model_transfer(tmp_path,monkeypatch):
    import hashlib,sys
    from types import SimpleNamespace
    from services.workers.image import adapter
    lock=tmp_path/'gpu1.lock';monkeypatch.setenv('TULSHE_IMAGE_GPU_LOCK',str(lock));loaded=threading.Event();errors=[]
    model={'model_id':'public-synthetic','revision':'a'*40,'pipeline':'SyntheticPipeline','steps':4,'guidance':1.,'release_id':'synthetic-release','license':'CC0-1.0'};monkeypatch.setattr(adapter,'MODELS',{'synthetic-image':model})
    snapshot=tmp_path/'model';snapshot.mkdir();(snapshot/'tulshe-snapshot.json').write_text(json.dumps({'model_id':model['model_id'],'upstream_revision':model['revision'],'gated':False,'files':[],'checkpoint_digest':hashlib.sha256(b'[]').hexdigest()}))
    class Pipeline:
        @staticmethod
        def from_pretrained(*args,**kwargs):loaded.set();return SimpleNamespace(to=lambda *_a:None,set_progress_bar_config=lambda **_k:None)
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(bfloat16='synthetic-bfloat16',cuda=SimpleNamespace(is_initialized=lambda:False,synchronize=lambda *_a:None)))
    monkeypatch.setitem(sys.modules,'diffusers',SimpleNamespace(SyntheticPipeline=Pipeline));monkeypatch.setattr(adapter.importlib.metadata,'version',lambda name:'0.37.0' if name=='diffusers' else 'synthetic')
    def load():
        try:adapter.NativeImageGenerator(snapshot,capability_id='synthetic-image',runtime_image_digest='sha256:'+'a'*64)
        except BaseException as error:errors.append(type(error).__name__)
    thread=threading.Thread(target=load)
    try:
        with gpu_device.serial(lock,synchronize=lambda:None):
            thread.start();assert not loaded.wait(.15),'Image initialization overlapped prior native GPU owner'
    finally:thread.join(2)
    assert loaded.is_set() and not errors
