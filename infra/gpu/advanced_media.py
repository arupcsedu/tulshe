"""Install optional advanced-media cold cells without starting inference.

Requires the deployed two-A100 base cells, exact local base images and already
licensed immutable checkpoints. `plan` is read-only. `stage` builds offline and
creates missing stopped cells only; installed profiles are attested and skipped.
It never upgrades, starts, stops, renames or removes a container, downloads a
checkpoint, changes feature flags or executes a model. Activate verified cells
separately with the existing two-A100 controller.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import two_a100 as ctl
from services.workers.image import reference as edit
from services.workers.image.registry import MODELS
from services.workers.media.native import video_hd as hd

INSTALL_DIR = ROOT / '.data/advanced-media'
IMAGE_BASE = 'sha256:3a153aa7d7d257ce8c13dc882392a9d3ded88f5e0ccf86dbaeb6a1a06ebc0c47'
HD_BASE = 'sha256:e3786343524994ac89040b248ff381d6ca711918c527ae750e0a9fc2e1c00649'
OWNER_LABEL = 'com.tulshe.advanced-media-installer'
PROFILE_SPECS = {}
for key, capability in [('image-reference', 'image-flux-klein'), ('zimage', 'image-z-turbo')]:
    model = MODELS[capability]
    PROFILE_SPECS[key] = {'kind': 'image', 'capability_id': capability, 'template': 'image',
        'model_id': model['model_id'], 'revision': model['revision'], 'checkpoint_digest': model['checkpoint_digest'],
        'license': model['license'], 'base_image': IMAGE_BASE, 'directory': key}
for key, capability in [('video-native720', hd.CAPABILITY_720), ('video-native1080', hd.CAPABILITY_1080)]:
    PROFILE_SPECS[key] = {'kind': 'hd', 'capability_id': capability, 'template': 'video720',
        'model_id': hd.MODEL, 'revision': hd.REVISION, 'checkpoint_digest': hd.CHECKPOINT,
        'license': 'MIT', 'base_image': HD_BASE, 'directory': hd.profile(capability)['directory']}


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def file_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def private_directory(path):
    require(not path.is_symlink(), 'Private installer directories cannot be symlinks.')
    path.mkdir(parents=True, exist_ok=True, mode=0o700); path.chmod(0o700)
    return path


def sources(kind):
    names = ([f'services/workers/image/{name}' for name in edit.SOURCE_FILES] +
        ['services/workers/gpu_device.py', 'services/workers/gpu_policy.py',
         'services/__init__.py', 'services/workers/__init__.py', 'services/workers/image/__init__.py']) if kind == 'image' else (
        list(hd.SOURCE_FILES) + ['services/__init__.py', 'services/workers/__init__.py',
        'services/workers/media/__init__.py', 'services/workers/media/native/__init__.py'])
    result = {}
    for name in names:
        path = ROOT / name
        require(not path.is_symlink() and path.is_file() and path.resolve().is_relative_to(ROOT.resolve()),
                'The complete regular local source closure is required.')
        result[name] = file_digest(path)
    return result


def verify_snapshot(path, spec):
    """Verify local public license metadata and every immutable file; no imports/downloads."""
    require(path.is_dir() and not path.is_symlink(), 'The exact local checkpoint must already be staged.')
    name = 'tulshe-snapshot.json' if spec['kind'] == 'image' else 'snapshot-manifest.json'
    manifest = json.loads((path / name).read_text())
    require(manifest.get('model_id') == spec['model_id'] and manifest.get('upstream_revision') == spec['revision'] and
        manifest.get('gated') is False and manifest.get('private', False) is False and
        str(manifest.get('license', '')).lower() == spec['license'].lower() and
        manifest.get('checkpoint_digest') == spec['checkpoint_digest'], 'Checkpoint identity, public access or license metadata changed.')
    files = manifest.get('files')
    require(isinstance(files, list) and 0 < len(files) <= 1000 and digest(ctl.packed(files)) == spec['checkpoint_digest'],
            'The immutable checkpoint manifest checksum changed.')
    seen = set()
    for item in files:
        relative = item.get('file') if spec['kind'] == 'image' else item.get('path')
        require(isinstance(relative, str) and relative not in seen and not Path(relative).is_absolute() and
            '..' not in Path(relative).parts, 'Checkpoint paths must be unique and scoped to the snapshot.')
        seen.add(relative); file = path / relative
        require(not file.is_symlink() and file.is_file() and file.resolve().is_relative_to(path.resolve()) and
            type(item.get('size_bytes')) is int and file.stat().st_size == item['size_bytes'] and
            file_digest(file) == item.get('sha256'), 'A pinned checkpoint file is missing, replaced or corrupt.')
    return manifest


def inventory(docker):
    result = {}
    for item in docker.call('GET', '/containers/json', params={'all': 'true'}):
        row = docker.inspect(item['Id'])
        result[row['Id']] = {'name': row['Name'], 'fingerprint': ctl.fingerprint(row),
            'state': {key: value for key, value in row['State'].items() if key != 'Health'}}
    return result


def assert_preserved(before, after, new_ids):
    require(set(after) == set(before) | set(new_ids) and all(after.get(ident) == row for ident, row in before.items()),
            'An existing container inventory, configuration or running state changed; retain the journal.')


def attest_created(key, row, body, owner):
    require(row and row['Name'] == '/' + ctl.CELLS[key].name and row['Image'] == body['Image'] and
        row['State']['Running'] is False and (row['Config'].get('Labels') or {}).get(OWNER_LABEL) == owner,
        'Only the exact owned stopped creation may be reconciled.')
    for name in ('User', 'Env', 'Cmd', 'Entrypoint', 'WorkingDir', 'Labels', 'Hostname'):
        require(row['Config'].get(name) == body.get(name), 'A created command, credential environment or owner changed.')
    expected = {m['Target']: (m['Source'], not m.get('ReadOnly', False)) for m in body['HostConfig']['Mounts']}
    actual = {m['Destination']: (m['Source'], m['RW']) for m in row['Mounts']}
    require(actual == expected and all(row['HostConfig'].get(name) == body['HostConfig'].get(name)
        for name in ('Memory', 'MemorySwap')), 'Created model, credential, state mounts or memory bounds changed.')
    record = {'id': row['Id'], 'image': row['Image'], 'original_id': body['Labels']['com.tulshe.two-a100-original'],
        'original_name': ctl.CELLS[PROFILE_SPECS[key]['template']].name, 'assigned_device': ctl.CELLS[key].device,
        'fingerprint': ctl.fingerprint(row)}
    ctl.attest_clone(key, row, record)
    return record


def publish(docker, updates, journal, journal_path):
    current = ctl.applied(docker); layout = ctl.layout()
    old_applied = (ctl.STATE / 'applied.json').read_bytes(); old_layout = ctl.LAYOUT.read_bytes()
    for key, record in updates.items():
        require(key not in current['cells'] or current['cells'][key] == record, 'An installed optional profile changed identity.')
        row = docker.inspect(record['id']); ctl.attest_clone(key, row, record)
        require(row['State']['Running'] is False, 'New optional profiles must remain stopped.')
        group = layout['groups'][str(ctl.CELLS[key].device)]
        if key not in group:
            group.append(key)
    merged = {**current, 'cells': {**current['cells'], **updates}, 'layout_sha256': digest(ctl.packed(layout) + b'\n')}
    journal.update(phase='publication_prepared', publication={'old_applied_sha256': digest(old_applied),
        'old_layout_sha256': digest(old_layout), 'new_applied': merged, 'new_layout': layout})
    ctl.private(journal_path, journal)
    require((ctl.STATE / 'applied.json').read_bytes() == old_applied and ctl.LAYOUT.read_bytes() == old_layout,
            'Controller state changed outside its lock; retain the prepared journal.')
    ctl.private(ctl.LAYOUT, layout); ctl.private(ctl.STATE / 'applied.json', merged)
    ctl.layout(); ctl.applied(docker)
    journal.update(phase='published'); ctl.private(journal_path, journal)


class Installer:
    def __init__(self, docker, cache_root=None, build=None):
        self.docker = docker
        self.cache_root = Path(cache_root if cache_root else ROOT.parent / '.cache/tulshe-models').expanduser().resolve()
        self.builder = build or self.build_image
        self.journal_path = INSTALL_DIR / 'stage.json'

    def checkpoint(self, key):
        spec = PROFILE_SPECS[key]
        return self.cache_root / spec['model_id'].rsplit('/', 1)[-1] / spec['revision']

    def plan(self, keys=None):
        keys = list(PROFILE_SPECS) if keys is None else list(keys)
        require(keys and len(keys) == len(set(keys)) and set(keys) <= set(PROFILE_SPECS), 'Select known optional profiles once each.')
        deployment = ctl.applied(self.docker); ctl.layout()
        installed = [key for key in keys if key in deployment['cells']]
        missing = [key for key in keys if key not in deployment['cells']]
        for key in missing:
            template_key = PROFILE_SPECS[key]['template']
            ctl.attest_clone(template_key, self.docker.inspect(deployment['cells'][template_key]['id']), deployment['cells'][template_key])
        return {'installed': installed, 'missing': missing, 'profiles': {key: {'name': ctl.CELLS[key].name,
            'physical_gpu': ctl.CELLS[key].device, 'port': ctl.CELLS[key].port, 'checkpoint': str(self.checkpoint(key)),
            'base_image': PROFILE_SPECS[key]['base_image']} for key in keys}, 'generation_calls': 0, 'model_starts': 0}

    def build_image(self, kind, files, journal):
        base = IMAGE_BASE if kind == 'image' else HD_BASE
        require(self.docker.call('GET', '/images/' + base + '/json').get('Id') == base, 'The exact offline local base image is required.')
        fingerprint = digest(ctl.packed({'base': base, 'files': files}))
        context = private_directory(INSTALL_DIR / ('build-' + fingerprint[:20]))
        for name, expected in files.items():
            target = context / name; target.parent.mkdir(parents=True, exist_ok=True)
            require(not target.is_symlink() and all(not p.is_symlink() for p in target.parents if p != context.parent),
                    'Source context paths cannot be symlinks.')
            shutil.copyfile(ROOT / name, target); target.chmod(0o644)
            for parent in target.parents:
                if parent == context: break
                parent.chmod(0o755)
            require(file_digest(target) == expected, 'Source changed while copying the exact closure.')
        dockerfile = context / 'Dockerfile'
        dockerfile.write_text('FROM ' + base + '\nCOPY services /opt/tulshe/services\nENV PYTHONPATH=/opt/tulshe\n'); dockerfile.chmod(0o600)
        require({str(p.relative_to(context)) for p in context.rglob('*') if p.is_file()} == set(files) | {'Dockerfile'},
                'The build context contains files outside the exact allowlist.')
        tag = 'tulshe/advanced-media:' + fingerprint[:20]
        result = subprocess.run(['docker', 'build', '--network', 'none', '--pull=false', '--label', OWNER_LABEL + '=' + fingerprint,
            '-t', tag, str(context)], check=True, capture_output=True, text=True, timeout=240)
        log = INSTALL_DIR / ('build-' + kind + '.log'); log.write_text(result.stdout + result.stderr); log.chmod(0o600)
        image = self.docker.call('GET', '/images/' + tag + '/json')
        require(re.fullmatch(r'sha256:[a-f0-9]{64}', str(image.get('Id'))) and
            (image.get('Config', {}).get('Labels') or {}).get(OWNER_LABEL) == fingerprint and sources(kind) == files,
            'The source image or closed source set changed during offline build.')
        return image['Id']

    def body(self, key, template, image, owner):
        spec = PROFILE_SPECS[key]; cell = ctl.CELLS[key]; is_hd = spec['kind'] == 'hd'
        mounts = {m['Destination']: m for m in template['Mounts']}
        env = dict(item.split('=', 1) for item in template['Config'].get('Env', []) if '=' in item)
        token_target = '/run/cell.token' if is_hd else env.get('TULSHE_IMAGE_TOKEN_FILE', '/run/image.token')
        require(token_target in mounts and mounts[token_target]['RW'] is False, 'The existing read-only private service token is required.')
        token = Path(mounts[token_target]['Source'])
        require(token.is_file() and not token.is_symlink() and token.stat().st_uid == os.getuid() and not token.stat().st_mode & 0o077 and 32 <= token.stat().st_size <= 4097,
                'An owner-private existing token file is required.')
        require(template['Config']['User'] == f'{os.getuid()}:{os.getgid()}' and os.getuid() != 0,
                'Run as the existing non-root runtime owner.')
        require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal') is True,
                'The canonical template must use an existing internal project network.')
        directory = (ROOT / '.data' / spec['directory']) if is_hd else (INSTALL_DIR / spec['directory'])
        runtime = private_directory(private_directory(directory) / 'cell')
        for name in (['attempts', 'home', 'hf', 'cache/xdg', 'cache/triton', 'cache/inductor'] if is_hd else ['requests']):
            private_directory(runtime / name)
        body = ctl.creation_body(key, template); body['Image'] = image
        body['Entrypoint'] = ['/usr/bin/python3']; body['WorkingDir'] = '/opt/tulshe'
        body['Labels'][OWNER_LABEL] = owner; body['Healthcheck'] = {'Test': ['NONE']}; body.pop('Volumes', None)
        body['ExposedPorts'] = {str(cell.upstream) + '/tcp': {}}
        selected = {'/runtime': (str(runtime), False), '/shared': (str(ctl.STATE / 'devices' / str(cell.device)), False),
                    token_target: (str(token), True), '/models/base' if is_hd else '/models': (str(self.checkpoint(key)), True)}
        env.update(PYTHONPATH='/opt/tulshe', CUDA_VISIBLE_DEVICES='0', NVIDIA_VISIBLE_DEVICES=str(cell.device),
            HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', PYTHONDONTWRITEBYTECODE='1')
        if is_hd:
            require('/broker' in mounts and mounts['/broker']['RW'] is False, 'The existing read-only decode broker mount is required.')
            uuid = env.get('TULSHE_VIDEO_720_GPU_UUID', '')
            require(re.fullmatch(r'GPU-[a-f0-9-]{36}', uuid), 'The existing exact physical-4 UUID is required.')
            selected['/broker'] = (mounts['/broker']['Source'], True)
            env.pop('TULSHE_VIDEO_720_GPU_UUID', None); env.pop('PYTORCH_CUDA_ALLOC_CONF', None)
            env.update(TULSHE_VIDEO_HD_GPU_UUID=uuid, TULSHE_VIDEO_HD_TOKEN_FILE=token_target, TULSHE_CELL_TOKEN_FILE=token_target,
                TULSHE_MEDIA_RUNTIME_DIGEST=image, TULSHE_RUNTIME_IMAGE_DIGEST=image,
                TULSHE_MEDIA_GPU_LOCK='/shared/gpu4.lock', TULSHE_DECODE_MODE='broker',
                TULSHE_DECODE_BROKER_SOCKET='/broker/broker.sock', TULSHE_DECODE_BROKER_TOKEN_FILE='/broker/token',
                PYTORCH_ALLOC_CONF='expandable_segments:True',
                TULSHE_VIDEO_HD_720_ENABLED='0', TULSHE_VIDEO_HD_1080_ENABLED='0', HOME='/runtime/home', HF_HOME='/runtime/hf')
            body['Cmd'] = ['-m', 'services.workers.media.native.video_hd_server', '--base-path', '/models/base',
                '--capability-id', spec['capability_id'], '--root', '/runtime/attempts', '--port', str(cell.upstream)]
        else:
            env.update(TULSHE_IMAGE_RUNTIME_DIGEST=image, TULSHE_IMAGE_GPU_LOCK='/shared/gpu0.lock', TULSHE_IMAGE_TOKEN_FILE=token_target)
            body['HostConfig'].update(Memory=64 * 1024**3, MemorySwap=64 * 1024**3)
            body['Cmd'] = ['-m', 'services.workers.image.server', '--model-path', '/models', '--root', '/runtime/requests',
                '--capability-id', spec['capability_id'], '--port', str(cell.upstream)]
        body['Env'] = [k + '=' + v for k, v in env.items()]
        body['HostConfig']['SecurityOpt'] = list(dict.fromkeys([*body['HostConfig'].get('SecurityOpt', []), 'no-new-privileges']))
        body['HostConfig']['Binds'] = None
        body['HostConfig']['Mounts'] = [{'Type': 'bind', 'Source': source, 'Target': target, 'ReadOnly': readonly,
            'BindOptions': {'Propagation': 'rprivate'}} for target, (source, readonly) in selected.items()]
        return body, directory, token

    def configuration(self, key, image, directory, token):
        spec = PROFILE_SPECS[key]; cell = ctl.CELLS[key]
        value = {'enabled': False, 'capability_id': spec['capability_id'], 'base_url': 'http://127.0.0.1:' + str(cell.port),
            'token_file': str(token), 'model_id': spec['model_id'], 'checkpoint_digest': spec['checkpoint_digest'], 'runtime_image_digest': image}
        if spec['kind'] == 'hd':
            value.update(schema_version='1.0.0', upstream_revision=hd.REVISION, release_id=hd.profile(spec['capability_id'])['release_id'],
                adapter_digest=hd.source_digest(), resource_pool_id='gpu-media', max_execution_seconds=hd.profile(spec['capability_id'])['execution_seconds'])
        else:
            value.update(ready=False, qualified=False, checkpoint_revision=spec['revision'], conditioning_adapter_digest=edit.source_digest())
        path = directory / 'runtime.json'
        if path.exists():
            require(not path.is_symlink() and not path.stat().st_mode & 0o077 and json.loads(path.read_text()) == value,
                    'An existing configuration differs; upgrades and approval changes require separate review.')
        else:
            ctl.private(path, value)

    def stage(self, keys=None):
        with ctl.exclusive():
            plan = self.plan(keys)
            if not plan['missing']:
                return {'already_installed': True, 'records': {}, 'installed_stopped': [], 'model_starts': 0, 'generation_calls': 0}
            before = inventory(self.docker); deployment = ctl.applied(self.docker)
            private_directory(INSTALL_DIR)
            require(not self.journal_path.is_symlink(), 'The installer journal cannot be a symlink.')
            require(not self.journal_path.exists() or (self.journal_path.is_file() and not self.journal_path.stat().st_mode & 0o077),
                    'The installer journal must be an owner-private regular file.')
            journal = json.loads(self.journal_path.read_text()) if self.journal_path.exists() else {
                'owner': secrets.token_hex(16), 'records': {}, 'intents': {}, 'builds': {}, 'phase': 'prepared'}
            require(re.fullmatch(r'[a-f0-9]{32}', str(journal.get('owner'))) and isinstance(journal.get('records'), dict), 'Invalid private installer journal.')
            for key in plan['missing']:
                row = self.docker.inspect(ctl.CELLS[key].name)
                require(not row or key in journal.get('intents', {}), 'An unknown optional canonical name already exists; never adopt it.')
                verify_snapshot(self.checkpoint(key), PROFILE_SPECS[key])
            updates = {}; new_ids = []
            for key in plan['missing']:
                spec = PROFILE_SPECS[key]; kind = spec['kind']; files = sources(kind)
                saved = journal['builds'].get(kind)
                require(not saved or saved['source_sha256'] == files, 'Source changed after saved staging intent; upgrades are not automatic.')
                if not saved or not saved.get('image'):
                    journal['builds'][kind] = {'source_sha256': files}; ctl.private(self.journal_path, journal)
                    image = self.builder(kind, files, journal)
                    require(re.fullmatch(r'sha256:[a-f0-9]{64}', str(image)), 'A pinned immutable source image is required.')
                    journal['builds'][kind]['image'] = image; ctl.private(self.journal_path, journal)
                image = journal['builds'][kind]['image']
                require(re.fullmatch(r'sha256:[a-f0-9]{64}', str(image)), 'A saved build must retain its immutable image identity.')
                template = self.docker.inspect(deployment['cells'][spec['template']]['id'])
                body, directory, token = self.body(key, template, image, journal['owner'])
                intent = {'body': body, 'body_sha256': digest(ctl.packed(body)), 'original_id': template['Id']}
                require(key not in journal['intents'] or journal['intents'][key] == intent, 'An original create intent changed; never recreate it.')
                journal['intents'][key] = intent; ctl.private(self.journal_path, journal)
                row = self.docker.inspect(ctl.CELLS[key].name)
                if not row:
                    require(key not in journal['records'], 'A recorded cell is missing; never silently recreate it.')
                    try:
                        ident = self.docker.create(ctl.CELLS[key].name, body)
                    except Exception:
                        observed = self.docker.inspect(ctl.CELLS[key].name)
                        if observed:
                            journal['records'][key] = attest_created(key, observed, body, journal['owner']); ctl.private(self.journal_path, journal)
                        raise
                    row = self.docker.inspect(ident); new_ids.append(ident)
                record = attest_created(key, row, body, journal['owner'])
                require(key not in journal['records'] or journal['records'][key] == record, 'The recorded stopped cell changed identity.')
                updates[key] = record; journal['records'][key] = record; ctl.private(self.journal_path, journal)
                self.configuration(key, image, directory, token)
            assert_preserved(before, inventory(self.docker), new_ids)
            publish(self.docker, updates, journal, self.journal_path)
            assert_preserved(before, inventory(self.docker), new_ids)
            return {'already_installed': False, 'records': updates, 'installed_stopped': list(updates),
                'model_starts': 0, 'generation_calls': 0, 'api_flags_changed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'stage'])
    parser.add_argument('--profile', action='append', choices=list(PROFILE_SPECS), dest='profiles')
    parser.add_argument('--cache-root', type=Path)
    args = parser.parse_args(); docker = ctl.Docker()
    try:
        installer = Installer(docker, args.cache_root)
        print(json.dumps(installer.plan(args.profiles) if args.action == 'plan' else installer.stage(args.profiles), indent=2))
    finally:
        docker.client.close()


if __name__ == '__main__':
    main()
