"""CPU-only scheduler controls. Fake processes never invoke native tooling."""
from pathlib import Path
from copy import deepcopy
from contextlib import contextmanager
import hashlib
import json
import os
import stat
import subprocess
from types import SimpleNamespace

import pytest

from tools import ltx_qualification_autorun as a


@pytest.mark.parametrize('image_case', ['missing', 'wrong_id', 'wrong_recipe', 'unlabeled', 'valid'])
def test_native_image_preflight_precedes_controller_and_native_calls(tmp_path, monkeypatch, image_case):
    """A pruned or mismatched image must be rejected before peer eviction."""
    tmp_path.chmod(0o700)
    image_id = 'sha256:' + 'a'*64
    recipe = 'b'*64
    record = tmp_path/'image-record.json'
    record.write_text(json.dumps({'recipe_digest': recipe}))
    record.chmod(0o600)
    events = []

    class FakeDocker:
        def __init__(self):
            self.client = self

        def call(self, method, path):
            events.append(('image_get', method, path))
            assert method == 'GET' and path == '/images/' + image_id + '/json'
            if image_case == 'missing':
                raise RuntimeError('FAKE_IMAGE_NOT_FOUND')
            return {'Id': 'sha256:' + 'c'*64 if image_case == 'wrong_id' else image_id,
                'Config': {'Labels': {} if image_case == 'unlabeled' else
                    {a.probe.LABEL: 'd'*64 if image_case == 'wrong_recipe' else recipe}}}

        def inspect(self, *_):
            pytest.fail('Image preflight must finish before native container inspection.')

        def close(self):
            events.append(('close',))

    @contextmanager
    def fake_exclusive():
        events.append(('fake_lock',))
        yield

    def applied(_):
        events.append(('applied',))
        assert image_case == 'valid', 'An invalid image reached controller state inspection.'
        raise RuntimeError('FAKE_NEXT_GUARD')

    def forbidden(*_, **__):
        pytest.fail('No further native or controller call is permitted in this preflight test.')

    gpu = SimpleNamespace(Docker=FakeDocker, exclusive=fake_exclusive, applied=applied,
        assert_activation_faults_clear=forbidden, foreign_allocations=forbidden,
        attest_clone=forbidden, idle=forbidden)
    monkeypatch.setattr(a.probe, '_deployment', lambda _: gpu)
    monkeypatch.setattr(a.probe, 'assert_pre_eviction_contexts', forbidden)
    runtime = object.__new__(a.Runtime)  # Never construct a live recovery adapter.
    runtime.meta = {'deployment_root': str(tmp_path)}
    runtime.plan = {'image_record_path': str(record),
        'image_record_sha256': hashlib.sha256(record.read_bytes()).hexdigest(), 'image_digest': image_id}
    expected = 'FAKE_IMAGE_NOT_FOUND' if image_case == 'missing' else (
        'FAKE_NEXT_GUARD' if image_case == 'valid' else 'AUTO_NATIVE_IMAGE_UNAVAILABLE')
    with pytest.raises(RuntimeError, match='^' + expected + '$'):
        runtime.native_ready()
    assert events[:2] == [('fake_lock',), ('image_get', 'GET', '/images/' + image_id + '/json')]
    assert events[-1] == ('close',)
    assert ('applied',) in events if image_case == 'valid' else ('applied',) not in events


class Clock:
    def __init__(self):
        self.now = 0.

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeChild:
    def __init__(self, code, clock):
        self.returncode = code
        self.pid = os.getpid()
        self.args = ['synthetic-driver-never-executed']
        self.clock = clock

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.clock.sleep(timeout or 1)
            raise subprocess.TimeoutExpired(self.args, timeout)
        return self.returncode

    def kill(self):
        pytest.fail('A status timeout must never kill a native custodian.')

    def terminate(self):
        pytest.fail('A status timeout must never terminate a native custodian.')

    def send_signal(self, *_):
        pytest.fail('The scheduler must never signal an uncertain native operation.')


