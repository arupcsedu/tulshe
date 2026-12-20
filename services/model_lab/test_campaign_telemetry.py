"""CPU clocks and real temporary Linux file locks; never GPU qualification."""
from contextlib import contextmanager
from copy import deepcopy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from . import campaign_telemetry as telemetry,campaign_native as host


@contextmanager
def lease(tmp_path):
    root=tmp_path/'state';root.mkdir(mode=0o700,parents=True)
    folder=root/'maintenance';folder.mkdir(mode=0o700)
    marker=folder/'0.json';marker.write_text(json.dumps({'owner':'1'*32,'device':0,'profile':'explicit-synthetic-cpu-lease'}));marker.chmod(0o600)
    descriptor=os.open(root/'controller.lock',os.O_CREAT|os.O_RDWR,0o600)
    fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
    try:yield root,marker,descriptor
    finally:os.close(descriptor)


def document(tmp_path):
    with lease(tmp_path)as(root,_marker,_descriptor):
        clock=iter([10,11,12,18,20,22])
        meter=telemetry.Meter(clock=lambda:next(clock)*10**9)
        meter.check_deadline(60);meter.reserve(root,0);meter.check_deadline(60)
        meter.release(root,0,drained=True,restored=True)
        return meter.finish(intent_sha256='a'*64,config_digest='b'*64,profile_sha256='c'*64,maximum_seconds=60)


def validate(value):
    return telemetry.validate(value,intent_sha256='a'*64,config_digest='b'*64,profile_sha256='c'*64,device=0,maximum_seconds=60)


def test_measured_pipeline_and_reservation_boundaries_use_actual_owned_file_lock(tmp_path):
    value=document(tmp_path);actual=validate(value)
    assert actual['pipeline_wall_seconds']==12 and actual['allocated_gpu_seconds']==8
    assert actual['gpu_measurement_scope']=='controller_admission_reserved_device_seconds'
    assert actual['kernel_busy_seconds']is None
    assert value['reservation']['lease_begin']['controller_lock']['host_pid']==os.getpid()
    assert value['pipeline']['excludes_final_telemetry_signing_and_persistence']is True
    assert value['reservation']['hardware_exclusive_mode_claimed']is False


@pytest.mark.parametrize('value',[False,True,0,-1,1.1,float('nan'),float('inf'),2**63])
def test_invalid_monotonic_clock_never_starts_a_measurement(value):
    with pytest.raises(ValueError,match='MONOTONIC_CLOCK'):telemetry.Meter(clock=lambda:value)


def test_nonmonotonic_or_empty_interval_cannot_qualify(tmp_path):
    with lease(tmp_path)as(root,_marker,_fd):
        ticks=iter([10,9]);meter=telemetry.Meter(clock=lambda:next(ticks))
        with pytest.raises(ValueError,match='CLOCK_REVERSED'):meter.reserve(root,0)
    with lease(tmp_path/'other')as(root,_marker,_fd):
        meter=telemetry.Meter(clock=lambda:10)
        meter.reserve(root,0)
        with pytest.raises(ValueError,match='EMPTY_RESERVATION'):meter.release(root,0,drained=True,restored=True)


def test_missing_or_changed_lease_and_unconfirmed_drain_cannot_qualify(tmp_path):
    with lease(tmp_path)as(root,marker,_fd):
        meter=telemetry.Meter();meter.reserve(root,0)
        with pytest.raises(ValueError,match='DRAIN_OR_RESTORE'):meter.release(root,0,drained=False,restored=True)
        marker.write_text(json.dumps({'owner':'2'*32,'device':0,'profile':'explicit-synthetic-cpu-lease'}))
        with pytest.raises(ValueError,match='OWNER_CHANGED'):meter.release(root,0,drained=True,restored=True)
        with pytest.raises(ValueError,match='INCOMPLETE'):meter.finish(intent_sha256='a'*64,config_digest='b'*64,profile_sha256='c'*64,maximum_seconds=60)


def test_marker_presence_without_actual_controller_exclusion_is_not_custody(tmp_path):
    with lease(tmp_path)as(root,_marker,descriptor):
        fcntl.flock(descriptor,fcntl.LOCK_UN)
        with pytest.raises(ValueError,match='NOT_EXCLUSIVE'):telemetry.capture_lease(root,0)


