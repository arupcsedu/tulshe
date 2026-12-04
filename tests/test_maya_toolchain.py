"""Offline prerequisite contracts; no compiler execution, CUDA or model load."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from services.workers.media.native import maya, maya_engine
from services.workers.media.native.validation import MediaError


@pytest.fixture
def toolchain(tmp_path, monkeypatch):
    rows = ['binutils\t2.38-fixture\tamd64', 'gcc\t4:11.2-fixture\tamd64',
            'libc6-dev\t2.35-fixture\tamd64']
    manifest = tmp_path / 'system.json'
    manifest.write_text(json.dumps(rows) + '\n')
    monkeypatch.setattr(maya, 'SYSTEM_MANIFEST_SHA256', hashlib.sha256(manifest.read_bytes()).hexdigest())
    compiler = tmp_path / 'gcc-real'
    compiler.write_bytes(b'unit-test-nonexecuted-compiler-fixture')
    compiler.chmod(0o755)
    link = tmp_path / 'gcc'
    link.symlink_to(compiler)
    monkeypatch.setattr(maya.shutil, 'which', lambda _: str(link))
    monkeypatch.delenv('CC', raising=False)
    return manifest, compiler, link


def test_cpu_preflight_accepts_exact_manifest_and_resolved_regular_gcc_without_executing(toolchain):
    manifest, compiler, _ = toolchain
    result = maya.runtime_toolchain(manifest)
    assert result['compiler_path'] == str(compiler)
    assert result['compiler_sha256'] == hashlib.sha256(compiler.read_bytes()).hexdigest()
    assert result['system_manifest_sha256'] == maya.SYSTEM_MANIFEST_SHA256
    assert result['system_package_count'] == 3


def test_missing_gcc_fails_before_model_or_cuda(toolchain, monkeypatch):
    manifest, _, _ = toolchain
    monkeypatch.setattr(maya.shutil, 'which', lambda _: None)
    with pytest.raises(MediaError) as caught:
        maya.runtime_toolchain(manifest)
    assert caught.value.code == 'RUNTIME_TOOLCHAIN_UNAVAILABLE'


@pytest.mark.parametrize('mutation', ['changed', 'missing', 'symlink'])
def test_missing_or_changed_system_manifest_never_becomes_readiness(toolchain, tmp_path, mutation):
    manifest, _, _ = toolchain
    if mutation == 'changed':
        manifest.write_text(manifest.read_text() + ' ')
    elif mutation == 'missing':
        manifest.unlink()
    else:
        alias = tmp_path / 'alias'
        alias.symlink_to(manifest)
        manifest = alias
    with pytest.raises(MediaError) as caught:
        maya.runtime_toolchain(manifest)
    assert caught.value.code == 'RUNTIME_TOOLCHAIN_UNAVAILABLE'


@pytest.mark.parametrize('rows', [[], ['\t\t', '\t\t'], ['gcc\t\tamd64', 'libc6-dev\t2.35\tamd64'],
    ['gcc\t11\tamd64', 'gcc\t12\tamd64', 'libc6-dev\t2.35\tamd64'],
    ['gcc\t11\tamd64', 'other\t1\tamd64'], ['gcc\t11\tarm64', 'libc6-dev\t2.35\tarm64'],
    ['libc6-dev\t2.35\tamd64', 'gcc\t11\tamd64'], ['gcc\t11\nmalformed\tamd64', 'libc6-dev\t2.35\tamd64']])
def test_even_self_rehashed_malformed_or_missing_tooling_records_are_refused(toolchain, monkeypatch, rows):
    manifest, _, _ = toolchain
    manifest.write_text(json.dumps(rows))
    monkeypatch.setattr(maya, 'SYSTEM_MANIFEST_SHA256', hashlib.sha256(manifest.read_bytes()).hexdigest())
    with pytest.raises(MediaError) as caught:
        maya.runtime_toolchain(manifest)
    assert caught.value.code == 'RUNTIME_TOOLCHAIN_UNAVAILABLE'


@pytest.mark.parametrize('mutation', ['nonexecutable', 'writable', 'missing', 'directory', 'fifo', 'foreign_CC'])
def test_unsafe_or_unreviewed_compiler_cannot_satisfy_readiness(toolchain, monkeypatch, mutation):
    manifest, compiler, _ = toolchain
    if mutation == 'nonexecutable':
        compiler.chmod(0o644)
    elif mutation == 'writable':
        compiler.chmod(0o777)
    elif mutation == 'missing':
        compiler.unlink()
    elif mutation == 'foreign_CC':
        monkeypatch.setenv('CC', '/unreviewed/compiler')
    else:
        compiler.unlink()
        if mutation == 'directory':
            compiler.mkdir()
        else:
            os.mkfifo(compiler, 0o600)
    with pytest.raises(MediaError) as caught:
        maya.runtime_toolchain(manifest)
    assert caught.value.code == 'RUNTIME_TOOLCHAIN_UNAVAILABLE'


def test_parent_and_child_fail_toolchain_before_reading_model_assets_or_torch(monkeypatch, tmp_path):
    calls = []
    def missing():
        calls.append('toolchain')
        raise MediaError('RUNTIME_TOOLCHAIN_UNAVAILABLE', 'Synthetic missing prerequisite')
    monkeypatch.setattr(maya, 'runtime_toolchain', missing)
    monkeypatch.setattr(maya, 'read_private', lambda *_: pytest.fail('No asset reads before prerequisite validation'))
    with pytest.raises(MediaError):
        maya_engine.NativeMayaGenerator('sha256:' + 'a' * 64)
    with pytest.raises(MediaError):
        maya_engine._generate({}, tmp_path / 'unused.wav', 'unused', lambda: False)
    assert calls == ['toolchain', 'toolchain']
    assert not (tmp_path / 'unused.wav').exists()
