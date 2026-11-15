"""Independent CPU-training and local registry checks. No GPU/model quality claim."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from ml.pipeline import Registry, TrainingError, check_dataset, train

ROOT = Path(__file__).resolve().parents[3]
DATASET = ROOT / "ml/fixtures/dataset.json"


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    directory = tmp_path_factory.mktemp("q0-training")
    return train(DATASET, directory / "trained", steps=1800)


def test_interrupted_checkpoint_resume_is_exactly_reproducible(tmp_path):
    full = train(DATASET, tmp_path / "full", steps=200)
    first = train(DATASET, tmp_path / "part", steps=60)
    resumed = train(DATASET, tmp_path / "resumed", steps=140, resume=first["checkpoint_path"])
    full_checkpoint = json.loads(Path(full["checkpoint_path"]).read_text())
    resumed_checkpoint = json.loads(Path(resumed["checkpoint_path"]).read_text())
    assert full_checkpoint["model"] == resumed_checkpoint["model"]
    assert full_checkpoint["rng_state"] == resumed_checkpoint["rng_state"]
    assert full_checkpoint["data_cursor"] == resumed_checkpoint["data_cursor"] == 200
    assert full_checkpoint["optimizer"] == resumed_checkpoint["optimizer"]


@pytest.mark.parametrize("change,code", [({"rights_approved": False}, "RIGHTS_DENIED"), ({"purpose": "inference"}, "RIGHTS_DENIED"), ({"consent_required": True, "consent_granted": False}, "CONSENT_REQUIRED"), ({"revoked": True}, "RIGHTS_DENIED")])
def test_training_manifest_denies_ineligible_rights_and_consent(change, code):
    manifest = json.loads(DATASET.read_text())
    manifest.update(change)
    with pytest.raises(TrainingError) as error:
        check_dataset(manifest)
    assert error.value.code == code


def test_token_equivalent_text_cannot_leak_from_train_into_evaluation():
    manifest = json.loads(DATASET.read_text())
    manifest["train"] = ["The observatory opened today."]
    manifest["evaluation"] = ["THE observatory opened TODAY."]
    with pytest.raises(TrainingError) as error:
        check_dataset(manifest)
    assert error.value.code == "SPLIT_LEAKAGE"


def test_recomputed_eval_prevents_invented_quality_metrics(trained, tmp_path):
    registry = Registry(tmp_path / "registry")
    metrics = json.loads(Path(trained["metrics_path"]).read_text())
    metrics["after"]["next_token_accuracy"] = 1.0
    metrics_path = tmp_path / "invented-metrics.json"
    metrics_path.write_text(json.dumps(metrics))
    with pytest.raises(TrainingError) as error:
        registry.register(trained["checkpoint_path"], metrics_path)
    assert error.value.code == "EVAL_MISMATCH"


def test_release_signature_and_registered_checkpoint_hash_are_enforced(trained, tmp_path):
    registry = Registry(tmp_path / "signed")
    release = registry.register(trained["checkpoint_path"], trained["metrics_path"])
    manifest_path = registry.root / "releases" / release / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["license"] = "unapproved-license"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(TrainingError) as error:
        registry.load(release)
    assert error.value.code == "UNSIGNED_ARTIFACT"
    clean_registry = Registry(tmp_path / "hash")
    release = clean_registry.register(trained["checkpoint_path"], trained["metrics_path"])
    checkpoint = clean_registry.root / "releases" / release / "checkpoint.json"
    checkpoint.write_text(checkpoint.read_text() + " ")
    with pytest.raises(TrainingError) as error:
        clean_registry.load(release)
    assert error.value.code == "CORRUPT_ARTIFACT"


def test_unqualified_candidate_cannot_promote_and_cancelled_training_cannot_register(tmp_path):
    initial = train(DATASET, tmp_path / "untrained", steps=0)
    registry = Registry(tmp_path / "registry")
    release = registry.register(initial["checkpoint_path"], initial["metrics_path"])
    with pytest.raises(TrainingError) as error:
        registry.promote(release, approved=True, warm=True)
    assert error.value.code == "EVAL_REGRESSION"
    cancelled = train(DATASET, tmp_path / "cancelled", steps=10, cancelled=lambda: True)
    assert cancelled["metrics"]["state"] == "cancelled"
    with pytest.raises(TrainingError) as error:
        registry.register(cancelled["checkpoint_path"], cancelled["metrics_path"])
    assert error.value.code == "INCOMPLETE_TRAINING"


def test_canary_order_pause_pinning_rollback_and_rights_retirement(trained, tmp_path):
    registry = Registry(tmp_path / "registry")
    initial = registry.register(trained["checkpoint_path"], trained["metrics_path"])
    with pytest.raises(TrainingError):
        registry.promote(initial)
    registry.promote(initial, approved=True, warm=True)
    old_pin = registry.pin()
    candidate = train(DATASET, tmp_path / "candidate", steps=1000, resume=trained["checkpoint_path"])
    release = registry.register(candidate["checkpoint_path"], candidate["metrics_path"])
    with pytest.raises(TrainingError) as error:
        registry.promote(release, percentage=25, approved=True, warm=True)
    assert error.value.code == "CANARY_ORDER"
    registry.pause()
    with pytest.raises(TrainingError) as error:
        registry.promote(release, percentage=1, approved=True, warm=True)
    assert error.value.code == "ROLLOUT_PAUSED"
    registry.pause(False)
    for percentage in (1, 5, 25, 50, 100):
        registry.promote(release, percentage=percentage, approved=True, warm=True)
    assert old_pin["release_id"] == initial
    assert registry.pin()["release_id"] == release
    registry.rollback(approved=True)
    assert registry.pin()["release_id"] == initial
    registry.retire(release)
    with pytest.raises(TrainingError) as error:
        registry.load(release)
    assert error.value.code == "RELEASE_RETIRED"
    assert registry.load(initial)["manifest"]["production_eligible"] is False
