"""Separate signed registry and encrypted original-fixture/native-adapter custody.

The API owns SQL/staff authority and actual native execution. These methods never
launch a runtime, train, infer, publish a public model or alter the old registry.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import base64
import fcntl
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import random
import secrets
import struct
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .profiles import NativeError, require, profile, packed, digest, dataset_digest
from . import protocol, checkpoint

ARTIFACTS = {'manifest.json', 'state.safetensors', 'adapter.json', 'adapter_model.safetensors'}
SHA = __import__('re').compile(r'[a-f0-9]{64}')


def _atomic(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(8))
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try: os.fsync(descriptor)
        finally: os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)


def _private_read(path, maximum):
    require(path.is_file() and not path.is_symlink() and not path.stat().st_mode & 0o077 and
        path.stat().st_uid == os.getuid() and path.stat().st_size <= maximum, 'REGISTRY_FILE')
    return path.read_bytes()


def _ids(*values):
    require(all(protocol.ident(value) for value in values), 'REGISTRY_SCOPE')


def _safe_metrics(value):
    require(type(value) is dict, 'METRICS_SCHEMA')
    numeric = {'steps', 'total_steps', 'global_step', 'heldout_loss_before', 'heldout_loss_after', 'adapter_delta_squared',
        'trainable_parameters', 'wall_seconds', 'peak_allocated_bytes'}
    scalar = {'state', 'full_state_resume_supported', 'dataset_digest', 'adapter_sha256', 'checkpoint_digest', 'tensor_sha256',
        'preprocessing_digest', 'evaluation_skipped', 'stop_reason', 'runtime_image_digest', 'model_id', 'revision',
        'base_checkpoint_digest', 'source_revision', 'id', 'kind', 'schema_version', 'quality_qualified',
        'production_eligible', 'independently_recomputed'}
    result = {}
    for key in numeric & set(value):
        item = value[key]
        require(item is None or type(item) in (int, float) and math.isfinite(item), 'METRICS_FINITE')
        result[key] = item
    for key in scalar & set(value):
        item = value[key]
        require(item is None or type(item) is bool or isinstance(item, str) and len(item) <= 512 and
            __import__('re').fullmatch(r'[A-Za-z0-9_./:+@=,-]*', item), 'METRICS_SCHEMA')
        result[key] = item
    for key in ('before', 'after'):
        item = value.get(key)
        require(item is None or type(item) is dict, 'METRICS_SCHEMA')
        result[key] = None if item is None else {k: v for k, v in item.items() if k in {'loss', 'perplexity', 'sequences'}}
        require(result[key] is None or all(type(v) in (int, float) and math.isfinite(v) for v in result[key].values()), 'METRICS_FINITE')
    if 'history' in value:
        require(type(value['history']) is list and len(value['history']) <= 4, 'METRICS_LIMIT')
        result['history'] = [{k: v for k, v in row.items() if k in {'step', 'sample_index', 'loss'}} for row in value['history']]
        require(all(type(v) in (int, float) and math.isfinite(v) for row in result['history'] for v in row.values()), 'METRICS_FINITE')
    require(len(packed(result)) <= 65536, 'METRICS_LIMIT'); return result


def _tensor_header(raw, expected):
    require(8 < len(raw) <= protocol.MAX_BYTES, 'CHECKPOINT_TENSORS')
    length = struct.unpack('<Q', raw[:8])[0]
    require(2 <= length <= min(1024**2, len(raw) - 8), 'CHECKPOINT_TENSORS')
    header = protocol.loads(raw[8:8+length], 1024**2); require(type(header) is dict and len(header) <= 8193, 'CHECKPOINT_TENSORS')
    descriptions = {}; ranges = []
    types = {'F32': (4, 'torch.float32'), 'F64': (8, 'torch.float64'), 'F16': (2, 'torch.float16'),
        'BF16': (2, 'torch.bfloat16'), 'I64': (8, 'torch.int64'), 'I32': (4, 'torch.int32'),
        'I16': (2, 'torch.int16'), 'I8': (1, 'torch.int8'), 'U8': (1, 'torch.uint8'), 'BOOL': (1, 'torch.bool')}
    for name, value in header.items():
        if name == '__metadata__':
            require(type(value) is dict and len(packed(value)) <= 4096, 'CHECKPOINT_TENSORS'); continue
        require(type(value) is dict and set(value) == {'dtype', 'shape', 'data_offsets'} and value['dtype'] in types, 'CHECKPOINT_TENSORS')
        shape, offsets = value['shape'], value['data_offsets']; width, dtype = types[value['dtype']]
        require(type(shape) is list and len(shape) <= 8 and all(type(v) is int and 0 < v <= protocol.MAX_BYTES for v in shape) and
            type(offsets) is list and len(offsets) == 2 and all(type(v) is int for v in offsets) and
            0 <= offsets[0] < offsets[1] <= len(raw) - 8 - length and offsets[1] - offsets[0] == math.prod(shape) * width, 'CHECKPOINT_TENSORS')
        block = memoryview(raw)[8+length+offsets[0]:8+length+offsets[1]]
        if value['dtype'] in {'F32', 'F64', 'F16'}:
            require(all(math.isfinite(v[0]) for v in struct.iter_unpack({'F32': '<f', 'F64': '<d', 'F16': '<e'}[value['dtype']], block)), 'CHECKPOINT_NONFINITE')
        elif value['dtype'] == 'BF16':
            require(all(v[0] & 0x7f80 != 0x7f80 for v in struct.iter_unpack('<H', block)), 'CHECKPOINT_NONFINITE')
        ranges.append(tuple(offsets)); descriptions[name] = {'shape': shape, 'dtype': dtype}
    cursor = 0
    for start, end in sorted(ranges): require(start == cursor, 'CHECKPOINT_OFFSETS'); cursor = end
    require(cursor == len(raw) - 8 - length and descriptions and descriptions == expected, 'CHECKPOINT_TENSORS')


def _full_state_manifest(m):
    """Check the serializer's closed primitive state without importing Torch."""
    fields = {'schema_version', 'config', 'config_digest', 'adapter_spec', 'optimizer', 'scheduler',
        'sampler_state', 'rng', 'tensor_file', 'tensor_sha256', 'tensor_bytes', 'tensor_specs', 'checkpoint_digest'}
    require(type(m) is dict and set(m) == fields and m['schema_version'] == checkpoint.VERSION and
        m['config_digest'] == digest(checkpoint.validate_config(m['config'])), 'CHECKPOINT_SCHEMA')
    sampler = checkpoint.validate_sampler(m['sampler_state']); tensors = m['tensor_specs']; adapters = m['adapter_spec']
    require(type(tensors) is dict and type(adapters) is list and 0 < len(adapters) <= 2048, 'CHECKPOINT_SCHEMA')
    names = []; used = set()
    for index, item in enumerate(adapters):
        require(type(item) is dict and set(item) == {'name', 'tensor', 'shape', 'dtype'} and
            type(item['name']) is str and checkpoint.NAME.fullmatch(item['name']) and
            item['tensor'] == 'adapter.' + str(index) and item['dtype'] == 'torch.float32' and
            tensors.get(item['tensor']) == {'shape': item['shape'], 'dtype': item['dtype']}, 'CHECKPOINT_ADAPTER_STATE')
        names.append(item['name']); used.add(item['tensor'])
    require(names == sorted(set(names)), 'CHECKPOINT_ADAPTER_STATE')
    optimizer = m['optimizer']
    require(type(optimizer) is dict and set(optimizer) == {'class', 'groups', 'states'} and optimizer['class'] == 'AdamW' and
        type(optimizer['groups']) is list and 0 < len(optimizer['groups']) <= 32 and
        type(optimizer['states']) is dict and set(optimizer['states']) == set(names), 'CHECKPOINT_OPTIMIZER_STATE')
    grouped = []
    for group in optimizer['groups']:
        require(type(group) is dict and set(group) == {'names', 'options'} and type(group['names']) is list and
            type(group['options']) is dict and group['names'], 'CHECKPOINT_OPTIMIZER_STATE')
        grouped.extend(group['names'])
    require(len(grouped) == len(set(grouped)) and set(grouped) == set(names), 'CHECKPOINT_OPTIMIZER_STATE')
    for index, item in enumerate(adapters):
        entries = optimizer['states'][item['name']]
        amsgrad = any(group['options'].get('amsgrad') and item['name'] in group['names'] for group in optimizer['groups'])
        keys = {'step', 'exp_avg', 'exp_avg_sq'} | ({'max_exp_avg_sq'} if amsgrad else set())
        require(type(entries) is dict and (set(entries) == keys or not entries and sampler['global_step'] == 0), 'CHECKPOINT_OPTIMIZER_STATE')
        for key, tensor in entries.items():
            require(tensor == f'optimizer.{index}.{key}' and tensor in tensors and
                tensors[tensor]['shape'] == ([] if key == 'step' else item['shape']) and
                tensors[tensor]['dtype'] == 'torch.float32', 'CHECKPOINT_OPTIMIZER_STATE')
            used.add(tensor)
    scheduler = m['scheduler']
    require(type(scheduler) is dict and set(scheduler) == {'class', 'state'} and
        scheduler['class'] in {'LambdaLR', 'ConstantLR'} and type(scheduler['state']) is dict and
        type(scheduler['state'].get('last_epoch')) is int and scheduler['state']['last_epoch'] == sampler['global_step'], 'CHECKPOINT_SCHEDULER_STATE')
    rng = m['rng']
    require(type(rng) is dict and set(rng) == {'python', 'numpy', 'cuda_devices', 'owned'} and
        type(rng['cuda_devices']) is int and rng['cuda_devices'] == 1 and
        type(rng['owned']) is dict and set(rng['owned']) == {'sampler'} and
        rng['owned']['sampler'] == {'device': 'cpu', 'tensor': 'rng.owned.0'}, 'CHECKPOINT_RNG_STATE')
    def tuples(value): return tuple(tuples(item) for item in value) if isinstance(value, list) else value
    try: random.Random().setstate(tuples(rng['python']))
    except (ValueError, TypeError): raise NativeError('CHECKPOINT_RNG_STATE') from None
    n = rng['numpy']
    require(type(n) is dict and set(n) == {'algorithm', 'position', 'has_gauss', 'cached_gaussian'} and n['algorithm'] == 'MT19937' and
        type(n['position']) is int and 0 <= n['position'] <= 624 and type(n['has_gauss']) is int and n['has_gauss'] in (0, 1) and
        type(n['cached_gaussian']) in (int, float) and math.isfinite(n['cached_gaussian']), 'CHECKPOINT_RNG_STATE')
    for key in ('rng.cpu', 'rng.cuda.0', 'rng.owned.0'):
        item = tensors.get(key)
        require(type(item) is dict and item.get('dtype') == 'torch.uint8' and type(item.get('shape')) is list and
            len(item['shape']) == 1 and type(item['shape'][0]) is int and 0 < item['shape'][0] <= 1024**2, 'CHECKPOINT_RNG_STATE')
        used.add(key)
    require(tensors.get('rng.numpy') == {'dtype': 'torch.int64', 'shape': [624]}, 'CHECKPOINT_RNG_STATE'); used.add('rng.numpy')
    require(used == set(tensors), 'CHECKPOINT_STATE_CLOSURE')



