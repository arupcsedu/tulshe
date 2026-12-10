#!/usr/bin/env python3
"""CPU-only reproducible profile build. Never loads CUDA/CUPTI or runs its outputs."""
from __future__ import annotations
import argparse
import base64
import csv
import hashlib
import json
import os
import re
from pathlib import Path
import stat
import subprocess

PACKAGES = {
    'nvidia_cuda_cupti_cu12-12.8.90.dist-info': (
        'e57e4d0f88f0d99b2e7c821aad5765e263b30f25b2529751f70acf305e72ad15',
        '09e77d128dda359554c8763781f7bc28ceb8b171c988518a10735141b1006f2e', 51),
    'nvidia_cuda_runtime_cu12-12.8.90.dist-info': (
        '6507d050124cdd85c17fa25ee2777880b1b356b731e5ccd11d1870b43252e94d',
        '39ce4c2e0abd753a3ad9a4b74532107341f968fb0bb7d52637a2223e29250e64', 105),
}
IMAGE = 'sha256:b310712323d662b4e64ff4e9954635787067ee8c508f656553279c389196a4e6'
SOURCE_NAMES = ('collector.h', 'collector.c', 'calibrate.c', 'build.py')

def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()

def packed(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()

def read_owned(path: Path, maximum=64 * 1024**2) -> bytes:
    info = path.lstat()
    if (path.resolve() != path or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_size > maximum or info.st_mode & 0o022):
        raise ValueError('UNTRUSTED_PRIVATE_BUILD_INPUT')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        with os.fdopen(fd, 'rb', closefd=False) as handle:
            value = handle.read(maximum + 1)
        after = os.fstat(fd)
        linked = path.lstat()
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
        if len(value) != info.st_size or any(getattr(info, key) != getattr(after, key)
                or getattr(after, key) != getattr(linked, key) for key in fields):
            raise ValueError('PRIVATE_INPUT_CHANGED')
        return value
    finally:
        os.close(fd)

def authenticate(sdk: Path):
    verified_bytes = read_owned(sdk / 'verified.json')
    verified = json.loads(verified_bytes)
    if verified['image'] != IMAGE or verified['gpu_calls'] != 0 or verified['container_preserved'] is not True:
        raise ValueError('EXACT_STOPPED_SDK_EXTRACTION_REQUIRED')
    site = sdk / 'site-packages'
    authenticated = {}
    for package, (raw_sha, text_sha, expected_count) in PACKAGES.items():
        record = read_owned(site / package / 'RECORD')
        text = record.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        if digest(record) != raw_sha or digest(text.encode()) != text_sha:
            raise ValueError('EXACT_INSTALLED_RECORD_REQUIRED')
        count = 0
        for filename, encoded, size in csv.reader(text.splitlines()):
            if not encoded:
                continue
            relative = Path(filename)
            if relative.is_absolute() or '..' in relative.parts or not encoded.startswith('sha256='):
                raise ValueError('CLOSED_RECORD_PATH_OR_HASH')
            content = read_owned(site / relative)
            wanted = base64.urlsafe_b64decode(encoded[7:] + '=' * (-len(encoded[7:]) % 4)).hex()
            if len(content) != int(size) or digest(content) != wanted:
                raise ValueError('AUTHENTICATED_SDK_FILE_CHANGED')
            authenticated[filename] = {'sha256': wanted, 'size_bytes': len(content)}
            count += 1
        if count != expected_count:
            raise ValueError('EXACT_SDK_RECORD_CLOSURE')
    supplement = json.loads(read_owned(sdk / 'verified-crt-supplement.json'))
    if supplement['image'] != IMAGE or supplement['gpu_calls'] != 0 or supplement['container_unchanged'] is not True:
        raise ValueError('EXACT_STOPPED_CRT_SUPPLEMENT_REQUIRED')
    record = read_owned(site / 'triton-3.4.0.dist-info/RECORD')
    text = record.decode().replace('\r\n', '\n').replace('\r', '\n')
    if (digest(record) != '65daf0b7f1372395025753a6436534675c0206ef14f258ca90a89c843648b387'
            or digest(text.encode()) != '10c0cfdd31a77525d3eaac37fe96f71bfde39821940178446b2e6ab45da4e167'):
        raise ValueError('EXACT_TRITON_RECORD_REQUIRED')
    names = []
    for filename, encoded, size in csv.reader(text.splitlines()):
        if not filename.startswith('triton/backends/nvidia/include/'):
            continue
        if not encoded.startswith('sha256=') or '..' in Path(filename).parts:
            raise ValueError('CLOSED_CRT_RECORD_REQUIRED')
        content = read_owned(site / filename)
        wanted = base64.urlsafe_b64decode(encoded[7:] + '=' * (-len(encoded[7:]) % 4)).hex()
        if digest(content) != wanted or len(content) != int(size):
            raise ValueError('AUTHENTICATED_CRT_FILE_CHANGED')
        authenticated[filename] = {'sha256': wanted, 'size_bytes': len(content)}
        names.append(filename)
    if len(names) != 160 or sorted(names) != sorted(supplement['verified_header_files']):
        raise ValueError('EXACT_CRT_SUBTREE_REQUIRED')
    for filename, symbol in [('nvidia/cuda_runtime/include/cuda.h', 'CUDA_VERSION'),
                             ('triton/backends/nvidia/include/cuda.h', 'CUDA_VERSION'),
                             ('triton/backends/nvidia/include/cuda_runtime_api.h', 'CUDART_VERSION')]:
        if not re.search(r'^#define\s+' + symbol + r'\s+12080\s*$', read_owned(site / filename).decode(), re.M):
            raise ValueError('MATCHING_CUDA12_8_HEADERS_REQUIRED')
    return digest(verified_bytes), authenticated

def write_new(path: Path, value: bytes):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, 'wb', closefd=False) as handle:
            handle.write(value)
            handle.flush()
            os.fsync(descriptor)
    finally:
        os.close(descriptor)