@pytest.fixture
def launch(tmp_path):
    tmp_path.chmod(0o700)
    output = tmp_path/'new-native-output'
    command = {'argv': ['synthetic-driver-never-executed', 'run', '--output', str(output)],
        'cwd': str(tmp_path), 'environment': {'PYTHONDONTWRITEBYTECODE': '1'}}
    return command, tmp_path/'dispatch.json', tmp_path/'native.log', output


def invoke(launch, *, code=0, clock=None, factory=None, timeout=3):
    command, dispatch, log, _ = launch
    clock = clock or Clock()
    return a.run_native_once(command, dispatch, log, timeout_seconds=timeout,
        popen=factory or (lambda *args, **kwargs: FakeChild(code, clock)),
        monotonic=clock.monotonic, sleep=clock.sleep)


def test_durable_exclusive_dispatch_precedes_the_only_spawn(launch, monkeypatch):
    command, dispatch, _, _ = launch
    clock = Clock(); events = []; original = os.fsync
    def fsync(fd):
        events.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
        original(fd)
    monkeypatch.setattr(a.os, 'fsync', fsync)
    calls = []
    def factory(argv, **kwargs):
        assert dispatch.exists() and dispatch.stat().st_mode & 0o777 == 0o600
        assert 'file' in events and 'directory' in events
        assert argv == command['argv'] and kwargs.get('shell', False) is False
        calls.append(argv)
        return FakeChild(0, clock)
    assert invoke(launch, factory=factory, clock=clock) == 0
    assert len(calls) == 1


def test_nonzero_return_is_an_outcome_for_artifact_validation_not_an_automatic_retry(launch):
    assert invoke(launch, code=1) == 1
    assert launch[1].exists()


def test_duplicate_dispatch_never_spawns_again_even_when_output_is_absent(launch):
    calls = []
    def factory(*args, **kwargs):
        calls.append(args)
        return FakeChild(0, Clock())
    assert invoke(launch, factory=factory) == 0
    assert not launch[3].exists()
    before = launch[1].read_bytes()
    with pytest.raises(a.AutoBlocked):
        invoke(launch, factory=factory)
    assert len(calls) == 1 and launch[1].read_bytes() == before


def test_existing_empty_operation_directory_is_not_permission_to_relaunch(launch):
    launch[3].mkdir(mode=0o700)
    def forbidden(*args, **kwargs):
        pytest.fail('An existing operation namespace must never be relaunched.')
    with pytest.raises(a.AutoBlocked):
        invoke(launch, factory=forbidden)
    assert launch[3].is_dir()


def test_timeout_retains_original_claim_and_never_signals_or_retries(launch, monkeypatch):
    clock = Clock(); calls = []
    monkeypatch.setattr(a.os, 'kill', lambda *args, **kwargs: pytest.fail('No process signals.'))
    monkeypatch.setattr(a.os, 'killpg', lambda *args, **kwargs: pytest.fail('No process-group signals.'))
    def factory(*args, **kwargs):
        calls.append(args)
        return FakeChild(None, clock)
    with pytest.raises(a.AutoBlocked):
        invoke(launch, factory=factory, clock=clock, timeout=2)
    assert launch[1].exists() and len(calls) == 1
    with pytest.raises(a.AutoBlocked):
        invoke(launch, factory=factory, clock=clock, timeout=2)
    assert len(calls) == 1
    # The original native output is neither synthesized nor removed by timeout.
    assert not launch[3].exists()


def test_spawn_exception_burns_the_once_claim_without_reissue(launch):
    calls = []
    def factory(*args, **kwargs):
        calls.append(args)
        raise OSError('Synthetic uncertain spawn acknowledgement.')
    with pytest.raises((a.AutoBlocked, OSError)):
        invoke(launch, factory=factory)
    assert launch[1].exists()
    with pytest.raises(a.AutoBlocked):
        invoke(launch, factory=factory)
    assert len(calls) == 1


COMPARISON_CHECKS = {
    'midpoint_weights', 'midpoint_all_state', 'final_weights', 'final_optimizer',
    'final_cpu_rng', 'final_cuda_rng', 'final_all_state', 'loss_history',
    'gradient_history', 'checkpoint_histories_bound', 'cache_maps', 'sigma_suffix',
    'caption_suffix', 'adapter_matches_final_weights', 'cuda_not_initialized',
}


