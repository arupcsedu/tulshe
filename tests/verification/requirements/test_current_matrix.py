"""Independent rejection checks for the evidence reconciliation boundary.

These use synthetic proof files and the real historical ID set. They check that
invalid reviews cannot silently become an authoritative completion report; they
do not run application tests, touch service state, or claim model qualification.
"""

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[3]
HISTORICAL = ROOT / "artifacts/verification/requirements/remaining-requirements.json"
HISTORICAL_HASHES = {
    "artifacts/verification/requirements/remaining-requirements.json":
        "79bee10cbd350806cb880305c947284741d20abef1f0430d6f57623acc43c8ae",
    "artifacts/verification/requirements/remaining-requirements.md":
        "26049db3ee4e84cdf02f2562fac7fa049d9f9115bc9302acc686361f035b8fba",
    "tests/verification/requirements/accepted.json":
        "ffe8a30c10222ad75cbf79dcfdccff461049f3e867e21a9b0f404639cf75d75e",
    "artifacts/verification/requirements/checkpoint-risks.md":
        "b5a13301365f07ea4db8205b209f88b64fa207a0b0bde2035d122d56b25daa6b",
}


@pytest.fixture(scope="module")
def audit():
    source = ROOT / "tests/verification/requirements/current_matrix.py"
    spec = importlib.util.spec_from_file_location("current_requirement_audit", source)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def inputs(tmp_path):
    historical = json.loads(HISTORICAL.read_text())
    (tmp_path / "evidence").mkdir()
    (tmp_path / "evidence/proof.json").write_text('{"synthetic":true}\n')
    reviews = []
    for row in historical["requirements"]:
        state = row["implementation"]
        kinds = ["qualification"] if state == "partial" else []
        if row["packet"] in {"C1", "C2"}:
            kinds.append("native_client")
        reviews.append({
            "id": row["id"],
            "implementation_state": state,
            "verification_state": "not_run" if state == "superseded" else "bounded_pass",
            "remaining_kinds": kinds,
            "remaining_detail": "Unqualified whole-brief acceptance." if kinds else "",
            "next_action": "Keep the explicitly bounded evidence separate from release qualification.",
            "evidence": [] if state == "superseded" else ["evidence/proof.json"],
            "rationale": "Synthetic validation fixture; no application result is asserted.",
        })
    return historical, reviews, tmp_path


def test_valid_complete_review_set_is_accepted(audit, inputs):
    historical, reviews, root = inputs
    assert len(reviews) == 193
    audit.validate_reviews(historical, reviews, root)


def test_completed_runtime_recovery_is_removed_from_active_queue(audit):
    assert 'restore-models' in {item['id'] for item in audit.queue_for([], {'gpu_model_containers_stopped':10})}
    assert 'restore-models' not in {item['id'] for item in audit.queue_for([], {'gpu_model_containers_stopped':0})}


def test_duplicate_requirement_is_rejected(audit, inputs):
    historical, reviews, root = inputs
    reviews.append(deepcopy(reviews[0]))
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_missing_requirement_is_rejected(audit, inputs):
    historical, reviews, root = inputs
    reviews.pop()
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_unknown_requirement_cannot_replace_a_known_one(audit, inputs):
    historical, reviews, root = inputs
    reviews[0]["id"] = "INVENTED.requirement"
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


@pytest.mark.parametrize("field,value", [
    ("implementation_state", "production_ready"),
    ("verification_state", "release_qualified"),
    ("remaining_kinds", ["imaginary_gate"]),
    ("remaining_kinds", ["qualification", "qualification"]),
])
def test_unknown_states_or_duplicate_categories_are_rejected(audit, inputs, field, value):
    historical, reviews, root = inputs
    reviews[0][field] = value
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


