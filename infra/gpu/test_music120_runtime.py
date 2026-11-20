"""CPU-only rejection checks for the fixed120s source/runtime boundary."""
from copy import deepcopy
from pathlib import Path
import pytest
from infra.gpu import music120_runtime as runtime

def test_controller_requires_explicit_maintenance_phase_before_any_access():
    with pytest.raises(ValueError,match='paused/drained'):runtime.start(maintenance_confirmed=False)

def test_fingerprint_canonicalizes_only_incidental_mount_order():
    row={'Id':'owned','Image':'sha256:pinned','Config':{'User':'1006','Env':['TOKEN_FILE=/run/token']},'HostConfig':{'ReadonlyRootfs':True},'Mounts':[{'Destination':'/runtime','Source':'private','RW':True},{'Destination':'/models','Source':'checkpoint','RW':False}]}
    changed=deepcopy(row);changed['Mounts'].reverse()
    assert runtime.fingerprint(row)==runtime.fingerprint(changed)
    changed['Mounts'][0]['RW']=True
    assert runtime.fingerprint(row)!=runtime.fingerprint(changed)

def test_source_context_rejects_symlink_instead_of_copying_external_bytes(tmp_path,monkeypatch):
    external=tmp_path/'external.py';external.write_text('synthetic only\n');context=tmp_path/'context';context.mkdir();(context/'module.py').symlink_to(external)
    monkeypatch.setattr(runtime,'ROOT',context);monkeypatch.setattr(runtime,'SOURCE_FILES',['module.py'])
    with pytest.raises(ValueError,match='regular source'):runtime.source_files()

def test_poisoned_device_never_reaches_docker_or_clears_fence(tmp_path,monkeypatch):
    (tmp_path/'.data').mkdir();(tmp_path/'.data/runtime-env.json').write_text('{}')
    lock=tmp_path/'gpu4.lock';lock.write_text('');poison=Path(str(lock)+'.poison');poison.write_text('retained-fault')
    monkeypatch.setattr(runtime,'ROOT',tmp_path);monkeypatch.setattr(runtime,'DEVICE_LOCK',lock);monkeypatch.setattr(runtime,'idle',lambda:None)
    monkeypatch.setattr(runtime,'command',lambda *a,**k:pytest.fail('Poisoned startup touched Docker'))
    with pytest.raises(ValueError,match='poisoned'):runtime.start(maintenance_confirmed=True)
    assert poison.read_text()=='retained-fault'

def test_busy_pool_never_loads_another_model(tmp_path,monkeypatch):
    (tmp_path/'.data').mkdir();(tmp_path/'.data/runtime-env.json').write_text('{}')
    monkeypatch.setattr(runtime,'ROOT',tmp_path)
    def busy():raise ValueError('active synthetic job')
    monkeypatch.setattr(runtime,'idle',busy);monkeypatch.setattr(runtime,'command',lambda *a,**k:pytest.fail('Busy pool touched Docker'))
    with pytest.raises(ValueError,match='active synthetic'):runtime.start(maintenance_confirmed=True)

def test_writable_or_foreign_checkpoint_is_not_an_approved_base(monkeypatch):
    row={'Image':runtime.BASE,'Mounts':[{'Destination':'/models','Source':'/tmp/unapproved/'+runtime.REVISION,'RW':False}]}
    monkeypatch.setattr(runtime,'inspect',lambda name:row)
    with pytest.raises(ValueError,match='immutable ACE checkpoint'):runtime.model_path()
    row['Mounts'][0]['RW']=True
    with pytest.raises(ValueError):runtime.model_path()