@pytest.fixture
def resume_plan(tmp_path):
    root = tmp_path/'operations'
    profiles = []
    for trial, seed in [('S02', 42), ('S09', 42), ('S15', 42), ('S17', 43), ('S18', 42)]:
        ident = trial.lower()
        operations = {role: ident+'-'+role for role in a.ROLES}
        commands = {}
        for role, name in operations.items():
            argv = ['synthetic-driver-never-executed', '-B', '-m',
                'infra.gpu.ltx_campaign_probe', 'run', '--output', str(root/name),
                '--image-record', str(tmp_path/'image.json'),
                '--dataset-root', str(tmp_path/'dataset'), '--import-id', '1'*64,
                '--expected-manifest-digest', '2'*64, '--deployment-root', str(tmp_path),
                '--weights', str(tmp_path/'weights'), '--ffmpeg', str(tmp_path/'ffmpeg'),
                '--gpu-uuid', 'GPU-00000000-0000-0000-0000-000000000004',
                '--trial', trial, '--steps', '4', '--max-wall-seconds', '300',
                '--training-seed', str(seed), '--deterministic']
            if role == 'interrupted':
                argv.append('--stop-after-checkpoint')
            elif role == 'resumed':
                argv += ['--resume-from', str(root/operations['interrupted']/'output/training/checkpoints/step-00002')]
            commands[role] = {'argv': argv, 'cwd': str(tmp_path), 'environment': {}}
        profiles.append({'id': ident, 'operations': operations, 'commands': commands,
            'config': {'trial_id': trial, 'recipe': {'training_seed': seed}}})
    return {'host_probe_root': str(root), '_external_sha256': 'a'*64,
        'source_commit': 'b'*40, 'maximum_native_operations': 15,
        'image_digest': 'sha256:'+'8'*64,
        'expected_new_updates': 40, 'profiles': profiles,
        'budgets': {'stage_max_retained_bytes': 24*a.GIB, 'stage_max_wall_seconds': 10800}}


def comparison_result(plan, profile):
    checks = {key: True for key in COMPARISON_CHECKS}
    if profile['config']['trial_id'] == 'S17':
        checks['empty_caption_control_exercised'] = True
    return {'schema_version': 'ltx-broader-interrupted-resume-comparison-v1',
        'passed': True, 'plan_sha256': plan['_external_sha256'],
        'profile_id': profile['id'], 'source_commit': plan['source_commit'],
        'physical_device': 4, 'training_seed': profile['config']['recipe']['training_seed'],
        'checks': checks,
        'receipt_sha256': {role: str(i+1)*64 for i, role in enumerate(a.ROLES)},
        'intent_sha256': {role: str(i+4)*64 for i, role in enumerate(a.ROLES)},
        'interrupted_midpoint_manifest_sha256': '7'*64,
        'quality_qualified': False, 'main_app_resume_qualified': False,
        'techniques_completed': False}


def test_capacity_reserves_full_output_and_snapshot_inside_unchanged_ceiling(resume_plan):
    a.require_capacity(15*a.GIB, 0, 480, resume_plan)
    with pytest.raises(a.AutoBlocked):
        a.require_capacity(15*a.GIB+1, 0, 480, resume_plan)
    assert resume_plan['budgets']['stage_max_retained_bytes'] == 24*a.GIB


@pytest.mark.parametrize('elapsed,outer', [(10321, 480), (10800, 1000), (0, 479)])
def test_capacity_reserves_the_whole_host_observation_window(resume_plan, elapsed, outer):
    with pytest.raises(a.AutoBlocked):
        a.require_capacity(0, elapsed, outer, resume_plan)


@pytest.mark.parametrize('role', ['fresh', 'interrupted', 'resumed'])
def test_command_selection_preserves_exact_original_role_argv_and_namespace(resume_plan, role):
    profile = resume_plan['profiles'][0]
    before = deepcopy(profile)
    assert a.command_for(resume_plan, profile, role) == profile['commands'][role]
    assert profile == before


