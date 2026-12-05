"""Synthetic/temp-only scanner controls; no daemon, image, network or service."""
from dataclasses import replace
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile

import pytest

SOURCE = Path(__file__).parents[1] / 'tools/scan_image_archive.py'
SPEC = importlib.util.spec_from_file_location('image_archive_scanner_candidate', SOURCE)
scan = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = scan
SPEC.loader.exec_module(scan)


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def tar(entries, *, fmt=tarfile.PAX_FORMAT):
    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode='w', format=fmt) as out:
        for name, body in entries:
            info = tarfile.TarInfo(name)
            info.mode = 0o644
            if isinstance(body, tarfile.TarInfo):
                out.addfile(body)
            else:
                info.size = len(body)
                out.addfile(info, io.BytesIO(body))
    return result.getvalue()


def image(layer, **extra):
    return {'architecture': 'amd64', 'os': 'linux',
            'config': {'Env': ['PATH=/usr/bin', 'TOKENIZERS_PARALLELISM=false']},
            'rootfs': {'type': 'layers', 'diff_ids': ['sha256:' + scan.sha(layer)]},
            'history': [{'created_by': 'RUN install public dependencies'}], **extra}


def docker(entries=None, *, cfg=None, cfg_raw=None, extra=(), layer=None, manifest_edit=None):
    layer = tar(entries or [('usr/lib/example.py', b'public source')]) if layer is None else layer
    raw = packed(image(layer) if cfg is None else cfg) if cfg_raw is None else cfg_raw
    config_name = scan.sha(raw) + '.json'
    manifest = [{'Config': config_name, 'RepoTags': ['example:synthetic'], 'Layers': ['layer/layer.tar']}]
    if manifest_edit:
        manifest_edit(manifest)
    return tar([('layer/layer.tar', layer), (config_name, raw), ('manifest.json', packed(manifest)), *extra])


def oci(*, compressed=True, broken_digest=False, bad_size=False, media=None):
    raw_layer = tar([('usr/lib/example.py', b'public')])
    layer = gzip.compress(raw_layer, mtime=0) if compressed else raw_layer
    config = packed(image(raw_layer))
    def desc(raw, kind):
        return {'mediaType': kind, 'digest': 'sha256:' + scan.sha(raw), 'size': len(raw)}
    layer_desc = desc(layer, media or next(iter(scan.OCI_GZIP if compressed else scan.OCI_LAYER)))
    if bad_size:
        layer_desc['size'] += 1
    manifest = packed({'schemaVersion': 2, 'mediaType': next(iter(scan.OCI_MANIFEST)),
                       'config': desc(config, next(iter(scan.OCI_CONFIG))), 'layers': [layer_desc]})
    index = packed({'schemaVersion': 2, 'manifests': [desc(manifest, next(iter(scan.OCI_MANIFEST)))]})
    layer_path = scan.sha(layer) if not broken_digest else 'a' * 64
    # References deliberately appear last, proving arbitrary tar member order.
    return tar([('blobs/sha256/' + layer_path, layer), ('blobs/sha256/' + scan.sha(config), config),
                ('blobs/sha256/' + scan.sha(manifest), manifest),
                ('oci-layout', packed({'imageLayoutVersion': '1.0.0'})), ('index.json', index)])


def run(tmp_path, raw=None, *, limits=None):
    p = tmp_path / 'synthetic.tar'
    p.write_bytes(docker() if raw is None else raw)
    return scan.scan_archive(p, limits=limits)


def codes(report):
    return {item['code'] for item in report['findings']}


@pytest.mark.parametrize('compressed', [False, True])
def test_docker_exact_input_hash_and_closed_pass(tmp_path, compressed):
    raw = docker()
    raw = gzip.compress(raw, mtime=0) if compressed else raw
    report = run(tmp_path, raw)
    assert report['passed'] and report['status'] == 'PASS', report
    assert report['archive_sha256'] == hashlib.sha256(raw).hexdigest()
    assert report['archive_size_bytes'] == len(raw)
    assert report['compression'] == ('gzip' if compressed else 'none')
    assert report['format'] == 'docker-save' and len(report['image_ids']) == 1
    assert report['scanner_source_sha256'] == scan.sha(SOURCE.read_bytes())
    assert report['scope']['files_extracted'] == report['scope']['images_executed_or_loaded'] == 0
    assert set(report) == {'schema_version', 'status', 'passed', 'archive_sha256', 'archive_size_bytes',
                           'compression', 'image_ids', 'scanner_source_sha256', 'format', 'limits',
                           'statistics', 'findings', 'unsupported', 'errors', 'scope'}


