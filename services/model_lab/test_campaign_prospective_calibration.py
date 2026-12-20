"""Synthetic CPU custody tests, never actual native or scientific acceptance."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from types import ModuleType, SimpleNamespace

import pytest

from . import campaign_native as host, campaign_calibration
from .test_campaign_native import world, json_file
from ml.ltx_lab.test_campaign import record
from ml.ltx_lab import campaign, spec
from tools import ltx_calibration_plan as planner
from services.api.model_lab_engineering_calibration import verify_engineering_result


@pytest.fixture
def prospective(world, monkeypatch):
    w = world
    rows = deepcopy(w.records) + [record(4), record(5, split='validation')]
    for row in rows: row['video'] = 'videos/' + row['sample_id'] + '.mp4'
    envelope = {'max_steps': 2, 'max_wall_seconds': 60, 'max_pipeline_wall_seconds': w.p['max_pipeline_wall_seconds'],
        'max_storage_bytes': 1024**2, 'max_peak_vram_bytes': 4096, 'physical_devices': [0]}
    counts = dict(validation_groups=200, cameras=1, generation_seeds=1, final_groups=200,
        reliability_pairs=368, safety_cases=300)
    plan = planner.build_plan(rows, w.p['dataset_digest'], training_validation_ids=[rows[-1]['sample_id']],
        execution_envelope=envelope, counts=counts)
    path = json_file(w.path.parent / 'full-plan.json', plan)
    w.plan, w.plan_path, w.full_rows = plan, path, rows
    w.descriptor = dict(expected_profile_sha256=host._sha(w.path), expected_plan_sha256=host._sha(path),
        case_id='S02-seed42', native_action_id='prospective_A')
    w.metadata_calls = []; w.preparation_calls = []
    def metadata(*args): w.metadata_calls.append(args); return deepcopy(w.full_rows)
    monkeypatch.setattr(campaign_calibration.campaign_inputs, 'metadata_records', metadata)
    @contextmanager
    def prepare(root, ident, *, dataset_digest, records_digest, private_parent, max_bytes, guard):
        guard()
        # The durable signed original must exist before any source snapshot.
        directory = Path(private_parent)
        assert (directory / 'prospective-admission.json').is_file()
        assert (directory / 'inputs/prospective-calibration-plan.json').is_file()
        assert root == Path(w.p['dataset_root']) and ident == w.p['import_id']
        assert records_digest == spec.digest(w.full_rows) and max_bytes == w.p['max_snapshot_bytes']
        snapshot = directory / 'full-snapshot'; snapshot.mkdir(mode=0o700)
        w.snapshots.append(snapshot); w.preparation_calls.append((root, ident, max_bytes))
        state = {'started': False, 'drained': False}
        scope = {'schema_version': 'ltx-campaign-training-inputs-v1', 'dataset_digest': dataset_digest,
            'records_digest': records_digest, 'videos': {row['video']: row['provenance']['video_sha256'] for row in w.full_rows},
            'test_media_opened': False, 'reference_images_opened': 0, 'pose_files_opened': 0,
            'snapshot_bytes': 128, 'metadata_hashes': {'synthetic-only': 'a' * 64}}
        scope['scope_digest'] = spec.digest(scope)
        try: yield {'snapshot_root': snapshot, 'records': deepcopy(w.full_rows), 'scope': scope, 'state': state}
        finally:
            if not state['started'] or state['drained']: shutil.rmtree(snapshot)
    monkeypatch.setattr(host.campaign_inputs, 'prepare', prepare)
    monkeypatch.setattr(host, '_inputs', w.real_inputs)
    monkeypatch.setenv(host.CONFIG_ENV,str(w.path))
    return w


def execute(w, **changes):
    return host.execute_prospective_calibration(w.path, w.plan_path, **{**w.descriptor, **changes})


def test_one_full_input_action_uses_original_custody_and_cannot_grant_scientific_admission(prospective):
    w = prospective; result = execute(w)
    assert result['qualification_only'] is True and result['quality_qualified'] is result['release_qualified'] is False
    assert all(result[key] is None for key in ['run_id', 'attempt_id', 'campaign_id', 'head_epoch', 'workspace_id', 'runtime'])
    assert result['prospective_calibration']['record_count'] == 6
    assert result['prospective_calibration']['input_mode'] == 'full_train_validation_only'
    assert result['execution']['updates'] == 2 and result['execution']['all_finite'] is True
    assert len(w.preparation_calls) == 1 and all(not path.exists() for path in w.snapshots)
    assert [item[0] for item in w.calls].count('start') == 1 and not w.fences
    verified = verify_engineering_result(result, profile_path=w.path)
    assert verified['engineering_only'] is True and verified['scientific_training_admitted'] is False
    assert verified['configuration']['records_digest'] == spec.digest(w.full_rows)
    assert verified['coverage']['prospective_calibration'] == result['prospective_calibration']
    with pytest.raises(ValueError, match='RECEIPT_STATE'):
        host.verify_host_receipt(result, {}, {'native_action_id': 'prospective_A'})


def test_existing_original_is_status_only_and_never_starts_or_copies_again(prospective):
    w = prospective; execute(w); before = deepcopy(w.calls)
    with pytest.raises(ValueError, match='ORIGINAL_STATUS_ONLY'): execute(w)
    assert w.calls == before and len(w.preparation_calls) == 1


@pytest.mark.parametrize('damage', ['profile-pin', 'plan-pin', 'case', 'fake-qualified', 'four-records', 'changed-counts', 'device', 'profile-cap'])
def test_unapproved_or_changed_plan_rejected_before_original_namespace_and_base_reads(prospective, damage):
    w = prospective; changes = {}
    if damage == 'profile-pin': changes['expected_profile_sha256'] = '0' * 64
    elif damage == 'plan-pin': changes['expected_plan_sha256'] = '0' * 64
    elif damage == 'case': changes['case_id'] = 'unregistered-trial'
    elif damage == 'four-records': w.full_rows = w.full_rows[:4]
    else:
        plan = deepcopy(w.plan)
        if damage == 'fake-qualified': plan['quality_qualified'] = True
        elif damage == 'changed-counts': plan['count_inputs']['validation_groups'] = 199
        elif damage == 'device': plan['execution_envelope']['physical_devices'] = [4]
        else: plan['execution_envelope']['max_steps'] = 5
        json_file(w.plan_path, plan); changes['expected_plan_sha256'] = host._sha(w.plan_path)
    with pytest.raises(ValueError): execute(w, **changes)
    assert w.calls == [] and w.preparation_calls == []
    assert not (w.dirs['operations'] / 'prospective_A').exists()


def test_full_input_memory_cap_failure_preserves_original_without_measured_receipt(prospective):
    w = prospective
    plan = planner.build_plan(w.full_rows, w.p['dataset_digest'], training_validation_ids=[w.full_rows[-1]['sample_id']],
        execution_envelope={**w.plan['execution_envelope'], 'max_peak_vram_bytes': 512}, counts=w.plan['count_inputs'])
    json_file(w.plan_path, plan)
    with pytest.raises(ValueError, match='MEMORY_ENVELOPE'):
        execute(w, expected_plan_sha256=host._sha(w.plan_path))
    directory = w.dirs['operations'] / 'prospective_A'
    assert (directory / 'failure.json').is_file() and not (directory / 'receipt.json').exists()
    assert all(not path.exists() for path in w.snapshots) and ('drained', 0) in w.calls


def test_lost_start_ack_is_never_replayed_and_retains_original_snapshot(prospective):
    w = prospective; w.start_error = True
    with pytest.raises(host.NativeUncertain): execute(w)
    assert w.snapshots[0].exists() and w.fences == [0]
    before = deepcopy(w.calls)
    with pytest.raises(ValueError, match='ORIGINAL_STATUS_ONLY'): execute(w)
    assert w.calls == before


@pytest.mark.parametrize('damage', ['plan', 'admission', 'video-scope'])
def test_signed_prospective_return_requires_retained_plan_admission_and_full_video_scope(prospective, damage):
    w = prospective; result = execute(w); directory = w.dirs['operations'] / 'prospective_A'
    if damage == 'plan':
        path = directory / 'inputs/prospective-calibration-plan.json'
        value = json.loads(path.read_bytes()); value['quality_qualified'] = True; json_file(path, value)
    elif damage == 'admission':
        path = directory / 'prospective-admission.json'
        value = json.loads(path.read_bytes()); value['claims']['qualification_only'] = False; json_file(path, value)
    else:
        path = directory / 'inputs/input-scope.json'
        value = json.loads(path.read_bytes()); value['videos'].pop(next(iter(value['videos']))); json_file(path, value)
    with pytest.raises(ValueError): verify_engineering_result(result, profile_path=w.path)


def test_byte_exact_v2_verifier_and_telemetry_survive_current_host_upgrade(prospective, monkeypatch):
    w = prospective
    archived = Path(host.__file__).with_name('campaign_native_v2.py')
    assert spec.file_sha(archived) == host.TELEMETRY_V2_HOST_SHA256
    p = deepcopy(w.p); p['host_source_sha256'] = host.TELEMETRY_V2_HOST_SHA256
    archived_profile = json_file(w.path.parent / 'historical-v2-profile.json', p)
    selected = host.verification_host(archived_profile)
    assert Path(selected.__file__) == archived
    # Explicitly synthetic legacy proof, using the exact archived bridge and
    # real file-lock metering while its CUDA/Docker transport remains mocked.
    monkeypatch.setattr(selected, '_inputs', lambda *a, **k: pytest.fail('not an execution test'))
    assert selected.load_profile(archived_profile)['value']['host_source_sha256'] == host.TELEMETRY_V2_HOST_SHA256
    invalid = json_file(w.path.parent / 'unknown-host-profile.json', {'host_source_sha256': '0' * 64, 'module': 'caller.py'})
    with pytest.raises(ValueError, match='UNSUPPORTED'): host.verification_host(invalid)


def test_archived_v2_signed_cpu_fixture_keeps_real_metered_fields_without_full_input_scope(world, monkeypatch):
    """Exact archived bridge with synthetic native transport, not GPU evidence."""
    w=world
    profile=deepcopy(w.p);profile['host_source_sha256']=host.TELEMETRY_V2_HOST_SHA256
    filename=json_file(w.path.parent/'archive-v2-profile.json',profile)
    archived=host.verification_host(filename)
    monkeypatch.setattr(archived,'_inputs',host._inputs)
    result=archived.execute_engineering(filename,w.config,native_action_id='synthetic_archived_v2')
    assert result['host_receipt_version']==2 and 'prospective_calibration'not in result
    measured=host.verified_resource_measurements(result,profile_path=filename)
    assert measured['pipeline_wall_seconds']>=measured['allocated_gpu_seconds']>=result['elapsed_seconds']>0
    verified=verify_engineering_result(result,profile_path=filename)
    assert verified['coverage']['max_pipeline_wall_seconds']==w.p['max_pipeline_wall_seconds']
    assert verified['measured_resources']['pipeline_wall_seconds']==measured['pipeline_wall_seconds']
    assert verified['measured_resources']['allocated_gpu_seconds']==measured['allocated_gpu_seconds']
    assert verified['scientific_training_admitted']is False


@pytest.mark.parametrize('target', ['helper', 'planner', 'metadata'])
def test_wrong_cached_module_origin_fails_before_any_helper_or_native_call(prospective, monkeypatch, target):
    import services.model_lab as package
    w = prospective
    foreign = ModuleType('synthetic.wrong_cached_module')
    foreign.__file__=str(w.path.parent/'wrong-package.py')
    foreign.load_plan=lambda *_a,**_k:pytest.fail('wrong helper must not run')
    foreign.build_plan=lambda *_a,**_k:pytest.fail('wrong planner must not run')
    foreign.metadata_records=lambda *_a,**_k:pytest.fail('wrong metadata helper must not run')
    if target=='helper':monkeypatch.setattr(package,'campaign_calibration',foreign)
    elif target=='planner':monkeypatch.setattr(campaign_calibration,'planner',foreign)
    else:monkeypatch.setattr(campaign_calibration,'campaign_inputs',foreign)
    with pytest.raises(ValueError,match='MODULE_ORIGIN'):
        execute(w)
    assert w.calls==[] and w.metadata_calls==[] and w.preparation_calls==[]


def test_non_module_cached_helper_rejected_before_attribute_or_native_calls(prospective,monkeypatch):
    import services.model_lab as package
    w=prospective
    monkeypatch.setattr(package,'campaign_calibration',SimpleNamespace(__file__=str(spec.ROOT/'services/model_lab/campaign_calibration.py')))
    with pytest.raises(ValueError,match='MODULE_ORIGIN'):execute(w)
    assert w.calls==[] and w.metadata_calls==[] and w.preparation_calls==[]
