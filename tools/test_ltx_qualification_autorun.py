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
        'physical_device': a.device_of(plan), 'training_seed': profile['config']['recipe']['training_seed'],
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


def gpu0_case(case):
    plan, run, clock, runtime = case
    plan['device'] = plan['_resume']['device'] = 0
    plan['_resume']['gpu_uuid'] = a.GPU0_UUID
    plan.pop('_recovery')
    plan['_idle_hold'] = {'synthetic_runner_only': True}
    for profile in plan['_resume']['profiles']:
        profile['config']['physical_device'] = 0
        for command in profile['commands'].values():
            command['argv'] += ['--device', '0']
            command['argv'][command['argv'].index('--gpu-uuid') + 1] = a.GPU0_UUID
    def forbidden(*args):
        pytest.fail('GPU0 must never inspect or restore the GPU4 original operation.')
    runtime.recovery_status = forbidden
    runtime.restore = forbidden
    return case


def test_gpu0_twenty_eight_new_operations_ignore_gpu4_recovery_and_preserve_all_gates(runner_case):
    gpu0_case(runner_case)
    resource = add_resource_stage(runner_case)
    for case in resource['cases']:
        case['command']['argv'] += ['--device', '0']
    run_case(runner_case)
    final = status(runner_case)
    assert len(executions(runner_case)) == final['native_operations_finished'] == 28
    assert final['physical_device'] == 0 and final['new_updates_verified'] == 66
    assert final['gpu4_recovery_modified'] is False and final['research_automatically_resumed'] is False
    assert final['human_reviews_supplied'] == final['T0_T9_completed_by_runner'] == 0
    assert final['release_qualified'] is final['main_app_resume_qualified'] is False
    assert final['expected_failed_interruptions_verified'] == 5
    assert not any(event[0] in {'restore', 'recovery_status'} for event in runner_case[3].events)
    before = list(executions(runner_case))
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert executions(runner_case) == before


def test_gpu0_waits_for_its_device_only_and_keeps_original_stop_and_budget_rules(runner_case):
    gpu0_case(runner_case)
    runner_case[0]['max_watch_seconds'] = 30
    runner_case[3].ready = False
    with pytest.raises(a.AutoBlocked): run_case(runner_case)
    assert not executions(runner_case)
    assert status(runner_case)['error_code'] == 'AUTO_WATCH_WINDOW_EXPIRED'
    assert status(runner_case)['physical_device'] == 0


@pytest.mark.parametrize('flag', ['missing', 'wrong', 'duplicate'])
def test_gpu0_command_must_bind_one_explicit_zero_device(runner_case, flag):
    plan, _, _, _ = gpu0_case(runner_case)
    profile = plan['_resume']['profiles'][0]
    argv = profile['commands']['fresh']['argv']
    if flag == 'missing': del argv[-2:]
    elif flag == 'wrong': argv[-1] = '4'
    else: argv += ['--device', '0']
    with pytest.raises(a.AutoBlocked): a.command_for(plan['_resume'], profile, 'fresh')


def test_device0_comparison_cannot_relabel_device4_evidence(runner_case):
    plan, _, _, _ = gpu0_case(runner_case)
    resume = plan['_resume']; profile = resume['profiles'][0]
    result = comparison_result(resume, profile)
    a.verify_comparison(result, resume, profile)
    result['physical_device'] = 4
    with pytest.raises(a.AutoBlocked): a.verify_comparison(result, resume, profile)


