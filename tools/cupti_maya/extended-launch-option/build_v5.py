"""Compile-only observer with the separately calibrated extended creator policy.

Target outputs are never loaded or executed by this builder. The authenticated
tool-metadata option remains immutable; a new private source mirror substitutes
the reviewed collector, creator and source policies and records every input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import types

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent / 'toolmetadata-option/build.py'
PARENT_SHA = 'a544cfd487e5a1df097453e6862fb19216e33a6278a0324677ef30e060dedc74'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def load_parent(path=PARENT, expected=PARENT_SHA):
    raw = path.read_bytes()
    if digest(raw) != expected:
        raise ValueError('EXACT_TOOL_METADATA_PARENT_REQUIRED')
    module = types.ModuleType('extended_launch_pinned_parent')
    module.__file__ = str(path)
    exec(compile(raw, str(path), 'exec'), module.__dict__)
    if path.read_bytes() != raw:
        raise ValueError('BUILD_PARENT_CHANGED_DURING_IMPORT')
    return module


T = load_parent()
B = T.D.B
BASE_ROOT = B.ROOT
BASE_NAMES = tuple(B.NAMES)
OPTION_NAMES = ('build_v5.py', 'collector_v5.c', 'creator_provenance_v5.c',
                'source_authority_v5.c', 'source_authority_v5.h', 'native_control_v5.c')


def source_payloads():
    if digest(B.H.read_owned(PARENT)) != PARENT_SHA:
        raise ValueError('LOADED_BUILD_PARENT_CHANGED')
    payloads = {name: B.H.read_owned(BASE_ROOT / name) for name in BASE_NAMES}
    option = {name: B.H.read_owned(HERE / name) for name in OPTION_NAMES}
    payloads['collector.c'] = option['collector_v5.c']
    payloads['creator_provenance.c'] = option['creator_provenance_v5.c']
    payloads['source_authority.c'] = option['source_authority_v5.c']
    payloads['source_authority.h'] = option['source_authority_v5.h']
    payloads.update({'extended-launch-option/' + name: raw for name, raw in option.items()})
    return payloads


def private_parent(out):
    parent = out.parent.lstat()
    if (out.parent.resolve() != out.parent or not stat.S_ISDIR(parent.st_mode)
            or parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError('OWNED_PRIVATE_CANONICAL_BUILD_PARENT_REQUIRED')
    if out.exists() or out.is_symlink():
        raise ValueError('FRESH_BUILD_OUTPUT_REQUIRED')


def snapshot(directory, payloads):
    directory.mkdir(mode=0o700, exist_ok=False)
    for name, raw in payloads.items():
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('CLOSED_SOURCE_SNAPSHOT_PATH')
        target = directory / relative
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        B.H.write_new(target, raw)


def build_observer(directory, names):
    previous = B.ROOT, B.NAMES
    try:
        B.ROOT, B.NAMES = directory, tuple(names)
        B.main()
    finally:
        B.ROOT, B.NAMES = previous


def compile_control(args, mirror, observer):
    sdk = args.sdk.resolve()
    sdk_sha, _ = B.H.authenticate(sdk)
    if sdk_sha != observer['sdk_verified_sha256']:
        raise ValueError('CALIBRATION_SDK_CHANGED')
    driver, driver_pin = B.REQUEST.system_input(args.driver_library)
    if driver_pin != observer['driver_link_input']:
        raise ValueError('CALIBRATION_DRIVER_CHANGED')
    nvidia = sdk / 'site-packages/nvidia'
    compiler = Path('/usr/bin/gcc').resolve(strict=True)
    if digest(compiler.read_bytes()) != observer['compiler_sha256']:
        raise ValueError('CALIBRATION_COMPILER_CHANGED')
    source = mirror / 'extended-launch-option/native_control_v5.c'
    out = args.output.absolute()
    output = out / 'extended_launch_control'
    if output.exists() or output.is_symlink():
        raise ValueError('FRESH_CALIBRATION_OUTPUT_REQUIRED')
    command = [str(compiler), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
        '-fno-common', '-pthread',
        '-I' + str(nvidia / 'cuda_cupti/include'),
        '-I' + str(nvidia / 'cuda_runtime/include'),
        '-I' + str(sdk / 'site-packages/triton/backends/nvidia/include'),
        str(source), str(nvidia / 'cuda_cupti/lib/libcupti.so.12'),
        str(nvidia / 'cuda_runtime/lib/libcudart.so.12'), str(driver), '-ldl',
        '-Wl,-z,relro,-z,now',
        '-Wl,-rpath,/opt/conda/lib/python3.11/site-packages/nvidia/cuda_cupti/lib',
        '-Wl,-rpath,/opt/conda/lib/python3.11/site-packages/nvidia/cuda_runtime/lib',
        '-o', str(output)]
    identity = {'schema_version': 'tulshe-extended-launch-control-cpu-build-v1',
        'observer_build_id': observer['build_id'], 'source_sha256': digest(source.read_bytes()),
        'sdk_verified_sha256': sdk_sha, 'driver_link_input': driver_pin,
        'compiler_sha256': observer['compiler_sha256'], 'command': command,
        'compiled_outputs_executed': False, 'gpu_calls': 0,
        'native_calibration_qualified': False}
    identity['build_id'] = digest(B.H.packed(identity))
    B.H.write_new(out / 'calibration-intent.json', B.H.packed(identity) + b'\n')
    completed = subprocess.run(command, capture_output=True, timeout=60,
        env={'PATH': '/usr/bin:/bin', 'LANG': 'C'})
    B.H.write_new(out / 'calibration-compiler.log', completed.stdout + completed.stderr)
    if completed.returncode:
        raise ValueError('CALIBRATION_COMPILE_FAILED_NO_OUTPUT_EXECUTED')
    output.chmod(0o700)
    dynamic = subprocess.run(['/usr/bin/readelf', '-d', str(output)],
        capture_output=True, check=True, timeout=10).stdout
    versions = subprocess.run(['/usr/bin/readelf', '--version-info', str(output)],
        capture_output=True, check=True, timeout=10).stdout
    if (b'libcudart.so.12' not in dynamic or b'libcupti.so.12' not in dynamic
            or b'libcuda.so.13' in dynamic or b'libstdc++' in dynamic):
        raise ValueError('CALIBRATION_PINNED_C_RUNTIME_DEPENDENCIES_REQUIRED')
    if any(tuple(map(int, value)) > (2, 34)
           for value in re.findall(rb'GLIBC_(\d+)\.(\d+)', versions)):
        raise ValueError('CALIBRATION_GLIBC_ABOVE_VERIFIED_RUNTIME_BOUND')
    B.H.write_new(out / 'extended_launch_control.dynamic.txt', dynamic)
    B.H.write_new(out / 'extended_launch_control.versions.txt', versions)
    if (B.H.authenticate(sdk)[0] != sdk_sha
            or B.REQUEST.system_input(driver)[1] != driver_pin
            or digest(compiler.read_bytes()) != observer['compiler_sha256']):
        raise ValueError('CALIBRATION_COMPILER_OR_SDK_INPUT_CHANGED')
    identity['output'] = {'sha256': digest(B.H.read_owned(output)),
        'size_bytes': output.stat().st_size, 'mode_octal': '0700',
        'dynamic_sha256': digest(dynamic), 'version_info_sha256': digest(versions)}
    B.H.write_new(out / 'calibration-build.json', B.H.packed(identity) + b'\n')
    return identity


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('sdk', 'python-sdk', 'output', 'driver-library', 'crypto-library',
                'manifest-root', 'project-root'):
        parser.add_argument('--' + key, type=Path, required=True)
    parser.add_argument('--gpu0-uuid', required=True)
    args = parser.parse_args()
    out = args.output.absolute()
    private_parent(out)
    payloads = source_payloads()
    mirror = out.with_name(out.name + '-source')
    snapshot(mirror, payloads)
    build_observer(mirror, payloads)
    observer = json.loads(B.H.read_owned(out / 'build.json'))
    if observer['source_files'] != {name: digest(raw) for name, raw in payloads.items()}:
        raise ValueError('EXACT_EXTENDED_SOURCE_BUILD_MAP_REQUIRED')
    control = compile_control(args, mirror, observer)
    if source_payloads() != payloads:
        raise ValueError('EXTENDED_SOURCE_CHANGED_DURING_BUILD')
    result = {'schema_version': 'tulshe-extended-launch-captured-memset-compile-only-v5',
        'observer_build_id': observer['build_id'], 'calibration_build_id': control['build_id'],
        'source_files': observer['source_files'], 'compiled_outputs_executed': False,
        'gpu_calls': 0, 'native_calibration_qualified': False,
        'native_model_qualification_inherited': False}
    B.H.write_new(out / 'extended-build.json', B.H.packed(result) + b'\n')
    print(json.dumps({'compiled': True, 'outputs_executed': False, 'gpu_calls': 0,
                      'observer_build_id': observer['build_id'],
                      'calibration_build_id': control['build_id']}))


if __name__ == '__main__':
    main()