@pytest.mark.parametrize("evidence", [
    "evidence/missing.json",
    "../outside.json",
    "/tmp/outside.json",
    "evidence",
])
def test_missing_or_unsafe_evidence_is_rejected(audit, inputs, evidence):
    historical, reviews, root = inputs
    reviews[0]["evidence"] = [evidence]
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_external_symlink_is_not_accepted_as_repository_evidence(audit, inputs, tmp_path):
    historical, reviews, root = inputs
    outside = tmp_path.parent / (tmp_path.name + "-outside.json")
    outside.write_text("{}\n")
    try:
        (root / "evidence/escaped.json").symlink_to(outside)
        reviews[0]["evidence"] = ["evidence/escaped.json"]
        with pytest.raises(ValueError):
            audit.validate_reviews(historical, reviews, root)
    finally:
        outside.unlink()


@pytest.mark.parametrize("style", ["absolute", "traversal"])
def test_existing_external_file_cannot_be_used_as_evidence(audit, inputs, style):
    historical, reviews, root = inputs
    outside = root.parent / (root.name + "-external.json")
    outside.write_text("{}\n")
    try:
        reviews[0]["evidence"] = [
            str(outside) if style == "absolute" else "../" + outside.name
        ]
        with pytest.raises(ValueError):
            audit.validate_reviews(historical, reviews, root)
    finally:
        outside.unlink()


def test_implemented_requirement_requires_proof(audit, inputs):
    historical, reviews, root = inputs
    reviews[0]["implementation_state"] = "implemented"
    reviews[0]["evidence"] = []
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


@pytest.mark.parametrize("verification", ["local_pass", "bounded_pass"])
def test_partial_requirement_cannot_claim_a_pass_without_proof(audit, inputs, verification):
    historical, reviews, root = inputs
    reviews[0].update(implementation_state="partial", verification_state=verification,
                      remaining_kinds=["qualification"],
                      remaining_detail="Representative release acceptance remains unqualified.",
                      evidence=[])
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_user_superseded_review_step_cannot_be_reinstated(audit, inputs):
    historical, reviews, root = inputs
    row = next(row for row in reviews if row["id"] == "UX.review-step")
    row.update(implementation_state="implemented", verification_state="local_pass",
               evidence=["evidence/proof.json"])
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_other_requirements_cannot_be_arbitrarily_marked_superseded(audit, inputs):
    historical, reviews, root = inputs
    reviews[0].update(implementation_state="superseded", verification_state="not_run", evidence=[])
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


@pytest.mark.parametrize("prefix", ["C1.", "C2."])
def test_native_client_requirement_must_keep_its_excluded_boundary(audit, inputs, prefix):
    historical, reviews, root = inputs
    row = next(row for row in reviews if row["id"].startswith(prefix))
    row["remaining_kinds"].remove("native_client")
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


@pytest.mark.parametrize("implementation,verification", [
    ("implemented", "bounded_pass"),
    ("partial", "local_pass"),
])
def test_release_gate_cannot_be_promoted_by_reconciliation(audit, inputs, implementation, verification):
    historical, reviews, root = inputs
    row = next(row for row in reviews if row["id"].startswith("GATE."))
    row.update(implementation_state=implementation, verification_state=verification)
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_implemented_scenario_cannot_mask_a_partial_dependency(audit, inputs):
    historical, reviews, root = inputs
    by_id = {row["id"]: row for row in reviews}
    assert by_id["SCENARIO.MEDIA-01"]["implementation_state"] == "implemented"
    by_id["I3.locales"].update(implementation_state="partial",
                              remaining_kinds=["human_review"],
                              remaining_detail="Human locale/listening acceptance has not run.")
    with pytest.raises(ValueError):
        audit.validate_reviews(historical, reviews, root)


def test_partial_scenario_retains_a_partial_dependency_honestly(audit, inputs):
    historical, reviews, root = inputs
    by_id = {row["id"]: row for row in reviews}
    for ident in ["I3.locales", "SCENARIO.MEDIA-01"]:
        by_id[ident].update(implementation_state="partial",
                           remaining_kinds=["human_review"],
                           remaining_detail="Human locale/listening acceptance has not run.")
    audit.validate_reviews(historical, reviews, root)


