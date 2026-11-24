"""Exclusive drained-GPU wrapper; signed cache-control code remains unchanged."""
import os,re,subprocess
from pathlib import Path
from .gpu_device import serial,fenced
from .gpu_policy import DEFAULT_PROFILE,profile_name,require_device

def assert_empty_device(identity):
    result=subprocess.run(['nvidia-smi','-i',str(identity),'--query-compute-apps=pid','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=5)
    if result.returncode or result.stdout.strip():raise RuntimeError('CACHE_GPU_REQUIRES_EXCLUSIVE_DRAINED_DEVICE')

def main():
    path=os.getenv('TULSHE_CACHE_GPU_LOCK');identity=os.getenv('TULSHE_CACHE_GPU_UUID','')
    # Physical0 is the current text device; old GPU1 is explicit proof scope only.
    device=0 if profile_name()==DEFAULT_PROFILE else 1
    require_device(device)
    if path!=f'/shared/gpu{device}.lock' or not re.fullmatch(r'GPU-[a-fA-F0-9-]{36}',identity):raise RuntimeError('CACHE_PHYSICAL_DEVICE_POLICY_REQUIRED')
    if fenced(path):raise RuntimeError('GPU_DEVICE_FENCED')
    with serial(path):
        assert_empty_device(identity)
        from .isolated_entrypoint import thread_bounds
        thread_bounds()
        from .text_cache_runtime import main as serve
        serve()
if __name__=='__main__':main()