def build(sdk: Path, output: Path, compiler: Path):
    parent = output.parent.lstat()
    if (not output.is_absolute() or output.parent.resolve() != output.parent
            or not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
            or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError('OWNED_PRIVATE_CANONICAL_BUILD_PARENT_REQUIRED')
    sdk_sha, sdk_files = authenticate(sdk)
    source_root = Path(__file__).resolve().parent
    source_files = {name: digest(read_owned(source_root / name)) for name in SOURCE_NAMES}
    compiler = compiler.resolve(strict=True)
    compiler_bytes = compiler.read_bytes()
    compiler_version = subprocess.run([str(compiler), '--version'], check=True, capture_output=True,
                                      text=True, timeout=10, env={'PATH': '/usr/bin:/bin', 'LANG': 'C'}).stdout.splitlines()[0]
    source_sha = digest(packed(source_files))
    crt_sha = digest(read_owned(sdk / 'verified-crt-supplement.json'))
    identity = {'sources': source_files, 'source_sha256': source_sha, 'sdk_verified_sha256': sdk_sha,
                'crt_supplement_sha256': crt_sha,
                'sdk_files': sdk_files, 'compiler_sha256': digest(compiler_bytes),
                'compiler_version': compiler_version, 'runtime_image_digest': IMAGE,
                'gpu_calls': 0, 'compiled_outputs_executed': False}
    build_id = digest(packed(identity))
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    pins = ('#define CAPTURE_BUILD_ID "' + build_id + '"\n#define CAPTURE_SOURCE_SHA256 "' + source_sha
            + '"\n#define CAPTURE_SDK_SHA256 "' + sdk_sha + '"\n#define CAPTURE_CRT_SHA256 "' + crt_sha + '"\n').encode()
    write_new(output / 'build_pins.h', pins)
    include = sdk / 'site-packages/nvidia'
    library = include / 'cuda_cupti/lib/libcupti.so.12'
    common = [str(compiler), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-fno-common', '-pthread',
              '-I' + str(output), '-I' + str(include / 'cuda_cupti/include'),
              '-I' + str(include / 'cuda_runtime/include'),
              '-I' + str(sdk / 'site-packages/triton/backends/nvidia/include'), '-I' + str(source_root)]
    linking = [str(library), '-Wl,-z,relro,-z,now',
               '-Wl,-rpath,/opt/conda/lib/python3.11/site-packages/nvidia/cuda_cupti/lib']
    commands = [
        common + ['-fPIC', '-shared', str(source_root / 'collector.c'), *linking,
                  '-o', str(output / 'libtulshe_cupti_control.so')],
        common + [str(source_root / 'collector.c'), str(source_root / 'calibrate.c'), *linking, str(include / 'cuda_runtime/lib/libcudart.so.12'), '-Wl,-rpath,/opt/conda/lib/python3.11/site-packages/nvidia/cuda_runtime/lib',
                  '-ldl', '-o', str(output / 'calibrate')],
    ]
    identity['build_id'] = build_id
    identity['compiler_commands'] = commands
    write_new(output / 'build-intent.json', packed(identity) + b'\n')
    for index, command in enumerate(commands):
        result = subprocess.run(command, capture_output=True, timeout=60, env={'PATH': '/usr/bin:/bin', 'LANG': 'C'})
        write_new(output / f'compiler-{index}.log', result.stdout + result.stderr)
        if result.returncode:
            raise ValueError('COMPILATION_FAILED_SEE_PRIVATE_LOG')
    # A source/SDK change during compilation invalidates the outputs.
    if source_files != {name: digest(read_owned(source_root / name)) for name in SOURCE_NAMES}:
        raise ValueError('SOURCE_CHANGED_DURING_BUILD')
    sdk_after, sdk_files_after = authenticate(sdk)
    if sdk_after != sdk_sha or sdk_files_after != sdk_files or digest(read_owned(sdk / 'verified-crt-supplement.json')) != crt_sha:
        raise ValueError('SDK_CHANGED_DURING_BUILD')
    identity['outputs'] = {}
    for name in ('build_pins.h', 'libtulshe_cupti_control.so', 'calibrate'):
        path = output / name
        path.chmod(0o700 if name == 'calibrate' else 0o600)
        content = read_owned(path)
        identity['outputs'][name] = {'sha256': digest(content), 'size_bytes': len(content)}
    write_new(output / 'build.json', packed(identity) + b'\n')
    return {'build_id': build_id, 'source_sha256': source_sha, 'gpu_calls': 0,
            'compiled_outputs_executed': False, 'output': str(output)}

def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cc', type=Path, default=Path('/usr/bin/gcc'))
    args = parser.parse_args()
    print(json.dumps(build(args.sdk.resolve(), args.output.absolute(), args.cc)))

if __name__ == '__main__':
    main()