@pytest.mark.parametrize('compressed', [False, True])
def test_oci_layers_and_arbitrary_member_order(tmp_path, compressed):
    report = run(tmp_path, oci(compressed=compressed))
    assert report['passed'] and report['format'] == 'oci', report
    assert report['statistics']['layer_count'] == 1


@pytest.mark.parametrize('path,code', [
    ('root/.ssh/id_rsa', 'SSH_MATERIAL_PATH'),
    ('home/synthetic/.ssh/config', 'SSH_MATERIAL_PATH'),
    ('root/.netrc', 'NETRC_PATH'),
    ('root/.aws/credentials', 'AWS_CREDENTIAL_PATH'),
    ('root/.config/gh/hosts.yml', 'GITHUB_CREDENTIAL_PATH'),
    ('root/.git-credentials', 'GIT_CREDENTIAL_PATH'),
    ('root/.docker/config.json', 'DOCKER_CREDENTIAL_PATH'),
    ('root/.config/gcloud/application_default_credentials.json', 'CLOUD_CREDENTIAL_PATH'),
    ('root/.kube/config', 'KUBERNETES_CREDENTIAL_PATH'),
    ('root/.cache/huggingface/token', 'TOKEN_FILE_PATH'),
    ('root/token', 'TOKEN_FILE_PATH'),
    ('run/service.token', 'TOKEN_FILE_PATH'),
    ('etc/ssl/private/synthetic.key', 'PRIVATE_KEY_PATH'),
    ('app/.data/objects/synthetic', 'PRIVATE_APPLICATION_DATA_PATH'),
    ('app/.data/db/synthetic', 'PRIVATE_APPLICATION_DATA_PATH'),
    ('app/.data/keyrings/synthetic.json', 'PRIVATE_APPLICATION_DATA_PATH'),
    ('app/.data/runtime-env.json', 'PRIVATE_APPLICATION_CONFIG_PATH'),
    ('app/.data/service.token', 'PRIVATE_APPLICATION_CONFIG_PATH'),
    ('var/lib/postgresql/data/PG_VERSION', 'DATABASE_DATA_PATH'),
    ('app/.env', 'ENVIRONMENT_FILE_PATH'),
])
def test_credential_and_private_data_paths(tmp_path, path, code):
    report = run(tmp_path, docker([(path, b'SENTINEL_PAYLOAD_NEVER_EXPORT')]))
    assert not report['passed'] and code in codes(report)
    encoded = packed(report)
    assert path.encode() not in encoded and b'SENTINEL_PAYLOAD_NEVER_EXPORT' not in encoded
    assert all(set(row) == {'code', 'outer_member', 'layer_member', 'path_sha256'} for row in report['findings'])


def test_private_key_content_with_benign_filename(tmp_path):
    report = run(tmp_path, docker([('app/unrelated.txt', b'-----BEGIN OPENSSH PRIVATE KEY-----\nSENTINEL_SECRET')]))
    assert 'PRIVATE_KEY_FILE_CONTENT' in codes(report)
    assert b'SENTINEL_SECRET' not in packed(report)


def test_source_filename_is_not_itself_a_private_key(tmp_path):
    assert run(tmp_path, docker([('usr/lib/python/site-packages/example/private_key.py', b'# public module')]))['passed']


@pytest.mark.parametrize('name', ['HF_TOKEN', 'AWS_SECRET_ACCESS_KEY', 'API_KEY', 'PASSWORD', 'SIGNING_KEY'])
def test_config_secret_literal_names(tmp_path, name):
    layer = tar([('usr/lib/public.py', b'public')])
    cfg = image(layer, config={'Env': [name + '=SENTINEL_SECRET_VALUE']})
    report = run(tmp_path, docker(layer=layer, cfg=cfg))
    assert 'CONFIG_SECRET_ENV_LITERAL' in codes(report)
    assert b'SENTINEL_SECRET_VALUE' not in packed(report)


