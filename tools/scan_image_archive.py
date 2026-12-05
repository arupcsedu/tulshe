#!/usr/bin/env python3
"""Bounded, read-only Docker-save/OCI scanner; never extracts or runs images."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tarfile
from urllib.parse import urlsplit

SCHEMA = 'gpu-image-archive-scan-v1'
SHA = re.compile(r'[0-9a-f]{64}\Z')
SAFE_ENV_VALUES = {'', '0', '1', 'true', 'false', 'yes', 'no', 'none', 'null', 'off', 'disabled'}
TOKEN_PATTERNS = (
    re.compile(r'(?<![A-Za-z0-9])hf_[A-Za-z0-9]{24,}'),
    re.compile(r'(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{20,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{20,}'),
    re.compile(r'(?<![A-Z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])'),
    re.compile(r'(?<![A-Za-z0-9])sk-(?:proj-)?[A-Za-z0-9_-]{24,}'),
)
AUTH_URL = re.compile(r'https?://[^/\s:@]+:[^/\s@]+@', re.I)
ASSIGNMENT = re.compile(r'\b([A-Za-z_][A-Za-z_0-9]*)\s*=\s*([^\s;]+)', re.I)
PRIVATE_PEM = re.compile(rb'-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----')
WEIGHT_SUFFIXES = ('.safetensors', '.ckpt', '.gguf', '.pt', '.pth', '.bin', '.onnx', '.h5', '.hdf5', '.msgpack', '.pb', '.npz')
OCI_MANIFEST = {'application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json'}
OCI_INDEX = {'application/vnd.oci.image.index.v1+json', 'application/vnd.docker.distribution.manifest.list.v2+json'}
OCI_CONFIG = {'application/vnd.oci.image.config.v1+json', 'application/vnd.docker.container.image.v1+json'}
OCI_LAYER = {'application/vnd.oci.image.layer.v1.tar', 'application/vnd.docker.image.rootfs.diff.tar'}
OCI_GZIP = {'application/vnd.oci.image.layer.v1.tar+gzip', 'application/vnd.docker.image.rootfs.diff.tar.gzip'}


class ScanError(Exception):
    """Only static codes, never archive-controlled values, leave this module."""


@dataclass(frozen=True)
class Limits:
    archive_bytes: int = 2 * 1024**4
    outer_tar_bytes: int = 4 * 1024**4
    layer_bytes: int = 1024**4
    all_layer_bytes: int = 8 * 1024**4
    outer_members: int = 100_000
    layer_members: int = 2_000_000
    all_layer_members: int = 4_000_000
    metadata_bytes: int = 8 * 1024**2
    all_metadata_bytes: int = 128 * 1024**2
    path_bytes: int = 4096
    all_outer_path_bytes: int = 16 * 1024**2
    json_nodes: int = 1_000_000
    json_depth: int = 64
    findings: int = 10_000
    read_bytes: int = 8 * 1024**2
    prefix_bytes: int = 8192
    weight_bytes: int = 64 * 1024**2
    fixture_weight_bytes: int = 8 * 1024**2
    image_count: int = 1024
    manifest_depth: int = 8
    tar_extension_depth: int = 8


def need(ok, code):
    if not ok:
        raise ScanError(code)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def path_name(name, limit, *, linux_layer=False):
    need(type(name) is str and '\0' not in name and (linux_layer or '\\' not in name) and len(name.encode('utf-8')) <= limit,
         'UNSAFE_OR_LONG_MEMBER_NAME')
    while name.startswith('./'):
        name = name[2:]
    need(not name.startswith('/') and not re.match(r'^[A-Za-z]:', name)
         and all(part != '..' for part in name.split('/')), 'TRAVERSAL_MEMBER_NAME')
    return '/'.join(part for part in name.split('/') if part and part != '.')


def strict_json(raw):
    def pairs(items):
        out = {}
        for key, item in items:
            need(key not in out, 'DUPLICATE_JSON_KEY')
            out[key] = item
        return out
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ScanError('NONFINITE_JSON')))
    except (ValueError, UnicodeError, RecursionError):
        raise ScanError('INVALID_JSON') from None


def reviewed_public_files(path):
    if path is None:
        return {'sha256': None, 'archive_sha256': None, 'entries': []}
    path = Path(path).absolute()
    need(path.resolve() == path, 'PUBLIC_REVIEW_SYMLINK')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as source:
        before = os.fstat(source.fileno())
        need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_uid == os.getuid()
             and not before.st_mode & 0o022 and 0 < before.st_size <= 1024**2, 'PUBLIC_REVIEW_FILE')
        raw = source.read(1024**2 + 1)
        need(len(raw) == before.st_size and file_identity(before) == file_identity(os.fstat(source.fileno()))
             == file_identity(path.lstat()), 'PUBLIC_REVIEW_CHANGED')
    obj = strict_json(raw)
    need(type(obj) is dict and set(obj) == {'schema_version', 'reviewed', 'archive_sha256', 'provenance_sha256', 'entries'}
         and obj['schema_version'] == 'reviewed-public-image-files-v1' and obj['reviewed'] is True
         and type(obj['archive_sha256']) is str and SHA.fullmatch(obj['archive_sha256'])
         and obj['archive_sha256'] != '0' * 64, 'PUBLIC_REVIEW_SCHEMA')
    need(type(obj['entries']) is list and 0 < len(obj['entries']) <= 512, 'PUBLIC_REVIEW_ENTRIES')
    provenance_path = path.parent / 'public-image-provenance-v1.json'
    need(provenance_path.resolve() == provenance_path, 'PUBLIC_PROVENANCE_SYMLINK')
    fd = os.open(provenance_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as source:
        before = os.fstat(source.fileno())
        need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_uid == os.getuid()
             and not before.st_mode & 0o022 and 0 < before.st_size <= 4 * 1024**2, 'PUBLIC_PROVENANCE_FILE')
        evidence_bytes = source.read(4 * 1024**2 + 1)
        need(len(evidence_bytes) == before.st_size and file_identity(before) == file_identity(os.fstat(source.fileno()))
             == file_identity(provenance_path.lstat()), 'PUBLIC_PROVENANCE_CHANGED')
    need(sha(evidence_bytes) == obj['provenance_sha256'], 'PUBLIC_PROVENANCE_SHA256')
    layers, source_files = public_evidence(strict_json(evidence_bytes), obj['archive_sha256'])
    seen, keys = set(), set()
    for row in obj['entries']:
        need(type(row) is dict and set(row) == {'id', 'relative_path', 'kind', 'sha256', 'link_target_sha256', 'size_bytes', 'codes', 'layer_diff_id', 'provenance'}, 'PUBLIC_REVIEW_ENTRY')
        need(type(row['id']) is str and re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', row['id']) and row['id'] not in seen, 'PUBLIC_REVIEW_ID')
        seen.add(row['id'])
        need(path_name(row['relative_path'], 4096, linux_layer=True) == row['relative_path'], 'PUBLIC_REVIEW_PATH')
        need(row['kind'] in {'regular', 'link'} and type(row['size_bytes']) is int and 0 <= row['size_bytes'] <= 64 * 1024**2
             and type(row['layer_diff_id']) is str and re.fullmatch(r'sha256:[a-f0-9]{64}', row['layer_diff_id'])
             and row['layer_diff_id'] != 'sha256:' + '0' * 64, 'PUBLIC_REVIEW_BYTES')
        if row['kind'] == 'regular':
            need(type(row['sha256']) is str and SHA.fullmatch(row['sha256']) and row['sha256'] != '0' * 64
                 and row['link_target_sha256'] is None, 'PUBLIC_REVIEW_FILE_HASH')
        else:
            need(row['size_bytes'] == 0 and row['sha256'] is None
                 and (row['link_target_sha256'] is None or type(row['link_target_sha256']) is str and SHA.fullmatch(row['link_target_sha256'])), 'PUBLIC_REVIEW_LINK_HASH')
        need(type(row['codes']) is list and row['codes'] == sorted(set(row['codes'])) and row['codes']
             and set(row['codes']) <= {'PRIVATE_KEY_FILE_CONTENT', 'PRIVATE_KEY_PATH', 'GIT_CREDENTIAL_PATH'}, 'PUBLIC_REVIEW_CODES')
        provenance = row['provenance']
        need(type(provenance) is dict and set(provenance) == {'classification', 'reference', 'revision', 'evidence_sha256', 'license', 'reviewed'}, 'PUBLIC_PROVENANCE_KEYS')
        need(provenance['classification'] in {'public-source-file', 'public-package-fixture', 'public-upstream-image-layer'}
             and provenance['reviewed'] is True, 'PUBLIC_PROVENANCE_REVIEW')
        reference = urlsplit(provenance['reference']) if type(provenance['reference']) is str else None
        need(reference and reference.scheme == 'https' and reference.hostname and not reference.username
             and not reference.password and not reference.query and not reference.fragment
             and len(provenance['reference']) <= 1024, 'PUBLIC_PROVENANCE_REFERENCE')
        need(type(provenance['revision']) is str and re.fullmatch(r'[a-f0-9]{40}|[a-f0-9]{64}', provenance['revision'])
             and set(provenance['revision']) != {'0'} and type(provenance['evidence_sha256']) is str
             and SHA.fullmatch(provenance['evidence_sha256']) and provenance['evidence_sha256'] != '0' * 64
             and type(provenance['license']) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+_-]{0,79}', provenance['license']), 'PUBLIC_PROVENANCE_IMMUTABLE')
        need(provenance['evidence_sha256'] == obj['provenance_sha256'], 'PUBLIC_PROVENANCE_ENTRY_BINDING')
        if provenance['classification'] == 'public-upstream-image-layer':
            need((provenance['reference'], provenance['revision'], row['layer_diff_id']) in layers, 'PUBLIC_LAYER_NOT_PROVEN')
        else:
            need(row['kind'] == 'regular' and (provenance['reference'], provenance['revision'], row['relative_path'], row['sha256'], row['size_bytes']) in source_files, 'PUBLIC_SOURCE_FILE_NOT_PROVEN')
        key = (row['relative_path'], row['sha256'], row['size_bytes'], row['layer_diff_id'])
        need(key not in keys, 'PUBLIC_REVIEW_DUPLICATE');keys.add(key)
    return {'sha256': sha(raw), 'archive_sha256': obj['archive_sha256'], 'entries': obj['entries']}


def public_evidence(obj, archive_sha):
    need(type(obj) is dict and set(obj) == {'schema_version', 'reviewed', 'archive_sha256', 'public_images', 'public_source_files'}
         and obj['schema_version'] == 'public-image-file-provenance-v1' and obj['reviewed'] is True
         and obj['archive_sha256'] == archive_sha, 'PUBLIC_PROVENANCE_SCHEMA')
    need(type(obj['public_images']) is list and len(obj['public_images']) <= 16
         and type(obj['public_source_files']) is list and len(obj['public_source_files']) <= 128, 'PUBLIC_PROVENANCE_BOUNDS')
    layers, sources = set(), set()
    for row in obj['public_images']:
        need(type(row) is dict and set(row) == {'reference', 'root_sha256', 'manifest_chain', 'config', 'anonymous_registry_get'}
             and row['anonymous_registry_get'] is True and type(row['root_sha256']) is str and SHA.fullmatch(row['root_sha256']), 'PUBLIC_IMAGE_PROOF')
        reference = urlsplit(row['reference'])
        need(reference.scheme == 'https' and reference.hostname == 'registry-1.docker.io'
             and not reference.username and not reference.password and not reference.query and not reference.fragment
             and reference.path.endswith('/manifests/sha256:' + row['root_sha256']), 'PUBLIC_REGISTRY_REFERENCE')
        chain = row['manifest_chain']
        need(type(chain) is list and 1 <= len(chain) <= 8, 'PUBLIC_MANIFEST_CHAIN')
        decoded = []
        for record in [*chain, row['config']]:
            need(type(record) is dict and set(record) == {'sha256', 'json_utf8'} and type(record['json_utf8']) is str
                 and len(record['json_utf8'].encode()) <= 512 * 1024 and sha(record['json_utf8'].encode()) == record['sha256'], 'PUBLIC_METADATA_RAW_SHA')
            decoded.append(strict_json(record['json_utf8'].encode()))
        need(chain[0]['sha256'] == row['root_sha256'], 'PUBLIC_ROOT_MANIFEST_SHA')
        for index, manifest in enumerate(decoded[:-1]):
            need(type(manifest) is dict and manifest.get('schemaVersion') == 2, 'PUBLIC_MANIFEST_SCHEMA')
            if index < len(chain) - 1:
                need(any(entry.get('digest') == 'sha256:' + chain[index + 1]['sha256']
                         and entry.get('platform', {}).get('architecture') == 'amd64'
                         and entry.get('platform', {}).get('os') == 'linux'
                         for entry in manifest.get('manifests', []) if type(entry) is dict), 'PUBLIC_MANIFEST_CHAIN_LINK')
        leaf, config = decoded[-2], decoded[-1]
        need(leaf.get('config', {}).get('digest') == 'sha256:' + row['config']['sha256']
             and type(config) is dict and config.get('architecture') == 'amd64' and config.get('os') == 'linux', 'PUBLIC_CONFIG_LINK')
        ids = config.get('rootfs', {}).get('diff_ids')
        need(type(ids) is list and len(ids) == len(leaf.get('layers', []))
             and all(type(value) is str and re.fullmatch(r'sha256:[a-f0-9]{64}', value) for value in ids), 'PUBLIC_ROOTFS_LAYER_PROOF')
        layers.update((row['reference'], row['root_sha256'], value) for value in ids)
    for row in obj['public_source_files']:
        need(type(row) is dict and set(row) == {'relative_path', 'sha256', 'size_bytes', 'source_url', 'source_archive_sha256', 'source_archive_size_bytes', 'source_member', 'pypi_metadata_sha256', 'anonymous_public_https', 'file_bytes_equal'}
             and row['anonymous_public_https'] is True and row['file_bytes_equal'] is True, 'PUBLIC_SOURCE_PROOF')
        u = urlsplit(row['source_url'])
        need(u.scheme == 'https' and u.hostname == 'files.pythonhosted.org' and not u.username and not u.password
             and not u.query and not u.fragment, 'PUBLIC_SOURCE_ORIGIN')
        need(path_name(row['relative_path'], 4096, linux_layer=True) == row['relative_path']
             and path_name(row['source_member'], 4096) == row['source_member']
             and all(type(row[key]) is str and SHA.fullmatch(row[key]) for key in ['sha256', 'source_archive_sha256', 'pypi_metadata_sha256'])
             and type(row['size_bytes']) is int and 0 < row['size_bytes'] <= 64 * 1024**2
             and type(row['source_archive_size_bytes']) is int and row['source_archive_size_bytes'] >= row['size_bytes'], 'PUBLIC_SOURCE_BYTE_PROOF')
        sources.add((row['source_url'], row['source_archive_sha256'], row['relative_path'], row['sha256'], row['size_bytes']))
    return layers, sources


class Reader:
    """Single-read and total-byte bounds, plus optional exact stream SHA."""
    def __init__(self, source, maximum, read_max, *, charge=None):
        self.source, self.maximum, self.read_max, self.charge = source, maximum, read_max, charge
        self.count, self.hash = 0, hashlib.sha256()
        self.tail = b''

    def read(self, size=-1):
        need(0 <= size <= self.read_max, 'UNBOUNDED_READ')
        data = self.source.read(size)
        self.count += len(data)
        need(self.count <= self.maximum, 'STREAM_BYTE_LIMIT')
        if self.charge:
            self.charge(len(data))
        self.hash.update(data)
        self.tail = (self.tail + data)[-1024:]
        return data

    def drain(self, *, zeros=False):
        while True:
            data = self.read(min(1024**2, self.read_max))
            if not data:
                break
            need(not zeros or not any(data), 'NONZERO_AFTER_TAR_END')


class Prefix:
    def __init__(self, prefix, source):
        self.prefix, self.source = prefix, source

    def read(self, size=-1):
        need(size >= 0, 'UNBOUNDED_READ')
        part, self.prefix = self.prefix[:size], self.prefix[size:]
        return part + self.source.read(size - len(part)) if len(part) < size else part


def tar_tail(archive):
    # r| prefetches blocks. Inspect its unread buffer as well as the backing
    # stream so a second concatenated tar cannot hide behind the first EOF.
    buffered = getattr(archive.fileobj, 'buf', None)
    need(type(buffered) is bytes and not any(buffered), 'NONZERO_BUFFER_AFTER_TAR_END')


def tar_complete(reader):
    need(reader.count >= 1024 and reader.count % 512 == 0 and reader.tail == b'\0' * 1024,
         'INCOMPLETE_TAR_TERMINATOR')


class Scanner:
    def __init__(self, limits=None):
        self.limits = limits or Limits()
        self.findings, self.unsupported, self.errors = [], [], []
        self.stats = {'outer_members': 0, 'layer_members': 0, 'layer_count': 0,
                      'metadata_bytes': 0, 'layer_bytes': 0, 'outer_path_bytes': 0,
                      'regular_layer_files': 0, 'links_not_followed': 0}
        self.entries, self.json, self.layers, self.image_ids = {}, {}, {}, set()
        self.location, self.layer_member = 0, 0
        self.public_review = {'sha256': None, 'archive_sha256': None, 'entries': []}
        self.public_matches = []

    def public_file_match(self, name, kind, size, checksum, link_checksum, diff_id, findings, member):
        codes = sorted({row['code'] for row in findings})
        for row in self.public_review['entries']:
            target_ok = (row['link_target_sha256'] == link_checksum
                         or kind == 'link' and row['link_target_sha256'] is None and row['provenance']['classification'] == 'public-upstream-image-layer')
            if target_ok and (row['relative_path'], row['kind'], row['size_bytes'], row['sha256'], row['layer_diff_id'], row['codes']) == (name, kind, size, checksum, diff_id, codes):
                self.public_matches.append({'entry_id': row['id'], 'outer_member': self.location,
                    'layer_member': member, 'path_sha256': sha(name.encode()), 'kind': kind, 'file_sha256': checksum,
                    'link_target_sha256': link_checksum,
                    'link_target_binding': 'whole_verified_public_layer' if kind == 'link' and row['link_target_sha256'] is None else 'exact_target_hash' if kind == 'link' else None,
                    'size_bytes': size, 'layer_diff_id': diff_id, 'codes': codes,
                    'provenance_sha256': sha(json.dumps(row['provenance'], sort_keys=True, separators=(',', ':')).encode())})
                return True
        return False

    def finding(self, code, path=None):
        need(len(self.findings) < self.limits.findings, 'FINDING_LIMIT')
        self.findings.append({'code': code, 'outer_member': self.location,
                              'layer_member': self.layer_member,
                              'path_sha256': sha(path.encode()) if path is not None else None})

    def unknown(self, code):
        if code not in self.unsupported:
            self.unsupported.append(code)

    def text(self, value, *, location):
        if PRIVATE_PEM.search(value.encode('utf-8', errors='replace')):
            self.finding('PRIVATE_KEY_LITERAL', location)
        if any(pattern.search(value) for pattern in TOKEN_PATTERNS):
            self.finding('HIGH_CONFIDENCE_TOKEN_LITERAL', location)
        if AUTH_URL.search(value):
            self.finding('AUTHENTICATED_URL_LITERAL', location)

    @staticmethod
    def secret_name(name):
        name = name.upper()
        return (not name.endswith(('_FILE', '_PATH'))
                and re.search(r'(?:^|_)(?:TOKEN|PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_KEY|PRIVATE_KEY|CREDENTIALS?|SIGNING_KEY|ENCRYPTION_KEY)(?:_|$)', name) is not None)

    @staticmethod
    def literal(value):
        value = value.strip('"\'')
        return value.lower() not in SAFE_ENV_VALUES and not value.startswith(('$', '${', '{{'))

    def metadata(self, obj, at):
        stack, nodes = [(obj, '', 0)], 0
        while stack:
            value, key, depth = stack.pop()
            nodes += 1
            need(nodes <= self.limits.json_nodes and depth <= self.limits.json_depth, 'JSON_COMPLEXITY_LIMIT')
            if type(value) is dict:
                stack.extend((item, key + '/' + name, depth + 1) for name, item in value.items())
            elif type(value) is list:
                stack.extend((item, key + '/' + str(i), depth + 1) for i, item in enumerate(value))
            elif type(value) is str:
                self.text(value, location=at + ':' + key)
                if '/Env/' in key:
                    need('=' in value, 'INVALID_ENV_ENTRY')
                    name, literal = value.split('=', 1)
                    if self.secret_name(name) and self.literal(literal):
                        self.finding('CONFIG_SECRET_ENV_LITERAL', at + ':' + key)
                elif self.secret_name(key.rsplit('/', 1)[-1]) and self.literal(value):
                    self.finding('METADATA_SECRET_FIELD_LITERAL', at + ':' + key)
                if key.endswith('/created_by'):
                    for match in ASSIGNMENT.finditer(value):
                        if self.secret_name(match[1]) and self.literal(match[2]):
                            self.finding('HISTORY_SECRET_ASSIGNMENT', at + ':' + key)

    def credential_path(self, path, size):
        p = '/' + path.lower().strip('/')
        base = p.rsplit('/', 1)[-1]
        if base.startswith('.wh.'):
            return
        rules = (
            ('SSH_MATERIAL_PATH', r'/(?:root|home/[^/]+)/\.ssh/'),
            ('NETRC_PATH', r'/(?:\.netrc|_netrc)$'),
            ('AWS_CREDENTIAL_PATH', r'/\.aws/'),
            ('GITHUB_CREDENTIAL_PATH', r'/\.config/gh/hosts\.ya?ml$'),
            ('GIT_CREDENTIAL_PATH', r'/(?:\.git-credentials|\.gitconfig)$'),
            ('DOCKER_CREDENTIAL_PATH', r'/\.docker/config\.json$'),
            ('CLOUD_CREDENTIAL_PATH', r'/gcloud/(?:credentials\.db|application_default_credentials\.json)$'),
            ('KUBERNETES_CREDENTIAL_PATH', r'/\.kube/config$'),
            ('TOKEN_FILE_PATH', r'/(?:\.cache/huggingface|huggingface)/token$'),
            ('TOKEN_FILE_PATH', r'/(?:root/(?:token|\.token)|run/[^/]+\.token)$'),
            ('PRIVATE_KEY_PATH', r'/(?:etc/ssl/private/[^/]+|(?:id_rsa|id_ed25519|id_ecdsa)(?:\.pub)?|private[_-]?key|[^/]*private[_-]?key[^/]*\.(?:pem|key|der)|[^/]+\.(?:pfx|p12|pkcs12|ppk))$'),
            ('PRIVATE_APPLICATION_DATA_PATH', r'/\.data/(?:objects|uploads|exports|db|postgres|backups|keyrings)(?:/|$)'),
            ('PRIVATE_APPLICATION_CONFIG_PATH', r'/\.data/(?:runtime-env\.json|[^/]*(?:token|keyring|private|signing-key)[^/]*)$'),
            ('DATABASE_DATA_PATH', r'/var/lib/postgresql/data/(?!\.wh\.)'),
            ('ENVIRONMENT_FILE_PATH', r'/(?:\.env|\.env\.(?:local|production|development))$'),
        )
        for code, pattern in rules:
            if re.search(pattern, p):
                self.finding(code, path)
        if path.lower().endswith(WEIGHT_SUFFIXES):
            fixture = ('/site-packages/' in p or '/dist-packages/' in p) and re.search(r'/(?:tests?|fixtures|test_data|testdata)/', p)
            threshold = self.limits.fixture_weight_bytes if fixture else self.limits.weight_bytes
            if size >= threshold:
                self.finding('LARGE_MODEL_WEIGHT_CANDIDATE', path)

    def charge_layers(self, size):
        self.stats['layer_bytes'] += size
        need(self.stats['layer_bytes'] <= self.limits.all_layer_bytes, 'ALL_LAYER_BYTE_LIMIT')

    def open_tar(self, data):
        # TarInfo processes PAX/GNU extensions *before* yielding a member.
        # Bound them before stdlib can allocate their claimed payload/chain.
        limits, active = self.limits, [0]

        class BoundedTarInfo(tarfile.TarInfo):
            def extended(self, archive, method, maximum):
                need(0 <= self.size <= maximum, 'TAR_EXTENDED_METADATA_LIMIT')
                active[0] += 1
                try:
                    need(active[0] <= limits.tar_extension_depth, 'TAR_EXTENSION_DEPTH_LIMIT')
                    return method(self, archive)
                finally:
                    active[0] -= 1

            def _proc_pax(self, archive):
                return self.extended(archive, tarfile.TarInfo._proc_pax, limits.metadata_bytes)

            def _proc_gnulong(self, archive):
                return self.extended(archive, tarfile.TarInfo._proc_gnulong, limits.path_bytes + 1)

            def _proc_sparse(self, *args):
                raise ScanError('SPARSE_LAYER_UNSUPPORTED')

            _proc_gnusparse_00 = _proc_sparse
            _proc_gnusparse_01 = _proc_sparse
            _proc_gnusparse_10 = _proc_sparse

        return tarfile.open(fileobj=data, mode='r|', tarinfo=BoundedTarInfo)

    def layer(self, stream, compression, location):
        raw = gzip.GzipFile(fileobj=stream, mode='rb') if compression == 'gzip' else stream
        data = Reader(raw, self.limits.layer_bytes, self.limits.read_bytes, charge=self.charge_layers)
        count = 0
        candidates = []
        with self.open_tar(data) as archive:
            for item in archive:
                count += 1
                self.stats['layer_members'] += 1
                need(count <= self.limits.layer_members and self.stats['layer_members'] <= self.limits.all_layer_members,
                     'LAYER_MEMBER_LIMIT')
                self.layer_member = count
                name = path_name(item.name, self.limits.path_bytes, linux_layer=True)
                need(0 <= item.size <= self.limits.layer_bytes, 'LAYER_MEMBER_SIZE_LIMIT')
                need(not getattr(item, 'sparse', None), 'SPARSE_LAYER_UNSUPPORTED')
                before_findings = len(self.findings)
                payload, prefix = None, b''
                if item.issym() or item.islnk():
                    self.stats['links_not_followed'] += 1
                    self.credential_path(name, item.size)
                elif item.isfile():
                    self.stats['regular_layer_files'] += 1
                    self.credential_path(name, item.size)
                    payload = archive.extractfile(item)
                    prefix = payload.read(min(self.limits.prefix_bytes, item.size))
                    if PRIVATE_PEM.search(prefix):
                        self.finding('PRIVATE_KEY_FILE_CONTENT', name)
                for key, value in item.pax_headers.items():
                    if type(value) is str:
                        self.text(value, location=location + ':pax:' + key)
                new_findings = self.findings[before_findings:]
                if new_findings and payload is not None and self.public_review['entries']:
                    file_hash, count_bytes = hashlib.sha256(prefix), len(prefix)
                    while True:
                        chunk = payload.read(1024**2)
                        if not chunk:
                            break
                        count_bytes += len(chunk)
                        need(count_bytes <= item.size, 'PUBLIC_FILE_SIZE_CHANGED')
                        file_hash.update(chunk)
                    need(count_bytes == item.size, 'PUBLIC_FILE_TRUNCATED')
                    candidates.append((name, 'regular', item.size, file_hash.hexdigest(), None, new_findings, count))
                elif new_findings and (item.issym() or item.islnk()) and self.public_review['entries']:
                    candidates.append((name, 'link', item.size, None, sha(item.linkname.encode()), new_findings, count))
            tar_tail(archive)
        data.drain(zeros=True)
        tar_complete(data)
        diff_id = 'sha256:' + data.hash.hexdigest()
        excluded = set()
        for name, kind, size, checksum, link_checksum, findings, member in candidates:
            if self.public_file_match(name, kind, size, checksum, link_checksum, diff_id, findings, member):
                excluded.update(id(row) for row in findings)
        self.findings[:] = [row for row in self.findings if id(row) not in excluded]
        self.layer_member = 0
        self.stats['layer_count'] += 1
        return {'diff_id': 'sha256:' + data.hash.hexdigest(), 'compression': compression,
                'uncompressed_bytes': data.count}

    def small_json(self, stream, size, path):
        need(size <= self.limits.metadata_bytes, 'METADATA_BYTE_LIMIT')
        self.stats['metadata_bytes'] += size
        need(self.stats['metadata_bytes'] <= self.limits.all_metadata_bytes, 'ALL_METADATA_BYTE_LIMIT')
        raw = bytearray()
        while len(raw) < size:
            part = stream.read(min(self.limits.read_bytes, size - len(raw)))
            need(part, 'TRUNCATED_METADATA')
            raw.extend(part)
        obj = strict_json(raw)
        self.metadata(obj, path)
        return obj

    def outer(self, data):
        with self.open_tar(data) as archive:
            for item in archive:
                self.stats['outer_members'] += 1
                self.location = self.stats['outer_members']
                need(self.location <= self.limits.outer_members, 'OUTER_MEMBER_LIMIT')
                name = path_name(item.name, self.limits.path_bytes)
                if item.isdir():
                    continue
                need(item.isfile() and not getattr(item, 'sparse', None), 'OUTER_SPECIAL_MEMBER_UNSUPPORTED')
                need(0 <= item.size <= self.limits.outer_tar_bytes, 'OUTER_MEMBER_SIZE_LIMIT')
                need(name and name not in self.entries, 'DUPLICATE_OUTER_MEMBER')
                self.stats['outer_path_bytes'] += len(name.encode())
                need(self.stats['outer_path_bytes'] <= self.limits.all_outer_path_bytes, 'OUTER_PATH_BYTE_LIMIT')
                source = Reader(archive.extractfile(item), item.size, self.limits.read_bytes)
                head = source.read(min(1024, item.size))
                replay = Prefix(head, source)
                blob = re.fullmatch(r'blobs/sha256/([a-f0-9]{64})', name)
                kind = None
                if name.endswith('/layer.tar') or (blob and (head[:2] == b'\x1f\x8b' or head[257:262] == b'ustar' or head[:512] == b'\0' * 512)):
                    compression = 'gzip' if head[:2] == b'\x1f\x8b' else 'none'
                    self.layers[name] = self.layer(replay, compression, name)
                    kind = 'layer'
                elif head[:4] == b'\x28\xb5\x2f\xfd':
                    self.unknown('ZSTD_BLOB_UNSUPPORTED')
                    kind = 'unsupported'
                elif (name in {'manifest.json', 'index.json', 'oci-layout', 'repositories'} or name.endswith('.json')
                      or name.endswith('/json') or (blob and head.lstrip()[:1] in {b'{', b'['})):
                    self.json[name] = self.small_json(replay, item.size, name)
                    kind = 'json'
                elif name.endswith('/VERSION') and item.size <= 32:
                    need(replay.read(item.size).strip() == b'1.0', 'UNKNOWN_DOCKER_LAYER_VERSION')
                    kind = 'legacy-version'
                else:
                    self.unknown('UNRECOGNIZED_OUTER_MEMBER')
                    kind = 'unsupported'
                source.drain()
                need(source.count == item.size, 'TRUNCATED_OUTER_MEMBER')
                digest = source.hash.hexdigest()
                if blob:
                    need(blob[1] == digest, 'OCI_BLOB_DIGEST_MISMATCH')
                if re.fullmatch(r'[a-f0-9]{64}\.json', name):
                    need(name[:-5] == digest, 'DOCKER_CONFIG_DIGEST_MISMATCH')
                self.entries[name] = {'kind': kind, 'sha256': digest, 'size': item.size}
            tar_tail(archive)
        data.drain(zeros=True)
        tar_complete(data)

    def image_config(self, name, layers):
        need(name in self.json and self.entries[name]['kind'] == 'json', 'MISSING_IMAGE_CONFIG')
        cfg = self.json[name]
        need(type(cfg) is dict and cfg.get('os') == 'linux' and cfg.get('architecture') == 'amd64', 'UNSUPPORTED_IMAGE_PLATFORM')
        rootfs = cfg.get('rootfs')
        need(type(rootfs) is dict and rootfs.get('type') == 'layers'
             and rootfs.get('diff_ids') == [self.layers[p]['diff_id'] for p in layers], 'ROOTFS_DIFF_ID_MISMATCH')
        for section in ('config', 'container_config'):
            config = cfg.get(section)
            need(config is None or type(config) is dict, 'INVALID_IMAGE_CONFIG')
            env = (config or {}).get('Env', [])
            need(env is None or type(env) is list, 'INVALID_ENV_LIST')
            for entry in env or []:
                need(type(entry) is str and '=' in entry, 'INVALID_ENV_ENTRY')
                key, literal = entry.split('=', 1)
                # Values were scanned before references were joined. Retain
                # this structural check even for configs shared by manifests.
        self.image_ids.add('sha256:' + self.entries[name]['sha256'])
        need(len(self.image_ids) <= self.limits.image_count, 'IMAGE_COUNT_LIMIT')

    def descriptor(self, desc, kinds):
        need(type(desc) is dict and type(desc.get('digest')) is str and re.fullmatch(r'sha256:[a-f0-9]{64}', desc['digest'])
             and type(desc.get('size')) is int and desc['size'] >= 0, 'INVALID_OCI_DESCRIPTOR')
        need(desc.get('mediaType') in kinds, 'UNSUPPORTED_OCI_MEDIA_TYPE')
        name = 'blobs/sha256/' + desc['digest'][7:]
        need(name in self.entries and self.entries[name]['size'] == desc['size'], 'OCI_DESCRIPTOR_SIZE_OR_BLOB_MISMATCH')
        return name

    def oci_manifest(self, desc, depth=0, visiting=None):
        need(depth <= self.limits.manifest_depth, 'OCI_MANIFEST_DEPTH_LIMIT')
        name = self.descriptor(desc, OCI_MANIFEST | OCI_INDEX)
        visiting = set() if visiting is None else visiting
        need(name not in visiting, 'OCI_MANIFEST_CYCLE')
        visiting = visiting | {name}
        obj = self.json.get(name)
        need(type(obj) is dict and obj.get('schemaVersion') == 2, 'INVALID_OCI_MANIFEST')
        if desc['mediaType'] in OCI_INDEX:
            entries = obj.get('manifests')
            need(type(entries) is list and 0 < len(entries) <= self.limits.image_count, 'INVALID_OCI_INDEX')
            for entry in entries:
                self.oci_manifest(entry, depth + 1, visiting)
            return
        config = self.descriptor(obj.get('config'), OCI_CONFIG)
        entries = obj.get('layers')
        need(type(entries) is list and len(entries) <= self.limits.outer_members, 'INVALID_OCI_LAYERS')
        layers = []
        for entry in entries:
            layer = self.descriptor(entry, OCI_LAYER | OCI_GZIP)
            need(layer in self.layers and self.layers[layer]['compression'] == ('gzip' if entry['mediaType'] in OCI_GZIP else 'none'),
                 'OCI_LAYER_MEDIA_MISMATCH')
            layers.append(layer)
        self.image_config(config, layers)

    def references(self):
        formats = []
        if 'manifest.json' in self.json:
            manifest = self.json['manifest.json']
            need(type(manifest) is list and 0 < len(manifest) <= self.limits.image_count, 'INVALID_DOCKER_MANIFEST')
            for record in manifest:
                need(type(record) is dict and {'Config', 'RepoTags', 'Layers'} <= set(record)
                     and not set(record) - {'Config', 'RepoTags', 'Layers', 'LayerSources'}, 'INVALID_DOCKER_MANIFEST_ENTRY')
                need(type(record['Config']) is str and type(record['Layers']) is list
                     and all(type(p) is str for p in record['Layers']), 'INVALID_DOCKER_MANIFEST_PATHS')
                layers = [path_name(p, self.limits.path_bytes) for p in record['Layers']]
                need(all(p in self.layers for p in layers), 'MISSING_DOCKER_LAYER')
                tags = record['RepoTags']
                need(tags is None or type(tags) is list and all(type(p) is str for p in tags), 'INVALID_DOCKER_TAGS')
                self.image_config(path_name(record['Config'], self.limits.path_bytes), layers)
            formats.append('docker-save')
        if 'index.json' in self.json or 'oci-layout' in self.json:
            layout, index = self.json.get('oci-layout'), self.json.get('index.json')
            need(type(layout) is dict and layout.get('imageLayoutVersion') == '1.0.0'
                 and type(index) is dict and index.get('schemaVersion') == 2, 'INVALID_OCI_LAYOUT')
            entries = index.get('manifests')
            need(type(entries) is list and 0 < len(entries) <= self.limits.image_count, 'INVALID_OCI_INDEX')
            for entry in entries:
                self.oci_manifest(entry)
            formats.append('oci')
        need(formats and self.image_ids, 'NO_SUPPORTED_IMAGE_MANIFEST')
        return '+'.join(formats)


def file_identity(info):
    return tuple(getattr(info, key) for key in ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns'))


def scan_archive(path, *, limits=None, reviewed_public_files_path=None):
    scanner = Scanner(limits)
    limits = scanner.limits
    report = {'schema_version': SCHEMA, 'status': 'ERROR', 'passed': False,
              'archive_sha256': None, 'archive_size_bytes': None, 'compression': None,
              'image_ids': [], 'scanner_source_sha256': sha(Path(__file__).read_bytes()),
              'format': None, 'limits': asdict(limits), 'statistics': scanner.stats,
              'findings': scanner.findings, 'unsupported': scanner.unsupported, 'errors': scanner.errors,
              'scope': {'static_bounded_detection_only': True, 'secret_values_or_payload_snippets_exported': False,
                        'files_extracted': 0, 'images_executed_or_loaded': 0,
                        'privacy_or_licence_approval': False, 'model_weights_expected': False,
                        'reviewed_public_files_sha256': None, 'reviewed_public_file_matches': scanner.public_matches}}
    raw = None
    try:
        scanner.public_review = reviewed_public_files(reviewed_public_files_path)
        report['scope']['reviewed_public_files_sha256'] = scanner.public_review['sha256']
        path = Path(path).absolute()
        need(path.resolve() == path, 'ARCHIVE_SYMLINK_PATH')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb', buffering=0) as source:
            before = os.fstat(source.fileno())
            need(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= limits.archive_bytes, 'ARCHIVE_FILE_OR_SIZE_LIMIT')
            report['archive_size_bytes'] = before.st_size
            raw = Reader(source, limits.archive_bytes, limits.read_bytes)
            prefix = raw.read(2)
            replay = Prefix(prefix, raw)
            report['compression'] = 'gzip' if prefix == b'\x1f\x8b' else 'none'
            decoded = gzip.GzipFile(fileobj=replay, mode='rb') if report['compression'] == 'gzip' else replay
            outer = Reader(decoded, limits.outer_tar_bytes, limits.read_bytes)
            try:
                scanner.outer(outer)
                report['format'] = scanner.references()
            finally:
                raw.drain()
                report['archive_sha256'] = raw.hash.hexdigest()
                after = os.fstat(source.fileno())
                linked = path.stat(follow_symlinks=False)
                need(file_identity(before) == file_identity(after) == file_identity(linked)
                     and raw.count == before.st_size, 'ARCHIVE_CHANGED')
        if scanner.public_review['entries']:
            need(scanner.public_review['archive_sha256'] == report['archive_sha256'], 'PUBLIC_REVIEW_ARCHIVE_MISMATCH')
            need({row['id'] for row in scanner.public_review['entries']} == {row['entry_id'] for row in scanner.public_matches}, 'PUBLIC_REVIEW_UNUSED_ENTRY')
    except ScanError as error:
        scanner.errors.append(str(error))
    except (tarfile.TarError, EOFError, OSError, ValueError, UnicodeError, RecursionError):
        scanner.errors.append('MALFORMED_OR_UNREADABLE_ARCHIVE')
    except Exception:
        scanner.errors.append('UNEXPECTED_SCANNER_ERROR')
    report['image_ids'] = sorted(scanner.image_ids)
    report['status'] = ('ERROR' if scanner.errors else 'UNSUPPORTED' if scanner.unsupported
                        else 'REJECTED' if scanner.findings else 'PASS')
    report['passed'] = report['status'] == 'PASS'
    return report


def write_report(path, report):
    path = Path(path).absolute()
    need(path.parent.resolve() == path.parent, 'REPORT_PARENT_SYMLINK')
    info = path.parent.stat()
    need(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022, 'REPORT_PARENT_NOT_PRIVATE_WRITER')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write(json.dumps(report, sort_keys=True, indent=2).encode() + b'\n')
        output.flush()
        os.fsync(output.fileno())
    parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', required=True)
    parser.add_argument('--report', required=True, help='New report file; existing files are never overwritten.')
    parser.add_argument('--reviewed-public-files', help='Optional exact reviewed public-file manifest; default has no exclusions.')
    args = parser.parse_args(argv)
    report = scan_archive(args.archive, reviewed_public_files_path=args.reviewed_public_files)
    try:
        write_report(args.report, report)
    except (ScanError, OSError):
        print('REPORT_WRITE_REFUSED', file=sys.stderr)
        return 3
    print(json.dumps({'status': report['status'], 'passed': report['passed'],
                      'images': len(report['image_ids']), 'findings': len(report['findings']),
                      'unsupported': len(report['unsupported']), 'errors': len(report['errors'])}, sort_keys=True))
    return 0 if report['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
