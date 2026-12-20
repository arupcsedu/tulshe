"""Bounded GitHub release transport; only the canonical API bridge may call it.

No credentials or network are accessed on import. POST/PATCH acknowledgements
are never retried. Existing operation directories support GET-only observation.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
from urllib.parse import quote, urlsplit

import httpx

SCHEMA = 'ltx-github-release-v1'
PROFILE_ENV = 'TULSHE_MODEL_LAB_GITHUB_RELEASE_PROFILE'
PROFILE_SHA_ENV = 'TULSHE_MODEL_LAB_GITHUB_RELEASE_PROFILE_SHA256'
REPOSITORIES = frozenset({'arupcsedu/tulshe'})
API = 'https://api.github.com'
UPLOADS = 'https://uploads.github.com'
DOWNLOAD_HOST = 'release-assets.githubusercontent.com'
API_VERSION = '2026-03-10'
ROLES = {'adapter': 'adapter_model.safetensors', 'configuration': 'adapter_config.json',
         'model_card': 'MODEL_CARD.md', 'evaluation': 'evaluation.json', 'license': 'LICENSE.txt'}
SHA = re.compile(r'^[0-9a-f]{64}$')
COMMIT = re.compile(r'^[0-9a-f]{40}$')
MAX_ASSET = 600 * 1024**2
MAX_TOTAL = 640 * 1024**2


class StatusOnly(RuntimeError):
    status_only = True


def require(value, code):
    if not value:
        raise ValueError(code)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_digest():
    root = Path(__file__).resolve().parents[2]
    from services.api.model_lab_campaign_evidence import source_digest as science_digest
    return sha(packed({'canonical_scientific_source_digest': science_digest(),
        'transport_sources': {name: sha((root / name).read_bytes()) for name in
        ['services/model_lab/github_release.py', 'services/api/model_lab_campaign_delivery.py',
         'services/api/model_lab_revisions.py', 'services/model_lab/campaign_native.py']}}))


def canonical(value):
    p = Path(value)
    require(p.is_absolute() and p.resolve() == p and not any(x.is_symlink() for x in [p, *p.parents]),
            'GITHUB_PRIVATE_PATH')
    return p


def directory(value):
    p = canonical(value); info = p.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
            'GITHUB_PRIVATE_DIRECTORY')
    return p


def read(value, limit=4 * 1024**2):
    p = canonical(value)
    descriptor = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == os.getuid()
                and not before.st_mode & 0o077 and before.st_nlink == 1 and 0 < before.st_size <= limit,
                'GITHUB_PRIVATE_FILE')
        raw = stream.read(limit + 1); after = os.fstat(stream.fileno()); linked = p.lstat()
    fields = lambda v: (v.st_dev, v.st_ino, v.st_size, v.st_mtime_ns, v.st_mode, v.st_uid, v.st_nlink)
    require(fields(before) == fields(after) == fields(linked) and len(raw) == before.st_size,
            'GITHUB_PRIVATE_FILE_CHANGED')
    return raw


def sync(p):
    descriptor = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(descriptor)
    finally: os.close(descriptor)


def write(p, value):
    directory(p.parent)
    descriptor = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, 'wb') as stream:
        stream.write(value); stream.flush(); os.fsync(stream.fileno())
    sync(p.parent)


def load_profile():
    """Only server environment plus an externally approved SHA selects secrets."""
    name = os.environ.get(PROFILE_ENV); expected = os.environ.get(PROFILE_SHA_ENV)
    require(name and type(expected) is str and SHA.fullmatch(expected), 'GITHUB_APPROVED_PROFILE_UNAVAILABLE')
    raw = read(name); p = json.loads(raw)
    require(sha(raw) == expected and type(p) is dict and set(p) == {
        'schema_version', 'repository', 'target_commit_sha', 'publication_mode', 'operation_root',
        'token_file', 'signing_private_key_file', 'signing_public_key_file', 'public_key_sha256',
        'source_digest', 'max_asset_bytes', 'max_total_bytes', 'max_requests', 'timeout_seconds'},
        'GITHUB_APPROVED_PROFILE_CHANGED')
    require(p['schema_version'] == SCHEMA + '-profile' and p['repository'] in REPOSITORIES
            and type(p['target_commit_sha']) is str and COMMIT.fullmatch(p['target_commit_sha'])
            and p['publication_mode'] in {'draft', 'publish'} and p['source_digest'] == source_digest(),
            'GITHUB_PROFILE_SCOPE')
    for key, ceiling in [('max_asset_bytes', MAX_ASSET), ('max_total_bytes', MAX_TOTAL), ('max_requests', 64), ('timeout_seconds', 60)]:
        require(type(p[key]) is int and 1 <= p[key] <= ceiling, 'GITHUB_PROFILE_CAP')
    require(p['max_total_bytes'] >= p['max_asset_bytes'] and p['max_requests'] >= 20, 'GITHUB_PROFILE_CAP')
    directory(p['operation_root'])
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = serialization.load_pem_private_key(read(p['signing_private_key_file'], 8192), password=None)
    require(isinstance(key, Ed25519PrivateKey), 'GITHUB_RECEIPT_KEY')
    public = read(p['signing_public_key_file'], 32)
    require(len(public) == 32 and sha(public) == p['public_key_sha256']
            and key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw) == public,
            'GITHUB_RECEIPT_KEY')
    # The token is deliberately not read until canonical authorization, bundle
    # validation and once-only operation admission have all succeeded.
    canonical(p['token_file'])
    return {'value': p, 'raw_sha256': expected, 'key': key, 'public': public, 'path': str(canonical(name))}


def validate_manifest(m, p):
    require(type(m) is dict and set(m) == {'schema_version', 'campaign_id', 'workspace_id', 'head_epoch',
        'dataset_digest', 'candidate_digest', 'final_evaluation_digest', 'base_revision', 'authorization_digest',
        'repository', 'target_commit_sha', 'tag_name', 'release_name', 'assets'}, 'GITHUB_SERVER_MANIFEST')
    require(m['schema_version'] == SCHEMA + '-manifest' and m['repository'] == p['repository']
            and m['target_commit_sha'] == p['target_commit_sha'] and type(m['head_epoch']) is int
            and m['head_epoch'] >= 1 and type(m['base_revision']) is str and 1 <= len(m['base_revision']) <= 200,
            'GITHUB_SERVER_MANIFEST_SCOPE')
    for key in ['candidate_digest', 'final_evaluation_digest', 'dataset_digest', 'authorization_digest']:
        require(type(m[key]) is str and SHA.fullmatch(m[key]), 'GITHUB_SERVER_MANIFEST_DIGEST')
    require(m['tag_name'] == 'tulshe-ltx25-' + m['candidate_digest'][:12] + '-' + m['final_evaluation_digest'][:12]
            and m['release_name'] == m['tag_name'] and type(m['assets']) is list
            and len(m['assets']) == len(ROLES) and {a.get('role') for a in m['assets']} == set(ROLES),
            'GITHUB_SERVER_MANIFEST_ASSETS')
    for a in m['assets']:
        require(type(a) is dict and set(a) == {'role', 'name', 'sha256', 'size'}
                and a['name'] == ROLES[a['role']] and type(a['size']) is int
                and 0 < a['size'] <= p['max_asset_bytes'] and type(a['sha256']) is str and SHA.fullmatch(a['sha256']),
                'GITHUB_SERVER_MANIFEST_ASSET')
    require(next(a['sha256'] for a in m['assets'] if a['role'] == 'adapter') == m['candidate_digest']
            and sum(a['size'] for a in m['assets']) <= p['max_total_bytes'], 'GITHUB_SERVER_MANIFEST_CAP')


def bundle_directory(profile, m):
    return Path(profile['value']['operation_root']) / ('bundle-' + sha(packed(m)))


def verify_bundle(profile, m):
    p = profile['value']; validate_manifest(m, p); root = directory(bundle_directory(profile, m))
    require({x.name for x in root.iterdir()} == {'manifest.json', *ROLES.values()}
            and read(root / 'manifest.json') == packed(m), 'GITHUB_CANONICAL_BUNDLE_CHANGED')
    for a in m['assets']:
        raw = read(root / a['name'], p['max_asset_bytes'])
        require(len(raw) == a['size'] and sha(raw) == a['sha256'], 'GITHUB_CANONICAL_ASSET_CHANGED')
    return root


def _sign(claims, key):
    return {'algorithm': 'Ed25519', 'claims': claims,
            'signature': base64.b64encode(key.sign(packed(claims))).decode()}


class Transport:
    def __init__(self, profile, manifest, authorize, client, operation):
        self.profile = profile; self.p = profile['value']; self.m = manifest
        self.authorize = authorize; self.client = client; self.operation = operation; self.count = 0
        self.asset_bytes = 0
        token = read(self.p['token_file'], 4096).decode('ascii').strip()
        require(20 <= len(token) <= 4096 and all(33 <= ord(c) <= 126 for c in token), 'GITHUB_TOKEN_PROFILE')
        self.headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': API_VERSION, 'User-Agent': 'Tulshe-canonical-release/1'}

    def checked(self):
        require(self.authorize() == self.m, 'GITHUB_CANONICAL_AUTHORITY_CHANGED')
        require(sha(read(self.profile['path'])) == self.profile['raw_sha256']
                and self.p['source_digest'] == source_digest(), 'GITHUB_APPROVED_PROFILE_CHANGED')
        verify_bundle(self.profile, self.m)

    def reserve_request(self):
        self.count += 1
        original = directory(_operation(self.profile, self.m))
        # Includes every retained original/observation request. Reconciliation
        # never resets the frozen lifetime request ceiling.
        used = len(list(original.glob('request-*.json')))
        observations = original / 'observations'
        if observations.exists():
            items = list(directory(observations).iterdir())
            require(len(items) <= 100, 'GITHUB_OBSERVATION_CAP')
            for item in items:
                require(re.fullmatch(r'[0-9]{4}', item.name), 'GITHUB_OBSERVATION_SCOPE')
                used += len(list(directory(item).glob('request-*.json')))
        require(used < self.p['max_requests'], 'GITHUB_REQUEST_CAP')

    def request(self, method, suffix, *, upload=False, content=None, json_body=None, binary=False, allow404=False):
        self.checked(); self.reserve_request()
        require(method in {'GET', 'POST', 'PATCH'} and suffix.startswith('/repos/' + self.p['repository'] + '/')
                and '..' not in suffix and '#' not in suffix, 'GITHUB_ENDPOINT_SCOPE')
        if upload:
            require(method == 'POST' and re.fullmatch(r'/repos/' + re.escape(self.p['repository'])
                + r'/releases/[1-9][0-9]*/assets\?name=[A-Za-z0-9_.-]+', suffix), 'GITHUB_UPLOAD_ENDPOINT')
        root = UPLOADS if upload else API
        headers = {**self.headers, **({'Accept': 'application/octet-stream'} if binary else {})}
        if content is not None: headers['Content-Type'] = 'application/octet-stream'
        index = len(list(self.operation.glob('request-*.json')))
        sent = {'method': method, 'url': root + suffix, 'manifest_sha256': sha(packed(self.m)),
                'body_sha256': sha(content) if content is not None else sha(packed(json_body)) if json_body is not None else None}
        # This exclusive record is the original request's custody; it remains on
        # timeout/lost ACK and cannot cause another POST/PATCH attempt.
        write(self.operation / f'request-{index:03d}.json', packed(sent))
        started = time.monotonic()
        try:
            with self.client.stream(method, root + suffix, headers=headers, content=content,
                                    json=json_body, timeout=self.p['timeout_seconds'], follow_redirects=False) as response:
                if allow404 and response.status_code == 404: return None
                if binary and response.status_code == 302:
                    return self.redirect(response.headers.get('Location'), started)
                require(response.status_code in ({200} if method == 'GET' else {200, 201}), 'GITHUB_REMOTE_RESPONSE')
                if binary:
                    return self.binary(response, started)
                raw = b''
                for chunk in response.iter_bytes():
                    raw += chunk; require(len(raw) <= 4 * 1024**2, 'GITHUB_REMOTE_METADATA_CAP')
                    require(time.monotonic() - started <= self.p['timeout_seconds'], 'GITHUB_REMOTE_WALL_CAP')
                return json.loads(raw)
        except httpx.HTTPError:
            raise StatusOnly('GITHUB_REQUEST_ACK_UNCONFIRMED') from None

    def binary(self, response, started):
        total = 0; checksum = hashlib.sha256()
        for chunk in response.iter_bytes():
            total += len(chunk); self.asset_bytes += len(chunk)
            require(total <= self.p['max_asset_bytes'] and self.asset_bytes <= self.p['max_total_bytes'],
                    'GITHUB_REMOTE_ASSET_CAP')
            require(time.monotonic() - started <= self.p['timeout_seconds'], 'GITHUB_REMOTE_WALL_CAP')
            checksum.update(chunk)
        return {'size': total, 'sha256': checksum.hexdigest()}

    def redirect(self, location, started):
        # GitHub documents this exact release-asset host. Never forward the
        # GitHub token, client auth, cookies, or a caller-controlled URL.
        require(type(location) is str and 1 <= len(location) <= 16384
                and all(33 <= ord(c) <= 126 for c in location), 'GITHUB_ASSET_REDIRECT_SCOPE')
        parsed = urlsplit(location)
        require(parsed.scheme == 'https' and parsed.netloc == DOWNLOAD_HOST and parsed.path.startswith('/')
                and parsed.path != '/' and not parsed.fragment and len(parsed.query) <= 8192,
                'GITHUB_ASSET_REDIRECT_SCOPE')
        self.checked(); self.reserve_request()
        index = len(list(self.operation.glob('request-*.json')))
        write(self.operation / f'request-{index:03d}.json', packed({'method': 'GET',
            'url': 'https://' + DOWNLOAD_HOST + '/[signed-location-redacted]', 'location_sha256': sha(location.encode()),
            'manifest_sha256': sha(packed(self.m)), 'body_sha256': None, 'credentials_forwarded': False}))
        timeout = float(self.p['timeout_seconds'])
        request = httpx.Request('GET', location, headers={'Accept': 'application/octet-stream',
            'User-Agent': 'Tulshe-canonical-release/1'}, extensions={'timeout': {
            name: timeout for name in ['connect', 'read', 'write', 'pool']}})
        response = self.client.send(request, stream=True, auth=None, follow_redirects=False)
        try:
            require(response.status_code == 200, 'GITHUB_ASSET_REDIRECT_RESPONSE')
            return self.binary(response, started)
        finally: response.close()

    def release_scope(self, value, *, draft=None):
        url = value.get('html_url') if type(value) is dict else None
        safe_url = type(url) is str and len(url) <= 1024 and url.startswith('https://github.com/' + self.p['repository'] + '/releases/')
        if safe_url:
            parsed = urlsplit(url)
            safe_url = not parsed.query and not parsed.fragment and '..' not in parsed.path
        require(type(value) is dict and type(value.get('id')) is int and value['id'] > 0
                and value.get('tag_name') == self.m['tag_name'] and value.get('name') == self.m['release_name']
                and value.get('target_commitish') == self.m['target_commit_sha']
                and value.get('body') == '<!-- tulshe-manifest:' + sha(packed(self.m)) + ' -->'
                and type(value.get('draft')) is bool and value.get('prerelease') is False
                and safe_url and (value['draft'] or url == 'https://github.com/' + self.p['repository'] + '/releases/tag/' + self.m['tag_name'])
                and (draft is None or value['draft'] is draft), 'GITHUB_REMOTE_RELEASE_SCOPE')
        return value

    def verify_remote(self, value):
        value = self.release_scope(value); assets = value.get('assets')
        require(type(assets) is list and len(assets) == len(ROLES)
                and {a.get('name') for a in assets} == set(ROLES.values()), 'GITHUB_REMOTE_ASSET_SET')
        verified = []
        for expected in self.m['assets']:
            a = next(a for a in assets if a['name'] == expected['name'])
            require(type(a.get('id')) is int and a['id'] > 0 and a.get('state') == 'uploaded'
                    and type(a.get('size')) is int and a['size'] == expected['size'], 'GITHUB_REMOTE_ASSET_SCOPE')
            observed = self.request('GET', '/repos/' + self.p['repository'] + '/releases/assets/' + str(a['id']), binary=True)
            require(observed == {'size': expected['size'], 'sha256': expected['sha256']}, 'GITHUB_REMOTE_ASSET_BYTES')
            verified.append({**expected, 'asset_id': a['id'], 'verified_download_sha256': observed['sha256']})
        self.verify_tag(allow_missing=value['draft'])
        return verified

    def verify_tag(self, *, allow_missing=False):
        ref = self.request('GET', '/repos/' + self.p['repository'] + '/git/ref/tags/' + self.m['tag_name'], allow404=allow_missing)
        if ref is None:
            # Draft release creation need not materialize the Git tag. It is
            # mandatory and checked again for an actual public release.
            return
        require(type(ref) is dict and type(ref.get('object')) is dict, 'GITHUB_REMOTE_TAG')
        obj = ref['object']
        if obj.get('type') == 'tag':
            require(type(obj.get('sha')) is str and COMMIT.fullmatch(obj['sha']), 'GITHUB_REMOTE_TAG')
            tag = self.request('GET', '/repos/' + self.p['repository'] + '/git/tags/' + obj['sha'])
            obj = tag.get('object', {})
        require(obj.get('type') == 'commit' and obj.get('sha') == self.m['target_commit_sha'], 'GITHUB_REMOTE_TAG_COMMIT')


def _operation(profile, m):
    return Path(profile['value']['operation_root']) / ('submit-' + sha(packed(m)))


@contextmanager
def _operation_lock(operation, *, create=False):
    flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    if create: flags |= os.O_CREAT | os.O_EXCL
    descriptor = os.open(operation / 'transport.lock', flags, 0o600)
    try:
        info = os.fstat(descriptor)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077 and info.st_nlink == 1, 'GITHUB_ORIGINAL_LOCK')
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if create: os.fsync(descriptor); sync(operation)
        yield
    finally: os.close(descriptor)


@contextmanager
def _client(client=None):
    if client is not None:
        yield client
    else:
        with httpx.Client(trust_env=False, follow_redirects=False) as owned:
            yield owned


def submit(profile, manifest, authorize, *, client=None):
    """Canonical server callback must recompute the same grant before each call."""
    require(authorize() == manifest, 'GITHUB_CANONICAL_AUTHORITY_CHANGED')
    root = verify_bundle(profile, manifest); operation = _operation(profile, manifest)
    if operation.exists() or operation.is_symlink(): raise StatusOnly('GITHUB_ORIGINAL_SUBMISSION_EXISTS')
    try: operation.mkdir(mode=0o700)
    except FileExistsError: raise StatusOnly('GITHUB_ORIGINAL_SUBMISSION_EXISTS') from None
    p = profile['value']
    try:
        sync(operation.parent)
        write(operation / 'intent.json', packed({'schema_version': SCHEMA + '-intent',
            'manifest': manifest, 'profile_sha256': profile['raw_sha256'], 'publication_mode': p['publication_mode'],
            'source_digest': source_digest(), 'automatic_retry': False}))
        with _operation_lock(operation, create=True), _client(client) as active:
            t = Transport(profile, manifest, authorize, active, operation)
            release = t.request('POST', '/repos/' + p['repository'] + '/releases', json_body={
                'tag_name': manifest['tag_name'], 'target_commitish': manifest['target_commit_sha'],
                'name': manifest['release_name'], 'body': '<!-- tulshe-manifest:' + sha(packed(manifest)) + ' -->',
                'draft': True, 'prerelease': False, 'generate_release_notes': False})
            t.release_scope(release, draft=True)
            write(operation / 'created.json', packed({'release_id': release['id']}))
            for a in manifest['assets']:
                raw = read(root / a['name'], p['max_asset_bytes'])
                uploaded = t.request('POST', '/repos/' + p['repository'] + '/releases/' + str(release['id'])
                    + '/assets?name=' + quote(a['name'], safe=''), upload=True, content=raw)
                require(uploaded.get('name') == a['name'] and uploaded.get('size') == a['size']
                        and uploaded.get('state') == 'uploaded', 'GITHUB_UPLOAD_ACK_SCOPE')
            observed = t.request('GET', '/repos/' + p['repository'] + '/releases/' + str(release['id']))
            t.release_scope(observed, draft=True); assets = t.verify_remote(observed)
            if p['publication_mode'] == 'publish':
                observed = t.request('PATCH', '/repos/' + p['repository'] + '/releases/' + str(release['id']),
                                     json_body={'draft': False})
                t.release_scope(observed, draft=False)
                observed = t.request('GET', '/repos/' + p['repository'] + '/releases/' + str(release['id']))
                t.release_scope(observed, draft=False)
                require({(a['id'], a['name'], a['size']) for a in observed['assets']} ==
                        {(a['asset_id'], a['name'], a['size']) for a in assets}, 'GITHUB_REMOTE_ASSET_SET_CHANGED')
                t.verify_tag()
            t.checked()
            return _finish(profile, manifest, operation, observed, assets, observed_only=False)
    except BaseException as error:
        try: write(operation / 'failure.json', packed({'schema_version': SCHEMA + '-failure',
            'error_class': type(error).__name__, 'status_only': True, 'automatic_retry': False}))
        except (OSError, ValueError): pass
        raise StatusOnly('GITHUB_ORIGINAL_SUBMISSION_STATUS_ONLY') from error


def observe(profile, manifest, authorize, *, client=None):
    """GET-only reconciliation; never finish an incomplete upload or publish."""
    try:
        return _observe(profile, manifest, authorize, client=client)
    except BaseException as error:
        raise StatusOnly('GITHUB_ORIGINAL_OBSERVATION_STATUS_ONLY') from error


def _observe(profile, manifest, authorize, *, client=None):
    require(authorize() == manifest, 'GITHUB_CANONICAL_AUTHORITY_CHANGED')
    verify_bundle(profile, manifest); operation = directory(_operation(profile, manifest))
    intent = json.loads(read(operation / 'intent.json'))
    require(intent['manifest'] == manifest and intent['profile_sha256'] == profile['raw_sha256']
            and intent['source_digest'] == source_digest(), 'GITHUB_ORIGINAL_INTENT_CHANGED')
    with _operation_lock(operation), _client(client) as active:
        # Reconciliation has its own immutable read-only observation namespace.
        observations = operation / 'observations'
        if not observations.exists(): observations.mkdir(mode=0o700); sync(operation)
        index = len(list(directory(observations).iterdir())); require(index < 100, 'GITHUB_OBSERVATION_CAP')
        area = observations / f'{index:04d}'; area.mkdir(mode=0o700); sync(observations)
        t = Transport(profile, manifest, authorize, active, area)
        created = operation / 'created.json'
        if created.exists():
            ident = json.loads(read(created))['release_id']
            require(type(ident) is int and ident > 0, 'GITHUB_ORIGINAL_RELEASE_ID')
            value = t.request('GET', '/repos/' + t.p['repository'] + '/releases/' + str(ident))
        else:
            values = t.request('GET', '/repos/' + t.p['repository'] + '/releases?per_page=100')
            require(type(values) is list and len(values) <= 100, 'GITHUB_RECONCILE_LIST_CAP')
            candidates = [v for v in values if v.get('tag_name') == manifest['tag_name']]
            require(len(candidates) == 1, 'GITHUB_ORIGINAL_RELEASE_UNCONFIRMED')
            value = candidates[0]
        t.release_scope(value); assets = t.verify_remote(value); t.checked()
        # A failed original publish cannot turn a draft into publication through
        # observation. Its truthful draft receipt cannot pass the final gate.
        return _finish(profile, manifest, area, value, assets, observed_only=True)


def _finish(profile, manifest, operation, remote, assets, *, observed_only):
    claims = {'schema_version': SCHEMA + '-receipt', 'source_kind': 'authenticated_artifact_delivery',
        **{k: manifest[k] for k in ['campaign_id', 'workspace_id', 'head_epoch', 'dataset_digest',
             'candidate_digest', 'final_evaluation_digest', 'base_revision', 'authorization_digest',
             'repository', 'target_commit_sha', 'tag_name']},
        'manifest_sha256': sha(packed(manifest)), 'profile_sha256': profile['raw_sha256'],
        'source_digest': source_digest(), 'release_id': remote['id'], 'release_url': remote['html_url'],
        'published': remote['draft'] is False, 'draft': remote['draft'],
        'artifact_roles': sorted(ROLES), 'assets': assets, 'all_remote_bytes_verified': True,
        'observed_only': observed_only, 'base_weights_included': False, 'raw_dataset_included': False}
    signed = _sign(claims, profile['key']); filename = operation / 'delivery.json'
    write(filename, packed(signed))
    return {'receipt_path': str(filename), 'receipt_sha256': sha(packed(signed)), 'claims': claims}


def verify_receipt(profile, manifest, checksum):
    """Read only an authority-derived original receipt or bounded observation."""
    require(type(checksum) is str and SHA.fullmatch(checksum), 'GITHUB_DELIVERY_RECEIPT_SHA256')
    operation = directory(_operation(profile, manifest)); candidates = [operation / 'delivery.json']
    intent = json.loads(read(operation / 'intent.json'))
    require(intent['manifest'] == manifest and intent['profile_sha256'] == profile['raw_sha256']
            and intent['source_digest'] == source_digest(), 'GITHUB_ORIGINAL_INTENT_CHANGED')
    observations = operation / 'observations'
    if observations.exists():
        entries = list(directory(observations).iterdir()); require(len(entries) <= 100, 'GITHUB_OBSERVATION_CAP')
        for item in entries:
            require(re.fullmatch(r'[0-9]{4}', item.name) and item.is_dir(), 'GITHUB_OBSERVATION_SCOPE')
            candidates.append(directory(item) / 'delivery.json')
    matched = []
    for candidate in candidates:
        if candidate.exists():
            raw = read(candidate)
            if sha(raw) == checksum: matched.append(json.loads(raw))
    require(len(matched) == 1, 'GITHUB_DELIVERY_ORIGINAL_RECEIPT')
    envelope = matched[0]
    require(set(envelope) == {'algorithm', 'claims', 'signature'} and envelope['algorithm'] == 'Ed25519', 'GITHUB_RECEIPT_SIGNATURE')
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try: Ed25519PublicKey.from_public_bytes(profile['public']).verify(base64.b64decode(envelope['signature'], validate=True), packed(envelope['claims']))
    except Exception: raise ValueError('GITHUB_RECEIPT_SIGNATURE') from None
    c = envelope['claims']
    require(c['schema_version'] == SCHEMA + '-receipt' and c['manifest_sha256'] == sha(packed(manifest))
            and c['profile_sha256'] == profile['raw_sha256'] and c['source_digest'] == source_digest()
            and all(c[k] == manifest[k] for k in ['campaign_id', 'workspace_id', 'head_epoch', 'dataset_digest',
                'candidate_digest', 'final_evaluation_digest', 'base_revision', 'authorization_digest',
                'repository', 'target_commit_sha', 'tag_name'])
            and c['source_kind'] == 'authenticated_artifact_delivery' and c['all_remote_bytes_verified'] is True
            and c['base_weights_included'] is False and c['raw_dataset_included'] is False
            and c['artifact_roles'] == sorted(ROLES) and type(c['published']) is bool
            and type(c['draft']) is bool and c['published'] is not c['draft'], 'GITHUB_DELIVERY_SCOPE')
    require([{k: a[k] for k in ['role', 'name', 'sha256', 'size']} for a in c['assets']] == manifest['assets']
            and all(a['verified_download_sha256'] == a['sha256'] for a in c['assets']), 'GITHUB_DELIVERY_BYTES')
    verify_bundle(profile, manifest)
    return c