class NativeRegistry:
    def __init__(self, root, *, retention_seconds=86400, clock=None):
        root = Path(root)
        require(root.is_absolute() and not root.is_symlink(), 'REGISTRY_SCOPE')
        root.mkdir(parents=True, exist_ok=True, mode=0o700); root.chmod(0o700)
        require(root.stat().st_uid == os.getuid() and type(retention_seconds) is int and 600 <= retention_seconds <= 30 * 86400, 'REGISTRY_OWNER')
        self.root = root; self.retention_seconds = retention_seconds
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        with self.locked():
            signing = root / 'signing-key.pem'; encryption = root / 'encryption-key'
            if not signing.exists():
                key = Ed25519PrivateKey.generate()
                _atomic(signing, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            self.signing = serialization.load_pem_private_key(_private_read(signing, 4096), None)
            require(isinstance(self.signing, Ed25519PrivateKey), 'REGISTRY_KEY')
            if not encryption.exists(): _atomic(encryption, os.urandom(32))
            self.encryption = _private_read(encryption, 32); require(len(self.encryption) == 32, 'REGISTRY_KEY')
            self.public_key_path = root / 'public-key.pem'
            public = self.authorization_key()
            if self.public_key_path.exists(): require(_private_read(self.public_key_path, 4096) == public, 'REGISTRY_KEY')
            else: _atomic(self.public_key_path, public)
            if not (root / 'control.json').exists(): self._write(root / 'control.json', {'version': 1, 'paused': False, 'actions': {}})

    @contextmanager
    def locked(self):
        fd = os.open(self.root / 'registry.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try: fcntl.flock(fd, fcntl.LOCK_EX); yield
        finally: os.close(fd)

    def authorization_key(self):
        return self.signing.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)

    def _envelope(self, value):
        return {'algorithm': 'Ed25519', 'manifest': value, 'signature': base64.b64encode(self.signing.sign(packed(value))).decode()}

    def _write(self, path, value): _atomic(path, packed(self._envelope(value)) + b'\n')

    def _read(self, path):
        envelope = protocol.loads(_private_read(path, 8 * 1024**2), 8 * 1024**2)
        require(type(envelope) is dict and set(envelope) == {'algorithm', 'manifest', 'signature'} and envelope['algorithm'] == 'Ed25519', 'REGISTRY_SIGNATURE')
        try: self.signing.public_key().verify(protocol.b64(envelope['signature'], 64), packed(envelope['manifest']))
        except Exception: raise NativeError('REGISTRY_SIGNATURE') from None
        return envelope['manifest']

    def _state_path(self, workspace):
        _ids(workspace); return self.root / 'namespaces' / (digest({'workspace': workspace}) + '.json')

    def _state(self, workspace):
        path = self._state_path(workspace)
        value = self._read(path) if path.exists() else {'version': 1, 'workspace_namespace': workspace, 'datasets': {}, 'runs': {}, 'releases': {}, 'policies': {}}
        require(value.get('workspace_namespace') == workspace and value.get('version') == 1, 'REGISTRY_SCOPE')
        return value

    def _commit(self, state): self._write(self._state_path(state['workspace_namespace']), state)
    def _control(self): return self._read(self.root / 'control.json')
    def _now(self): return self.clock().astimezone(timezone.utc)

    def _action(self, workspace, action, kind, arguments, ident):
        _ids(workspace, action); control = self._control()
        claim = {'workspace_namespace': workspace, 'kind': kind, 'digest': digest(arguments), 'id': ident}
        require(action not in control['actions'] or control['actions'][action] == claim, 'ACTION_CONFLICT')
        control['actions'][action] = claim; self._write(self.root / 'control.json', control)

    def _entity(self, state, kind, ident):
        _ids(ident); value = state[kind].get(ident)
        require(value is not None and value['workspace_namespace'] == state['workspace_namespace'], 'REGISTRY_NOT_FOUND')
        return value

    def _active(self, state, dataset_id):
        value = self._entity(state, 'datasets', dataset_id)
        require(not value['revoked'] and self._now() < datetime.fromisoformat(value['retain_until']), 'DATASET_WITHDRAWN')
        return value

    def _blob_path(self, workspace, kind, ident):
        _ids(workspace, ident); return self.root / 'encrypted' / (digest({'workspace': workspace, 'kind': kind, 'id': ident}) + '.bin')

    def _put_blob(self, workspace, kind, ident, value):
        raw = packed(value); require(len(raw) <= protocol.MAX_BYTES, 'BUNDLE_LIMIT')
        path = self._blob_path(workspace, kind, ident); aad = packed({'workspace': workspace, 'kind': kind, 'id': ident})
        if path.exists():
            prior = _private_read(path, protocol.MAX_BYTES + 28)
            try: decoded = AESGCM(self.encryption).decrypt(prior[:12], prior[12:], aad)
            except Exception: raise NativeError('REGISTRY_CIPHER') from None
            require(decoded == raw, 'IMMUTABLE_BUNDLE')
        else:
            nonce = os.urandom(12); _atomic(path, nonce + AESGCM(self.encryption).encrypt(nonce, raw, aad))
        return hashlib.sha256(_private_read(path, protocol.MAX_BYTES + 28)).hexdigest()

    def _get_blob(self, workspace, kind, ident, expected):
        raw = _private_read(self._blob_path(workspace, kind, ident), protocol.MAX_BYTES + 28)
        require(hashlib.sha256(raw).hexdigest() == expected, 'REGISTRY_CIPHER')
        try: clear = AESGCM(self.encryption).decrypt(raw[:12], raw[12:], packed({'workspace': workspace, 'kind': kind, 'id': ident}))
        except Exception: raise NativeError('REGISTRY_CIPHER') from None
        return protocol.loads(clear)

    def _public(self, value):
        result = {key: item for key, item in value.items() if key not in {'bundle_sha256', 'dataset_manifest', 'policies'}}
        result['expired'] = 'retain_until' in value and self._now() >= datetime.fromisoformat(value['retain_until'])
        if result['expired'] and 'serve_enabled' in result: result['serve_enabled'] = False
        result['namespace'] = value.get('workspace_namespace')
        if 'run_id' in value:
            result['checkpoint_id'] = value.get('checkpoint_digest')
            result['can_resume'] = bool(value.get('bundle_sha256')) and value.get('total_steps', 4) < 4 and not result['expired'] and not value.get('withdrawn', False) and value.get('state') in {'completed', 'cancelled', 'stopped_budget'}
        return result

    def fixture(self, workspace_id, owner_id, profile_id, action_id):
        _ids(workspace_id, owner_id, action_id); p = profile(profile_id)
        ident = 'native-dataset-' + digest({'workspace': workspace_id, 'owner': owner_id, 'profile': profile_id, 'action': action_id})[:24]
        with self.locked():
            state = self._state(workspace_id)
            self._action(workspace_id, action_id, 'fixture', {'owner': owner_id, 'profile': profile_id}, ident)
            if ident in state['datasets']: return self._public(state['datasets'][ident])
            require(not self._control()['paused'], 'TRAINING_PAUSED')
            plugin = importlib.import_module('ml.native.' + p['module'])
            with tempfile.TemporaryDirectory(prefix='native-fixture-', dir=self.root) as temporary:
                data = plugin.make_fixture() if p['mode'] == 'text' else plugin.make_fixture(Path(temporary) / 'source')
                data.update(dataset_id=ident, workspace_namespace=workspace_id)
                data['dataset_digest'] = dataset_digest(data)
                payload = protocol.pack_dataset(data)
                checksum = self._put_blob(workspace_id, 'dataset', ident, payload)
            value = {'id': ident, 'dataset_id': ident, 'workspace_namespace': workspace_id, 'owner_id': owner_id,
                'profile_id': profile_id, 'action_id': action_id, 'state': 'ready', 'dataset_digest': data['dataset_digest'],
                'license': 'CC0-1.0', 'rights_approved': True, 'revoked': False, 'object_count': len(data.get('rows', [])) or
                    len(data.get('train', [])) + len(data.get('evaluation', [])), 'created_at': self._now().isoformat(),
                'retain_until': (self._now() + timedelta(seconds=self.retention_seconds)).isoformat(), 'bundle_sha256': checksum}
            state['datasets'][ident] = value; self._commit(state); return self._public(value)

    def dataset(self, workspace, ident):
        with self.locked(): return self._public(self._entity(self._state(workspace), 'datasets', ident))

    def dataset_payload(self, workspace, ident):
        with self.locked():
            value = self._active(self._state(workspace), ident)
            return self._get_blob(workspace, 'dataset', ident, value['bundle_sha256'])

    def run(self, workspace, ident):
        with self.locked(): return self._public(self._entity(self._state(workspace), 'runs', ident))

    def create_run(self, workspace, owner, profile_id, dataset_id, action_id, steps, resume_run_id=None):
        _ids(workspace, owner, dataset_id, action_id); p = profile(profile_id)
        require(type(steps) is int and 1 <= steps <= 4, 'TRAINING_BUDGET')
        arguments = {'owner': owner, 'profile': profile_id, 'dataset': dataset_id, 'steps': steps, 'resume': resume_run_id}
        ident = 'native-run-' + digest({'workspace': workspace, 'action': action_id, **arguments})[:24]
        with self.locked():
            state = self._state(workspace); source = self._active(state, dataset_id)
            require(source['profile_id'] == profile_id and source['owner_id'] == owner, 'DATASET_SCOPE')
            require(not self._control()['paused'], 'TRAINING_PAUSED')
            if resume_run_id:
                prior = self._entity(state, 'runs', resume_run_id)
                require(prior['dataset_id'] == dataset_id and prior['profile_id'] == profile_id and prior['owner_id'] == owner and
                    prior['state'] in {'completed', 'cancelled', 'stopped_budget'} and 0 <= prior['total_steps'] < steps and prior.get('bundle_sha256'), 'RESUME_SCOPE')
            self._action(workspace, action_id, 'train', arguments, ident)
            if ident in state['runs']: return self._public(state['runs'][ident])
            value = {'id': ident, 'run_id': ident, 'workspace_namespace': workspace, 'owner_id': owner, 'profile_id': profile_id,
                'action_id': action_id, 'dataset_id': dataset_id, 'dataset_digest': source['dataset_digest'], 'steps': steps,
                'total_steps': 0, 'resume_run_id': resume_run_id, 'state': 'created', 'created_at': self._now().isoformat(),
                'retain_until': source['retain_until'], 'evaluation_action_id': None, 'evaluation': None, 'resume_qualification': None,
                'quality_qualified': False, 'production_eligible': False}
            state['runs'][ident] = value; self._commit(state); return self._public(value)

    def _validate_artifacts(self, workspace, run, bundle):
        require(type(bundle) is dict and set(bundle) == ARTIFACTS, 'ARTIFACT_FILES')
        decoded = {key: protocol.b64(value) for key, value in bundle.items()}
        require(sum(map(len, decoded.values())) <= protocol.MAX_BYTES, 'BUNDLE_LIMIT')
        m = protocol.loads(decoded['manifest.json'], checkpoint.MAX_MANIFEST); _full_state_manifest(m); config = checkpoint.validate_config(m.get('config'))
        p = profile(run['profile_id'])
        require(config.get('id') == run['profile_id'] and config.get('model_id') == p['model_id'] and config.get('revision') == p['revision'] and
            config.get('base_checkpoint_digest') == p['checkpoint_digest'] and config.get('dataset_digest') == run['dataset_digest'] and
            config.get('workspace_namespace') == workspace and config.get('rank') == 2, 'ARTIFACT_BASE')
        require(m.get('checkpoint_digest') == digest({k: v for k, v in m.items() if k != 'checkpoint_digest'}) and
            m.get('tensor_file') == 'state.safetensors' and m.get('tensor_sha256') == hashlib.sha256(decoded['state.safetensors']).hexdigest() and
            m.get('tensor_bytes') == len(decoded['state.safetensors']), 'CHECKPOINT_INTEGRITY')
        _tensor_header(decoded['state.safetensors'], m.get('tensor_specs'))
        sampler = checkpoint.validate_sampler(m.get('sampler_state'))
        require(sampler['global_step'] <= run['steps'], 'CHECKPOINT_STEP')
        # Model-specific readers parse primitive headers only. No Torch/model import occurs.
        plugin = importlib.import_module('ml.native.' + p['module'])
        scratch_parent = '/dev/shm' if Path('/dev/shm').is_dir() else self.root
        with tempfile.TemporaryDirectory(prefix='native-artifact-scan-', dir=scratch_parent) as temporary:
            folder = protocol.unpack_bundle(bundle, Path(temporary) / 'files', allowed=ARTIFACTS)
            adapter, _ = plugin.read_adapter(folder)
        require(adapter['config'] == config and adapter.get('checkpoint_digest') == m['checkpoint_digest'] and
            adapter.get('adapter_sha256') == hashlib.sha256(decoded['adapter_model.safetensors']).hexdigest(), 'ADAPTER_CHECKPOINT_BINDING')
        return m, adapter, sampler['global_step']

    def save_training(self, workspace, run_id, result, bundle):
        expected = {'checkpoint/manifest.json': 'manifest.json', 'checkpoint/state.safetensors': 'state.safetensors',
            'adapter/adapter.json': 'adapter.json', 'adapter/adapter_model.safetensors': 'adapter_model.safetensors'}
        require(type(bundle) is dict and set(bundle) == set(expected), 'ARTIFACT_FILES')
        bundle = {expected[key]: value for key, value in bundle.items()}
        metrics = _safe_metrics(result.get('metrics', result))
        with self.locked():
            state = self._state(workspace); run = self._entity(state, 'runs', run_id); self._active(state, run['dataset_id'])
            m, adapter, total = self._validate_artifacts(workspace, run, bundle)
            require(metrics.get('state') in {'completed', 'cancelled', 'stopped_budget'} and metrics.get('total_steps') == total and
                metrics.get('dataset_digest') == run['dataset_digest'] and metrics.get('adapter_sha256') == adapter['adapter_sha256'] and
                metrics.get('checkpoint_digest') == m['checkpoint_digest'] and metrics.get('tensor_sha256') == m['tensor_sha256'] and
                metrics.get('full_state_resume_supported') is True and
                (metrics['state'] != 'completed' or total == run['steps']), 'TRAINING_RESULT')
            checksum = self._put_blob(workspace, 'run', run_id, bundle)
            if run.get('bundle_sha256'):
                require(run['bundle_sha256'] == checksum and run['metrics'] == metrics, 'IMMUTABLE_TRAINING_RESULT')
                return self._public(run)
            run.update(state=metrics['state'], total_steps=total, metrics=metrics, bundle_sha256=checksum,
                adapter_sha256=adapter['adapter_sha256'], checkpoint_digest=m['checkpoint_digest'], tensor_sha256=m['tensor_sha256'])
            self._commit(state); return self._public(run)

    def evaluate(self, workspace, run_id, action_id):
        with self.locked():
            state = self._state(workspace); run = self._entity(state, 'runs', run_id); self._active(state, run['dataset_id'])
            require(run['state'] == 'completed', 'RUN_NOT_COMPLETE')
            self._action(workspace, action_id, 'evaluate', {'run_id': run_id}, run_id)
            require(run['evaluation_action_id'] in {None, action_id}, 'EVALUATION_EXISTS')
            run['evaluation_action_id'] = action_id; self._commit(state); return self._public(run)

    def save_evaluation(self, workspace, run_id, result):
        value = _safe_metrics(result.get('metrics', result))
        with self.locked():
            state = self._state(workspace); run = self._entity(state, 'runs', run_id); self._active(state, run['dataset_id'])
            require(run['evaluation_action_id'] and run['state'] == 'completed' and value.get('independently_recomputed') is True and
                value.get('dataset_digest') == run['dataset_digest'] and value.get('adapter_sha256') == run['adapter_sha256'], 'EVALUATION_BINDING')
            for key in ('before', 'after'):
                score = value.get(key, {}).get('loss')
                require(type(score) in (int, float) and math.isfinite(score) and score >= 0, 'EVALUATION_FINITE')
            require(value['after']['loss'] <= value['before']['loss'] * 1.10 + 1e-9, 'EVALUATION_REGRESSION')
            require(run['evaluation'] is None or run['evaluation'] == value, 'IMMUTABLE_EVALUATION')
            run['evaluation'] = value; self._commit(state); return self._public(run)

    def _qualification(self, state, run_id, reference_run_id):
        candidate = self._entity(state, 'runs', run_id); reference = self._entity(state, 'runs', reference_run_id)
        require(candidate['resume_run_id'] and not reference['resume_run_id'] and candidate['id'] != reference['id'] and
            candidate['state'] == reference['state'] == 'completed' and candidate['total_steps'] == reference['total_steps'] == 4 and
            all(candidate[key] == reference[key] for key in ('profile_id', 'dataset_id', 'dataset_digest', 'owner_id',
                'adapter_sha256', 'checkpoint_digest', 'tensor_sha256')), 'RESUME_EQUIVALENCE')
        prior = self._entity(state, 'runs', candidate['resume_run_id'])
        require(prior['state'] in {'completed', 'cancelled', 'stopped_budget'} and 0 < prior['total_steps'] < 4 and
            all(prior[key] == candidate[key] for key in ('profile_id', 'dataset_id', 'dataset_digest', 'owner_id')),
            'RESUME_OPTIMIZER_PROGRESS_REQUIRED')
        self._active(state, candidate['dataset_id'])
        left = self._get_blob(state['workspace_namespace'], 'run', run_id, candidate['bundle_sha256'])
        right = self._get_blob(state['workspace_namespace'], 'run', reference_run_id, reference['bundle_sha256'])
        a = protocol.loads(protocol.b64(left['manifest.json'])); b = protocol.loads(protocol.b64(right['manifest.json']))
        _full_state_manifest(a); _full_state_manifest(b)
        require(all(a.get(key) == b.get(key) for key in ('config', 'adapter_spec', 'optimizer', 'scheduler', 'sampler_state',
            'rng', 'tensor_specs', 'tensor_sha256', 'checkpoint_digest')), 'RESUME_FULL_STATE_MISMATCH')
        receipt = {'run_id': run_id, 'reference_run_id': reference_run_id, 'passed': True, 'total_steps': 4,
            'adapter_sha256': candidate['adapter_sha256'], 'checkpoint_digest': candidate['checkpoint_digest'],
            'tensor_sha256': candidate['tensor_sha256'], 'proof_digest': digest(a)}
        candidate['resume_qualification'] = receipt; reference['resume_qualification'] = receipt
        return receipt

    def qualify_resume(self, workspace, run_id, reference_run_id):
        with self.locked():
            state = self._state(workspace); value = self._qualification(state, run_id, reference_run_id); self._commit(state); return value

    def register(self, workspace, run_id, action_id):
        with self.locked():
            state = self._state(workspace); run = self._entity(state, 'runs', run_id); self._active(state, run['dataset_id'])
            require(run['state'] == 'completed' and run['total_steps'] == 4 and run['evaluation'], 'REGISTRATION_GATES')
            if not run['resume_qualification']:
                for other in state['runs'].values():
                    if other['id'] != run_id and all(other.get(key) == run.get(key) for key in ('dataset_id', 'profile_id', 'total_steps')):
                        try:
                            self._qualification(state, run_id if run['resume_run_id'] else other['id'], other['id'] if run['resume_run_id'] else run_id)
                            break
                        except NativeError: continue
            require(run['resume_qualification'] and run['resume_qualification']['passed'] is True, 'RESUME_QUALIFICATION_REQUIRED')
            ident = 'native-release-' + digest({'workspace': workspace, 'run': run_id, 'adapter': run['adapter_sha256'], 'checkpoint': run['checkpoint_digest']})[:24]
            self._action(workspace, action_id, 'register', {'run_id': run_id}, ident)
            if ident in state['releases']: return self._public(state['releases'][ident])
            value = {key: run[key] for key in ('workspace_namespace', 'owner_id', 'profile_id', 'dataset_id', 'dataset_digest',
                'adapter_sha256', 'checkpoint_digest', 'retain_until', 'metrics', 'evaluation', 'evaluation_action_id', 'resume_qualification')}
            value.update(id=ident, release_id=ident, run_id=run_id, action_id=run['action_id'], registration_action_id=action_id,
                deployment_action_id=None, deployment_receipt=None, state='registered', serve_enabled=False, retired=False,
                created_at=self._now().isoformat(), quality_qualified=False, production_eligible=False)
            state['releases'][ident] = value; self._commit(state); return self._public(value)

    def release(self, workspace, ident, allow_retired=False):
        with self.locked():
            state = self._state(workspace); value = self._entity(state, 'releases', ident)
            if not allow_retired: self._active(state, value['dataset_id']); require(not value['retired'], 'RELEASE_RETIRED')
            return self._public(value)

    def deploy(self, workspace, release_id, action_id):
        with self.locked():
            state = self._state(workspace); value = self._entity(state, 'releases', release_id); self._active(state, value['dataset_id'])
            require(not value['retired'], 'RELEASE_RETIRED')
            self._action(workspace, action_id, 'deploy', {'release_id': release_id}, release_id)
            require(value['deployment_action_id'] in {None, action_id}, 'DEPLOYMENT_EXISTS')
            value['deployment_action_id'] = action_id; value['state'] = 'deployment_pending'
            self._commit(state); return self._public(value)

    def save_deployment(self, workspace, release_id, receipt):
        with self.locked():
            state = self._state(workspace); value = self._entity(state, 'releases', release_id); self._active(state, value['dataset_id'])
            require(value['deployment_action_id'] and not value['retired'] and type(receipt) is dict and
                receipt.get('actual_inference') is True and receipt.get('adapter_sha256') == value['adapter_sha256'] and
                SHA.fullmatch(str(receipt.get('result_digest'))) and SHA.fullmatch(str(receipt.get('executor_digest'))) and
                __import__('re').fullmatch(r'sha256:[a-f0-9]{64}', str(receipt.get('runtime_image_digest'))), 'DEPLOYMENT_PROOF')
            for key, expected in [('workspace_namespace', workspace), ('release_id', release_id), ('profile_id', value['profile_id'])]:
                require(key not in receipt or receipt[key] == expected, 'DEPLOYMENT_SCOPE')
            safe = {key: receipt[key] for key in ('actual_inference', 'adapter_sha256', 'result_digest', 'executor_digest', 'runtime_image_digest')}
            require(value['deployment_receipt'] is None or value['deployment_receipt'] == safe, 'IMMUTABLE_DEPLOYMENT')
            value.update(deployment_receipt=safe, state='ready', serve_enabled=True)
            self._commit(state); return self._public(value)

    def checkpoint_bundle(self, workspace, run_id):
        with self.locked():
            state = self._state(workspace); run = self._entity(state, 'runs', run_id); self._active(state, run['dataset_id'])
            value = self._get_blob(workspace, 'run', run_id, run['bundle_sha256'])
            return {key: value[key] for key in ('manifest.json', 'state.safetensors')}

    def adapter_bundle(self, workspace, release_id):
        with self.locked():
            state = self._state(workspace); release = self._entity(state, 'releases', release_id); self._active(state, release['dataset_id'])
            require(not release['retired'], 'RELEASE_RETIRED'); run = self._entity(state, 'runs', release['run_id'])
            value = self._get_blob(workspace, 'run', run['id'], run['bundle_sha256'])
            return {key: value[key] for key in ('adapter.json', 'adapter_model.safetensors')}

    def run_adapter_bundle(self, workspace, run_id):
        with self.locked():
            state = self._state(workspace); run = self._entity(state, 'runs', run_id); self._active(state, run['dataset_id'])
            value = self._get_blob(workspace, 'run', run_id, run['bundle_sha256'])
            return {key: value[key] for key in ('adapter.json', 'adapter_model.safetensors')}

    def authorize(self, workspace_id, subject_id, request_sha256, *, profile_id, allowed=True, ttl_seconds=600, dataset_id=None, release_id=None):
        _ids(workspace_id, subject_id); profile(profile_id)
        require(type(allowed) is bool and type(ttl_seconds) is int and 1 <= ttl_seconds <= 900 and SHA.fullmatch(str(request_sha256)), 'POLICY_CLAIMS')
        with self.locked():
            state = self._state(workspace_id)
            if subject_id in state['runs']: dataset_id = state['runs'][subject_id]['dataset_id']
            if subject_id in state['releases']: release_id = subject_id
            if release_id:
                release = self._entity(state, 'releases', release_id)
                require(release['profile_id'] == profile_id and (not allowed or not release['retired']), 'POLICY_SCOPE')
                dataset_id = release['dataset_id']
            require(dataset_id is not None, 'POLICY_DEPENDENCY')
            source = self._entity(state, 'datasets', dataset_id); require(source['profile_id'] == profile_id, 'POLICY_SCOPE')
            if allowed:
                self._active(state, dataset_id)
                require(release_id is not None or not self._control()['paused'], 'TRAINING_PAUSED')
            prior = state['policies'].get(subject_id)
            require(not prior or prior['profile_id'] == profile_id and prior['dataset_id'] == dataset_id and prior.get('release_id') == release_id,
                    'POLICY_SCOPE')
            require(not prior or prior['envelope']['manifest']['allowed'] or not allowed, 'POLICY_RETIRED')
            if prior and prior['envelope']['manifest']['allowed'] == allowed and prior['envelope']['manifest']['request_sha256'] == request_sha256 and (not allowed or self._now() < datetime.fromisoformat(prior['envelope']['manifest']['expires_at'])):
                return prior['envelope']
            epoch = 1 if prior is None else prior['envelope']['manifest']['epoch'] + 1
            claims = {'subject_id': subject_id, 'workspace_id': workspace_id, 'profile_id': profile_id, 'allowed': allowed,
                'epoch': epoch, 'expires_at': min(self._now() + timedelta(seconds=ttl_seconds), datetime.fromisoformat(source['retain_until'])).isoformat() if allowed else (self._now() + timedelta(seconds=ttl_seconds)).isoformat(), 'request_sha256': request_sha256}
            envelope = self._envelope(claims)
            state['policies'][subject_id] = {'profile_id': profile_id, 'dataset_id': dataset_id, 'release_id': release_id, 'envelope': envelope}
            self._commit(state); return envelope

    def _deny(self, state, dataset_id=None, training_only=False):
        receipts = []
        for value in state['policies'].values():
            if dataset_id is not None and value['dataset_id'] != dataset_id or training_only and value.get('release_id'):
                continue
            claims = value['envelope']['manifest']
            if claims['allowed']:
                claims = {**claims, 'allowed': False, 'epoch': claims['epoch'] + 1}
                value['envelope'] = self._envelope(claims)
            receipts.append(value['envelope'])
        return receipts

    def _retire(self, state, dataset_id, reason):
        workspace = state['workspace_namespace']; source = self._entity(state, 'datasets', dataset_id)
        source.update(revoked=True, state=reason, payload_purge_pending=True)
        for run in state['runs'].values():
            if run['dataset_id'] == dataset_id: run['withdrawn'] = True
        for release in state['releases'].values():
            if release['dataset_id'] == dataset_id: release.update(retired=True, serve_enabled=False, state='retired')
        revoked = self._deny(state, dataset_id); self._commit(state)
        targets = [('dataset', dataset_id)] + [('run', run['id']) for run in state['runs'].values() if run['dataset_id'] == dataset_id]
        for kind, ident in targets:
            path = self._blob_path(workspace, kind, ident)
            require(not path.is_symlink(), 'REGISTRY_SCOPE'); path.unlink(missing_ok=True)
        source['payload_purge_pending'] = False; self._commit(state)
        return {**self._public(source), 'policies': revoked}

    def withdraw(self, workspace, dataset_id):
        with self.locked(): return self._retire(self._state(workspace), dataset_id, 'withdrawn')

    def reconcile(self, workspace=None):
        """Erase only expired owned payloads; return DENY policies for the API bridge."""
        with self.locked():
            states = [self._state(workspace)] if workspace is not None else [self._read(path) for path in (self.root / 'namespaces').glob('*.json')]
            expired = []; policies = []
            for state in states:
                for source in state['datasets'].values():
                    if not source['revoked'] and self._now() >= datetime.fromisoformat(source['retain_until']):
                        value = self._retire(state, source['id'], 'expired'); expired.append(source['id']); policies.extend(value['policies'])
                    elif source['revoked']:
                        # Retirement is committed before erasure. Revisit it after
                        # an interrupted unlink and resend durable DENY envelopes
                        # when a previous cold-worker delivery was unavailable.
                        if source.get('payload_purge_pending', True):
                            value = self._retire(state, source['id'], source['state']); policies.extend(value['policies'])
                        else: policies.extend(self._deny(state, source['id']))
            return {'expired_dataset_ids': expired, 'policies': policies}

    def pause(self, paused=True):
        """Pause new training admission; already accepted operations keep authority."""
        require(type(paused) is bool, 'TRAINING_PAUSE')
        with self.locked():
            control = self._control(); control['paused'] = paused; self._write(self.root / 'control.json', control)
            return {'paused': paused, 'policies': []}

    def status(self, workspace):
        with self.locked():
            state = self._state(workspace)
            return {'workspace_namespace': workspace, 'paused': self._control()['paused'],
                **{kind: [self._public(value) for value in state[kind].values()] for kind in ('datasets', 'runs', 'releases')}}


def configured():
    from services.api import config
    return NativeRegistry(Path(os.getenv('TULSHE_NATIVE_REGISTRY_ROOT', str(config.DATA_ROOT / 'native-training-registry'))))