@pytest.mark.parametrize('env', [
    'TOKEN_FILE=/run/service.token', 'PRIVATE_KEY_PATH=/run/private.pem',
    'TOKENIZERS_PARALLELISM=false', 'HF_HUB_DISABLE_IMPLICIT_TOKEN=1',
    'HF_TOKEN=', 'PASSWORD=${RUNTIME_PASSWORD}', 'CUDA_VISIBLE_DEVICES=0',
])
def test_paths_and_boolean_controls_are_not_literal_secrets(tmp_path, env):
    layer = tar([('usr/lib/public.py', b'public')])
    assert run(tmp_path, docker(layer=layer, cfg=image(layer, config={'Env': [env]})))['passed']


@pytest.mark.parametrize('command,code', [
    ('RUN pip install https://synthetic:SECRET_SENTINEL@example.invalid/simple', 'AUTHENTICATED_URL_LITERAL'),
    ('RUN export PASSWORD=SECRET_SENTINEL', 'HISTORY_SECRET_ASSIGNMENT'),
    ('RUN export HF_TOKEN=hf_' + 'a' * 28, 'HIGH_CONFIDENCE_TOKEN_LITERAL'),
    ('RUN echo ghp_' + 'b' * 30, 'HIGH_CONFIDENCE_TOKEN_LITERAL'),
])
def test_history_rules_without_values_in_report(tmp_path, command, code):
    layer = tar([('usr/lib/public.py', b'public')])
    report = run(tmp_path, docker(layer=layer, cfg=image(layer, history=[{'created_by': command}])))
    assert code in codes(report)
    assert command.encode() not in packed(report) and b'SECRET_SENTINEL' not in packed(report)


def test_history_runtime_variable_reference_is_safe(tmp_path):
    layer = tar([('usr/lib/public.py', b'public')])
    report = run(tmp_path, docker(layer=layer, cfg=image(layer, history=[{'created_by': 'RUN HF_TOKEN=$RUNTIME_TOKEN public-tool'}])))
    assert report['passed']


@pytest.mark.parametrize('extension', ['safetensors', 'ckpt', 'gguf', 'pt', 'pth', 'bin', 'onnx', 'npz'])
def test_large_weight_candidates_without_payload_readback(tmp_path, extension):
    limits = replace(scan.Limits(), weight_bytes=32)
    report = run(tmp_path, docker([('opt/model.' + extension, b'x' * 64)]), limits=limits)
    assert 'LARGE_MODEL_WEIGHT_CANDIDATE' in codes(report)


def test_small_package_fixture_is_bounded_exception(tmp_path):
    limits = replace(scan.Limits(), weight_bytes=32, fixture_weight_bytes=128)
    report = run(tmp_path, docker([('usr/lib/python/site-packages/example/tests/fixtures/sample.pt', b'x' * 64)]), limits=limits)
    assert report['passed']


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'a/../../escape', 'C:/drive', 'a\\..\\escape'])
def test_no_outer_traversal(tmp_path, name):
    report = run(tmp_path, docker(extra=[(name, b'NO_EXTRACTION')]))
    assert not report['passed'] and report['errors']
    assert not (tmp_path / 'escape').exists()


def test_no_inner_traversal(tmp_path):
    report = run(tmp_path, docker([('../escape', b'NO_EXTRACTION')]))
    assert not report['passed'] and report['errors']
    assert not (tmp_path / 'escape').exists()


def test_symlink_targets_are_never_followed(tmp_path):
    info = tarfile.TarInfo('usr/bin/public-link')
    info.type, info.linkname = tarfile.SYMTYPE, '/nonexistent/private-target'
    report = run(tmp_path, docker([('unused', info)]))
    assert report['passed'] and report['statistics']['links_not_followed'] == 1
    assert not (tmp_path / 'usr').exists()


