import threading
import pytest
from .device import gpu_serial

def test_device_lock_waits_for_actual_owner_then_admits(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_IMAGE_GPU_LOCK',str(tmp_path/'gpu1.lock'))
    entered=threading.Event()
    def second():
        with gpu_serial():entered.set()
    with gpu_serial():
        thread=threading.Thread(target=second);thread.start()
        assert not entered.wait(.15)
    assert entered.wait(2);thread.join(2)

def test_cancelled_waiter_never_enters_or_unlocks_the_owner(tmp_path,monkeypatch):
    monkeypatch.setenv('TULSHE_IMAGE_GPU_LOCK',str(tmp_path/'gpu1.lock'))
    cancelled=threading.Event();outcome=[]
    def second():
        try:
            with gpu_serial(cancelled.is_set):outcome.append('entered')
        except InterruptedError:outcome.append('cancelled')
    with gpu_serial():
        thread=threading.Thread(target=second);thread.start();cancelled.set();thread.join(2)
        assert outcome==['cancelled']
    with gpu_serial():pass