@pytest.mark.parametrize('mutation', ['wrong_output', 'duplicate_output', 'fresh_stop_flag', 'fresh_resume_source', 'resumed_from_fresh'])
def test_command_role_and_checkpoint_lineage_cannot_be_substituted(resume_plan, mutation):
    profile = resume_plan['profiles'][0]
    role = 'resumed' if mutation == 'resumed_from_fresh' else 'fresh'
    argv = profile['commands'][role]['argv']
    if mutation == 'wrong_output':
        argv[argv.index('--output')+1] += '-replacement'
    elif mutation == 'duplicate_output':
        argv += ['--output', argv[argv.index('--output')+1]]
    elif mutation == 'fresh_stop_flag':
        argv.append('--stop-after-checkpoint')
    elif mutation == 'fresh_resume_source':
        argv += ['--resume-from', '/synthetic/checkpoint']
    else:
        # A fresh midpoint can have equal bytes but is still the wrong lineage.
        argv[argv.index('--resume-from')+1] = str(Path(resume_plan['host_probe_root'])/
            profile['operations']['fresh']/'output/training/checkpoints/step-00002')
    with pytest.raises(a.AutoBlocked):
        a.command_for(resume_plan, profile, role)


def test_comparison_requires_the_full_actual_state_check_set_and_correct_scope(resume_plan):
    profile = resume_plan['profiles'][0]
    result = comparison_result(resume_plan, profile)
    a.verify_comparison(result, resume_plan, profile)
    assert not result['quality_qualified'] and not result['main_app_resume_qualified']


@pytest.mark.parametrize('mutation', ['empty_checks', 'missing_optimizer', 'failed_rng', 'integer_true',
    'bad_plan', 'bad_profile', 'bad_seed', 'bad_device', 'missing_receipts',
    'same_original_receipts', 'missing_midpoint', 'quality_override', 'main_app_override'])
def test_comparison_exit_or_passed_flag_alone_cannot_complete_a_profile(resume_plan, mutation):
    profile = resume_plan['profiles'][0]; result = comparison_result(resume_plan, profile)
    if mutation == 'empty_checks': result['checks'] = {}
    elif mutation == 'missing_optimizer': del result['checks']['final_optimizer']
    elif mutation == 'failed_rng': result['checks']['final_cuda_rng'] = False
    elif mutation == 'integer_true': result['checks']['final_weights'] = 1
    elif mutation == 'bad_plan': result['plan_sha256'] = '0'*64
    elif mutation == 'bad_profile': result['profile_id'] = 'different'
    elif mutation == 'bad_seed': result['training_seed'] = 43
    elif mutation == 'bad_device': result['physical_device'] = 0
    elif mutation == 'missing_receipts': del result['receipt_sha256']
    elif mutation == 'same_original_receipts': result['receipt_sha256'] = dict.fromkeys(a.ROLES, 'c'*64)
    elif mutation == 'missing_midpoint': del result['interrupted_midpoint_manifest_sha256']
    elif mutation == 'quality_override': result['quality_qualified'] = True
    else: result['main_app_resume_qualified'] = True
    with pytest.raises(a.AutoBlocked):
        a.verify_comparison(result, resume_plan, profile)


def test_caption_dropout_profile_requires_actual_empty_caption_exercise(resume_plan):
    profile = next(p for p in resume_plan['profiles'] if p['config']['trial_id'] == 'S17')
    result = comparison_result(resume_plan, profile)
    a.verify_comparison(result, resume_plan, profile)
    del result['checks']['empty_caption_control_exercised']
    with pytest.raises(a.AutoBlocked):
        a.verify_comparison(result, resume_plan, profile)