def test_earlier_layer_secret_is_not_hidden_by_later_whiteout(tmp_path):
    first = tar([('root/.netrc', b'private')])
    second = tar([('root/.wh..netrc', b'')])
    cfg = image(first)
    cfg['rootfs']['diff_ids'].append('sha256:' + scan.sha(second))
    raw = packed(cfg)
    outer = tar([('first/layer.tar', first), ('second/layer.tar', second), (scan.sha(raw) + '.json', raw),
                 ('manifest.json', packed([{'Config': scan.sha(raw) + '.json', 'RepoTags': None,
                                           'Layers': ['first/layer.tar', 'second/layer.tar']}]))])
    assert 'NETRC_PATH' in codes(run(tmp_path, outer))


def test_rootfs_content_digest_join(tmp_path):
    layer = tar([('usr/lib/example', b'public')])
    cfg = image(layer)
    cfg['rootfs']['diff_ids'] = ['sha256:' + 'a' * 64]
    report = run(tmp_path, docker(layer=layer, cfg=cfg))
    assert 'ROOTFS_DIFF_ID_MISMATCH' in report['errors']


@pytest.mark.parametrize('kwargs,code', [
    ({'broken_digest': True}, 'OCI_BLOB_DIGEST_MISMATCH'),
    ({'bad_size': True}, 'OCI_DESCRIPTOR_SIZE_OR_BLOB_MISMATCH'),
    ({'media': 'application/vnd.oci.image.layer.v1.tar+zstd'}, 'UNSUPPORTED_OCI_MEDIA_TYPE'),
])
def test_oci_integrity_and_media_refusals(tmp_path, kwargs, code):
    report = run(tmp_path, oci(**kwargs))
    assert not report['passed'] and code in report['errors']


@pytest.mark.parametrize('raw', [
    b'not a tar', docker()[:-15_000], gzip.compress(docker(), mtime=0)[:-12],
])
def test_truncation_or_malformed_is_not_pass(tmp_path, raw):
    assert not run(tmp_path, raw)['passed']


def test_duplicate_outer_member_refused(tmp_path):
    report = run(tmp_path, docker(extra=[('manifest.json', b'[]')]))
    assert 'DUPLICATE_OUTER_MEMBER' in report['errors']


def test_duplicate_json_key_refused(tmp_path):
    report = run(tmp_path, docker(cfg_raw=b'{"os":"linux","os":"windows"}'))
    assert 'DUPLICATE_JSON_KEY' in report['errors']


def test_unknown_file_is_explicit_nonpass(tmp_path):
    report = run(tmp_path, docker(extra=[('unknown-private-content', b'SENTINEL')]))
    assert not report['passed'] and report['status'] == 'UNSUPPORTED'
    assert report['unsupported'] == ['UNRECOGNIZED_OUTER_MEMBER']
    assert b'unknown-private-content' not in packed(report) and b'SENTINEL' not in packed(report)


@pytest.mark.parametrize('obj,code', [
    ({'config': {'Env': ['HF_TOKEN=UNREFERENCED_SENTINEL']}}, 'CONFIG_SECRET_ENV_LITERAL'),
    ({'password': 'UNREFERENCED_SENTINEL'}, 'METADATA_SECRET_FIELD_LITERAL'),
])
def test_unreferenced_json_is_scanned_too(tmp_path, obj, code):
    report = run(tmp_path, docker(extra=[('unused.json', packed(obj))]))
    assert not report['passed'] and code in codes(report)
    assert b'UNREFERENCED_SENTINEL' not in packed(report)


@pytest.mark.parametrize('where', ['outer', 'inner'])
def test_truncated_tar_padding_is_not_a_complete_archive(tmp_path, where):
    raw = docker()[:-1] if where == 'outer' else docker(layer=tar([('public', b'public')])[:-1])
    report = run(tmp_path, raw)
    assert not report['passed'] and 'INCOMPLETE_TAR_TERMINATOR' in report['errors']


@pytest.mark.parametrize('where', ['outer', 'inner'])
def test_concatenated_tar_after_first_eof_is_not_hidden(tmp_path, where):
    hidden = tar([('root/.netrc', b'NEVER_HIDDEN')])
    raw = docker() + hidden if where == 'outer' else docker(layer=tar([('public', b'public')]) + hidden)
    report = run(tmp_path, raw)
    assert not report['passed']
    assert any(code in report['errors'] for code in ('NONZERO_BUFFER_AFTER_TAR_END', 'NONZERO_AFTER_TAR_END'))


