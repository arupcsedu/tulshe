"""Explicit, pinned reconciliation of an original pre-send GPU0 rollover.

Only the exact stopped optional cell may be renamed and removed from applied
metadata. Original intent/backup, containers and profiles are retained. Any
previous recovery namespace or original rename-sent record is status-only.
Importing this module never contacts Docker, PostgreSQL or hardware.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re

from infra.gpu import private_ltx_rollover as base

ctl = base.ctl
SCHEMA = 'tulshe-private-ltx-presend-recovery-v1'
PLAN_FIELDS = {'schema_version', 'deployment_root', 'expected_record_sha256', 'gpu_uuid',
               'original_intent_sha256', 'original_applied_sha256', 'expected_fault_sha256',
               'expected_marker_sha256', 'original_sources', 'recovery_sources'}


def sources():
    root = Path(__file__).resolve().parents[2]
    return {name: base.digest((root / name).read_bytes()) for name in (
        'infra/gpu/private_ltx_rollover_recovery.py', 'infra/gpu/private_ltx_rollover.py',
        'infra/gpu/two_a100.py')}


def validate_plan(filename, expected_sha256):
    base.require(type(expected_sha256) is str and base.SHA.fullmatch(expected_sha256), 'RECOVERY_PLAN_PIN')
    raw = base.read(filename)
    base.require(base.digest(raw) == expected_sha256, 'RECOVERY_PLAN_CHANGED')
    value = json.loads(raw)
    base.require(type(value) is dict and set(value) == PLAN_FIELDS and value['schema_version'] == SCHEMA + '-plan',
                 'RECOVERY_PLAN_SCHEMA')
    base.path(value['deployment_root'])
    for key in ('expected_record_sha256', 'original_intent_sha256', 'original_applied_sha256',
                'expected_fault_sha256', 'expected_marker_sha256'):
        base.require(type(value[key]) is str and base.SHA.fullmatch(value[key]), 'RECOVERY_PLAN_PIN')
    base.require(type(value['gpu_uuid']) is str and base.UUID.fullmatch(value['gpu_uuid']), 'RECOVERY_PLAN_UUID')
    base.require(value['recovery_sources'] == sources(), 'RECOVERY_SOURCE_CHANGED')
    old = value['original_sources']
    base.require(type(old) is dict and set(old) == {'infra/gpu/private_ltx_rollover.py', 'infra/gpu/two_a100.py'}
                 and all(type(v) is str and base.SHA.fullmatch(v) for v in old.values()), 'RECOVERY_ORIGINAL_SOURCE_PIN')
    return {'value': value, 'sha256': expected_sha256, 'path': str(base.path(filename))}


def _plan_current(plan):
    base.require(base.digest(base.read(plan['path'])) == plan['sha256']
                 and json.loads(base.read(plan['path'])) == plan['value']
                 and plan['value']['recovery_sources'] == sources(), 'RECOVERY_PLAN_OR_SOURCE_CHANGED')


def _bound_file(filename, expected):
    raw = base.read(filename)
    base.require(base.digest(raw) == expected, 'RECOVERY_BOUND_FILE_CHANGED')
    return raw, base.identity(filename.lstat())


def _check_file(filename, raw, identity):
    base.require(base.read(filename) == raw and base.identity(filename.lstat()) == identity,
                 'RECOVERY_BOUND_FILE_CHANGED')


def _remove_exact(filename, raw, identity):
    _check_file(filename, raw, identity)
    filename.unlink()
    base.fsync_directory(filename.parent)


def _original(plan, docker):
    value = plan['value']
    base.require(value['recovery_sources'] == sources(), 'RECOVERY_SOURCE_CHANGED')
    directory = base.private_directory(base.operation_directory(value['expected_record_sha256']))
    base.require({p.name for p in directory.iterdir()} == {'intent.json', 'original-applied.json'},
                 'RECOVERY_ORIGINAL_NOT_PRESEND')
    original = base.read(directory / 'original-applied.json')
    intent_raw = base.read(directory / 'intent.json')
    base.require(base.digest(original) == value['original_applied_sha256']
                 and base.digest(intent_raw) == value['original_intent_sha256'], 'RECOVERY_ORIGINAL_CHANGED')
    intent = json.loads(intent_raw)
    base.require(type(intent) is dict and intent.get('schema_version') == base.SCHEMA + '-intent'
                 and type(intent.get('device')) is int and intent['device'] == 0
                 and intent.get('profile') == base.KEY and intent.get('gpu_uuid') == value['gpu_uuid']
                 and intent.get('expected_record_sha256') == value['expected_record_sha256']
                 and intent.get('original_applied_sha256') == base.digest(original)
                 and intent.get('sources') == value['original_sources']
                 and all(type(intent.get(k)) is int and intent[k] == 0 for k in ('model_starts', 'model_stops')),
                 'RECOVERY_ORIGINAL_INTENT')
    current = base.snapshot(docker, value['expected_record_sha256'])
    applied, deployment, record, row, retired = current
    base.require(applied == original and intent.get('record') == record
                 and intent.get('container_id') == row['Id']
                 and intent.get('container_fingerprint') == ctl.fingerprint(row)
                 and intent.get('container_state') == row['State']
                 and intent.get('canonical_name') == ctl.CELLS[base.KEY].name
                 and intent.get('retired_name') == retired, 'RECOVERY_ORIGINAL_STATE_CHANGED')
    return directory, intent, current


def _controls(plan, directory):
    value = plan['value']; fault = ctl.STATE / 'devices/0/controller.poison'; marker = ctl.STATE / 'maintenance/0.json'
    fault_raw, fault_id = _bound_file(fault, value['expected_fault_sha256'])
    marker_raw, marker_id = _bound_file(marker, value['expected_marker_sha256'])
    expected = {'reason': 'private_ltx_rollover_uncertain', 'device': 0,
                'expected_record_sha256': value['expected_record_sha256'], 'journal': str(directory), 'status_only': True}
    f = json.loads(fault_raw)
    base.require(f == expected and type(f.get('device')) is int and f['device'] == 0
                 and f.get('status_only') is True, 'RECOVERY_FAULT_SCOPE')
    m = json.loads(marker_raw)
    base.require(type(m) is dict and set(m) == {'owner', 'device', 'profile'} and type(m['device']) is int
                 and m['device'] == 0 and m['profile'] == ctl.DEFAULT_PROFILE
                 and type(m['owner']) is str and re.fullmatch(r'[0-9a-f]{32}', m['owner'])
                 and marker_raw.endswith(b'\n'), 'RECOVERY_MARKER_SCOPE')
    base.require([p.name for p in fault.parent.iterdir() if p.name.endswith('.poison')] == ['controller.poison'],
                 'RECOVERY_OTHER_FAULT')
    return {'fault': (fault, fault_raw, fault_id), 'marker': (marker, marker_raw, marker_id)}


def _unchanged_controls(controls):
    for args in controls.values():_check_file(*args)


@contextmanager
def admission_guard(controls):
    """Authenticate the existing durable maintenance fence under admission lock.

    As in admission_maintenance, the transaction ends before idle() takes the
    same lock through its own connection. The retained marker blocks all new
    admissions throughout; no replacement owner or maintenance file is made.
    """
    from services.api import capacity
    from services.api.db import transaction
    base.require(capacity.maintenance_path(0) == controls['marker'][0], 'RECOVERY_DEPLOYMENT_ROOT')
    with transaction() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(7092123)')
        _unchanged_controls(controls)
    yield


def _live(plan, docker, deployment, controls):
    from infra.gpu.ltx_campaign_probe import verify_physical_uuid
    _unchanged_controls(controls)
    ctl.idle(0)
    base.all_cold(docker, deployment)
    verify_physical_uuid(0, plan['value']['gpu_uuid'])
    ctl.drained(0)
    _unchanged_controls(controls)


def release_controls(controls):
    from services.api.db import transaction
    with transaction() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(7092123)')
        _unchanged_controls(controls)
        # The owned maintenance fence is removed last while admission is locked.
        _remove_exact(*controls['fault'])
        _remove_exact(*controls['marker'])


def _retain(controls, error):
    # Never overwrite a changed/new owner. Preserve the original pinned bytes
    # only if absent; the padded maintenance fence remains on all body failures.
    for filename, raw, _identity in controls.values():
        try:
            if not filename.exists() and not filename.is_symlink():base.write(filename, raw)
        except BaseException:pass


def recover(docker, plan):
    """Finish this exact pre-send operation once; never retry a rename intent."""
    _plan_current(plan)
    base.require(base.path(plan['value']['deployment_root']) == ctl.ROOT, 'RECOVERY_DEPLOYMENT_ROOT')
    controls = None; claimed = False
    with ctl.exclusive(), base.device_lock():
        recovery = base.operation_directory(plan['value']['expected_record_sha256']) / 'presend-recovery-v1'
        if recovery.exists() or recovery.is_symlink():raise base.StatusOnly('RECOVERY_ORIGINAL_NAMESPACE_EXISTS')
        directory, old_intent, current = _original(plan, docker)
        controls = _controls(plan, directory)
        original, deployment, record, row, retired = current
        recovery = directory / 'presend-recovery-v1'
        try:
            with admission_guard(controls):
                _live(plan, docker, deployment, controls)
                # Reopen all original facts immediately before once-only claim.
                again = _original(plan, docker)
                base.require(base.inspect_identity(again[2][3]) == base.inspect_identity(row),
                             'RECOVERY_SNAPSHOT_CHANGED')
                recovery.mkdir(mode=0o700);claimed = True;base.fsync_directory(directory)
                recovery_intent = {'schema_version': SCHEMA + '-intent', 'plan_sha256': plan['sha256'],
                    'original_intent_sha256': plan['value']['original_intent_sha256'],
                    'expected_fault_sha256': plan['value']['expected_fault_sha256'],
                    'expected_marker_sha256': plan['value']['expected_marker_sha256'],
                    'container_id': row['Id'], 'retired_name': retired, 'sources': sources(),
                    'model_starts': 0, 'model_stops': 0, 'gpu4_mutations': 0}
                base.write(recovery / 'intent.json', base.packed(recovery_intent))
                _plan_current(plan)
                base.require(base.read(ctl.STATE / 'applied.json') == original
                             and plan['value']['recovery_sources'] == sources(), 'RECOVERY_SOURCE_OR_APPLIED_CHANGED')
                _live(plan, docker, deployment, controls)
                observed = docker.inspect(row['Id'])
                base.require(base.inspect_identity(observed) == base.inspect_identity(row)
                             and docker.inspect(retired) is None, 'RECOVERY_SNAPSHOT_CHANGED')
                base.write(recovery / 'rename-sent.json', base.packed({'container_id': row['Id'],
                    'retired_name': retired, 'recovery_intent_sha256': base.digest(base.packed(recovery_intent))}))
                docker.rename(row['Id'], retired)
                observed = docker.inspect(row['Id'])
                base.require(observed and observed['Name'] == '/' + retired
                             and ctl.fingerprint(observed) == ctl.fingerprint(row)
                             and observed['State'] == row['State']
                             and docker.inspect(ctl.CELLS[base.KEY].name) is None, 'RECOVERY_RENAME_UNCONFIRMED')
                base.write(recovery / 'renamed.json', base.packed({'container_id': row['Id'], 'retired_name': retired}))
                updated = deepcopy(deployment);del updated['cells'][base.KEY]
                replacement = base.packed(updated) + b'\n'
                _plan_current(plan)
                base.replace_applied(original, replacement, recovery)
                _live(plan, docker, updated, controls)
                receipt = {**recovery_intent, 'schema_version': SCHEMA + '-receipt', 'status': 'completed',
                    'device': 0, 'gpu_uuid': plan['value']['gpu_uuid'], 'profile': base.KEY,
                    'expected_record_sha256': plan['value']['expected_record_sha256'],
                    'original_applied_sha256': base.digest(original), 'applied_sha256': base.digest(replacement),
                    'removed_keys': [base.KEY], 'other_records_unchanged': True, 'original_files_retained': True,
                    'original_container_retained': True, 'original_profiles_retained': True,
                    'physical_drain_verified': True, 'container_removals': 0}
                base.write(recovery / 'receipt.json', base.packed(receipt))
                base.require(base.read(recovery / 'receipt.json') == base.packed(receipt)
                             and base.read(ctl.STATE / 'applied.json') == replacement
                             and sources() == plan['value']['recovery_sources'], 'RECOVERY_FINAL_STATE_CHANGED')
                _plan_current(plan)
                final = docker.inspect(row['Id'])
                base.require(final and final['Name'] == '/' + retired
                             and ctl.fingerprint(final) == ctl.fingerprint(row) and final['State'] == row['State'],
                             'RECOVERY_FINAL_CONTAINER_CHANGED')
                _live(plan, docker, updated, controls)
                release_controls(controls)
                return {**receipt, 'receipt_sha256': base.digest(base.packed(receipt)),
                        'receipt_path': str(recovery / 'receipt.json'), 'status_only': False}
        except BaseException as error:
            if claimed:
                _retain(controls, error)
                raise base.StatusOnly('RECOVERY_UNCERTAIN_KEEP_ORIGINAL_AND_RECOVERY_JOURNALS') from error
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--expected-plan-sha256', required=True)
    parser.add_argument('--validate-only', action='store_true')
    args = parser.parse_args()
    plan = validate_plan(args.plan, args.expected_plan_sha256)
    if args.validate_only:
        print(json.dumps({'valid': True, 'plan_sha256': plan['sha256'], 'runtime_calls': 0}));return
    base.deployment(plan['value']['deployment_root'])
    docker = ctl.Docker()
    try:print(json.dumps(recover(docker, plan), sort_keys=True))
    finally:docker.client.close()


if __name__ == '__main__':main()