class FakeRuntime:
    """Only scheduler state transitions are simulated; no native evidence claimed."""
    def __init__(self, plan, clock):
        self.plan = plan
        self.clock = clock
        self.events = []
        self.recovery = 'already_restored'
        self.restoration_confirmed = True
        self.ready = True
        self.execute_codes = {}
        self.invalid_inspection = None
        self.invalid_comparison = False
        self.comparison_timeout = False
        self.last_comparison_clock_jump = 0
        self.invalid_resource = None
        self.resource_clock_jump = 0

    def verify_sources(self):
        self.events.append(('verify_sources',))

    def recovery_status(self):
        self.events.append(('recovery_status', self.recovery))
        return {'status': self.recovery}

    def restore(self, attempt):
        self.events.append(('restore', str(attempt)))
        return {'original_profile_restored': self.restoration_confirmed}

    def native_ready(self):
        self.events.append(('native_ready',))
        return self.ready

    def execute(self, command, dispatch, log, timeout):
        argv = command['argv']; name = Path(argv[argv.index('--output')+1]).name
        self.events.append(('execute', name, timeout))
        role = next((role for role in a.ROLES if name.endswith('-'+role)), 'resource')
        return self.execute_codes.get(role, 1 if role == 'interrupted' else 0)

    def inspect_operation(self, profile, role):
        self.events.append(('inspect', profile['id'], role))
        if role == self.invalid_inspection:
            raise a.AutoBlocked('SYNTHETIC_INTERRUPTION_EVIDENCE_INVALID')
        return {'synthetic_validation_only': True}

    def compare(self, profile, log):
        self.events.append(('compare', profile['id']))
        if self.comparison_timeout:
            raise a.AutoBlocked('AUTO_CPU_COMPARISON_TIMEOUT_STATUS_ONLY')
        if profile is self.plan['_resume']['profiles'][-1]:
            self.clock.sleep(self.last_comparison_clock_jump)
        result = comparison_result(self.plan['_resume'], profile)
        if self.invalid_comparison:
            result['checks'] = {'cuda_not_initialized': True}
        return result

    def inspect_resource(self, case):
        self.events.append(('inspect_resource', case['trial_id']))
        if case['trial_id'] == self.invalid_resource:
            raise a.AutoBlocked('SYNTHETIC_RESOURCE_EVIDENCE_INVALID')
        if case is self.plan['_resource']['cases'][-1]:
            self.clock.sleep(self.resource_clock_jump)
        return {'trial_id': case['trial_id'], 'config_digest': 'd'*64,
            'new_updates': 2, 'receipt_sha256': 'e'*64, 'adapter_sha256': 'f'*64}


@pytest.fixture
def runner_case(tmp_path, resume_plan):
    run = tmp_path/'coordinator'; run.mkdir(mode=0o700)
    recovery = tmp_path/'recovery'; recovery.mkdir(mode=0o700)
    plan = {'_resume': resume_plan, '_recovery': {'recovery_root': str(recovery)},
        '_plan_sha256': 'c'*64, 'max_watch_seconds': 21600, 'poll_seconds': 15}
    clock = Clock(); runtime = FakeRuntime(plan, clock)
    return plan, run, clock, runtime


def run_case(case):
    plan, run, clock, runtime = case
    return a.Runner(plan, run, runtime, clock=clock.monotonic, sleep=clock.sleep).run()


def status(case):
    return json.loads((case[1]/'status.json').read_text())


def executions(case):
    return [event for event in case[3].events if event[0] == 'execute']


def test_runner_accepts_only_three_verified_arms_per_profile_and_preserves_real_gates(runner_case):
    run_case(runner_case)
    final = status(runner_case)
    assert len(executions(runner_case)) == 15
    assert final['native_operations_finished'] == 15
    assert final['expected_failed_interruptions_verified'] == 5
    assert final['native_completed_operations'] == 10
    assert final['new_updates_verified'] == 40
    assert len(final['broader_profiles_verified']) == 5
    assert final['human_reviews_supplied'] == final['T0_T9_completed_by_runner'] == 0
    assert final['release_qualified'] is False and final['main_app_resume_qualified'] is False
    # A missing separately frozen resource continuation is still an open gate.
    assert any('resource' in entry for entry in final['remaining_gates'])
    events = [event for event in runner_case[3].events if event[0] in {'execute', 'inspect', 'compare'}]
    for offset in range(0, len(events), 7):
        wave = events[offset:offset+7]
        assert [event[0] for event in wave] == ['execute', 'inspect', 'execute', 'inspect', 'execute', 'inspect', 'compare']
        assert [wave[i][2] for i in [1, 3, 5]] == ['fresh', 'interrupted', 'resumed']