@pytest.mark.parametrize('changes', [
    {'archive_bytes': 10}, {'outer_tar_bytes': 1024}, {'layer_bytes': 1024},
    {'all_layer_bytes': 1024}, {'outer_members': 1}, {'layer_members': 0},
    {'all_layer_members': 0}, {'metadata_bytes': 10}, {'all_metadata_bytes': 10},
    {'path_bytes': 3}, {'all_outer_path_bytes': 3}, {'json_depth': 0}, {'json_nodes': 1},
])
def test_bounds_fail_closed(tmp_path, changes):
    report = run(tmp_path, limits=replace(scan.Limits(), **changes))
    assert not report['passed'] and report['errors']


def test_gzip_expansion_limit(tmp_path):
    report = run(tmp_path, gzip.compress(docker(), mtime=0), limits=replace(scan.Limits(), outer_tar_bytes=1024))
    assert not report['passed'] and 'STREAM_BYTE_LIMIT' in report['errors']


def test_no_sparse_outer_payload(tmp_path):
    sparse = tarfile.TarInfo('untrusted')
    sparse.type = tarfile.GNUTYPE_SPARSE
    report = run(tmp_path, tar([('unused', sparse)]))
    assert not report['passed']


@pytest.mark.parametrize('kind', [tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK])
def test_extended_headers_bounded_before_stdlib_reads_claimed_payload(tmp_path, kind):
    info = tarfile.TarInfo('extended')
    info.type, info.size = kind, 2**40
    raw = info.tobuf(format=tarfile.GNU_FORMAT) + b'\0' * 1024
    report = run(tmp_path, raw)
    assert report['errors'] == ['TAR_EXTENDED_METADATA_LIMIT']


def test_recursive_pax_chain_bounded_before_allocation(tmp_path):
    info = tarfile.TarInfo('extended')
    info.type, info.size = tarfile.XHDTYPE, 0
    raw = info.tobuf(format=tarfile.GNU_FORMAT) * 12 + b'\0' * 1024
    report = run(tmp_path, raw)
    assert report['errors'] == ['TAR_EXTENSION_DEPTH_LIMIT']


def test_gnu_sparse_pax_unsupported_before_map_processing(tmp_path):
    info = tarfile.TarInfo('sparse')
    info.pax_headers = {'GNU.sparse.major': '1', 'GNU.sparse.minor': '0', 'GNU.sparse.realsize': '1099511627776'}
    report = run(tmp_path, tar([('unused', info)]))
    assert report['errors'] == ['SPARSE_LAYER_UNSUPPORTED']


def test_new_report_mode_and_no_overwrite(tmp_path):
    target = tmp_path / 'report.json'
    scan.write_report(target, {'passed': True})
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        scan.write_report(target, {'passed': False})
    assert json.loads(target.read_bytes()) == {'passed': True}


def test_symlink_input_refused(tmp_path):
    archive = tmp_path / 'original.tar'
    archive.write_bytes(docker())
    link = tmp_path / 'alias.tar'
    link.symlink_to(archive)
    assert scan.scan_archive(link)['errors'] == ['ARCHIVE_SYMLINK_PATH']


def test_cli_summary_no_secret_values(tmp_path, capsys):
    archive = tmp_path / 'secret.tar'
    archive.write_bytes(docker([('root/.netrc', b'NEVER_PRINT_THIS_SECRET')]))
    target = tmp_path / 'report.json'
    assert scan.main(['--archive', str(archive), '--report', str(target)]) == 2
    assert 'NEVER_PRINT_THIS_SECRET' not in capsys.readouterr().out
    assert 'NEVER_PRINT_THIS_SECRET' not in target.read_text()


def test_source_has_no_resource_or_extract_operations():
    text = SOURCE.read_text()
    assert 'import subprocess' not in text and 'import socket' not in text
    assert '.extractall(' not in text and '.extract(' not in text
    assert 'os.system(' not in text and 'docker load' not in text


