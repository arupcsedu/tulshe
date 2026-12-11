"""Compile only the separate captured memset/kernel control; never execute it."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import types

HERE = Path(__file__).resolve().parent
PARENT_SHA = 'effce40c379313a72c6810914f742e2920e2a007a85f32aec7e9a7a21cb0af6b'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('sdk', 'driver-library', 'observer-build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--observer-build-sha256', required=True)
    args = parser.parse_args()
    parent_path = HERE / 'build_v3.py'
    parent_raw = parent_path.read_bytes()
    if sha(parent_raw) != PARENT_SHA:
        raise ValueError('PINNED_COMPILE_ONLY_PARENT_REQUIRED')
    parent = types.ModuleType('captured_runtime_control_compile_helpers')
    parent.__file__ = str(parent_path)
    exec(compile(parent_raw, str(parent_path), 'exec'), parent.__dict__)
    if parent_path.read_bytes() != parent_raw:
        raise ValueError('COMPILE_PARENT_CHANGED')
    observer_raw = parent.B.H.read_owned(args.observer_build)
    if sha(observer_raw) != args.observer_build_sha256:
        raise ValueError('EXACT_APPROVED_OBSERVER_BUILD_INPUTS_REQUIRED')
    observer = json.loads(observer_raw)
    if not (observer['schema_version'] == 'tulshe-portable-maya-source-gpu0-cpu-build-v1'
            and observer['compiled_outputs_executed'] is False
            and observer['gpu_calls'] == 0
            and observer['native_qualification_authority_inherited'] is False):
        raise ValueError('COMPILE_ONLY_INPUT_BUILD_REQUIRED')
    out = args.output.absolute()
    parent.private_parent(out)
    source_path = HERE / 'native_control_v5.c'
    source = parent.B.H.read_owned(source_path)
    own_raw = parent.B.H.read_owned(Path(__file__).resolve())
    mirror = out.with_name(out.name + '-source')
    parent.snapshot(mirror, {
        'extended-launch-option/native_control.c': source,
        'extended-launch-option/native_control_v5.c': source,
        'extended-launch-option/build_control_v5.py': own_raw,
    })
    out.mkdir(mode=0o700)
    result = parent.compile_control(args, mirror, observer)
    if (parent.B.H.read_owned(source_path) != source
            or parent.B.H.read_owned(Path(__file__).resolve()) != own_raw
            or parent_path.read_bytes() != parent_raw
            or parent.B.H.read_owned(args.observer_build) != observer_raw):
        raise ValueError('CONTROL_BUILD_SOURCE_OR_REFERENCE_CHANGED')
    provenance = {
        'schema_version': 'tulshe-captured-runtime-control-compile-provenance-v5',
        'builder_sha256': sha(own_raw), 'parent_builder_sha256': PARENT_SHA,
        'control_source_sha256': sha(source),
        'reference_observer_build_sha256': sha(observer_raw),
        'calibration_build_sha256': sha(parent.B.H.read_owned(out / 'calibration-build.json')),
        'outputs_executed': False, 'gpu_calls': 0,
        'model_observer_compiled_or_executed': False,
        'native_qualification_inherited': False,
    }
    parent.B.H.write_new(out / 'control-provenance-v5.json', parent.B.H.packed(provenance) + b'\n')
    print(json.dumps({'compiled': True, 'outputs_executed': False,
                      'build_id': result['build_id'], 'binary_sha256': result['output']['sha256']}))


if __name__ == '__main__':
    main()
