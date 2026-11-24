"""Failure evidence must be useful without adopting private application files."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from tools.ci import browser_diagnostics as diagnostics

STAMP='20261124T190000Z-abcdef'


@pytest.fixture
def campaign(tmp_path):
    folder=tmp_path/'.data/calculator-browser'/STAMP;folder.mkdir(parents=True)
    reports=tmp_path/'.data/reports';reports.mkdir()
    for name in diagnostics.FILES:(folder/name).write_text('isolated '+name+'\n')
    return {'root':tmp_path,'reports':reports,'receipt':{'private_logs':str(folder)},
        'script':'calculator_tools','name':'calculator-browser','stamp':STAMP}


def test_only_exact_whitelisted_fixture_files_are_retained_with_hashes(campaign):
    folder=Path(campaign['receipt']['private_logs'])
    for name in ('keys.json','control.json','profiles.json','operations.sqlite'):(folder/name).write_text('must not upload')
    manifest=diagnostics.capture(**campaign);target=campaign['reports']/manifest['directory']
    assert manifest['available'] is True
    assert {path.name for path in target.iterdir()}==set(diagnostics.FILES)|{'manifest.json'}
    assert json.loads((target/'manifest.json').read_text())==manifest
    for row in manifest['files']:
        assert (target/row['file']).read_bytes()==(folder/row['source_name']).read_bytes()
        assert row['sha256']==hashlib.sha256((target/row['file']).read_bytes()).hexdigest()
        assert row['truncated'] is False


def test_large_logs_keep_bounded_head_and_tail_with_explicit_preview_hash(campaign,monkeypatch):
    monkeypatch.setattr(diagnostics,'MAX_FILE_BYTES',128)
    folder=Path(campaign['receipt']['private_logs']);raw=b'HEAD'+b'x'*512+b'TAIL'
    (folder/'worker.log').write_bytes(raw)
    manifest=diagnostics.capture(**campaign);row=next(r for r in manifest['files'] if r['source_name']=='worker.log')
    copied=(campaign['reports']/manifest['directory']/row['file']).read_bytes()
    assert len(copied)==row['captured_size_bytes']==128
    assert copied.startswith(b'HEAD') and copied.endswith(b'TAIL') and b'bounded diagnostic preview' in copied
    assert row['truncated'] is True and row['source_size_bytes']==len(raw)
    assert row['file']=='worker.log.preview.txt' and row['sha256']==hashlib.sha256(copied).hexdigest()
    assert (folder/'worker.log').read_bytes()==raw


@pytest.mark.parametrize('change',[
    'foreign-folder','old-stamp','relative','symlink-folder','symlink-parent',
    'unknown-script','unsafe-name','unsafe-stamp','outside-reports',
])
def test_unowned_diagnostic_paths_reject_before_copy(campaign,change):
    folder=Path(campaign['receipt']['private_logs']);root=campaign['root']
    if change=='foreign-folder':
        other=root/'.data/runtime';other.mkdir();campaign['receipt']['private_logs']=str(other)
    elif change=='old-stamp':
        other=folder.with_name('20261123T190000Z-abcdef');other.mkdir();campaign['receipt']['private_logs']=str(other)
    elif change=='relative':campaign['receipt']['private_logs']=str(folder.relative_to(root))
    elif change=='symlink-folder':
        other=folder.with_name('original');folder.rename(other);folder.symlink_to(other,target_is_directory=True)
    elif change=='symlink-parent':
        other=folder.parent.with_name('original');folder.parent.rename(other);folder.parent.symlink_to(other,target_is_directory=True)
    elif change=='unknown-script':campaign['script']='runtime'
    elif change=='unsafe-name':campaign['name']='../../runtime'
    elif change=='unsafe-stamp':campaign['stamp']='../runtime'
    else:campaign['reports']=root/'outside'
    with pytest.raises(ValueError):diagnostics.capture(**campaign)
    assert not list((root/'.data/reports').iterdir())


def test_whitelisted_symlink_cannot_upload_a_keyring(campaign):
    folder=Path(campaign['receipt']['private_logs']);secret=campaign['root']/'.data/keys.json'
    secret.write_text('private-keyring-marker');(folder/'worker.log').unlink();(folder/'worker.log').symlink_to(secret)
    with pytest.raises(OSError):diagnostics.capture(**campaign)
    assert all(b'private-keyring-marker' not in path.read_bytes()
        for path in campaign['reports'].rglob('*') if path.is_file())


def test_fifo_diagnostic_is_rejected_without_waiting_for_a_writer(campaign):
    path=Path(campaign['receipt']['private_logs'])/'worker.log';path.unlink();os.mkfifo(path)
    with pytest.raises(ValueError):diagnostics.capture(**campaign)


def test_output_symlink_cannot_redirect_capture(campaign):
    other=campaign['root']/'.data/runtime';other.mkdir()
    (campaign['reports']/'calculator-browser-diagnostics').symlink_to(other,target_is_directory=True)
    with pytest.raises(ValueError):diagnostics.capture(**campaign)
    assert not list(other.iterdir())


def test_existing_evidence_is_never_overwritten(campaign):
    target=campaign['reports']/'calculator-browser-diagnostics';target.mkdir()
    previous=target/'report.json';previous.write_text('original evidence')
    with pytest.raises(FileExistsError):diagnostics.capture(**campaign)
    assert previous.read_text()=='original evidence'


def test_old_fixture_without_log_field_does_not_adopt_any_directory(tmp_path):
    result=diagnostics.capture(tmp_path,tmp_path/'reports',{},script='calculator_tools',name='calculator-browser',stamp=STAMP)
    assert result=={'available':False,'reason':'fixture_did_not_report_logs','files':[]}
    assert not list(tmp_path.iterdir())


def test_missing_reported_directory_is_not_inferred_or_created(campaign):
    folder=Path(campaign['receipt']['private_logs'])
    for path in folder.iterdir():path.unlink()
    folder.rmdir()
    with pytest.raises(ValueError):diagnostics.capture(**campaign)
    assert not folder.exists()
