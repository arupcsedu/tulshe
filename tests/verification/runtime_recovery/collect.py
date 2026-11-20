"""Collect the scheduled recovery browser results and real ledger invariants.

This reads retained browser reports and current PostgreSQL state. It never
submits a job, restarts a process or calls a model/provider.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
OUT = ROOT / 'artifacts/verification/runtime-recovery'
PRIVATE = ROOT / '.data/runtime-recovery'

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def cases(suites):
    for suite in suites:
        for spec in suite.get('specs', []):
            for test in spec['tests']:
                last = test['results'][-1]
                yield {'title': spec['title'], 'project': test['projectName'], 'status': last['status'], 'duration_ms': last['duration']}
        yield from cases(suite.get('suites', []))

def main():
    os.environ.update(json.loads((ROOT / '.data/runtime-env.json').read_text()))
    from services.api.db import transaction
    from services.api.operations import database_metrics
    profiles = json.loads((PRIVATE / 'native-results.json').read_text())
    profiles.update(json.loads((PRIVATE / 'image-result.json').read_text()))
    expected = {'text', 'image', 'research-brief', 'speech', 'instrumental', 'effects', 'video'}
    if set(profiles) != expected: raise ValueError('The exact seven scheduled model families are required')
    browser_cases = []
    reports = []
    for name in ['text', 'research-brief', 'media', 'image']:
        path = PRIVATE / (name + '-results.json')
        value = json.loads(path.read_text())
        if value['stats']['unexpected'] or value['stats']['skipped'] or value['errors']:
            raise ValueError('Recovery browser report is not an unconditional pass: ' + name)
        browser_cases.extend(cases(value['suites']))
        reports.append({'path': str(path.relative_to(ROOT)), 'sha256': sha(path), 'stats': value['stats']})
    if len(browser_cases) != 7 or any(c['status'] != 'passed' for c in browser_cases):
        raise ValueError('Seven actual Chromium cases must have passed')
    with transaction() as conn:
        metrics = database_metrics(conn)
        ledger = {}
        for name, profile in profiles.items():
            job = conn.execute("SELECT id,state,charge_state,charged_credits,released_credits,max_credits FROM jobs WHERE id=%s", (profile['job_id'],)).fetchone()
            journal = conn.execute("SELECT count(*) n FROM journals WHERE job_id=%s AND kind IN ('settle','release')", (profile['job_id'],)).fetchone()['n']
            outbox = conn.execute('SELECT attempts,done,lease_until FROM outbox WHERE job_id=%s', (profile['job_id'],)).fetchone()
            purge = conn.execute('SELECT state,attempts FROM runtime_purges WHERE job_id=%s', (profile['job_id'],)).fetchone()
            held = conn.execute('SELECT COALESCE(sum(held),0) n FROM credit_lots WHERE workspace_id=%s', (profile['workspace_id'],)).fetchone()['n']
            if job['state'] not in {'completed', 'partial'} or journal != 1 or held or not outbox['done'] or outbox['attempts'] != 1:
                raise ValueError('Canonical job/settlement invariant failed: ' + name)
            if purge and purge['state'] != 'done': raise ValueError('Native purge is pending: ' + name)
            ledger[name] = {'job': job, 'settlement_journals': journal, 'outbox_attempts': outbox['attempts'], 'outbox_done': outbox['done'], 'execution_lease_cleared': outbox['lease_until'] is None, 'held_credits': held, 'runtime_purge': purge}
        financial = {k: metrics[k] for k in ['unbalanced_journals', 'wallet_projection_drift', 'terminal_unsettled', 'runtime_purge_pending', 'deletion_backlog']}
        if any(financial.values()): raise ValueError('Global financial or cleanup backlog remains')
    result = {
        'schema_version': '1.0.0', 'collected_at': datetime.now(timezone.utc).isoformat(),
        'scope': 'Fresh bounded post-restoration public web jobs on unchanged native images. Desktop Chromium only; not human/model quality, fleet/SLO or production qualification.',
        'browser_cases_passed': len(browser_cases), 'browser_cases': browser_cases, 'browser_reports': reports,
        'new_model_jobs': len(profiles), 'completed_jobs': sum(p['state'] == 'completed' for p in profiles.values()),
        'partial_jobs': sum(p['state'] == 'partial' for p in profiles.values()),
        'one_submit_per_job': all(p['generation_requests'] == 1 for p in profiles.values()),
        'profiles': profiles, 'ledger': ledger, 'global_invariants': financial,
        'conditioned_scope': 'Image/native-audio/Wan exact loaded health and pins were checked during restoration. Their prior output evidence is preserved; no conditioned generation was repeated.',
        'retained_harness_history': [{'command_issue': 'An initial anchored --grep matched no full Playwright titles.', 'exit_code': 1, 'application_job_submissions': 0, 'resolution': 'Removed the full-title anchor before executing the one text case.'}],
        'source_sha256': {str(p.relative_to(ROOT)): sha(p) for p in [Path(__file__), ROOT / 'tests/verification/runtime_recovery/recover.py', ROOT / 'apps/web/tests/browser/backend-native.spec.ts', ROOT / 'apps/web/tests/browser/backend-fixtures.ts', ROOT / 'apps/web/playwright.config.ts']},
        'production_qualified': False,
    }
    (OUT / 'smoke.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'passed_browser_cases': len(browser_cases), 'new_model_jobs': len(profiles), 'completed': result['completed_jobs'], 'partial': result['partial_jobs'], 'financial': financial}))

if __name__ == '__main__': main()