def test_another_pid_owns_lock_does_not_establish_our_reservation(tmp_path):
    with lease(tmp_path)as(root,_marker,descriptor):
        fcntl.flock(descriptor,fcntl.LOCK_UN)
        program="import fcntl,sys; f=open(sys.argv[1],'r+'); fcntl.flock(f,fcntl.LOCK_EX); print('locked',flush=True); sys.stdin.read(1)"
        child=subprocess.Popen([sys.executable,'-B','-c',program,str(root/'controller.lock')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        try:
            assert child.stdout.readline().strip()=='locked'
            with pytest.raises(ValueError,match='OWNER_UNCONFIRMED'):telemetry.capture_lease(root,0)
        finally:child.communicate('x',timeout=5)


@pytest.mark.parametrize('damage',['duration','reversed','outside_pipeline','kernel_claim','wrong_scope','wrong_device','marker_changed','profile','wrong_clock','cap'])
def test_signed_measurement_arithmetic_scope_and_lease_identity_are_recomputed(tmp_path,damage):
    value=document(tmp_path)
    if damage=='duration':value['pipeline']['duration_ns']+=1
    elif damage=='reversed':value['reservation']['end_ns']=value['reservation']['start_ns']-1
    elif damage=='outside_pipeline':value['reservation']['start_ns']=1
    elif damage=='kernel_claim':value['reservation']['kernel_busy_time_measured']=True
    elif damage=='wrong_scope':value['reservation']['scope']='kernel_seconds'
    elif damage=='wrong_device':value['reservation']['lease_begin']['physical_device']=4
    elif damage=='marker_changed':value['reservation']['lease_end']=deepcopy(value['reservation']['lease_end']);value['reservation']['lease_end']['admission_marker']['sha256']='0'*64
    elif damage=='profile':value['profile_sha256']='0'*64
    elif damage=='wrong_clock':value['clock']='time.time'
    elif damage=='cap':value['pipeline']['maximum_seconds']=600
    with pytest.raises(ValueError):validate(value)


def test_byte_exact_archived_host_is_the_only_allowed_legacy_implementation(tmp_path):
    path=Path(host.__file__).with_name('campaign_native_v1.py')
    assert hashlib.sha256(path.read_bytes()).hexdigest()==host.LEGACY_HOST_SHA256
    profile=tmp_path/'profile.json';profile.write_text(json.dumps({'host_source_sha256':host.LEGACY_HOST_SHA256}));profile.chmod(0o600)
    selected=host.verification_host(profile)
    assert Path(selected.__file__)==path
    profile.write_text(json.dumps({'host_source_sha256':'0'*64,'module':'untrusted.py'}))
    with pytest.raises(ValueError,match='UNSUPPORTED'):host.verification_host(profile)


def test_actual_historical_ac55_keeps_executor_only_and_never_inherits_new_telemetry():
    from services.api.model_lab_engineering_calibration import verify_engineering_result
    root=Path('/raid/arup/tulshe/.data/ltx-qualification-20261219/campaign-native-gpu0-rank8-v1')
    if not(root/'execution-result.json').exists():pytest.skip('Private original ac55 engineering proof is not on this machine')
    before=hashlib.sha256((root/'operations/campaign_rank8_gpu0_v1/receipt.json').read_bytes()).hexdigest()
    assert before=='ac55efb93de04e8f15059cbbc03e0eb1a1c13664e0133da57030b81006c5729e'
    actual=verify_engineering_result(json.loads((root/'execution-result.json').read_bytes()),profile_path=root/'profile.json')
    assert actual['measured_resources']['executor_wall_seconds']==pytest.approx(22.529646611772478)
    assert actual['measured_resources']['pipeline_wall_seconds']is actual['measured_resources']['allocated_gpu_seconds']is None
    assert actual['gpu_measurement_scope']=='unmeasured_no_allocated_gpu_lease_telemetry'
    assert hashlib.sha256((root/'operations/campaign_rank8_gpu0_v1/receipt.json').read_bytes()).hexdigest()==before


def registry_fixture(tmp_path,monkeypatch):
    def private(name,value):
        path=tmp_path/name;path.write_text(json.dumps(value));path.chmod(0o600);return path
    current=private('current.json',{'host_source_sha256':hashlib.sha256(Path(host.__file__).read_bytes()).hexdigest(),
        'operation_root':str(tmp_path/'new-operations')})
    old=private('historical.json',{'host_source_sha256':host.LEGACY_HOST_SHA256,'operation_root':str(tmp_path/'old-operations')})
    registry=private('registry.json',{'schema_version':'ltx-campaign-verification-profiles-v1',
        'profiles':[{'path':str(old),'sha256':hashlib.sha256(old.read_bytes()).hexdigest()}]})
    monkeypatch.setenv(host.CONFIG_ENV,str(current));monkeypatch.setenv(host.VERIFY_PROFILES_ENV,str(registry))
    result={'native_action_id':'original_action','receipt_path':str(tmp_path/'old-operations/original_action/receipt.json')}
    return current,old,registry,result


def test_pinned_historical_profile_lookup_never_mutates_active_execution_environment(tmp_path,monkeypatch):
    current,old,_registry,result=registry_fixture(tmp_path,monkeypatch)
    assert host.verification_profile(result)==old
    assert os.environ[host.CONFIG_ENV]==str(current)


@pytest.mark.parametrize('damage',['changed_profile','ambiguous_namespace','unsupported_host','arbitrary_module'])
def test_historical_registry_refuses_drift_ambiguity_and_non_allowlisted_code(tmp_path,monkeypatch,damage):
    current,old,registry,result=registry_fixture(tmp_path,monkeypatch)
    if damage=='ambiguous_namespace':
        value=json.loads(current.read_text());value['operation_root']=json.loads(old.read_text())['operation_root'];current.write_text(json.dumps(value))
    elif damage=='changed_profile':old.write_text(old.read_text()+'\n')
    else:
        value=json.loads(old.read_text());value['host_source_sha256']='0'*64
        if damage=='arbitrary_module':value['module']='operator_supplied_arbitrary_python'
        old.write_text(json.dumps(value));value=json.loads(registry.read_text())
        value['profiles'][0]['sha256']=hashlib.sha256(old.read_bytes()).hexdigest();registry.write_text(json.dumps(value))
    with pytest.raises(ValueError):host.verification_profile(result)
