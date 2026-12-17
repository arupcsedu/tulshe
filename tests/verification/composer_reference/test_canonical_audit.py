"""Offline checks for the audit's fail-closed read-only and custody boundary."""
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

SOURCE = Path(__file__).with_name('canonical_audit.py')
spec = importlib.util.spec_from_file_location('composer_canonical_audit', SOURCE)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


@pytest.fixture
def private(tmp_path):
    tmp_path.chmod(0o700)
    return tmp_path


def write(path, value):
    path.write_text(json.dumps(value))
    path.chmod(0o600)
    return path


def test_frozen_json_cannot_be_replaced_or_mutated_between_reads(private):
    path = write(private / 'state.json', {'job_id': 'acknowledged'})
    evidence = audit.Evidence()
    assert evidence.json(path) == {'job_id': 'acknowledged'}
    write(path, {'job_id': 'different'})
    with pytest.raises(ValueError, match='frozen_evidence_changed'):
        evidence.recheck()


@pytest.mark.parametrize('contents', ['{"job_id":"one","job_id":"two"}', '{"credits":NaN}', '{"credits":Infinity}'])
def test_json_rejects_ambiguous_or_nonfinite_receipts(private, contents):
    path = private / 'state.json'; path.write_text(contents); path.chmod(0o600)
    with pytest.raises(ValueError):
        audit.Evidence().json(path)


def test_evidence_cannot_escape_through_symlinks_or_hardlinks(private):
    original = write(private / 'original.json', {'ok': True})
    alias = private / 'alias.json'; alias.symlink_to(original)
    with pytest.raises(ValueError, match='canonical_absolute_path_required'):
        audit.Evidence().json(alias)
    alias.unlink(); os.link(original, alias)
    with pytest.raises(ValueError, match='owned_bounded_regular_file_required'):
        audit.Evidence().json(original)


@pytest.mark.parametrize('query', ['UPDATE jobs SET state=\'completed\'', 'DELETE FROM journals',
                                  'SELECT 1; DELETE FROM jobs', 'SELECT * FROM jobs FOR UPDATE',
                                  'WITH x AS (DELETE FROM jobs RETURNING *) SELECT * FROM x'])
def test_sql_wrapper_rejects_mutating_or_ambiguous_queries_before_driver(query):
    called = []
    db = audit.ReadOnly(SimpleNamespace(execute=lambda *args: called.append(args)))
    with pytest.raises(ValueError, match='read_only_select_required'):
        db.all(query)
    assert called == []


def test_sql_wrapper_binds_parameters_and_never_interpolates_identities():
    calls = []
    def execute(query, values):
        calls.append((query, values)); return SimpleNamespace(fetchall=lambda: [{'count': 1}])
    db = audit.ReadOnly(SimpleNamespace(execute=execute))
    assert db.one('SELECT count(*) count FROM jobs WHERE id=%s', ("job_'",)) == {'count': 1}
    assert calls == [('SELECT count(*) count FROM jobs WHERE id=%s', ("job_'",))]


def test_database_default_is_parsed_without_executing_configuration(private):
    folder = private / 'services/api'; folder.mkdir(parents=True)
    (folder / 'config.py').write_text("raise RuntimeError('must never run')\nDATABASE_URL = os.getenv('DATABASE_URL', 'postgresql://example')\n")
    assert audit.database_route(private, {}, audit.Evidence()) == 'postgresql://example'
    assert audit.database_route(private, {'DATABASE_URL': 'private-local-dsn'}, audit.Evidence()) == 'private-local-dsn'


def test_ledger_requires_one_balanced_reserve_and_one_balanced_settlement():
    job = {'id': 'job_case', 'workspace_id': 'workspace_alpha', 'max_credits': 150, 'charged_credits': 150}
    journals = [{'id': name, 'kind': name, 'operation_id': name + ':job_case', 'workspace_id': 'workspace_alpha'}
                for name in ('reserve', 'settle')]
    postings = {'reserve': [{'lot_id': 'lot', 'account': 'available', 'credits': -150},
                             {'lot_id': 'lot', 'account': 'held', 'credits': 150}],
                'settle': [{'lot_id': 'lot', 'account': 'held', 'credits': -150},
                            {'lot_id': 'lot', 'account': 'spent', 'credits': 150}]}
    class DB:
        def all(self, query, values):
            return journals if 'FROM journals' in query else postings[values[0]]
        def one(self, query, values): return {'total': 150}
    assert audit.ledger_audit(DB(), job)['held_posting_sum'] == 0
    postings['settle'][1]['credits'] = 149
    with pytest.raises(ValueError, match='unbalanced_job_journal'):
        audit.ledger_audit(DB(), job)


def test_cli_requires_explicit_readonly_action_and_acknowledged_cases_before_any_sql(private, monkeypatch):
    with pytest.raises(SystemExit) as missing:
        audit.main([])
    assert missing.value.code == 2
    root = private / 'main'; run = root / '.data/composer-reference-main-canary/20261217T040605Z-ef99d4'
    run.mkdir(parents=True, mode=0o700)
    path = write(run / 'state.json', {'schema_version': 'composer-reference-main-canary-v1',
                                    'mode': 'image-run', 'account': 'alice', 'stamp': run.name,
                                    'generation_intent': True, 'job_id': 'job_unfinished'})
    called = []
    monkeypatch.setattr(audit.subprocess, 'run', lambda *a, **k: called.append(a))
    monkeypatch.setattr(audit.subprocess, 'check_output', lambda *a, **k: called.append(a))
    output = root / '.data/audit'
    assert audit.main(['--run-read-only-audit', '--project-root', str(root), '--image-state', str(path),
                       '--video-state', str(path), '--output', str(output)]) == 1
    report = json.loads((output / 'report.json').read_text())
    assert report['failure'] == 'completed_acknowledged_original_canary_required'
    assert report['main_sql_read_only'] is True and report['native_generation_calls'] == 0
    assert called == []
    assert not output.stat().st_mode & 0o077


@pytest.mark.parametrize('requests', [[], [{'Driver':'nvidia','Count':-1,'DeviceIDs':[],'Capabilities':[['gpu']]}],
    [{'Driver':'nvidia','Count':0,'DeviceIDs':['0','4'],'Capabilities':[['gpu']]}],
    [{'Driver':'nvidia','Count':0,'DeviceIDs':['1'],'Capabilities':[['gpu']]}]])
def test_gpu_boundary_rejects_all_device_or_wrong_physical_assignments(requests):
    with pytest.raises(ValueError, match='exact_physical_gpu_request_required'):
        audit.device_request({'HostConfig':{'DeviceRequests':requests}}, 0)


def test_gpu_boundary_accepts_only_the_exact_single_physical_a100():
    for device in (0, 4):
        audit.device_request({'HostConfig':{'DeviceRequests':[{'Driver':'nvidia','Count':0,
            'DeviceIDs':[str(device)],'Capabilities':[['gpu']]}]}}, device)