def public_policy(tmp_path, raw_archive, layer, name, body, *, kind='regular', link_hash=None):
    config=packed(image(layer));manifest=packed({'schemaVersion':2,'config':{'digest':'sha256:'+scan.sha(config)},'layers':[{'digest':'sha256:'+scan.sha(layer)}]})
    reference='https://registry-1.docker.io/v2/example/synthetic/manifests/sha256:'+scan.sha(manifest)
    evidence={'schema_version':'public-image-file-provenance-v1','reviewed':True,'archive_sha256':scan.sha(raw_archive),
        'public_images':[{'reference':reference,'root_sha256':scan.sha(manifest),'manifest_chain':[{'sha256':scan.sha(manifest),'json_utf8':manifest.decode()}],
          'config':{'sha256':scan.sha(config),'json_utf8':config.decode()},'anonymous_registry_get':True}], 'public_source_files':[]}
    evidence_raw=packed(evidence);(tmp_path/'public-image-provenance-v1.json').write_bytes(evidence_raw);(tmp_path/'public-image-provenance-v1.json').chmod(0o600)
    value={'schema_version':'reviewed-public-image-files-v1','reviewed':True,'archive_sha256':scan.sha(raw_archive),'provenance_sha256':scan.sha(evidence_raw),
        'entries':[{'id':'public_fixture_1','relative_path':name,'kind':kind,'sha256':scan.sha(body)if kind=='regular'else None,
          'link_target_sha256':link_hash,'size_bytes':len(body)if kind=='regular'else 0,'codes':['PRIVATE_KEY_FILE_CONTENT']if kind=='regular'else['PRIVATE_KEY_PATH'],
          'layer_diff_id':'sha256:'+scan.sha(layer),'provenance':{'classification':'public-upstream-image-layer','reference':reference,
            'revision':scan.sha(manifest),'evidence_sha256':scan.sha(evidence_raw),'license':'upstream-image-notice-set','reviewed':True}}]}
    policy=tmp_path/'public-image-files-v1.json';policy.write_bytes(packed(value));policy.chmod(0o600);return policy,value,evidence


def scan_public(tmp_path, raw_archive, policy):
    archive=tmp_path/'public-test.tar';archive.write_bytes(raw_archive)
    return scan.scan_archive(archive,reviewed_public_files_path=policy)


def test_realistic_literal_systemd_backslash_is_linux_data(tmp_path):
    report=run(tmp_path,docker([(r'usr/lib/systemd/system/system-systemd\x2dcryptsetup.slice',b'public unit')]))
    assert report['passed']


def test_broad_marker_detection_is_preserved(tmp_path):
    report=run(tmp_path,docker([('usr/share/public.py',b'HEADER = b"-----BEGIN PRIVATE KEY-----"')]))
    assert 'PRIVATE_KEY_FILE_CONTENT' in codes(report)


def test_exact_reviewed_public_file_pass_is_transparent(tmp_path):
    name='usr/share/example/synthetic.pem';body=b'-----BEGIN PRIVATE KEY-----\nSYNTHETIC_TEST_ONLY'
    layer=tar([(name,body)]);raw=docker(layer=layer);policy,_,_=public_policy(tmp_path,raw,layer,name,body)
    assert not run(tmp_path,raw)['passed']
    report=scan_public(tmp_path,raw,policy)
    assert report['passed'] and report['findings']==[]
    assert report['scope']['reviewed_public_files_sha256']==scan.sha(policy.read_bytes())
    match=report['scope']['reviewed_public_file_matches'][0]
    assert match['file_sha256']==scan.sha(body)and match['kind']=='regular'
    assert body not in packed(report)and name.encode()not in packed(report)


@pytest.mark.parametrize('change', ['path','sha','size','code','layer','review','archive','zero_provenance','unknown_key'])
def test_review_unknown_mismatch_or_incomplete_never_passes(tmp_path,change):
    name='usr/share/example/synthetic.pem';body=b'-----BEGIN PRIVATE KEY-----\nSYNTHETIC_TEST_ONLY';layer=tar([(name,body)]);raw=docker(layer=layer)
    policy,value,_=public_policy(tmp_path,raw,layer,name,body);row=value['entries'][0]
    if change=='path':row['relative_path']='other/file.pem'
    if change=='sha':row['sha256']='a'*64
    if change=='size':row['size_bytes']+=1
    if change=='code':row['codes']=['PRIVATE_KEY_PATH']
    if change=='layer':row['layer_diff_id']='sha256:'+'a'*64
    if change=='review':value['reviewed']=False
    if change=='archive':value['archive_sha256']='a'*64
    if change=='zero_provenance':row['provenance']['evidence_sha256']='0'*64
    if change=='unknown_key':row['unknown']='not allowed'
    policy.write_bytes(packed(value));report=scan_public(tmp_path,raw,policy)
    assert not report['passed']