def test_runner_restart_is_status_only_and_cannot_reset_an_existing_stage(runner_case):
    run_case(runner_case)
    before = list(executions(runner_case))
    with pytest.raises(a.AutoBlocked):
        run_case(runner_case)
    assert executions(runner_case) == before


def test_foreign_blocked_recovery_waits_boundedly_without_launching_or_restoring(runner_case):
    plan, _, _, runtime = runner_case
    plan['max_watch_seconds'] = 30; runtime.recovery = 'blocked_foreign'
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)
    assert not any(e[0] == 'restore' for e in runtime.events)
    assert status(runner_case)['status'] == 'stopped_without_automatic_retry'


def test_unknown_recovery_state_cannot_be_treated_as_owned_gpu4(runner_case):
    runner_case[3].recovery = 'unavailable'
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)


def test_unconfirmed_original_restoration_prevents_every_new_operation(runner_case):
    runtime = runner_case[3]; runtime.recovery = 'ready'; runtime.restoration_confirmed = False
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)
    assert sum(event[0] == 'restore' for event in runtime.events) == 1


def test_current_native_ownership_is_required_even_after_restoration(runner_case):
    runner_case[0]['max_watch_seconds'] = 30; runner_case[3].ready = False
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)


@pytest.mark.parametrize('role,code,expected_calls', [('fresh', 1, 1), ('interrupted', 0, 2)])
def test_unexpected_exit_never_admits_resume_or_another_profile(runner_case, role, code, expected_calls):
    runtime = runner_case[3]; runtime.execute_codes[role] = code
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert len(executions(runner_case)) == expected_calls
    assert not any(name.endswith('-resumed') for _, name, _ in executions(runner_case))


def test_nonzero_interrupt_without_verified_artifacts_is_not_done(runner_case):
    runner_case[3].invalid_inspection = 'interrupted'
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert len(executions(runner_case)) == 2
    final = status(runner_case)
    assert final['native_operations_finished'] == 1
    assert final['expected_failed_interruptions_verified'] == 0
    assert not final['broader_profiles_verified']


def test_skipped_or_incomplete_tensor_comparison_does_not_qualify_a_profile(runner_case):
    runner_case[3].invalid_comparison = True
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert len(executions(runner_case)) == 3
    assert not status(runner_case)['broader_profiles_verified']


def test_cpu_comparison_uncertainty_does_not_admit_next_profile(runner_case):
    runner_case[3].comparison_timeout = True
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert len(executions(runner_case)) == 3
    assert status(runner_case)['original_operations_status_only'] is True


def test_final_comparison_overrun_cannot_be_reported_as_completed_sequence(runner_case):
    runner_case[3].last_comparison_clock_jump = 10801
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert status(runner_case)['status'] == 'stopped_without_automatic_retry'


def test_coordinator_logs_are_included_in_stage_storage_checks(runner_case, monkeypatch):
    observed = []; run = runner_case[1]
    def counted(roots):
        observed.append([Path(p) for p in roots])
        # Native outputs alone would fit; coordinator logs consume the remainder.
        return 15*a.GIB+1 if run in observed[-1] else 0
    monkeypatch.setattr(a, 'used_bytes', counted)
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)
    assert any(run in roots for roots in observed)


def test_stop_file_prevents_new_work_without_touching_original_operations(runner_case):
    (runner_case[1]/'STOP').write_text('Stop new admissions only.\n')
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)