@pytest.fixture
def report_fixture(audit, inputs):
    """Exercise report tampering with a private synthetic evidence tree."""
    historical, reviews, root = inputs
    baseline = json.loads((ROOT / audit.BASELINE).read_text())
    paths = {
        audit.BASELINE,
        *(name for name, _ in audit.SOURCE_ANNOTATIONS),
        baseline["source"],
        *baseline["preserved_inputs"],
        "tests/verification/requirements/current_matrix.py",
    }
    for relative in paths:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    # These reviews exercise validation only; the files are never published as
    # an application result. Every referenced proof is the synthetic JSON above.
    midpoint = len(reviews) // 2
    for name, part in zip(audit.REVIEWS, [reviews[:midpoint], reviews[midpoint:]], strict=True):
        (root / name).write_text(json.dumps({"rows": part}))
    for task in audit.queue_for([], baseline["runtime_observation"]):
        path = root / task["runbook"]
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("Synthetic validator fixture, not release evidence.\n")
    return root, audit.build_report(root)


def test_complete_synthetic_report_is_accepted(audit, report_fixture):
    root, report = report_fixture
    audit.validate_report(root, report)


def test_report_with_inflated_count_is_rejected(audit, report_fixture):
    root, report = report_fixture
    report["summary"]["requirements"] += 1
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_report_cannot_omit_an_evidence_digest(audit, report_fixture):
    root, report = report_fixture
    report["evidence_inventory"].pop()
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_stale_evidence_digest_is_rejected(audit, report_fixture):
    root, report = report_fixture
    report["evidence_inventory"][0]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_changed_proof_bytes_are_rejected(audit, report_fixture):
    root, report = report_fixture
    (root / "evidence/proof.json").write_text('{"tampered":true}\n')
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


@pytest.mark.parametrize("key,value", [
    ("audited_commit", "0" * 40),
    ("source_sha256", "0" * 64),
    ("source", "docs/other-brief.md"),
    ("as_of", "2099-01-01"),
])
def test_report_cannot_relabel_pinned_source_or_observation(audit, report_fixture, key, value):
    root, report = report_fixture
    report[key] = value
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_report_cannot_drop_the_input_manifest(audit, report_fixture):
    root, report = report_fixture
    report["inputs"] = []
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_report_cannot_grant_launch_qualification(audit, report_fixture):
    root, report = report_fixture
    report["requirements"][0]["launch_qualified"] = True
    report["summary"] = audit.counts(report["requirements"])
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_report_cannot_detach_queue_from_remaining_rows(audit, report_fixture):
    root, report = report_fixture
    report["next_actions"][-1]["requirement_ids"] = []
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


@pytest.mark.parametrize("key,value", [
    ("packet", "INVENTED"),
    ("requirement", "A replacement requirement with a different promise."),
    ("implementation_paths", ["invented/source.py"]),
    ("depends_on", ["I1.cache"]),
])
def test_report_cannot_rewrite_historical_requirement_metadata(audit, report_fixture, key, value):
    root, report = report_fixture
    report["requirements"][0][key] = value
    with pytest.raises(ValueError):
        audit.validate_report(root, report)


def test_changed_pinned_brief_cannot_generate_a_report(audit, report_fixture):
    root, _ = report_fixture
    baseline = json.loads((root / audit.BASELINE).read_text())
    (root / baseline["source"]).write_text("Changed product commitments.\n")
    with pytest.raises(ValueError):
        audit.build_report(root)


def test_exact_operational_annotation_verifies_original_requirement_bytes_offline(audit, report_fixture):
    root, report = report_fixture
    identity = report['source_identity']
    assert identity['operational_annotation_applied'] is True
    assert identity['inserted_byte_count'] == 272 and identity['byte_offset'] == 34
    assert identity['applied_annotation_count'] == 2
    assert identity['removed_annotation_byte_count'] == 423 + 272
    assert [item['inserted_byte_count'] for item in identity['annotations']] == [423, 272]
    assert all(item['applied'] for item in identity['annotations'])
    assert all(item['manifest_sha256'] == hashlib.sha256((root / item['manifest']).read_bytes()).hexdigest()
               for item in identity['annotations'])
    assert identity['pinned_historical_source_sha256'] == report['source_sha256']
    assert identity['current_raw_source_sha256'] == hashlib.sha256((root / report['source']).read_bytes()).hexdigest()
    assert identity['manifest_sha256'] == hashlib.sha256((root / audit.SOURCE_ANNOTATION).read_bytes()).hexdigest()
    assert not (root / '.git').exists()
    assert len(report['requirements']) == len({row['id'] for row in report['requirements']}) == 193


