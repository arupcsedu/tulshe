"""Synthetic local release evidence and mocked HTTP only; no credentials/network."""
from copy import deepcopy
import json
import os
from pathlib import Path

import httpx
import pytest

from services.model_lab import github_release as gh


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    root = tmp_path / 'private'; root.mkdir(mode=0o700)
    key = Ed25519PrivateKey.generate()
    private = root / 'key.pem'; public = root / 'public.raw'; token = root / 'token'
    gh.write(private, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    gh.write(public, key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
    gh.write(token, b'synthetic-test-token-never-valid')
    p = {'schema_version': gh.SCHEMA + '-profile', 'repository': 'arupcsedu/tulshe',
        'target_commit_sha': 'd' * 40, 'publication_mode': 'publish', 'operation_root': str(root),
        'token_file': str(token), 'signing_private_key_file': str(private), 'signing_public_key_file': str(public),
        'public_key_sha256': gh.sha(public.read_bytes()), 'source_digest': gh.source_digest(),
        'max_asset_bytes': 4096, 'max_total_bytes': 16384, 'max_requests': 32, 'timeout_seconds': 30}
    profile_file = root / 'profile.json'; raw = gh.packed(p); gh.write(profile_file, raw)
    monkeypatch.setenv(gh.PROFILE_ENV, str(profile_file)); monkeypatch.setenv(gh.PROFILE_SHA_ENV, gh.sha(raw))
    profile = gh.load_profile()
    assets = {role: ('synthetic-cleared-' + role).encode() for role in sorted(gh.ROLES)}
    candidate = gh.sha(assets['adapter']); evaluation = 'e' * 64
    tag = 'tulshe-ltx25-' + candidate[:12] + '-' + evaluation[:12]
    manifest = {'schema_version': gh.SCHEMA + '-manifest', 'campaign_id': 'campaign_synthetic', 'workspace_id': 'ws_synthetic',
        'head_epoch': 1, 'dataset_digest': 'a' * 64, 'candidate_digest': candidate,
        'final_evaluation_digest': evaluation, 'base_revision': 'b' * 40, 'authorization_digest': 'c' * 64,
        'repository': p['repository'], 'target_commit_sha': p['target_commit_sha'], 'tag_name': tag, 'release_name': tag,
        'assets': [{'role': role, 'name': gh.ROLES[role], 'size': len(assets[role]), 'sha256': gh.sha(assets[role])}
                   for role in sorted(assets)]}
    bundle = gh.bundle_directory(profile, manifest); bundle.mkdir(mode=0o700)
    gh.write(bundle / 'manifest.json', gh.packed(manifest))
    for role, data in assets.items(): gh.write(bundle / gh.ROLES[role], data)
    return {'profile': profile, 'manifest': manifest, 'assets': assets, 'root': root,
            'profile_file': profile_file, 'token': token, 'bundle': bundle}


class Remote:
    def __init__(self, w):
        self.w = w; self.requests = []; self.release = None; self.assets = {}; self.bodies = {}
        self.redirect = False; self.redirect_target = 'https://' + gh.DOWNLOAD_HOST + '/synthetic/file?signature=synthetic'
        self.redirect_status = 200; self.mutate_asset = False; self.fail = None; self.tag = 'd' * 40

    def handle(self, request):
        self.requests.append(request)
        path = request.url.path
        if request.url.host == gh.DOWNLOAD_HOST:
            assert 'authorization' not in request.headers and 'cookie' not in request.headers
            if self.redirect_status == 302:
                return httpx.Response(302, headers={'Location': 'https://evil.invalid/second'})
            return httpx.Response(self.redirect_status, content=self.bodies[self.redirect_id])
        assert request.url.host in {'api.github.com', 'uploads.github.com'}
        assert request.headers['Authorization'] == 'Bearer synthetic-test-token-never-valid'
        if path.endswith('/git/ref/tags/' + self.w['manifest']['tag_name']):
            return httpx.Response(200, json={'object': {'type': 'commit', 'sha': self.tag}})
        if request.method == 'POST' and path.endswith('/releases'):
            body = json.loads(request.content)
            assert body['draft'] is True and body['generate_release_notes'] is False
            self.release = {**body, 'id': 7, 'html_url': 'https://github.com/arupcsedu/tulshe/releases/tag/'
                + body['tag_name'], 'assets': []}
            if self.fail == 'create-after': raise httpx.ReadTimeout('synthetic lost ACK', request=request)
            return httpx.Response(201, json=self.release)
        if request.method == 'POST' and path.endswith('/assets'):
            assert request.url.host == 'uploads.github.com'
            name = request.url.params['name']; ident = len(self.assets) + 100
            value = {'id': ident, 'name': name, 'size': len(request.content), 'state': 'uploaded'}
            self.assets[name] = value; self.bodies[ident] = request.content
            self.release['assets'] = list(self.assets.values())
            if self.fail == 'upload-after': raise httpx.ReadTimeout('synthetic lost upload ACK', request=request)
            return httpx.Response(201, json=value)
        if request.method == 'PATCH':
            assert json.loads(request.content) == {'draft': False}
            self.release['draft'] = False
            if self.fail == 'publish-after': raise httpx.ReadTimeout('synthetic lost publish ACK', request=request)
            return httpx.Response(200, json=self.release)
        if path.endswith('/releases'):
            return httpx.Response(200, json=[self.release] if self.release else [])
        if '/releases/assets/' in path:
            ident = int(path.rsplit('/', 1)[1]); self.redirect_id = ident
            if self.redirect: return httpx.Response(302, headers={'Location': self.redirect_target})
            data = self.bodies[ident] + (b'changed' if self.mutate_asset else b'')
            return httpx.Response(200, content=data)
        if path.endswith('/releases/7'): return httpx.Response(200, json=self.release)
        raise AssertionError('unexpected mock route ' + request.method + ' ' + str(request.url))


def client(remote, **kwargs):
    return httpx.Client(transport=httpx.MockTransport(remote.handle), trust_env=False, **kwargs)


def submit(w, remote, authorize=None):
    with client(remote) as active:
        return gh.submit(w['profile'], w['manifest'], authorize or (lambda: w['manifest']), client=active)


def test_complete_release_verifies_all_remote_bytes_before_publication_and_signed_receipt(prepared):
    w = prepared; remote = Remote(w); result = submit(w, remote)
    claims = gh.verify_receipt(w['profile'], w['manifest'], result['receipt_sha256'])
    assert claims['published'] is True and claims['draft'] is False
    assert claims['all_remote_bytes_verified'] is True and claims['artifact_roles'] == sorted(gh.ROLES)
    assert {a['verified_download_sha256'] for a in claims['assets']} == {gh.sha(v) for v in w['assets'].values()}
    methods = [r.method for r in remote.requests]
    patch = methods.index('PATCH')
    assert len([r for r in remote.requests[:patch] if '/releases/assets/' in r.url.path]) == 5
    assert all(r.url.scheme == 'https' for r in remote.requests)
    original_count = len(remote.requests)
    with pytest.raises(gh.StatusOnly, match='ORIGINAL_SUBMISSION_EXISTS'): submit(w, remote)
    assert len(remote.requests) == original_count
    operation = gh._operation(w['profile'], w['manifest'])
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in operation.iterdir() if p.is_file())
    assert not any(b'synthetic-test-token' in p.read_bytes() for p in operation.iterdir() if p.is_file())


def test_single_approved_download_redirect_has_no_auth_or_cookies_even_with_client_defaults(prepared):
    w = prepared; remote = Remote(w); remote.redirect = True
    class LeakyDefaultAuth(httpx.Auth):
        def auth_flow(self, request):
            if request.url.host == gh.DOWNLOAD_HOST:
                request.headers['Authorization'] = 'must-never-be-injected'
            yield request
    # Deliberately hostile defaults prove fresh redirected requests do not
    # inherit either default headers, cookies or client authentication.
    with client(remote, headers={'Cookie': 'private=never-forward'}, cookies={'session': 'never-forward'},
                auth=LeakyDefaultAuth()) as active:
        result = gh.submit(w['profile'], w['manifest'], lambda: w['manifest'], client=active)
    assert result['claims']['published'] is True
    redirected = [r for r in remote.requests if r.url.host == gh.DOWNLOAD_HOST]
    assert len(redirected) == 5
    assert all('authorization' not in r.headers and 'cookie' not in r.headers for r in redirected)
    operation = gh._operation(w['profile'], w['manifest'])
    assert not any(b'signature=synthetic' in p.read_bytes() for p in operation.iterdir() if p.is_file())


@pytest.mark.parametrize('location', ['http://release-assets.githubusercontent.com/file',
    'https://evil.invalid/file', 'https://release-assets.githubusercontent.com.evil.invalid/file',
    'https://user:password@release-assets.githubusercontent.com/file',
    'https://release-assets.githubusercontent.com:8443/file', '//release-assets.githubusercontent.com/file',
    'https://release-assets.githubusercontent.com/file#fragment', 'https://release-assets.githubusercontent.com/'])
def test_other_redirects_fail_before_any_second_host_request(prepared, location):
    w = prepared; remote = Remote(w); remote.redirect = True; remote.redirect_target = location
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    assert not any(r.method == 'PATCH' or r.url.host not in {'api.github.com', 'uploads.github.com'} for r in remote.requests)
    assert not (gh._operation(w['profile'], w['manifest']) / 'delivery.json').exists()


def test_second_redirect_is_rejected_and_never_followed(prepared):
    w = prepared; remote = Remote(w); remote.redirect = True; remote.redirect_status = 302
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    assert len([r for r in remote.requests if r.url.host == gh.DOWNLOAD_HOST]) == 1
    assert not any(r.url.host == 'evil.invalid' for r in remote.requests)


@pytest.mark.parametrize('failure', ['create-after', 'upload-after', 'publish-after'])
def test_lost_ack_is_once_only_and_observation_never_replays_mutations(prepared, failure):
    w = prepared; remote = Remote(w); remote.fail = failure
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    before = len(remote.requests)
    with pytest.raises(gh.StatusOnly, match='ORIGINAL_SUBMISSION_EXISTS'): submit(w, remote)
    assert len(remote.requests) == before
    remote.fail = None
    with client(remote) as active:
        if failure == 'publish-after':
            result = gh.observe(w['profile'], w['manifest'], lambda: w['manifest'], client=active)
            assert result['claims']['published'] is True and result['claims']['observed_only'] is True
            assert gh.verify_receipt(w['profile'], w['manifest'], result['receipt_sha256'])['published'] is True
        else:
            with pytest.raises(gh.StatusOnly): gh.observe(w['profile'], w['manifest'], lambda: w['manifest'], client=active)
    assert all(r.method == 'GET' for r in remote.requests[before:])
    assert (gh._operation(w['profile'], w['manifest']) / 'failure.json').is_file()


def test_remote_corruption_prevents_publish_and_canonical_receipt(prepared):
    w = prepared; remote = Remote(w); remote.mutate_asset = True
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    assert not any(r.method == 'PATCH' for r in remote.requests)
    assert not (gh._operation(w['profile'], w['manifest']) / 'delivery.json').exists()


def test_draft_is_a_truthful_receipt_and_never_automatically_published(prepared):
    w = prepared; remote = Remote(w)
    w['profile']['value']['publication_mode'] = 'draft'
    # Update the server profile/pin, exactly as a separately approved fixture.
    raw = gh.packed(w['profile']['value']); w['profile_file'].write_bytes(raw)
    w['profile']['raw_sha256'] = gh.sha(raw)
    result = submit(w, remote)
    assert result['claims']['published'] is False and result['claims']['draft'] is True
    assert not any(r.method == 'PATCH' for r in remote.requests)


@pytest.mark.parametrize('damage', ['missing-role', 'extra-role', 'baseweights-name', 'path', 'bad-adapter-hash', 'size', 'repository'])
def test_arbitrary_manifest_or_asset_roles_rejected_with_zero_requests(prepared, damage):
    w = prepared; remote = Remote(w); m = w['manifest']
    if damage == 'missing-role': m['assets'].pop()
    elif damage == 'extra-role': m['assets'].append({'role': 'base_weights', 'name': 'base.safetensors', 'size': 1, 'sha256': 'a' * 64})
    elif damage == 'baseweights-name': m['assets'][0]['name'] = 'base-model.safetensors'
    elif damage == 'path': m['assets'][0]['path'] = '/private/key'
    elif damage == 'bad-adapter-hash': m['candidate_digest'] = 'f' * 64
    elif damage == 'size': m['assets'][0]['size'] = True
    else: m['repository'] = 'other/repository'
    with pytest.raises(ValueError): submit(w, remote)
    assert remote.requests == []


@pytest.mark.parametrize('damage', ['bundle-bytes', 'extra-file', 'manifest-bytes', 'profile-bytes', 'revoked'])
def test_local_changes_and_revoked_authority_never_submit(prepared, damage):
    w = prepared; remote = Remote(w); authorize = None
    if damage == 'bundle-bytes': (w['bundle'] / gh.ROLES['adapter']).write_bytes(b'changed')
    elif damage == 'extra-file': gh.write(w['bundle'] / 'raw-dataset.mp4', b'forbidden')
    elif damage == 'manifest-bytes': (w['bundle'] / 'manifest.json').write_bytes(b'{}')
    elif damage == 'profile-bytes': w['profile_file'].write_bytes(b'{}')
    else: authorize = lambda: {'changed': True}
    with pytest.raises((ValueError, gh.StatusOnly)): submit(w, remote, authorize)
    assert remote.requests == []


def test_authority_revocation_during_sequence_retains_original_and_stops_next_effect(prepared):
    w = prepared; remote = Remote(w); count = [0]
    def authorize():
        count[0] += 1
        if count[0] > 2: raise ValueError('revoked')
        return w['manifest']
    with pytest.raises(gh.StatusOnly): submit(w, remote, authorize)
    assert [r.method for r in remote.requests] == ['POST']
    assert (gh._operation(w['profile'], w['manifest']) / 'created.json').is_file()


def test_changed_remote_tag_prevents_publication(prepared):
    w = prepared; remote = Remote(w); remote.tag = 'f' * 40
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    assert not any(r.method == 'PATCH' for r in remote.requests)


def test_receipt_signature_or_canonical_scope_tampering_rejected(prepared):
    w = prepared; remote = Remote(w); result = submit(w, remote)
    filename = Path(result['receipt_path']); envelope = json.loads(filename.read_bytes())
    envelope['claims']['published'] = False
    filename.write_bytes(gh.packed(envelope))
    with pytest.raises(ValueError, match='SIGNATURE'):
        gh.verify_receipt(w['profile'], w['manifest'], gh.sha(filename.read_bytes()))


@pytest.mark.parametrize('field,value', [('repository', 'evil/tulshe'), ('target_commit_sha', 'main'),
    ('publication_mode', True), ('max_asset_bytes', True), ('max_requests', 100), ('timeout_seconds', 100),
    ('source_digest', 'f' * 64)])
def test_approved_profile_rejects_unbounded_or_changed_contract(prepared, monkeypatch, field, value):
    w = prepared; p = deepcopy(w['profile']['value']); p[field] = value
    raw = gh.packed(p); w['profile_file'].write_bytes(raw)
    monkeypatch.setenv(gh.PROFILE_SHA_ENV, gh.sha(raw))
    with pytest.raises(ValueError): gh.load_profile()


@pytest.mark.parametrize('kind', ['fifo', 'symlink', 'hardlink'])
def test_private_profile_input_cannot_block_or_follow_links(prepared, tmp_path, kind):
    w = prepared; p = w['profile_file']; raw = p.read_bytes(); p.unlink()
    if kind == 'fifo': os.mkfifo(p, 0o600)
    else:
        alternate = tmp_path / 'alternate'; alternate.write_bytes(raw); alternate.chmod(0o600)
        if kind == 'symlink': p.symlink_to(alternate)
        else: os.link(alternate, p)
    with pytest.raises(ValueError): gh.load_profile()


def test_request_intent_is_durable_before_every_actual_mutation(prepared):
    w = prepared; remote = Remote(w); handler = remote.handle
    def checked(request):
        if request.method != 'GET':
            operation = gh._operation(w['profile'], w['manifest'])
            saved = [json.loads(p.read_bytes()) for p in operation.glob('request-*.json')]
            assert any(v['method'] == request.method and v['url'] == str(request.url) for v in saved)
            assert json.loads((operation / 'intent.json').read_bytes())['manifest'] == w['manifest']
        return handler(request)
    with httpx.Client(transport=httpx.MockTransport(checked)) as active:
        gh.submit(w['profile'], w['manifest'], lambda: w['manifest'], client=active)


def test_remote_byte_cap_prevents_publication(prepared):
    w = prepared; remote = Remote(w)
    original = remote.handle
    def oversized(request):
        if '/releases/assets/' in request.url.path:
            remote.requests.append(request)
            return httpx.Response(200, content=b'x' * 4097)
        return original(request)
    with httpx.Client(transport=httpx.MockTransport(oversized), trust_env=False) as active:
        with pytest.raises(gh.StatusOnly): gh.submit(w['profile'], w['manifest'], lambda: w['manifest'], client=active)
    assert not any(r.method == 'PATCH' for r in remote.requests)


def test_lifetime_request_budget_includes_original_and_all_observations(prepared):
    w = prepared; remote = Remote(w); submit(w, remote)
    # The normal original consumed16 requests. Each complete GET observation
    # adds7; no new observation may reset the approved32-request ceiling.
    successes = 0
    for _ in range(5):
        with client(remote) as active:
            try:
                gh.observe(w['profile'], w['manifest'], lambda: w['manifest'], client=active)
                successes += 1
            except gh.StatusOnly:
                break
    assert successes >= 1 and len(remote.requests) <= w['profile']['value']['max_requests']
    assert all(r.method == 'GET' for r in remote.requests[16:])


def test_monotonic_response_deadline_is_enforced_without_http_retries(prepared, monkeypatch):
    w = prepared; remote = Remote(w); ticks = [0]
    def clock(): ticks[0] += 31; return ticks[0]
    monkeypatch.setattr(gh.time, 'monotonic', clock)
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    assert len(remote.requests) == 1 and remote.requests[0].method == 'POST'


def test_active_original_mutex_prevents_concurrent_observation(prepared):
    w = prepared; remote = Remote(w); submit(w, remote); before = len(remote.requests)
    with gh._operation_lock(gh._operation(w['profile'], w['manifest'])):
        with client(remote) as active:
            with pytest.raises(gh.StatusOnly): gh.observe(w['profile'], w['manifest'], lambda: w['manifest'], client=active)
    assert len(remote.requests) == before


def test_partial_pre_network_journal_remains_status_only_with_zero_requests(prepared, monkeypatch):
    w = prepared; remote = Remote(w); original = gh.write
    def write(p, raw):
        if p.name == 'intent.json': raise OSError('synthetic fsync uncertainty')
        return original(p, raw)
    monkeypatch.setattr(gh, 'write', write)
    with pytest.raises(gh.StatusOnly): submit(w, remote)
    assert remote.requests == []
    monkeypatch.setattr(gh, 'write', original)
    with pytest.raises(gh.StatusOnly, match='ORIGINAL_SUBMISSION_EXISTS'): submit(w, remote)
    assert remote.requests == []