def add_resource_stage(case):
    plan, run, _, _ = case
    root = run.parent/'continuation'
    rows = []
    for trial in ['S07', 'S08', 'S09', 'S10', 'S11', 'S12', 'S17', 'S18', 'S19', 'S20', 'S21', 'S22', 'S23']:
        name = 'continue-'+trial.lower()
        rows.append({'trial_id': trial, 'operation_name': name,
            'command': {'argv': ['synthetic-driver-never-executed', 'run', '--output', str(root/name)],
                        'cwd': str(run.parent), 'environment': {}}})
    resource = {'host_probe_root': str(root), '_external_sha256': 'd'*64,
        'frozen_records_path': str(run.parent/'original-resources/s01/inputs/records.json'),
        'cases': rows, 'native_request_ceiling': 13,
        'stage_output_cap_bytes': 20*a.GIB, 'stage_wall_ceiling_seconds': 10800}
    plan['_resource'] = resource
    return resource


def test_separately_frozen_thirteen_case_stage_runs_after_all_resume_comparisons(runner_case):
    resource = add_resource_stage(runner_case)
    run_case(runner_case)
    final = status(runner_case)
    assert len(executions(runner_case)) == final['native_operations_finished'] == 28
    assert final['native_completed_operations'] == 23
    assert final['expected_failed_interruptions_verified'] == 5
    assert final['new_updates_verified'] == 66
    assert final['resource_cases_verified'] == [row['trial_id'] for row in resource['cases']]
    assert final['human_reviews_supplied'] == final['T0_T9_completed_by_runner'] == 0
    assert not final['release_qualified'] and not final['main_app_resume_qualified']
    events = runner_case[3].events
    last_comparison = max(i for i, event in enumerate(events) if event[0] == 'compare')
    first_resource = next(i for i, event in enumerate(events)
        if event[0] == 'execute' and event[1].startswith('continue-'))
    assert first_resource > last_comparison


def test_all_thirteen_resource_logs_use_the_pinned_resource_parent(runner_case, monkeypatch):
    resource = add_resource_stage(runner_case)
    run = runner_case[1]
    log_directory = Path(resource['host_probe_root'])/'logs'
    resource['stage_accounting'] = {'case_log_directory': str(log_directory)}
    runtime = runner_case[3]
    execute = runtime.execute
    calls = []

    def capture(command, dispatch, log, timeout):
        output = Path(command['argv'][command['argv'].index('--output')+1])
        calls.append((output.name, Path(dispatch), Path(log)))
        return execute(command, dispatch, log, timeout)

    monkeypatch.setattr(runtime, 'execute', capture)
    run_case(runner_case)
    resources = [(name, dispatch, log) for name, dispatch, log in calls if name.startswith('continue-')]
    assert len(resources) == 13
    assert {name for name, _, _ in resources} == {case['operation_name'] for case in resource['cases']}
    assert all(log == log_directory/(name + '.log') and log.parent != run
        for name, _, log in resources)
    assert all(dispatch == run/(name + '-dispatch.json') for name, dispatch, _ in resources)
    assert log_directory.stat().st_mode & 0o777 == 0o700
    assert all(log.parent == run for name, _, log in calls if not name.startswith('continue-'))


def test_resource_receipt_failure_stops_remaining_cases_without_counting_unverified_work(runner_case):
    add_resource_stage(runner_case); runner_case[3].invalid_resource = 'S08'
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    final = status(runner_case)
    assert len(executions(runner_case)) == 17  # 15 resume + first two resource attempts.
    assert final['native_operations_finished'] == 16
    assert final['resource_cases_verified'] == ['S07']
    assert final['status'] == 'stopped_without_automatic_retry'


def test_resource_stage_keeps_old_retained_evidence_inside_its_twenty_gib_cap(runner_case, monkeypatch):
    resource = add_resource_stage(runner_case)
    old_root = Path(resource['frozen_records_path']).parents[2]
    observed = []
    def count(roots):
        paths = [Path(p) for p in roots]; observed.append(paths)
        return 11*a.GIB+1 if old_root in paths else 0
    monkeypatch.setattr(a, 'used_bytes', count)
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert len(executions(runner_case)) == 15  # No resource starts after the budget denial.
    assert status(runner_case)['resource_cases_verified'] == []
    assert any(old_root in roots and runner_case[1] in roots for roots in observed)


def test_resource_stage_last_case_cannot_hide_a_stage_deadline_overrun(runner_case):
    add_resource_stage(runner_case); runner_case[3].resource_clock_jump = 10801
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert status(runner_case)['status'] == 'stopped_without_automatic_retry'
    assert not status(runner_case)['release_qualified']