def test_original_exact_brief_still_verifies_without_annotation(audit, report_fixture):
    root, report = report_fixture
    path = root / report['source']; raw = path.read_bytes()
    for item in reversed(report['source_identity']['annotations']):
        offset, size = item['byte_offset'], item['inserted_byte_count']
        raw = raw[:offset] + raw[offset + size:]
    path.write_bytes(raw)
    original = audit.build_report(root)
    assert original['source_identity']['operational_annotation_applied'] is False
    assert original['source_identity']['applied_annotation_count'] == 0
    assert original['source_identity']['removed_annotation_byte_count'] == 0
    assert original['source_identity']['current_raw_source_sha256'] == original['source_sha256']
    assert [row['id'] for row in original['requirements']] == [row['id'] for row in report['requirements']]
    assert original['requirements'] == report['requirements']
    assert original['summary'] == report['summary']


def test_previous_december3_annotated_brief_still_verifies_without_new_followup(audit, report_fixture):
    root, report = report_fixture
    newest = report['source_identity']['annotations'][-1]
    path = root / report['source']; raw = path.read_bytes()
    offset, size = newest['byte_offset'], newest['inserted_byte_count']
    path.write_bytes(raw[:offset] + raw[offset + size:])
    previous = audit.build_report(root)
    identity = previous['source_identity']
    assert identity['operational_annotation_applied'] is True
    assert identity['applied_annotation_count'] == 1
    assert identity['removed_annotation_byte_count'] == 423
    assert [item['applied'] for item in identity['annotations']] == [True, False]
    assert identity['current_raw_source_sha256'] == newest['previous_raw_source_sha256']
    assert previous['requirements'] == report['requirements']
    assert previous['summary'] == report['summary']


def test_new_followup_cannot_skip_the_previous_pinned_annotation(audit, report_fixture):
    root, report = report_fixture
    first, newest = report['source_identity']['annotations']
    path = root / report['source']; raw = path.read_bytes()
    offset = first['byte_offset'] + newest['inserted_byte_count']
    path.write_bytes(raw[:offset] + raw[offset + first['inserted_byte_count']:])
    with pytest.raises(ValueError, match='Pinned historical/source input changed'):
        audit.build_report(root)


@pytest.mark.parametrize('change', ['altered', 'incomplete', 'moved', 'arbitrary_edit'])
def test_unrecognized_annotation_or_normative_brief_edits_fail_closed(audit, report_fixture, change):
    root, report = report_fixture
    annotation = json.loads((root / audit.SOURCE_ANNOTATION).read_text())
    path = root / report['source']; raw = path.read_bytes(); offset = annotation['byte_offset']; size = annotation['inserted_byte_count']
    if change == 'altered': changed = raw[:offset] + b'X' + raw[offset + 1:]
    elif change == 'incomplete': changed = raw[:offset] + raw[offset + size - 1:]
    elif change == 'moved': changed = raw[:offset] + raw[offset + size:] + raw[offset:offset + size]
    else: changed = raw + b'Changed normative requirement.\n'
    path.write_bytes(changed)
    with pytest.raises(ValueError, match='Pinned historical/source input changed'):
        audit.build_report(root)


@pytest.mark.parametrize('annotation_index', [0, 1])
@pytest.mark.parametrize('change', ['missing_manifest', 'missing_annotation', 'offset', 'current_hash', 'previous_hash'])
def test_annotation_manifest_cannot_be_missing_or_rebound(audit, report_fixture, change, annotation_index):
    root, _ = report_fixture; path = root / audit.SOURCE_ANNOTATIONS[annotation_index][0]
    if change == 'missing_manifest': path.unlink()
    else:
        value = json.loads(path.read_text())
        if change == 'missing_annotation': value.pop('inserted_utf8')
        elif change == 'offset': value['byte_offset'] += 1
        elif change == 'previous_hash': value['original_sha256'] = '0' * 64
        else: value['current_sha256'] = '0' * 64
        path.write_text(json.dumps(value))
    with pytest.raises(ValueError): audit.build_report(root)


