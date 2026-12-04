"""Stage one stopped Bengali cold cell from an already verified local image.

No downloads, builds, starts/stops, renames, removals, flags or inference. Root
builds the dependency/runtime image separately, then supplies its immutable ID.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import two_a100 as ctl, advanced_media as shared
from services.workers.media.native import maya as native

KEY = 'speech-bengali'
DIRECTORY = ROOT / '.data/maya-bn'
LABEL = 'com.tulshe.maya.installer'


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def packaged_assets():
    return native.approved_assets(json.loads((ROOT / 'services/workers/media/native/maya_assets.json').read_text()))


def source_context(destination):
    """Create a new, closed offline build context; no Docker or model access."""
    destination = Path(destination)
    require(destination.is_absolute() and not destination.exists() and not destination.is_symlink(),
            'Use a new absolute owner-private build context directory.')
    before = native.source_digest()
    destination.mkdir(mode=0o700)
    for name in native.SOURCE_FILES:
        original = ROOT / name
        require(original.is_file() and not original.is_symlink() and original.resolve().is_relative_to(ROOT.resolve()),
                'The complete regular local source closure is required.')
        target = destination / name
        cursor = destination
        for part in Path(name).parts[:-1]:
            cursor = cursor / part
            cursor.mkdir(exist_ok=True, mode=0o700)
        shutil.copyfile(original, target)
        target.chmod(0o600)
    copied = native.digest({name: hashlib.sha256((destination / name).read_bytes()).hexdigest()
                            for name in native.SOURCE_FILES})
    require(before == copied == native.source_digest(), 'Source changed during preparation; do not build this context.')
    return {'context': str(destination), 'source_digest': before, 'packages_image_digest': native.PACKAGE_IMAGE,
            'wheel_manifest_sha256': native.WHEEL_SHA256, 'model_starts': 0, 'generation_calls': 0}


def cell_body(template, image, image_metadata, roots, owner):
    mounts = {row['Destination']: row for row in template['Mounts']}
    old_env = dict(row.split('=', 1) for row in template['Config'].get('Env', []) if '=' in row)
    require('/broker' in mounts and not mounts['/broker']['RW'], 'The read-only decoder broker mount is required.')
    token_target = old_env.get('TULSHE_CELL_TOKEN_FILE', '/run/cell.token')
    require(token_target in mounts and not mounts[token_target]['RW'], 'The existing read-only service token is required.')
    token = Path(mounts[token_target]['Source'])
    secret = native.read_private(token, 4096).decode('ascii').strip()
    require(32 <= len(secret) <= 4096 and all(33 <= ord(c) <= 126 for c in secret),
            'The existing token must be bounded printable private authentication material.')
    require(template['Config']['User'] == f'{os.getuid()}:{os.getgid()}' and os.getuid() != 0,
            'Use the existing non-root runtime owner.')
    uuid = old_env.get('TULSHE_VIDEO_720_GPU_UUID')
    require(re.fullmatch(r'GPU-[a-f0-9-]{36}', str(uuid)), 'The canonical physical-4 UUID is required.')
    runtime = shared.private_directory(shared.private_directory(DIRECTORY) / 'cell')
    for name in ('attempts', 'home', 'hf', 'cache/xdg', 'cache/triton', 'cache/inductor'):
        shared.private_directory(runtime / name)
    assets_path = DIRECTORY / 'assets.json'
    assets = packaged_assets()
    if assets_path.exists():
        require(json.loads(native.read_private(assets_path, 2 * 1024**2)) == assets, 'Existing approved assets changed.')
    else:
        ctl.private(assets_path, assets)
    body = ctl.creation_body(KEY, template)
    body.update(Image=image, Entrypoint=['python'], WorkingDir='/opt/tulshe',
                Cmd=['-m', 'services.workers.media.native.maya_server', '--root', '/runtime/attempts',
                     '--port', str(native.PORT)], ExposedPorts={str(native.PORT) + '/tcp': {}})
    body['Labels'] = {**(image_metadata['Config'].get('Labels') or {}), **body['Labels'], LABEL: owner}
    body['Healthcheck'] = {'Test': ['NONE']}
    body.pop('Volumes', None)
    env = dict(row.split('=', 1) for row in image_metadata['Config'].get('Env', []) if '=' in row)
    env.update(PYTHONPATH='/opt/tulshe', CUDA_VISIBLE_DEVICES='0', NVIDIA_VISIBLE_DEVICES='4',
               TULSHE_MEDIA_RUNTIME_DIGEST=image, TULSHE_RUNTIME_IMAGE_DIGEST=image,
               TULSHE_MEDIA_GPU_LOCK='/shared/gpu4.lock', TULSHE_MAYA_GPU_UUID=uuid,
               TULSHE_MAYA_TOKEN_FILE='/run/cell.token', TULSHE_CELL_TOKEN_FILE='/run/cell.token',
               TULSHE_DECODE_MODE='broker', TULSHE_DECODE_BROKER_SOCKET='/broker/broker.sock',
               TULSHE_DECODE_BROKER_TOKEN_FILE='/broker/token', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               MAYA3_BACKBONE_FROM_CONFIG='1', PYTHONDONTWRITEBYTECODE='1', HOME='/runtime/home', HF_HOME='/runtime/hf',
               TRITON_CACHE_DIR='/runtime/cache/triton', TORCHINDUCTOR_CACHE_DIR='/runtime/cache/inductor',
               XDG_CACHE_HOME='/runtime/cache/xdg', TOKENIZERS_PARALLELISM='false',
               OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', BLIS_NUM_THREADS='1',
               NUMEXPR_NUM_THREADS='1', TORCHINDUCTOR_COMPILE_THREADS='1', MAX_JOBS='2')
    body['Env'] = [key + '=' + value for key, value in sorted(env.items())]
    selected = {'/runtime': (str(runtime), False), '/shared': (str(ctl.STATE / 'devices/4'), False),
                '/run/cell.token': (str(token), True), '/run/maya-assets.json': (str(assets_path), True),
                '/broker': (mounts['/broker']['Source'], True)}
    selected.update({'/models/' + key: (str(path), True) for key, path in roots.items()})
    host = body['HostConfig']
    host.update(Memory=64 * 1024**3, MemorySwap=64 * 1024**3, PidsLimit=512, Binds=None)
    host['SecurityOpt'] = list(dict.fromkeys([*host.get('SecurityOpt', []), 'no-new-privileges']))
    host['Mounts'] = [{'Type': 'bind', 'Source': source, 'Target': target, 'ReadOnly': readonly,
                      'BindOptions': {'Propagation': 'rprivate'}} for target, (source, readonly) in selected.items()]
    return body, token, assets_path


def configuration(image, token, assets_path, wheel_sha):
    return {'schema_version': '1.0.0', 'enabled': False, 'base_url': 'http://127.0.0.1:' + str(native.PORT),
            'token_file': str(token), 'assets_file': str(assets_path), 'capability_id': native.CAPABILITY,
            'model_id': native.MODEL, 'release_id': native.RELEASE, 'upstream_revision': native.REVISION,
            'runtime_image_digest': image, 'adapter_digest': native.source_digest(),
            'wheel_manifest_sha256': wheel_sha, 'resource_pool_id': 'gpu-media',
            'max_execution_seconds': native.EXECUTION_SECONDS, **native.asset_pins(packaged_assets())}


def attest(row, body, owner):
    require(row and row['Name'] == '/' + ctl.CELLS[KEY].name and not row['State']['Running']
            and row['Image'] == body['Image'] and row['Config'].get('Labels', {}).get(LABEL) == owner,
            'Only the exact owned stopped Maya cell can be reconciled.')
    for key in ('Env', 'Cmd', 'Entrypoint', 'WorkingDir', 'User', 'Labels', 'Hostname'):
        require(row['Config'].get(key) == body.get(key), 'The stopped Maya configuration changed.')
    actual = {item['Destination']: (item['Source'], item['RW']) for item in row['Mounts']}
    expected = {item['Target']: (item['Source'], not item.get('ReadOnly', False)) for item in body['HostConfig']['Mounts']}
    require(actual == expected, 'The Maya model/source/identity/broker mounts changed.')
    for key in ('Memory', 'MemorySwap', 'PidsLimit', 'SecurityOpt'):
        require(row['HostConfig'].get(key) == body['HostConfig'].get(key), 'The Maya resource/isolation bounds changed.')
    record = {'id': row['Id'], 'image': row['Image'],
              'original_id': body['Labels']['com.tulshe.two-a100-original'],
              'original_name': ctl.CELLS['video720'].name, 'assigned_device': 4, 'fingerprint': ctl.fingerprint(row)}
    ctl.attest_clone(KEY, row, record)
    return record


def plan(docker):
    deployed = ctl.applied(docker)
    ctl.layout()
    require(KEY in ctl.OPTIONAL_CELLS and ctl.CELLS[KEY].device == 4 and ctl.CELLS[KEY].port == native.PORT,
            'Install the reviewed Maya controller source first.')
    return {'profile': KEY, 'physical_gpu': 4, 'port': native.PORT,
            'already_installed': KEY in deployed['cells'], 'generation_calls': 0, 'model_starts': 0,
            'missing_runtime_image_is_not_an_available_capability': True}


def stage(docker, image, roots, wheel_sha):
    with ctl.exclusive():
        proposed = plan(docker)
        if proposed['already_installed']:
            return proposed
        require(type(image) is str and image.startswith('sha256:') and native.sha(image[7:]) and wheel_sha == native.WHEEL_SHA256,
                'Supply actual immutable runtime and wheel digests; placeholders are not approvals.')
        metadata = docker.call('GET', '/images/' + image + '/json')
        require(metadata.get('Id') == image and metadata.get('Config', {}).get('Labels', {}).get('com.tulshe.maya.source_digest') == native.source_digest()
                and metadata['Config']['Labels'].get('com.tulshe.maya.packages_image') == native.PACKAGE_IMAGE
                and metadata['Config']['Labels'].get('com.tulshe.maya.wheel_manifest_sha256') == wheel_sha,
                'The exact closed-source local runtime image and actual wheel manifest must already exist.')
        native.verify_assets(packaged_assets(), roots)
        before = shared.inventory(docker)
        deployed = ctl.applied(docker)
        template = docker.inspect(deployed['cells']['video720']['id'])
        require(docker.network(template['HostConfig']['NetworkMode']).get('Internal') is True, 'Internal project network required.')
        shared.private_directory(DIRECTORY)
        journal_path = DIRECTORY / 'stage.json'
        journal = (json.loads(native.read_private(journal_path, 2 * 1024**2)) if journal_path.exists()
                   else {'owner': secrets.token_hex(16), 'records': {}, 'intents': {}, 'phase': 'prepared'})
        require(type(journal) is dict and set(journal) >= {'owner', 'records', 'intents', 'phase'}
                and type(journal['owner']) is str and re.fullmatch('[a-f0-9]{32}', journal['owner'])
                and type(journal['records']) is dict and not set(journal['records']) - {KEY}
                and type(journal['intents']) is dict and not set(journal['intents']) - {KEY},
                'Private owner journal required.')
        body, token, assets_path = cell_body(template, image, metadata, roots, journal['owner'])
        intent = {'body': body, 'body_sha256': native.digest(body)}
        require(not journal['intents'] or journal['intents'].get(KEY) == intent, 'A prior create intent changed; do not replay it.')
        row = docker.inspect(ctl.CELLS[KEY].name)
        require(not row or KEY in journal['intents'], 'Never adopt an unrecognized canonical cell name.')
        journal['intents'][KEY] = intent
        ctl.private(journal_path, journal)
        new_ids = []
        if not row:
            require(KEY not in journal['records'], 'A recorded cell disappeared; never recreate it silently.')
            try:
                created = docker.create(ctl.CELLS[KEY].name, body)
            except Exception:
                observed = docker.inspect(ctl.CELLS[KEY].name)
                if observed:
                    journal['records'][KEY] = attest(observed, body, journal['owner'])
                    ctl.private(journal_path, journal)
                raise
            row = docker.inspect(created)
            new_ids.append(created)
        record = attest(row, body, journal['owner'])
        require(KEY not in journal['records'] or journal['records'][KEY] == record, 'Owned stopped identity changed.')
        journal['records'][KEY] = record
        ctl.private(journal_path, journal)
        cfg = configuration(image, token, assets_path, wheel_sha)
        path = DIRECTORY / 'runtime.json'
        if path.exists():
            require(json.loads(native.read_private(path)) == cfg, 'Existing approval/configuration differs; no upgrades.')
        else:
            ctl.private(path, cfg)
        shared.assert_preserved(before, shared.inventory(docker), new_ids)
        shared.publish(docker, {KEY: record}, journal, journal_path)
        return {'installed_stopped': [record['id']], 'generation_calls': 0, 'model_starts': 0, 'enabled': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['context', 'plan', 'stage'])
    parser.add_argument('--output', type=Path)
    parser.add_argument('--runtime-image')
    parser.add_argument('--wheel-sha256')
    parser.add_argument('--model-root', type=Path)
    parser.add_argument('--mimi-root', type=Path)
    parser.add_argument('--code-root', type=Path)
    args = parser.parse_args()
    if args.action == 'context':
        require(args.output is not None, 'Supply a new private --output directory.')
        print(json.dumps(source_context(args.output), indent=2))
        return
    docker = ctl.Docker()
    result = plan(docker) if args.action == 'plan' else stage(docker, args.runtime_image,
             {'model': args.model_root, 'mimi': args.mimi_root, 'code': args.code_root}, args.wheel_sha256)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