def test_previous_resource_wall_reservation_reduces_continuation_admissions(runner_case):
    add_resource_stage(runner_case)
    runner_case[0]['original_resource_wall_reserve_seconds'] = 10320
    runner_case[0]['resource_active_wall_seconds'] = 480
    original_execute = runner_case[3].execute
    def advancing(command, *args):
        code = original_execute(command, *args)
        if 'continue-' in command['argv'][command['argv'].index('--output')+1]:
            runner_case[2].sleep(1)
        return code
    runner_case[3].execute = advancing
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert len(executions(runner_case)) == 16
    assert status(runner_case)['resource_cases_verified'] == ['S07']


def cpu_runtime(case):
    plan, run, _, _ = case
    plan.update(source_root=str(run.parent/'frozen-source'),
        resume_plan_path=str(run.parent/'frozen-plan.json'),
        resume_plan_sha256=plan['_resume']['_external_sha256'])
    # Exercise only the CPU command boundary. The live recovery adapter is
    # independently tested and must never be constructed for these fake calls.
    runtime = object.__new__(a.Runtime)
    runtime.meta = plan
    runtime.plan = plan['_resume']
    runtime.run_dir = run
    return runtime


def test_cpu_comparison_uses_pinned_readonly_inputs_without_gpu_devices(runner_case, monkeypatch):
    runtime = cpu_runtime(runner_case); plan, run, clock, _ = runner_case
    profile = plan['_resume']['profiles'][0]; calls = []
    def factory(argv, **kwargs):
        calls.append(argv)
        assert argv[:3] == ['docker', 'run', '--rm']
        assert '--gpus' not in argv and '--device' not in argv and '--privileged' not in argv
        assert 'NVIDIA_VISIBLE_DEVICES=void' in argv and 'CUDA_VISIBLE_DEVICES=' in argv
        assert argv[argv.index('--network')+1] == 'none' and '--read-only' in argv
        mounts = [argv[i+1] for i, item in enumerate(argv) if item == '--mount']
        assert any('target=/checks,readonly' in value for value in mounts)
        assert any('target=/operations,readonly' in value for value in mounts)
        assert any('target=/plan.json,readonly' in value for value in mounts)
        assert plan['_resume']['image_digest'] in argv
        assert argv[argv.index('--expected-plan-sha256')+1] == plan['resume_plan_sha256']
        a.probe.write(run/(profile['id']+'-comparison.json'), comparison_result(plan['_resume'], profile))
        return FakeChild(0, clock)
    monkeypatch.setattr(a.subprocess, 'Popen', factory)
    result = runtime.compare(profile, run/'cpu.log')
    a.verify_comparison(result, plan['_resume'], profile)
    assert len(calls) == 1


def test_cpu_comparison_timeout_preserves_dispatch_without_signal_or_duplicate(runner_case, monkeypatch):
    runtime = cpu_runtime(runner_case); plan, run, clock, _ = runner_case
    profile = plan['_resume']['profiles'][0]; calls = []
    def factory(argv, **kwargs):
        calls.append(argv)
        return FakeChild(None, clock)
    monkeypatch.setattr(a.subprocess, 'Popen', factory)
    monkeypatch.setattr(a.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(a.time, 'sleep', clock.sleep)
    monkeypatch.setattr(a.os, 'kill', lambda *args, **kwargs: pytest.fail('No process signals.'))
    monkeypatch.setattr(a.os, 'killpg', lambda *args, **kwargs: pytest.fail('No process-group signals.'))
    with pytest.raises(a.AutoBlocked): runtime.compare(profile, run/'cpu.log')
    dispatch = run/(profile['id']+'-comparison-dispatch.json')
    assert dispatch.exists() and len(calls) == 1
    with pytest.raises((a.AutoBlocked, FileExistsError)):
        runtime.compare(profile, run/'second-cpu.log')
    assert len(calls) == 1 and not (run/(profile['id']+'-comparison.json')).exists()
