"""CPU-only rejection and immutable-route placement checks; no device imports."""
import subprocess
import sys

import pytest

from . import gpu_policy as policy


@pytest.fixture(autouse=True)
def default_profile(monkeypatch):
    monkeypatch.delenv('TULSHE_GPU_PROFILE',raising=False)


def test_default_profile_allows_exactly_two_a100_indices():
    assert policy.profile_name()=='two-a100'
    assert policy.allowed_devices()==(0,4)
    assert [policy.require_device(index) for index in (0,4)]==[0,4]


@pytest.mark.parametrize('device',[1,2,3,-1,5,True,False,0.0,'0',None])
def test_nonallowlisted_and_ambiguous_device_values_are_rejected(device):
    with pytest.raises(policy.GPUProfileError):policy.require_device(device)


@pytest.mark.parametrize('route,device',[
    ('native-vllm-text',0),('native-dedicated-text',0),('wikipedia-qwen38-research',0),
    ('native-diffusers-image',0),('native-qwen3-tts',4),('native-acestep-music',4),
    ('native-acestep-music-120',4),('native-kandinsky6-video',4),
    ('native-kandinsky-video-720',4),('native-moss-effects',4),
])
def test_known_gpu_routes_share_only_the_two_selected_devices(route,device):
    assert policy.physical_device({'route':route,'environment_profile':'gpu-staging'})==device


@pytest.mark.parametrize('target',['wan22-performer','kandinsky6-master-audio','kandinsky6-image','ltx25-audio'])
def test_conditioned_jobs_do_not_select_a_third_gpu_via_their_old_pool(target):
    q={'route':'native-conditioned-video','resource_pool_id':'gpu-image',
       'conditioning':{'target':target},'environment_profile':'gpu-staging'}
    assert policy.physical_device(q)==4
    assert q['resource_pool_id']=='gpu-image'


@pytest.mark.parametrize('route',['fixture-vllm','fixture-sglang','native-codec-fixture',
                                  'trained-smollm-cpu','trained-private-smollm-cpu',
                                  'approved-web-readonly','wikipedia-readonly','editor-export'])
def test_cpu_and_extracting_routes_consume_no_physical_gpu(route):
    assert policy.physical_device({'route':route,'environment_profile':'cpu-dev'}) is None


@pytest.mark.parametrize('payload',[
    {'route':'unknown','environment_profile':'gpu-staging'},
    {'route':'unknown','environment_profile':'research-staging'},
    {'route':'native-unqualified-engine','environment_profile':'cpu-dev'},
    {'route':'fixture-vllm','environment_profile':'gpu-dedicated-cache'},None,[],
])
def test_unmapped_gpu_envelopes_never_fall_back_to_cpu(payload):
    with pytest.raises(policy.GPUProfileError):policy.physical_device(payload)


def test_explicit_legacy_mode_is_separate_and_never_the_default(monkeypatch):
    assert policy.physical_device({'route':'native-diffusers-image'})==0
    monkeypatch.setenv('TULSHE_GPU_PROFILE','legacy-four-a100')
    assert policy.allowed_devices()==(0,1,2,4)
    assert policy.physical_device({'route':'native-diffusers-image'})==1
    assert policy.physical_device({'route':'wikipedia-qwen38-research'})==2
    assert policy.physical_device({'route':'native-conditioned-video','resource_pool_id':'gpu-image'})==1


@pytest.mark.parametrize('profile',['','two-a100 ','all','legacy',True,2])
def test_unknown_policy_never_enables_an_unrestricted_device_set(profile):
    with pytest.raises(policy.GPUProfileError):policy.allowed_devices(profile)


def test_policy_import_performs_no_runtime_discovery_or_cuda_import():
    code='''import sys
from services.workers import gpu_policy as p
assert p.allowed_devices()==(0,4)
assert 'torch' not in sys.modules and 'pynvml' not in sys.modules
assert not any(name.startswith('docker')for name in sys.modules)
'''
    subprocess.run([sys.executable,'-c',code],check=True,timeout=10)
