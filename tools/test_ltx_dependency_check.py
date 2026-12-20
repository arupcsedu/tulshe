import json
import os
import stat

import pytest
from tools import ltx_dependency_check as cli


def test_credentials_are_private_regular_owned_files_and_never_written(tmp_path):
    session=tmp_path/'session.json';session.write_text(json.dumps({'token':'private-session-value'}));session.chmod(0o600)
    assert cli.private_session(session)=='private-session-value'
    session.chmod(0o644)
    with pytest.raises(ValueError): cli.private_session(session)
    link=tmp_path/'link';link.symlink_to(session)
    with pytest.raises(OSError): cli.private_session(link)
    output=tmp_path/'output.json';cli.write_new(output,{'admission_granted':False})
    assert stat.S_IMODE(output.stat().st_mode)==0o600
    with pytest.raises(FileExistsError): cli.write_new(output,{'overwrite':True})


def test_unavailable_resources_remain_unknown_and_fences_are_preserved(tmp_path,monkeypatch):
    def unavailable(*args, **kwargs):raise OSError('unavailable')
    monkeypatch.setattr(cli.subprocess,'run',unavailable)
    fence=tmp_path/'.data/two-a100/devices/4/controller.poison';fence.parent.mkdir(parents=True);fence.write_bytes(b'original-fault-fence')
    before=fence.read_bytes()
    result=cli.observe_resources(tmp_path)
    assert result['gpu_query_state']=='unavailable' and result['gpus'] is None
    assert result['fault_fences'][1]['state']=='present' and fence.read_bytes()==before
    assert result['recovery_attempted'] is result['native_admission_granted'] is False


def test_only_explicit_physical_devices_are_observed(tmp_path,monkeypatch):
    calls=[]
    def query(cmd,**kwargs):
        calls.append(cmd);return type('Result',(),{'stdout':'0, 100, 81920, 10\n4, 200, 81920, 20\n'})()
    monkeypatch.setattr(cli.subprocess,'run',query)
    result=cli.observe_resources(tmp_path)
    assert '--id=0,4' in calls[0] and len(calls)==1
    assert [g['physical_index'] for g in result['gpus']]==[0,4]
    assert result['ownership_verified'] is False
