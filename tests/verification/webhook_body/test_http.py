"""One finite actual-source HTTP campaign; no default database fixture/import."""
import subprocess


def test_actual_webhook_caps_raw_bytes_deadline_and_cleanup(tmp_path):
    from .campaign import ROOT, run
    source = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True,
                            text=True, check=True, timeout=2).stdout.strip()
    result = run(tmp_path / 'owned-webhook-http', source)
    assert result['passed'], (result.get('next_case'), result.get('error_class'),
                             result.get('error_message'), tmp_path)
    assert len(result['cases']) == 14
    assert result['all_guard_counters_zero']
