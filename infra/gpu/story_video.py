#!/usr/bin/env python3
"""Install one prebuilt prompt-video worker as an owned stopped physical4 cell.

Plan reads only. Stage never builds, downloads, starts a model, changes an API
flag or replaces an existing cell. Each capability keeps its own original
token, create intent and recoverable controller-publication journal.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from infra.gpu import advanced_media as shared, two_a100 as ctl, story_video_build as builder
from infra.gpu.ltx25 import private_read, private_directory, new_file, strict_json
from services.workers.media.native import story_video_spec as spec

TEMPLATE = 'wan'
LABEL = 'com.tulshe.story-video-installer'
JOURNAL_SCHEMA = 'stopped-story-video-install-v1'
WORKDIR = '/app'
DEFAULT_WEIGHTS = {
    'video-ltx25': ROOT.parent / '.cache/tulshe-models/LTX-2.5-49b093a3',
    'video-wan22': ROOT.parent / '.cache/tulshe-models/Wan2.2-TI2V-5B' / spec.PROFILES['video-wan22']['revision'],
}


def require(value, code):
    if not value:
        raise RuntimeError(code)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def effective_environment(requested, defaults):
    """Docker keeps request order, then appends missing immutable image keys."""
    for values in (requested, defaults):
        require(type(values) is list and all(type(item) is str and '=' in item for item in values)
                and len({item.split('=', 1)[0] for item in values}) == len(values),
                'STORY_INVALID_EFFECTIVE_ENVIRONMENT')
    keys = {item.split('=', 1)[0] for item in requested}
    return list(requested) + [item for item in defaults if item.split('=', 1)[0] not in keys]


class Installer:
    def __init__(self, docker, capability_id, weights_root=None, image_readiness=None):
        self.docker = docker
        self.p = spec.profile(capability_id)
        self.capability_id = capability_id
        self.key = self.p['controller_key']
        self.engine = self.p['engine']
        self.directory = ROOT / '.data/story-video' / self.engine
        self.checkpoint = Path(weights_root if weights_root is not None else DEFAULT_WEIGHTS[capability_id]).expanduser()
        require(self.checkpoint.is_absolute() and self.checkpoint.resolve() == self.checkpoint,
                'STORY_CANONICAL_MODEL_DIRECTORY')
        self.readiness_path = Path(image_readiness if image_readiness is not None else
                                   ROOT / ('.data/story-video-' + self.engine + '-image-readiness.json'))
        self.readiness_raw = private_read(self.readiness_path, 65536)
        self.readiness = self.readiness_record(self.readiness_raw)
        self.image = self.readiness['image_id']
        self.source = self.readiness['source_digest']
        self.journal_path = self.directory / 'stage.json'
        self.last_journal = None

    def readiness_record(self, raw):
        value = strict_json(raw)
        keys = {'schema_version', 'capability_id', 'image_id', 'base_image_id', 'source_digest',
                'upstream_git', 'checkpoint_digest', 'cpu_package_ready'}
        require(type(value) is dict and set(value) == keys
                and value['schema_version'] == 'story-video-image-readiness-v1', 'STORY_IMAGE_READINESS_SCHEMA')
        require(all(type(value[key]) is str and re.fullmatch('sha256:[a-f0-9]{64}', value[key])
                    for key in ('image_id', 'base_image_id')), 'STORY_IMAGE_READINESS_PIN')
        require(value['capability_id'] == self.capability_id
                and value['base_image_id'] == builder.BASE_IDS[self.capability_id]
                and type(value['source_digest']) is str and re.fullmatch('[a-f0-9]{64}', value['source_digest'])
                and value['upstream_git'] == self.p['native_source_revision']
                and value['checkpoint_digest'] == self.p['checkpoint_digest']
                and value['cpu_package_ready'] is True, 'STORY_IMAGE_READINESS_PIN')
        return value

    def image_metadata(self):
        ready = self.readiness
        require(spec.source_digest() == ready['source_digest'], 'STORY_SOURCE_CHANGED_FROM_BUILT_IMAGE')
        metadata = self.docker.call('GET', '/images/' + ready['image_id'] + '/json')
        config = metadata.get('Config', {})
        labels = config.get('Labels') or {}
        require(metadata.get('Id') == ready['image_id']
                and labels.get('com.tulshe.story.source_digest') == ready['source_digest']
                and labels.get('com.tulshe.story.base_image') == ready['base_image_id']
                and labels.get('com.tulshe.story.capability_id') == self.capability_id
                and config.get('Entrypoint') in (None, [])
                and config.get('Cmd') == builder.CPU_COMMAND[self.capability_id]
                and config.get('WorkingDir') == WORKDIR, 'STORY_PREBUILT_IMAGE_CHANGED')
        environment = config.get('Env') or []
        require(type(environment) is list and all(type(item) is str and '=' in item for item in environment)
                and len({item.split('=', 1)[0] for item in environment}) == len(environment)
                and config.get('Volumes') in (None, {}), 'STORY_IMAGE_DEFAULTS_OR_VOLUMES_CHANGED')
        return metadata

    def verify_checkpoint(self):
        path = self.checkpoint
        require(path.is_dir() and not path.is_symlink(), 'STORY_MODEL_DIRECTORY')
        manifest_path = path / 'snapshot-manifest.json'
        require(manifest_path.is_file() and not manifest_path.is_symlink(), 'STORY_MODEL_MANIFEST')
        descriptor = os.open(manifest_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
        seal = lambda value: tuple(getattr(value, key) for key in fields)
        with os.fdopen(descriptor, 'rb') as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and before.st_nlink == 1
                    and 0 < before.st_size <= 1024 * 1024, 'STORY_MODEL_MANIFEST')
            raw = stream.read(1024 * 1024 + 1)
            after = os.fstat(stream.fileno())
        require(seal(before) == seal(after) == seal(manifest_path.lstat()) and len(raw) == before.st_size,
                'STORY_MODEL_MANIFEST_CHANGED')
        manifest = strict_json(raw)
        require(manifest == spec.manifest(self.capability_id), 'STORY_EXACT_MODEL_MANIFEST_REQUIRED')
        for item in manifest['files']:
            file = path / item['path']
            require(file.resolve() == file and file.is_relative_to(path), 'STORY_MODEL_FILE_SCOPE')
            descriptor = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as stream:
                before = os.fstat(stream.fileno())
                require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid() and before.st_nlink == 1
                        and before.st_size == item['size_bytes'], 'STORY_EXACT_MODEL_FILE_REQUIRED')
                checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
                after = os.fstat(stream.fileno())
            require(seal(before) == seal(after) == seal(file.lstat()) and checksum == item['sha256'],
                    'STORY_MODEL_FILE_CHANGED')
        return manifest

    def configuration(self, token):
        return {'schema_version': '1.0.0', 'targets': {self.p['target']:
            spec.runtime_target(self.capability_id, self.image, token, enabled=False)}}

    def cell_body(self, template, token, owner, metadata):
        require(os.getuid() != 0 and template['Config'].get('User') in
                {str(os.getuid()), f'{os.getuid()}:{os.getgid()}'}, 'STORY_NONROOT_OWNER_REQUIRED')
        port = str(self.p['port'])
        python = builder.PYTHONS[self.capability_id]
        body = ctl.creation_body(self.key, template)
        body.update(Image=self.image, User=template['Config']['User'],
                    Entrypoint=[python, '-m', 'services.workers.media.native.story_video_server'],
                    Cmd=['--profile-file', '/run/profile.json', '--root', '/runtime', '--port', port],
                    WorkingDir=WORKDIR, ExposedPorts={port + '/tcp': {}}, Healthcheck={'Test': ['NONE']})
        body.pop('Volumes', None)
        defaults = metadata['Config']
        body['ExposedPorts'] = {**(defaults.get('ExposedPorts') or {}), port + '/tcp': {}}
        body['Labels'] = {**(defaults.get('Labels') or {}), **body['Labels']}
        body['Labels'].pop(shared.OWNER_LABEL, None)
        body['Labels'].pop('com.tulshe.ltx25-installer', None)
        body['Labels'].update({LABEL: owner, 'com.tulshe.story.source_digest': self.source,
                              'com.tulshe.story.base_image': self.readiness['base_image_id'],
                              'com.tulshe.story.capability_id': self.capability_id})
        keep = {'PATH', 'LD_LIBRARY_PATH', 'CUDA_HOME', 'CUDA_PATH', 'NVIDIA_REQUIRE_CUDA', 'LANG', 'LC_ALL', 'TZ'}
        env = {key: value for item in defaults.get('Env', []) for key, value in [item.split('=', 1)] if key in keep}
        env.update({key: value for item in template['Config'].get('Env', []) if '=' in item
                    for key, value in [item.split('=', 1)] if key in keep})
        # Omitting a default does not clear it: Docker would append it again.
        # Clear secret-bearing image defaults explicitly, before setting our
        # approved token-file paths. Benign omitted defaults retain Docker's
        # exact ordered inheritance and are checked in attest().
        for item in defaults.get('Env', []):
            key = item.split('=', 1)[0]
            if re.search(r'TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH|API_KEY|ACCESS_KEY|PRIVATE_KEY', key.upper()):
                env[key] = ''
        source_path = '/opt/ltx-src' if self.engine == 'ltx' else '/opt/wan-src'
        pythonpath = '/app:' + source_path
        if self.engine == 'ltx':
            pythonpath += ':' + source_path + '/packages/ltx-core/src:' + source_path + '/packages/ltx-pipelines/src'
        env.update(PYTHONPATH=pythonpath, CUDA_VISIBLE_DEVICES='0', NVIDIA_VISIBLE_DEVICES='4',
            NVIDIA_DRIVER_CAPABILITIES='compute,utility', TULSHE_RUNTIME_IMAGE_DIGEST=self.image,
            TULSHE_STORY_TOKEN_FILE='/run/service.token', TULSHE_MEDIA_GPU_LOCK='/shared/gpu4.lock',
            TULSHE_GPU_PROFILE='two-a100', TULSHE_STORY_PHYSICAL_DEVICE='4', TULSHE_STORY_RESOURCE_POOL_ID='gpu-media',
            TULSHE_DECODE_MODE='broker', TULSHE_DECODE_BROKER_SOCKET='/broker/broker.sock',
            TULSHE_DECODE_BROKER_TOKEN_FILE='/broker/token', TULSHE_DECODE_RUNTIME_FILE='/run/decode-runtime.json',
            HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', PYTHONDONTWRITEBYTECODE='1',
            OMP_NUM_THREADS='4', MKL_NUM_THREADS='4', OPENBLAS_NUM_THREADS='1', BLIS_NUM_THREADS='1', NUMEXPR_NUM_THREADS='1',
            TULSHE_TORCH_NUM_THREADS='4', TULSHE_TORCH_INTEROP_THREADS='2', TORCHINDUCTOR_COMPILE_THREADS='1', MAX_JOBS='2',
            TOKENIZERS_PARALLELISM='false', USER='tulshe-story-video', LOGNAME='tulshe-story-video',
            HOME='/runtime/home', HF_HOME='/runtime/hf', XDG_CACHE_HOME='/runtime/cache/xdg',
            TRITON_CACHE_DIR='/runtime/cache/triton', TORCHINDUCTOR_CACHE_DIR='/runtime/cache/inductor',
            TORCH_EXTENSIONS_DIR='/runtime/cache/torch_extensions')
        body['Env'] = [key + '=' + value for key, value in sorted(env.items())]
        selected = [m for m in template['Mounts'] if m['Destination'] in {'/broker', '/run/decode-runtime.json'}]
        borrowed = {m['Destination']: m for m in selected}
        require(len(selected) == 2 and set(borrowed) == {'/broker', '/run/decode-runtime.json'}
                and all(m['Type'] == 'bind' and m['RW'] is False for m in borrowed.values()),
                'STORY_EXACT_TEMPLATE_DECODE_MOUNTS_REQUIRED')
        mounts = {'/runtime': (str(self.directory / 'cell'), False),
                  '/shared': (str(ctl.STATE / 'devices/4'), False), '/models': (str(self.checkpoint), True),
                  '/run/service.token': (str(token), True), '/run/profile.json': (str(self.directory / 'profile.json'), True)}
        mounts.update({destination: (mount['Source'], True) for destination, mount in borrowed.items()})
        host = body['HostConfig']
        host.update(Memory=192 * 1024**3, MemorySwap=192 * 1024**3, NanoCpus=8 * 10**9,
            CpuPeriod=0, CpuQuota=0, PidsLimit=512, Binds=None, ReadonlyRootfs=True, Privileged=False,
            CapDrop=['ALL'], CapAdd=None, Devices=[], PortBindings={},
            RestartPolicy={'Name': 'no', 'MaximumRetryCount': 0}, AutoRemove=False, ShmSize=4 * 1024**3,
            Tmpfs={'/tmp': 'rw,nosuid,size=2g'})
        host['SecurityOpt'] = list(dict.fromkeys([*host.get('SecurityOpt', []), 'no-new-privileges']))
        host['Mounts'] = [{'Type': 'bind', 'Source': source, 'Target': target, 'ReadOnly': readonly,
                          'BindOptions': {'Propagation': 'rprivate'}} for target, (source, readonly) in mounts.items()]
        return body

    def attest(self, row, body, owner):
        require(row and row['Name'] == '/' + ctl.CELLS[self.key].name and row['Image'] == self.image
                and row['State']['Running'] is False and row['Config'].get('Labels', {}).get(LABEL) == owner,
                'STORY_OWNED_STOPPED_IDENTITY_REQUIRED')
        for field in ('User', 'Cmd', 'Entrypoint', 'WorkingDir', 'Labels', 'Hostname', 'ExposedPorts'):
            require(row['Config'].get(field) == body.get(field), 'STORY_CREATED_CONFIGURATION_CHANGED')
        image_defaults = self.image_metadata()['Config'].get('Env') or []
        require(row['Config'].get('Env') == effective_environment(body.get('Env') or [], image_defaults),
                'STORY_CREATED_CONFIGURATION_CHANGED')
        expected = {m['Target']: (m['Source'], not m['ReadOnly']) for m in body['HostConfig']['Mounts']}
        actual = {m['Destination']: (m['Source'], m['RW']) for m in row['Mounts']}
        require(len(row['Mounts']) == len(expected) and actual == expected
                and all(m['Type'] == 'bind' for m in row['Mounts']), 'STORY_EXACT_MODEL_TOKEN_RUNTIME_MOUNTS_REQUIRED')
        for field in ('Memory', 'MemorySwap', 'NanoCpus', 'CpuPeriod', 'CpuQuota', 'PidsLimit', 'ReadonlyRootfs',
                      'Privileged', 'CapDrop', 'CapAdd', 'Devices', 'PortBindings', 'RestartPolicy', 'AutoRemove',
                      'SecurityOpt', 'NetworkMode', 'DeviceRequests', 'ShmSize', 'Tmpfs'):
            require(row['HostConfig'].get(field) == body['HostConfig'].get(field),
                    'STORY_CREATED_RESOURCE_OR_ISOLATION_CHANGED')
        record = {'id': row['Id'], 'image': self.image, 'original_id': body['Labels']['com.tulshe.two-a100-original'],
                  'original_name': ctl.CELLS[TEMPLATE].name, 'assigned_device': ctl.CELLS[self.key].device, 'fingerprint': ctl.fingerprint(row)}
        ctl.attest_clone(self.key, row, record)
        return record

    def plan(self):
        self.current_readiness()
        expected = ('tulshe-story-' + self.engine + '-gpu4', 4, self.p['port'], self.p['port'],
                    73728 if self.engine == 'ltx' else 49152, 1200)
        cell = ctl.CELLS[self.key]
        require(self.key in ctl.OPTIONAL_CELLS and
                (cell.name, cell.device, cell.port, cell.upstream, cell.free_mib, cell.startup_seconds) == expected,
                'STORY_REVIEWED_CONTROLLER_PROFILE_REQUIRED')
        deployment = ctl.applied(self.docker)
        ctl.layout()
        self.image_metadata()
        require(TEMPLATE in deployment['cells'], 'STORY_EXISTING_WAN_TEMPLATE_REQUIRED')
        template = self.docker.inspect(deployment['cells'][TEMPLATE]['id'])
        ctl.attest_clone(TEMPLATE, template, deployment['cells'][TEMPLATE])
        require(self.docker.network(template['HostConfig']['NetworkMode']).get('Internal') is True,
                'STORY_INTERNAL_TEMPLATE_NETWORK_REQUIRED')
        self.verify_checkpoint()
        return {'profile': self.key, 'capability_id': self.capability_id,
                'already_installed': self.key in deployment['cells'], 'image': self.image,
                'source_digest': self.source, 'base_image': self.readiness['base_image_id'],
                'checkpoint': str(self.checkpoint), 'physical_gpu': 4, 'port': self.p['port'],
                'model_starts': 0, 'generation_calls': 0, 'build_calls': 0}

    def current_readiness(self):
        require(private_read(self.readiness_path,65536)==self.readiness_raw,'STORY_IMAGE_READINESS_CHANGED')
        require(self.readiness_record(self.readiness_raw)==self.readiness,'STORY_IMAGE_READINESS_CHANGED')

    def save(self,journal):
        if self.last_journal is None:
            require(not self.journal_path.exists() and not self.journal_path.is_symlink(),'STORY_UNKNOWN_JOURNAL')
            new_file(self.journal_path,ctl.packed(journal)+b'\n')
        else:
            require(private_read(self.journal_path)==self.last_journal,'STORY_JOURNAL_CAS_CHANGED')
            ctl.private(self.journal_path,journal)
        self.last_journal=private_read(self.journal_path)

    def load(self):
        private_directory(self.directory.parent)
        private_directory(self.directory)
        if not self.journal_path.exists():
            require(not self.journal_path.is_symlink() and not list(self.directory.iterdir()),'STORY_UNKNOWN_INSTALLER_STATE')
            journal={'schema_version':JOURNAL_SCHEMA,'profile':self.key,'image':self.image,'source_digest':self.source,
                     'readiness_sha256':digest(self.readiness_raw),
                     'owner':secrets.token_hex(16),'phase':'prepared','intents':{},'records':{},'token_sha256':None}
            self.save(journal)
        else:
            self.last_journal=private_read(self.journal_path);journal=strict_json(self.last_journal)
        require(type(journal)is dict and set(journal)<= {'schema_version','profile','image','source_digest','readiness_sha256','owner','phase',
            'intents','records','token_sha256','publication'} and set(journal)>={'schema_version','profile','image','source_digest','readiness_sha256',
            'owner','phase','intents','records','token_sha256'} and journal['schema_version']==JOURNAL_SCHEMA
            and journal['profile']==self.key and journal['image']==self.image and journal['source_digest']==self.source
            and journal['readiness_sha256']==digest(self.readiness_raw)
            and re.fullmatch('[a-f0-9]{32}',str(journal['owner'])) and type(journal['intents'])is dict
            and type(journal['records'])is dict and not set(journal['intents'])-{self.key} and not set(journal['records'])-{self.key}
            and type(journal['phase'])is str and journal['phase']in{'prepared','publication_prepared','published'}
            and(journal['token_sha256']is None or(type(journal['token_sha256'])is str
                 and re.fullmatch('[a-f0-9]{64}',journal['token_sha256']))), 'STORY_JOURNAL_SCOPE_CHANGED')
        if 'publication'in journal:
            publication=journal['publication']
            require(type(publication)is dict and set(publication)=={'old_applied_sha256','old_layout_sha256','new_applied','new_layout'}
                    and all(type(publication[k])is str and re.fullmatch('[a-f0-9]{64}',publication[k])
                            for k in('old_applied_sha256','old_layout_sha256'))
                    and type(publication['new_applied'])is dict and type(publication['new_layout'])is dict,
                    'STORY_PUBLICATION_JOURNAL_CHANGED')
        require(journal['phase']=='prepared' or 'publication'in journal,'STORY_MISSING_PUBLICATION_JOURNAL')
        require(set(p.name for p in self.directory.iterdir())<={'stage.json','service.token','cell','runtime.json','profile.json'},'STORY_UNKNOWN_INSTALLER_ENTRY')
        return journal

    def token(self,journal):
        path=self.directory/'service.token'
        if path.exists()or path.is_symlink():
            raw=private_read(path,4096)
            require(journal['token_sha256']==digest(raw),'STORY_TOKEN_CHANGED_OR_UNOWNED')
        else:
            require(not journal['intents'] and not journal['records'],'STORY_ORIGINAL_TOKEN_MISSING')
            raw=secrets.token_urlsafe(48).encode()+b'\n'
            journal['token_sha256']=digest(raw);self.save(journal)
            new_file(path,raw)
        value=raw.decode('ascii').strip()
        require(32<=len(value)<=4096 and all(33<=ord(c)<=126 for c in value),'STORY_PRIVATE_TOKEN_INVALID')
        return path

    def runtime(self):
        runtime=private_directory(self.directory/'cell')
        for relative in ('requests','home','hf','cache','cache/xdg','cache/triton','cache/inductor','cache/torch_extensions'):
            private_directory(runtime/relative)

    def config(self,token):
        for filename,value in [('profile.json',spec.launch_profile(self.capability_id)),('runtime.json',self.configuration(token))]:
            path=self.directory/filename
            if path.exists()or path.is_symlink():require(strict_json(private_read(path))==value,'STORY_DISABLED_CONFIGURATION_CHANGED')
            else:new_file(path,ctl.packed(value)+b'\n')

    def resume_publication(self,journal,record):
        """Finish only a recognized byte-exact prefix of the frozen publication."""
        publication=journal['publication']
        new_layout=ctl.packed(publication['new_layout'])+b'\n'
        new_applied=ctl.packed(publication['new_applied'])+b'\n'
        require(publication['new_applied'].get('cells',{}).get(self.key)==record
                and self.key in publication['new_layout'].get('groups',{}).get(str(ctl.CELLS[self.key].device),[])
                and publication['new_applied'].get('layout_sha256')==digest(new_layout),
                'STORY_PREPARED_PUBLICATION_BINDING_CHANGED')
        layout_path,applied_path=ctl.LAYOUT,ctl.STATE/'applied.json'
        current_layout,current_applied=layout_path.read_bytes(),applied_path.read_bytes()
        layout_old=digest(current_layout)==publication['old_layout_sha256']
        applied_old=digest(current_applied)==publication['old_applied_sha256']
        layout_new=current_layout==new_layout;applied_new=current_applied==new_applied
        require((layout_old and applied_old)or(layout_new and applied_old)or(layout_new and applied_new),
                'STORY_PREPARED_PUBLICATION_STATE_CHANGED')
        require(private_read(self.journal_path)==self.last_journal,'STORY_JOURNAL_CAS_CHANGED')
        if not layout_new:
            require(layout_path.read_bytes()==current_layout and applied_path.read_bytes()==current_applied,
                    'STORY_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(layout_path,publication['new_layout'])
        if not applied_new:
            require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==current_applied,
                    'STORY_PREPARED_PUBLICATION_STATE_CHANGED')
            ctl.private(applied_path,publication['new_applied'])
        require(layout_path.read_bytes()==new_layout and applied_path.read_bytes()==new_applied,
                'STORY_PREPARED_PUBLICATION_STATE_CHANGED')
        ctl.layout();ctl.applied(self.docker)
        journal['phase']='published';self.save(journal)

    def stage(self):
        with ctl.exclusive():
            proposed=self.plan();before=shared.inventory(self.docker);deployed=ctl.applied(self.docker)
            template=self.docker.inspect(deployed['cells'][TEMPLATE]['id'])
            existing=self.docker.inspect(ctl.CELLS[self.key].name)
            require(not existing or self.journal_path.exists(),'STORY_UNKNOWN_CANONICAL_NAME')
            journal=self.load();token=self.token(journal);self.runtime();self.config(token)
            self.current_readiness();metadata=self.image_metadata()
            body=self.cell_body(template,token,journal['owner'],metadata)
            intent={'body':body,'body_sha256':digest(ctl.packed(body)),'token_sha256':journal['token_sha256']}
            require(not journal['intents']or journal['intents'].get(self.key)==intent,'STORY_ORIGINAL_CREATE_INTENT_CHANGED')
            require(not existing or self.key in journal['intents'],'STORY_UNOWNED_CANONICAL_NAME')
            if proposed['already_installed']:
                require(self.key in journal['records'] and existing and deployed['cells'][self.key]==journal['records'][self.key],
                        'STORY_INSTALLED_OWNER_JOURNAL_REQUIRED')
            journal['intents'][self.key]=intent;self.save(journal)
            new_ids=[]
            if existing is None:
                require(self.key not in journal['records'],'STORY_RECORDED_CELL_MISSING')
                try:created=self.docker.create(ctl.CELLS[self.key].name,body)
                except Exception:
                    observed=self.docker.inspect(ctl.CELLS[self.key].name)
                    if observed:
                        journal['records'][self.key]=self.attest(observed,body,journal['owner']);self.save(journal)
                    raise
                existing=self.docker.inspect(created);new_ids.append(created)
            record=self.attest(existing,body,journal['owner'])
            require(self.key not in journal['records']or journal['records'][self.key]==record,'STORY_ORIGINAL_STOPPED_IDENTITY_CHANGED')
            journal['records'][self.key]=record;self.save(journal);self.config(token)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            if journal['phase']=='publication_prepared':
                self.resume_publication(journal,record)
            elif proposed['already_installed']:
                require(journal['phase']=='published','STORY_UNFINISHED_INSTALLER_JOURNAL')
            else:
                require(private_read(self.journal_path)==self.last_journal,'STORY_JOURNAL_CAS_CHANGED')
                shared.publish(self.docker,{self.key:record},journal,self.journal_path)
                self.last_journal=private_read(self.journal_path)
            shared.assert_preserved(before,shared.inventory(self.docker),new_ids)
            return {'already_installed':proposed['already_installed'],'installed_stopped':[record['id']],
                    'physical_gpu':ctl.CELLS[self.key].device,'enabled':False,'model_starts':0,'generation_calls':0,'build_calls':0,
                    'api_flags_changed':False}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['plan', 'stage'])
    parser.add_argument('--capability', required=True, choices=sorted(spec.PROFILES))
    parser.add_argument('--weights-root', type=Path)
    parser.add_argument('--image-readiness', type=Path)
    args = parser.parse_args()
    docker = ctl.Docker()
    try:
        installer = Installer(docker, args.capability, args.weights_root, args.image_readiness)
        print(json.dumps(installer.plan() if args.action == 'plan' else installer.stage(), indent=2))
    finally:
        docker.client.close()


if __name__ == '__main__':
    main()