def put_private(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.chmod(0o700)
    path.write_bytes(a.probe.packed(value))
    path.chmod(0o600)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def idle_hold(tmp_path):
    deployment = tmp_path/'actual-deployment'
    folder = tmp_path/'pause-evidence'
    folder.mkdir(mode=0o700)
    record = {'id': 'a'*64, 'fingerprint': 'b'*64, 'assigned_device': 0,
              'image': 'sha256:'+'c'*64, 'original_id': 'd'*64}
    control = {'scope': 'capability', 'resource_id': a.GPU0_CAPABILITY, 'paused': True,
               'unsafe': False, 'reason_code': 'maintenance', 'expires_at': None,
               'updated_at': '2026-12-19 19:18:35.440250+00:00'}
    intent = {'profile': a.GPU0_PROFILE, 'device': 0, 'gpu_uuid': a.GPU0_UUID,
              'prior_record': record, 'prior_running': True, 'configuration_preserved': True,
              'capability_id': a.GPU0_CAPABILITY}
    receipt = {'profile': a.GPU0_PROFILE, 'device': 0, 'gpu_uuid': a.GPU0_UUID,
               'container_id': record['id'], 'container_stopped': True,
               'configuration_fingerprint_unchanged': True, 'cuda_drained': True,
               'physical_compute_processes': 0, 'route_paused': True, 'route_pause_expires_at': None}
    hold = {'schema_version': a.IDLE_HOLD_SCHEMA, 'deployment_root': str(deployment),
            'device': 0, 'gpu_uuid': a.GPU0_UUID, 'research_profile': a.GPU0_PROFILE,
            'research_record': record, 'keep_paused_until_explicit_resume': True,
            'native_prior_profile': None, 'native_prior_record': None,
            'old_gpu4_recovery_required': False}
    for name, value in [('intent', intent), ('receipt', receipt), ('control', control)]:
        path = folder/(name+'.json')
        hold['pause_'+name+'_path'] = str(path)
        hold['pause_'+name+'_sha256'] = put_private(path, value)
    path = folder/'hold.json'
    meta = {'device': 0, 'deployment_root': str(deployment), 'idle_hold_plan_path': str(path),
            'idle_hold_plan_sha256': put_private(path, hold)}
    return SimpleNamespace(meta=meta, hold=hold, control=control, record=record,
                           path=path, folder=folder, deployment=deployment)


def test_idle_hold_validates_only_metadata_without_any_runtime_or_gpu4_dependency(idle_hold, monkeypatch):
    monkeypatch.setattr(a.probe, '_deployment', lambda *_: pytest.fail('metadata only'))
    monkeypatch.setattr(a.subprocess, 'check_output', lambda *_args, **_kwargs: pytest.fail('metadata only'))
    hold = a.validate_idle_hold(idle_hold.meta)
    assert hold['_control'] == idle_hold.control
    assert hold['old_gpu4_recovery_required'] is False and hold['native_prior_record'] is None


@pytest.mark.parametrize('field,value', [('device', 4), ('device', False), ('research_profile', 'research'),
    ('gpu_uuid', 'GPU-00000000-0000-0000-0000-000000000004'),
    ('native_prior_profile', 'research64k-bf16'), ('old_gpu4_recovery_required', True),
    ('keep_paused_until_explicit_resume', False)])
def test_even_rehashed_hold_cannot_expand_gpu0_pause_authority(idle_hold, field, value):
    hold = deepcopy(idle_hold.hold); hold[field] = value
    idle_hold.meta['idle_hold_plan_sha256'] = put_private(idle_hold.path, hold)
    with pytest.raises(a.AutoBlocked): a.validate_idle_hold(idle_hold.meta)


@pytest.mark.parametrize('field,value', [('paused', False), ('paused', 1), ('resource_id', 'other'),
    ('expires_at', '2026-12-20'), ('unsafe', True), ('reason_code', 'other')])
def test_pause_record_must_be_exact_nonexpiring_research_control(idle_hold, field, value):
    control = deepcopy(idle_hold.control); control[field] = value
    hold = deepcopy(idle_hold.hold)
    hold['pause_control_sha256'] = put_private(Path(hold['pause_control_path']), control)
    idle_hold.meta['idle_hold_plan_sha256'] = put_private(idle_hold.path, hold)
    with pytest.raises(a.AutoBlocked): a.validate_idle_hold(idle_hold.meta)


@pytest.mark.parametrize('kind', ['hash', 'symlink'])
def test_pause_evidence_cannot_change_after_pin(idle_hold, kind):
    path = Path(idle_hold.hold['pause_receipt_path'])
    if kind == 'hash': put_private(path, {'container_stopped': False})
    else:
        original = path.with_suffix('.original'); path.rename(original); path.symlink_to(original)
    with pytest.raises(a.AutoBlocked): a.validate_idle_hold(idle_hold.meta)


@pytest.mark.parametrize('invalid', [False, True, float('nan'), float('inf'), '123'])
def test_absolute_deadline_requires_finite_numeric_wall_time(runner_case, invalid):
    plan, run, clock, runtime = runner_case
    plan['absolute_deadline_epoch'] = invalid
    runner = a.Runner(plan, run, runtime, clock=clock.monotonic, sleep=clock.sleep, wall_clock=lambda: 100.)
    with pytest.raises(a.AutoBlocked): runner.run()
    assert not executions(runner_case) and not runtime.events


def test_expired_original_absolute_window_prevents_even_first_runtime_call(runner_case):
    plan, run, clock, runtime = gpu0_case(runner_case)
    plan['absolute_deadline_epoch'] = 100.
    runner = a.Runner(plan, run, runtime, clock=clock.monotonic, sleep=clock.sleep, wall_clock=lambda: 101.)
    with pytest.raises(a.AutoBlocked): runner.run()
    assert not runtime.events and not executions(runner_case)


def test_backward_wall_clock_cannot_extend_monotonic_watch_ceiling(runner_case):
    plan, run, clock, runtime = runner_case
    plan['max_watch_seconds'] = 100
    plan['absolute_deadline_epoch'] = 1000.
    wall = [950.]
    runner = a.Runner(plan, run, runtime, clock=clock.monotonic, sleep=clock.sleep, wall_clock=lambda: wall[0])
    assert runner.remaining() == 50
    wall[0] = 100.
    clock.sleep(30)
    assert runner.remaining() == 70
    clock.sleep(70)
    assert runner.remaining() == 0


def test_absolute_window_also_limits_poll_waits(runner_case):
    plan, run, clock, runtime = gpu0_case(runner_case)
    plan['max_watch_seconds'] = 28800
    plan['absolute_deadline_epoch'] = 120.
    runtime.ready = False
    runner = a.Runner(plan, run, runtime, clock=clock.monotonic, sleep=clock.sleep,
                      wall_clock=lambda: 100. + clock.now)
    with pytest.raises(a.AutoBlocked): runner.run()
    assert clock.now == 20 and not executions(runner_case)


@pytest.fixture
def gpu0_runtime(idle_hold, monkeypatch):
    hold = a.validate_idle_hold(idle_hold.meta)
    runtime = object.__new__(a.Runtime)
    runtime.meta = {**idle_hold.meta, '_idle_hold': hold, 'source_root': str(a.ROOT)}
    record = idle_hold.folder/'image-record.json'
    digest = put_private(record, {'recipe_digest': 'e'*64})
    runtime.plan = {'image_digest': 'sha256:'+'f'*64, 'image_record_path': str(record),
                    'image_record_sha256': digest}
    events = []
    state = SimpleNamespace(running=False, foreign=False, physical=False, free=73728,
                            uuid=a.GPU0_UUID, changed_record=False, native_device='0')
    class Docker:
        client = SimpleNamespace(close=lambda: events.append(('close',)))
        def call(self, method, path):
            assert method == 'GET' and path == '/images/'+runtime.plan['image_digest']+'/json'
            return {'Id': runtime.plan['image_digest'], 'Config': {'Labels': {a.probe.LABEL: 'e'*64}}}
        def inspect(self, identity):
            if identity == 'native-id':
                return {'Image': runtime.plan['image_digest'], 'State': {'Running': False, 'ExitCode': 0},
                    'Config': {'Labels': {a.probe.LABEL: 'synthetic-action'}},
                    'HostConfig': {'DeviceRequests': [{'Driver': 'nvidia', 'DeviceIDs': [state.native_device],
                                                      'Count': 0, 'Capabilities': [['gpu']]}]}}
            assert identity == idle_hold.record['id']
            return {'State': {'Running': state.running}, 'Id': identity}
    @contextmanager
    def exclusive():
        events.append(('lock',))
        yield
        events.append(('unlock',))
    def target(name):
        def call(device):
            assert type(device) is int and device == 0, 'No GPU4 query or mutation is permitted.'
            events.append((name, device))
            return state.free if name == 'hardware' else None
        return call
    def applied(docker):
        record = {**idle_hold.record, 'image': 'changed'} if state.changed_record else idle_hold.record
        return {'cells': {a.GPU0_PROFILE: record}}
    def foreign(docker, device, owned):
        assert device == 0
        return ['foreign'] if state.foreign else []
    def guard(docker, prior, device=4):
        assert prior is None and device == 0
        events.append(('physical_guard', 0))
        if state.physical:
            raise ValueError('PROBE_FOREIGN_PHYSICAL_CONTEXT_BEFORE_EVICTION')
        return {'device': 0, 'local_proc_namespace_used': False}
    gpu = SimpleNamespace(__file__=str(a.ROOT/'infra/gpu/two_a100.py'),
        Docker=Docker, exclusive=exclusive, applied=applied,
        assert_activation_faults_clear=target('faults'), foreign_allocations=foreign,
        CELLS={a.GPU0_PROFILE: SimpleNamespace(device=0)},
        attest_clone=lambda profile, row, record: events.append(('attest', profile)),
        drained=target('drained'), hardware=target('hardware'), idle=target('idle'))
    monkeypatch.setattr(a.probe, '_deployment', lambda root: gpu)
    monkeypatch.setattr(a.probe, 'assert_pre_eviction_contexts', guard)
    def uuid(argv, **kwargs):
        assert argv[:3] == ['nvidia-smi', '-i', '0']
        events.append(('uuid', 0))
        return state.uuid+'\n'
    monkeypatch.setattr(a.subprocess, 'check_output', uuid)
    monkeypatch.setattr(runtime, 'current_pause_control', lambda: idle_hold.control)
    return runtime, state, events, gpu


def test_gpu0_live_boundary_is_readonly_selected_device_and_requires_idle_hold(gpu0_runtime):
    runtime, state, events, _ = gpu0_runtime
    assert runtime.native_ready() is True
    assert ('drained', 0) in events and ('idle', 0) in events
    assert ('attest', a.GPU0_PROFILE) in events
    assert runtime.idle_hold_status()['gpu4_recovery_required'] is False
    with pytest.raises(a.AutoBlocked): runtime.recovery_status()
    with pytest.raises(a.AutoBlocked): runtime.restore('/unused')


@pytest.mark.parametrize('blocker', ['foreign', 'physical'])
def test_gpu0_foreign_work_waits_without_evicting_or_touching_gpu4(gpu0_runtime, blocker):
    runtime, state, events, _ = gpu0_runtime
    setattr(state, blocker, True)
    assert runtime.native_ready() is False
    assert not any(event[0] == 'idle' for event in events)


@pytest.mark.parametrize('blocker', ['running', 'changed_record', 'uuid', 'free', 'control', 'updated_at'])
def test_gpu0_identity_pause_or_cold_state_change_stops_admission(gpu0_runtime, blocker, monkeypatch):
    runtime, state, events, _ = gpu0_runtime
    if blocker in {'running', 'changed_record'}: setattr(state, blocker, True)
    elif blocker == 'uuid': state.uuid = 'GPU-other'
    elif blocker == 'free': state.free = 73727
    elif blocker == 'control':
        monkeypatch.setattr(runtime, 'current_pause_control', lambda: {**runtime.meta['_idle_hold']['_control'], 'paused': False})
    else:
        monkeypatch.setattr(runtime, 'current_pause_control', lambda: {**runtime.meta['_idle_hold']['_control'], 'updated_at': 'changed'})
    with pytest.raises(a.AutoBlocked): runtime.native_ready()


@pytest.mark.parametrize('mutation', ['valid', 'prior', 'intent', 'guard', 'container'])
def test_gpu0_host_custody_requires_none_prior_and_actual_zero_container(gpu0_runtime, idle_hold, mutation):
    runtime, state, events, _ = gpu0_runtime
    directory = idle_hold.folder/'native-operation'
    intent = {'device': 0, 'native_action_id': 'synthetic-action'}
    if mutation == 'intent': intent['device'] = 4
    intent_sha = put_private(directory/'inputs/intent.json', intent)
    custody = {'device': 0, 'prior_profile': None, 'prior_record': None,
               'native_action_id': 'synthetic-action', 'intent_sha256': intent_sha,
               'physical_context_guard': {'device': 0, 'local_proc_namespace_used': False}}
    if mutation == 'prior': custody['prior_profile'] = a.GPU0_PROFILE
    elif mutation == 'guard': custody['physical_context_guard']['device'] = 4
    elif mutation == 'container': state.native_device = '4'
    put_private(directory/'custody-intent.json', custody)
    put_private(directory/'container.json', {'id': 'native-id', 'device': 0, 'native_action_id': 'synthetic-action'})
    if mutation == 'valid': runtime.assert_host_custody(directory)
    else:
        with pytest.raises(a.AutoBlocked): runtime.assert_host_custody(directory)


def test_current_pause_control_uses_only_readonly_sql(monkeypatch, idle_hold):
    import sys
    import services.api as api_package
    from datetime import datetime
    queries = []
    row = {**idle_hold.control, 'updated_at': datetime.fromisoformat(idle_hold.control['updated_at'])}
    class Connection:
        def execute(self, sql, params=None):
            queries.append((sql, params))
            return SimpleNamespace(fetchone=lambda: row)
    @contextmanager
    def transaction(): yield Connection()
    fake_db = SimpleNamespace(__file__=str(a.ROOT/'services/api/db.py'), transaction=transaction)
    fake_config = SimpleNamespace(__file__=str(a.ROOT/'services/api/config.py'),
                                  DATA_ROOT=idle_hold.deployment/'.data')
    monkeypatch.setitem(sys.modules, 'services.api.db', fake_db)
    monkeypatch.setitem(sys.modules, 'services.api.config', fake_config)
    # Earlier tests can leave real submodules cached as package attributes;
    # Python's from-package import consults those as well as sys.modules.
    monkeypatch.setattr(api_package, 'db', fake_db, raising=False)
    monkeypatch.setattr(api_package, 'config', fake_config, raising=False)
    runtime = object.__new__(a.Runtime)
    runtime.meta = {**idle_hold.meta, 'source_root': str(a.ROOT)}
    assert runtime.current_pause_control() == idle_hold.control
    assert queries[0] == ('SET TRANSACTION READ ONLY', None)
    assert queries[1][0].startswith('SELECT ') and queries[1][1] == ('capability', a.GPU0_CAPABILITY)


@pytest.mark.parametrize('module', ['probe', 'comparison', 'controller'])
def test_gpu0_imports_must_come_from_the_frozen_source_not_deployment(gpu0_runtime, monkeypatch, module):
    runtime, _, _, gpu = gpu0_runtime
    target = {'probe': a.probe, 'comparison': a.comparison, 'controller': gpu}[module]
    monkeypatch.setattr(target, '__file__', str(Path(runtime.meta['deployment_root'])/
                                             ('infra/gpu/two_a100.py' if module == 'controller'
                                              else 'infra/gpu/other.py')))
    if module in {'probe', 'comparison'}:
        monkeypatch.setattr(a.probe, '_deployment', lambda *_: pytest.fail('reject wrong source before deployment'))
    with pytest.raises(a.AutoBlocked, match='AUTO_IMPORTED_SOURCE_CHANGED'):
        runtime.native_ready()


@pytest.fixture
def gpu0_envelope(idle_hold, resume_plan, monkeypatch):
    resume = deepcopy(resume_plan)
    resume.update(device=0, gpu_uuid=a.GPU0_UUID)
    resume['budgets'].update(per_operation_executor_wall_seconds=300,
        per_operation_host_status_timeout_seconds=480, per_operation_max_output_bytes=8*a.GIB)
    for profile in resume['profiles']:
        profile['config']['physical_device'] = 0
        for command in profile['commands'].values():
            command['argv'][0] = str(idle_hold.deployment/'.venv/bin/python')
            command['argv'] += ['--device', '0']
            command['argv'][command['argv'].index('--gpu-uuid')+1] = a.GPU0_UUID
            command['cwd'] = str(a.ROOT)
            command['environment'] = {'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONPATH': str(a.ROOT)}
    path = idle_hold.folder/'resume.json'
    resume_sha = put_private(path, resume)
    meta = {**idle_hold.meta, 'schema_version': a.SCHEMA, 'source_root': str(a.ROOT),
        'run_directory': str(idle_hold.folder/'new-coordinator'), 'max_watch_seconds': 28800, 'poll_seconds': 15,
        'resume_plan_path': str(path), 'resume_plan_sha256': resume_sha,
        'runtime_environment_sha256': put_private(idle_hold.deployment/'.data/runtime-env.json', {}),
        'applied_deployment_sha256': put_private(idle_hold.deployment/'.data/two-a100/applied.json', {}),
        'sources': {name: 'e'*64 for name in ['tools/ltx_qualification_autorun.py',
            'infra/gpu/ltx_campaign_probe.py', 'infra/gpu/ltx_resume_compare.py',
            'infra/gpu/two_a100.py', 'ml/native/custody.py']}}
    # Core device-aware plan validation is qualified separately. This fixture
    # exercises the coordinator's immutable envelope/source/device contracts.
    monkeypatch.setattr(a.comparison, 'validate_plan', a.checked_json)
    outer = idle_hold.folder/'execution.json'
    return meta, resume, outer


def test_gpu0_envelope_accepts_separate_frozen_source_and_real_deployment_roots(gpu0_envelope):
    meta, resume, path = gpu0_envelope
    loaded = a.load_plan(path, put_private(path, meta))
    assert loaded['source_root'] != loaded['deployment_root']
    assert loaded['_resume']['device'] == loaded['_idle_hold']['device'] == 0
    assert '_recovery' not in loaded
    assert 'infra/gpu/ltx_probe_recovery.py' not in loaded['sources']


@pytest.mark.parametrize('mutation', ['source-root', 'wrong-python', 'resume-device', 'gpu4-recovery',
                                      'missing-device-flag', 'absolute-bool'])
def test_gpu0_envelope_rejects_mixed_roots_devices_or_recovery_authority(gpu0_envelope, mutation):
    meta, resume, path = gpu0_envelope
    if mutation == 'source-root': meta['source_root'] = meta['deployment_root']
    elif mutation == 'gpu4-recovery': meta['recovery_plan_path'] = '/never-open-gpu4.json'
    elif mutation == 'absolute-bool': meta['absolute_deadline_epoch'] = True
    else:
        if mutation == 'wrong-python': resume['profiles'][0]['commands']['fresh']['argv'][0] = str(a.ROOT/'.venv/bin/python')
        elif mutation == 'resume-device': resume['device'] = 4
        else: del resume['profiles'][0]['commands']['fresh']['argv'][-2:]
        meta['resume_plan_sha256'] = put_private(Path(meta['resume_plan_path']), resume)
    with pytest.raises(a.AutoBlocked): a.load_plan(path, put_private(path, meta))


@pytest.fixture
def resource_identity():
    config = {'physical_device': 4, 'steps': 2, 'max_wall_seconds': 300,
              'max_output_bytes': 8*a.GIB, 'recipe': {'training_seed': 42},
              'recipe_digest': 'a'*64, 'matrix_digest': 'b'*64}
    config['config_digest'] = a.comparison.digest(config)
    old_case = {key: config[key] for key in ['config_digest', 'recipe_digest', 'matrix_digest']}
    new = {**config, 'physical_device': 0}
    new['config_digest'] = a.comparison.digest({key: value for key, value in new.items() if key != 'config_digest'})
    case = {'config': new, **{key: new[key] for key in old_case},
            'original_case_config_digest': old_case['config_digest'],
            'new_guard_engineering_operation': True, 'replaces_or_retries_original_s07_intent': False}
    return case, old_case


def test_gpu0_resource_identity_changes_only_device_and_its_config_digest(resource_identity):
    case, old_case = resource_identity
    assert case['config_digest'] != old_case['config_digest']
    a.verify_resource_config_identity(case, old_case, 0)


@pytest.mark.parametrize('mutation', ['output-cap', 'recipe', 'old-config-as-zero', 'retry', 'old-device', 'not-new'])
def test_old_gpu4_config_or_extra_semantic_change_cannot_qualify_a_gpu0_resource(resource_identity, mutation):
    case, old_case = resource_identity
    config = case['config']
    if mutation == 'output-cap': config['max_output_bytes'] = 4*a.GIB
    elif mutation == 'recipe': config['recipe'] = {'training_seed': 43}
    elif mutation == 'old-config-as-zero':
        config['config_digest'] = case['config_digest'] = old_case['config_digest']
    elif mutation == 'retry': case['replaces_or_retries_original_s07_intent'] = True
    elif mutation == 'old-device': config['physical_device'] = 4
    else: case['new_guard_engineering_operation'] = False
    if mutation not in {'old-config-as-zero', 'retry', 'not-new'}:
        config['config_digest'] = a.comparison.digest({key: value for key, value in config.items() if key != 'config_digest'})
        case['config_digest'] = config['config_digest']
    with pytest.raises(a.AutoBlocked): a.verify_resource_config_identity(case, old_case, 0)


def prior_resume(case, *, wall=66):
    plan, run, _, _ = case
    old_operations = run.parent/'original-failed-resume'
    old_run = run.parent/'original-coordinator'
    old_operations.mkdir(mode=0o700); old_run.mkdir(mode=0o700)
    (old_operations/'retained-snapshot.bin').write_bytes(b'private synthetic retained input')
    (old_run/'failure.log').write_bytes(b'original failure is preserved')
    plan['resume_prior_stage_roots'] = [str(old_operations), str(old_run)]
    plan['resume_prior_stage_wall_seconds'] = wall
    return old_operations, old_run


def test_resume_continuation_counts_all_prior_roots_without_altering_original_evidence(runner_case, monkeypatch):
    roots = prior_resume(runner_case)
    before = {path: {child.name: child.read_bytes() for child in path.iterdir()} for path in roots}
    observed = []
    original = a.used_bytes
    def counted(paths):
        observed.append([Path(path) for path in paths])
        return original(paths)
    monkeypatch.setattr(a, 'used_bytes', counted)
    run_case(runner_case)
    assert all(all(root in paths for root in roots) for paths in observed)
    intent = json.loads((Path(runner_case[0]['_resume']['host_probe_root'])/'autorun-stage-intent.json').read_bytes())
    assert intent['prior_retained_roots_counted'] == [str(path) for path in roots]
    assert intent['prior_stage_wall_seconds_counted'] == 66
    assert {path: {child.name: child.read_bytes() for child in path.iterdir()} for path in roots} == before


def test_prior_retained_bytes_can_block_the_first_new_admission(runner_case, monkeypatch):
    roots = prior_resume(runner_case)
    def counted(paths):
        return 15*a.GIB+1 if all(root in [Path(value) for value in paths] for root in roots) else 0
    monkeypatch.setattr(a, 'used_bytes', counted)
    with pytest.raises(a.AutoBlocked, match='AUTO_STORAGE_CEILING'): run_case(runner_case)
    assert not executions(runner_case)


def test_prior_wall_reservation_can_exhaust_the_unchanged_stage_before_first_admission(runner_case):
    prior_resume(runner_case, wall=10321)
    with pytest.raises(a.AutoBlocked, match='AUTO_TIME_CEILING'): run_case(runner_case)
    assert not executions(runner_case)
    assert runner_case[0]['_resume']['budgets']['stage_max_wall_seconds'] == 10800


def test_prior_wall_is_counted_again_before_the_next_native_admission(runner_case):
    prior_resume(runner_case, wall=10320)
    execute = runner_case[3].execute
    def advance(*args):
        result = execute(*args)
        runner_case[2].sleep(120)
        return result
    runner_case[3].execute = advance
    # The first admission fits exactly, but the next full 480s reservation does
    # not. A continuation cannot reset the old wall offset at operation change.
    with pytest.raises(a.AutoBlocked, match='AUTO_TIME_CEILING'): run_case(runner_case)
    assert len(executions(runner_case)) == 1


def test_prior_wall_is_counted_before_the_cpu_comparison_reservation(runner_case):
    prior_resume(runner_case, wall=10200)
    execute = runner_case[3].execute
    def advance(command, *args):
        result = execute(command, *args)
        if command['argv'][command['argv'].index('--output')+1].endswith('-resumed'):
            runner_case[2].sleep(480)
        return result
    runner_case[3].execute = advance
    with pytest.raises(a.AutoBlocked, match='AUTO_TIME_CEILING'): run_case(runner_case)
    assert len(executions(runner_case)) == 3
    assert not any(event[0] == 'compare' for event in runner_case[3].events)


def test_resource_capacity_counts_prior_resume_and_old_coordinator_roots(runner_case, monkeypatch):
    prior_roots = prior_resume(runner_case)
    resource = add_resource_stage(runner_case)
    old_resource = Path(resource['frozen_records_path']).parents[2]
    observed = []
    def counted(roots):
        paths = [Path(path) for path in roots]
        if old_resource in paths:
            observed.append(paths)
            return 11*a.GIB+1 if all(root in paths for root in prior_roots) else 0
        return 0
    monkeypatch.setattr(a, 'used_bytes', counted)
    with pytest.raises(a.AutoBlocked, match='AUTO_STORAGE_CEILING'): run_case(runner_case)
    assert len(executions(runner_case)) == 15  # Resume stage only; no resource admission.
    assert not status(runner_case)['resource_cases_verified']
    assert observed and all(all(root in paths for root in prior_roots) for paths in observed)
    assert resource['stage_output_cap_bytes'] == 20*a.GIB


@pytest.mark.parametrize('wall', [False, -1, float('nan'), float('inf'), 10801, '66'])
def test_prior_wall_offset_must_be_finite_nonnegative_and_inside_original_stage(runner_case, wall):
    prior_resume(runner_case, wall=wall)
    with pytest.raises(a.AutoBlocked, match='AUTO_RESUME_PRIOR_SCOPE'): run_case(runner_case)
    assert not executions(runner_case)


@pytest.mark.parametrize('mutation', ['missing', 'outside', 'symlink', 'duplicate', 'ancestor', 'new-root', 'missing-offset'])
def test_prior_roots_must_be_private_existing_nonoverlapping_scoped_directories(runner_case, mutation):
    plan, run, _, _ = runner_case
    first, second = prior_resume(runner_case)
    if mutation == 'missing': plan['resume_prior_stage_roots'] = [str(first/'absent')]
    elif mutation == 'outside': plan['resume_prior_stage_roots'] = [str(run.parent.parent)]
    elif mutation == 'symlink':
        link = run.parent/'alias'; link.symlink_to(first, target_is_directory=True)
        plan['resume_prior_stage_roots'] = [str(link)]
    elif mutation == 'duplicate': plan['resume_prior_stage_roots'] = [str(first), str(first)]
    elif mutation == 'ancestor': plan['resume_prior_stage_roots'] = [str(run.parent)]
    elif mutation == 'new-root': plan['resume_prior_stage_roots'] = [str(run)]
    else: plan.pop('resume_prior_stage_wall_seconds')
    with pytest.raises((a.AutoBlocked, FileNotFoundError)): run_case(runner_case)
    assert not executions(runner_case)
