"""Genuine signed legacy reads and independent literal serving-code maps.

These checks never construct a registry against existing signing-key custody.
The public-key facades deliberately have no signing or state-writing capability.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace

from .support import (MAIN, PUBLIC_OLD, PUBLIC_NEW, PRIVATE_OLD, PRIVATE_NEW,
                      BASE_DIGEST, MODEL, digest, file_hash, packed)

LEGACY_INIT = '39dd81d3cabab173df33341bc5974f5cf29cbafdee6c4174a9a825b8acaf18f4'
LEGACY_PUBLIC = MAIN / '.data/pretrained-registry/releases/pretrained-release-80a6eca6435361e3'
LEGACY_PRIVATE = MAIN / '.data/private-registry/releases/private-release-ae962c17fa3a1bc0cdab596e'


def code_map(directory, names, *, bootstrap=False):
    directory = Path(directory)
    allowed = set(names) | ({'__init__.py'} if bootstrap else set())
    if {p.name for p in directory.iterdir()} != allowed:
        raise ValueError('The executable source-file set is not the declared closed format')
    for name in allowed:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('Source files must be regular, unlinked files')
    return {name: file_hash(directory / name) for name in names}


def signature(path, public):
    signed = json.loads(Path(path).read_text())
    if signed.get('algorithm') != 'Ed25519':
        raise ValueError('The original Ed25519 signature is required')
    public.verify(base64.b64decode(signed['signature'], validate=True), packed(signed['manifest']))
    return signed['manifest']


def reader(root, public, *, private=False):
    # __new__ avoids constructors which initialize keys/lineage/locks. The real
    # read implementation still verifies its original signature and artifacts.
    from ml.private_registry import PrivateRegistry
    from ml.pretrained_registry import Registry
    value = (PrivateRegistry if private else Registry).__new__(PrivateRegistry if private else Registry)
    value.root = Path(root)
    value.key = SimpleNamespace(public_key=lambda: public)
    return value


def protected_legacy_snapshot():
    """Frozen release custody only; signed60-second serving policy is mutable."""
    paths = []
    for folder in [LEGACY_PUBLIC, LEGACY_PRIVATE]:
        paths.extend([folder / 'manifest.json',
                      folder / ('adapter.encrypted' if folder == LEGACY_PRIVATE else 'adapter.safetensors')])
        paths.extend(p for p in (folder / 'code/ml').rglob('*') if p.is_file())
    paths.extend([MAIN / '.data/pretrained-registry/routing.json',
                  MAIN / '.data/private-registry/state.json'])
    return {str(p): file_hash(p) for p in sorted(set(paths)) if p.is_file()}


def live_legacy_policy_snapshot():
    """Read and verify live policy independently, without opening a signer."""
    from cryptography.hazmat.primitives import serialization
    from .support import utc
    path = LEGACY_PRIVATE / 'policy/policy.json'
    raw = path.read_bytes()
    signed = json.loads(raw)
    public = serialization.load_pem_public_key((LEGACY_PRIVATE / 'public-key.pem').read_bytes())
    if signed.get('algorithm') != 'Ed25519':
        raise ValueError('The live policy requires its genuine Ed25519 signature')
    public.verify(base64.b64decode(signed['signature'], validate=True), packed(signed['manifest']))
    import hashlib
    return {'path': str(path), 'observed_at': utc(), 'sha256': hashlib.sha256(raw).hexdigest(),
            'manifest': signed['manifest'], 'signature_valid': True,
            'mutable': True, 'included_in_immutable_guard': False,
            'writer_pid_attributed': False}


def legacy_reads(temporary_root):
    from cryptography.hazmat.primitives import serialization
    before = protected_legacy_snapshot()
    policy_before = live_legacy_policy_snapshot()
    result = []
    for private, folder, key in [
        (False, LEGACY_PUBLIC, MAIN / '.data/pretrained-registry/public-key.pem'),
        (True, LEGACY_PRIVATE, LEGACY_PRIVATE / 'public-key.pem'),
    ]:
        public = serialization.load_pem_public_key(key.read_bytes())
        manifest = signature(folder / 'manifest.json', public)
        names = PRIVATE_OLD if private else PUBLIC_OLD
        actual = code_map(folder / 'code/ml', names, bootstrap=not private)
        expected = manifest['private_runtime_code_digest' if private else 'runtime_code_digest']
        assert digest(actual) == expected
        if not private:
            assert file_hash(folder / 'code/ml/__init__.py') == LEGACY_INIT
        view = reader(folder.parent.parent, public, private=private)
        current = (view.read(folder.name, manifest['workspace_namespace'], allow_retired=True)
                   if private else view.read(folder.name, allow_retired=True))
        assert current == manifest
        assert manifest['model_id'] == MODEL and manifest['base_checkpoint_digest'] == BASE_DIGEST
        result.append({'release_id': folder.name, 'private': private,
                       'original_manifest_sha256': file_hash(folder / 'manifest.json'),
                       'source_file_count': len(names), 'source_map': actual,
                       'package_initializer_sha256': file_hash(folder / 'code/ml/__init__.py'),
                       'signature_verified': True, 'actual_product_read_passed': True,
                       'legacy_bounds_claimed': False, 'legacy_runtime_started': False})
    after = protected_legacy_snapshot()
    assert before == after
    # The old public digest intentionally omits init. Its separately reviewed
    # initializer must still reject changes before any future fresh launch.
    with tempfile.TemporaryDirectory(prefix='cpu-legacy-init-', dir=temporary_root) as temporary:
        root = Path(temporary)
        target = root / 'releases' / LEGACY_PUBLIC.name
        shutil.copytree(LEGACY_PUBLIC, target)
        path = target / 'code/ml/__init__.py'
        path.write_bytes(path.read_bytes() + b'\n# Unreviewed legacy initializer.\n')
        public = serialization.load_pem_public_key((MAIN / '.data/pretrained-registry/public-key.pem').read_bytes())
        try:
            reader(root, public).read(target.name, allow_retired=True)
        except (OSError, ValueError) as error:
            legacy_init_negative = {'passed': True, 'error_class': type(error).__name__,
                                    'model_initialized': False, 'original_changed': False}
        else:
            raise AssertionError('An unreviewed legacy package initializer was accepted')
    return {'passed': True, 'releases': result, 'before': before, 'after': after,
            'unchanged': before == after, 'old_signing_keys_read': False,
            'legacy_public_initializer_negative': legacy_init_negative,
            'live_policy_observations': {'before': policy_before,
                                         'after': live_legacy_policy_snapshot(),
                                         'immutable_guard_scope': 'Frozen code,manifest,adapter/encryptedartifact and existing routing/state; live signed policy recorded separately.'}}


def new_bundle(registry, manifest, *, private=False):
    folder = registry.path(manifest['release_id'])
    names = PRIVATE_NEW if private else PUBLIC_NEW
    public = registry.key.public_key()
    assert signature(folder / 'manifest.json', public) == manifest
    actual = code_map(folder / 'code/ml', names)
    expected = manifest['private_runtime_code_digest' if private else 'runtime_code_digest']
    assert digest(actual) == expected
    if private:
        assert digest({name: actual[name] for name in PUBLIC_NEW}) == manifest['runtime_code_digest']
    assert manifest['quality_qualified'] is False and manifest['production_eligible'] is False
    return {'source_map': actual, 'source_file_count': len(names), 'code_digest': expected,
            'manifest_sha256': file_hash(folder / 'manifest.json'),
            'signature_verified': True, 'qualified': False, 'production_eligible': False}


def negative_reads(registry, manifest, folder, *, private=False):
    """Change owned copies only; each real product read must reject the change."""
    source = registry.path(manifest['release_id'])
    outcomes = []
    for name, change in [('helper-tampered', 'tamper-helper'), ('initializer-tampered', 'tamper-init'),
                         ('helper-missing', 'remove-helper'), ('initializer-missing', 'remove-init'),
                         ('helper-symlink', 'link-helper'), ('shadow-package', 'shadow-package')]:
        case = Path(folder) / ('private-' if private else 'public-') / name
        target = case / 'releases' / manifest['release_id']
        shutil.copytree(source, target)
        code = target / 'code/ml'
        if change.startswith('tamper'):
            path = code / ('serving_http.py' if change.endswith('helper') else '__init__.py')
            path.write_bytes(path.read_bytes() + b'\n# Independent source-binding negative.\n')
        elif change.startswith('remove'):
            (code / ('serving_http.py' if change.endswith('helper') else '__init__.py')).unlink()
        elif change == 'link-helper':
            (code / 'serving_http.py').unlink()
            (code / 'serving_http.py').symlink_to(source / 'code/ml/serving_http.py')
        else:
            shadow = code / 'pipeline'
            shadow.mkdir()
            (shadow / '__init__.py').write_text("raise AssertionError('Shadow package must never execute')\n")
        view = reader(case, registry.key.public_key(), private=private)
        try:
            if private:
                view.read(manifest['release_id'], manifest['workspace_namespace'], allow_retired=True)
            else:
                view.read(manifest['release_id'], allow_retired=True)
        except (OSError, ValueError) as error:
            outcomes.append({'id': name, 'passed': True, 'error_class': type(error).__name__,
                             'model_initialized': False})
        else:
            raise AssertionError('Changed signed code was accepted: ' + name)
    return outcomes