def test_report_cannot_hide_current_brief_or_annotation_identity(audit, report_fixture):
    root, report = report_fixture
    report['source_identity']['current_raw_source_sha256'] = report['source_sha256']
    with pytest.raises(ValueError, match='Versioned source identity'):
        audit.validate_report(root, report)


@pytest.mark.parametrize('change', ['drop_previous', 'reorder', 'hide_applied', 'inflate_removal'])
def test_report_cannot_hide_or_rewrite_annotation_chain(audit, report_fixture, change):
    root, report = report_fixture
    identity = report['source_identity']
    if change == 'drop_previous': identity['annotations'].pop(0)
    elif change == 'reorder': identity['annotations'].reverse()
    elif change == 'hide_applied': identity['annotations'][0]['applied'] = False
    else: identity['removed_annotation_byte_count'] += 1
    with pytest.raises(ValueError, match='Versioned source identity'):
        audit.validate_report(root, report)


@pytest.mark.parametrize("destination", ["missing", "preserved", "symlink_alias"])
def test_legacy_builder_refuses_default_or_preserved_output(tmp_path, destination):
    # Exercise refusal against copied snapshots. If the guard regresses, a test
    # failure must never overwrite the repository's actual historical evidence.
    fixture_root = tmp_path / "repository"
    for relative in {
        *HISTORICAL_HASHES,
        "docs/tulshe-dev.md",
        "tests/verification/requirements/build_matrix.py",
    }:
        target = fixture_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / relative, target)
    command = [sys.executable, "tests/verification/requirements/build_matrix.py"]
    if destination == "preserved":
        command += ["--output-dir", "artifacts/verification/requirements"]
    elif destination == "symlink_alias":
        alias = tmp_path / "preserved-alias"
        alias.symlink_to(fixture_root / "artifacts/verification/requirements", target_is_directory=True)
        command += ["--output-dir", str(alias)]
    result = subprocess.run(command, cwd=fixture_root, capture_output=True, text=True, timeout=20)
    assert result.returncode != 0
    if destination == "missing":
        assert "--output-dir" in result.stderr and "required" in result.stderr
    else:
        assert "historical audit is preserved" in result.stderr
    for path, expected in HISTORICAL_HASHES.items():
        assert hashlib.sha256((fixture_root / path).read_bytes()).hexdigest() == expected


def test_legacy_builder_can_write_a_separate_scratch_reconstruction(tmp_path):
    result = subprocess.run(
        [sys.executable, "tests/verification/requirements/build_matrix.py", "--output-dir", str(tmp_path)],
        cwd=ROOT, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "remaining-requirements.json").read_text())
    original = json.loads(HISTORICAL.read_text())
    assert {row["id"] for row in report["requirements"]} == {row["id"] for row in original["requirements"]}
    assert report["summary"] == original["summary"]
    for path, expected in HISTORICAL_HASHES.items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected


@pytest.mark.parametrize("path,expected", HISTORICAL_HASHES.items())
def test_historical_audit_and_accepted_updates_remain_byte_identical(path, expected):
    assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == expected


def test_two_a100_runtime_queue_never_restores_all_old_resident_cells(audit):
    queue = audit.queue_for([], {'gpu_profile':'two-a100', 'gpu_activation_blocked':True,
                                  'gpu_model_containers_stopped':12, 'gpu_model_containers_running':0})
    assert queue[0]['id'] == 'activate-two-a100'
    assert 'one cold profile per physical device' in queue[0]['next_action']
    assert all(item['id'] != 'restore-models' for item in queue)
    running = audit.queue_for([], {'gpu_profile':'two-a100', 'gpu_activation_blocked':False,
                                   'gpu_model_containers_stopped':10, 'gpu_model_containers_running':2})
    assert not any(item['id'] in {'restore-models','activate-two-a100'} for item in running)