def test_missing_real_public_proof_cannot_be_replaced_by_hash_assertion(tmp_path):
    name='usr/share/example/synthetic.pem';body=b'-----BEGIN PRIVATE KEY-----';layer=tar([(name,body)]);raw=docker(layer=layer)
    policy,_,_=public_policy(tmp_path,raw,layer,name,body)
    (tmp_path/'public-image-provenance-v1.json').unlink()
    assert not scan_public(tmp_path,raw,policy)['passed']


@pytest.mark.parametrize('change',['raw_metadata','config_link','unproven_layer','unreviewed','authenticated_reference'])
def test_public_provenance_chain_failures(tmp_path,change):
    name='usr/share/example/synthetic.pem';body=b'-----BEGIN PRIVATE KEY-----';layer=tar([(name,body)]);raw=docker(layer=layer)
    policy,value,evidence=public_policy(tmp_path,raw,layer,name,body);image=evidence['public_images'][0]
    if change=='raw_metadata':image['config']['json_utf8']+=' '
    if change=='config_link':image['config']['sha256']='a'*64
    if change=='unproven_layer':value['entries'][0]['layer_diff_id']='sha256:'+'a'*64
    if change=='unreviewed':evidence['reviewed']=False
    if change=='authenticated_reference':image['reference']='https://user:PRIVATE_SENTINEL@registry-1.docker.io/test'
    raw_evidence=packed(evidence);(tmp_path/'public-image-provenance-v1.json').write_bytes(raw_evidence)
    value['provenance_sha256']=scan.sha(raw_evidence);value['entries'][0]['provenance']['evidence_sha256']=scan.sha(raw_evidence)
    policy.write_bytes(packed(value));report=scan_public(tmp_path,raw,policy)
    assert not report['passed']and b'PRIVATE_SENTINEL'not in packed(report)


def test_exact_public_layer_binds_zero_byte_link_and_actual_target(tmp_path):
    name='opt/cmake/Windows_TemporaryKey.pfx';info=tarfile.TarInfo(name);info.type=tarfile.SYMTYPE;info.linkname='../../pkgs/public-template.pfx'
    layer=tar([('unused',info)]);raw=docker(layer=layer);policy,_,_=public_policy(tmp_path,raw,layer,name,b'',kind='link')
    report=scan_public(tmp_path,raw,policy)
    assert report['passed']
    match=report['scope']['reviewed_public_file_matches'][0]
    assert match['file_sha256']is None and match['link_target_sha256']==scan.sha(info.linkname.encode())
    assert match['link_target_binding']=='whole_verified_public_layer'


def test_link_target_change_is_not_covered_by_old_public_layer(tmp_path):
    name='opt/cmake/Windows_TemporaryKey.pfx';info=tarfile.TarInfo(name);info.type=tarfile.SYMTYPE;info.linkname='../../pkgs/public-template.pfx'
    layer=tar([('unused',info)]);raw=docker(layer=layer);policy,_,_=public_policy(tmp_path,raw,layer,name,b'',kind='link')
    info.linkname='/unproven/other-target.pfx';changed=docker(layer=tar([('unused',info)]))
    assert not scan_public(tmp_path,changed,policy)['passed']


def test_explicit_link_target_hash_mismatch_refuses(tmp_path):
    name='opt/cmake/Windows_TemporaryKey.pfx';info=tarfile.TarInfo(name);info.type=tarfile.SYMTYPE;info.linkname='public-template.pfx'
    layer=tar([('unused',info)]);raw=docker(layer=layer);policy,_,_=public_policy(tmp_path,raw,layer,name,b'',kind='link',link_hash='a'*64)
    assert not scan_public(tmp_path,raw,policy)['passed']
