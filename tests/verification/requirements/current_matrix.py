"""Reconcile the full brief against reviewed, bounded implementation evidence.

This offline generator does not call services or infer qualification from code.
The original audit is immutable. Two independently owned review files account
for every original requirement, including excluded native-client requirements.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[3]
DIRECTORY = "tests/verification/requirements"
OUT = "artifacts/verification/requirements"
HISTORICAL = f"{OUT}/remaining-requirements.json"
BASELINE = f"{DIRECTORY}/current-baseline.json"
REVIEWS = [f"{DIRECTORY}/reconciliation-platform.json", f"{DIRECTORY}/reconciliation-acceptance.json"]
SOURCE_ANNOTATIONS = (
    (f"{DIRECTORY}/source-annotation-20261203.json",
     "aa853b5b80a4399b3be234eab555536ab1423966730684577d865fcc726ffeca"),
    (f"{DIRECTORY}/source-annotation-20261205.json",
     "aa52f70a6814a9a48e7a5b1f3dc00c69901d669a95b328fd946962d49c4ca13d"),
)
SOURCE_ANNOTATION, SOURCE_ANNOTATION_SHA256 = SOURCE_ANNOTATIONS[-1]
IMPLEMENTATION_STATES = {"implemented", "partial", "superseded"}
VERIFICATION_STATES = {"local_pass", "bounded_pass", "not_run", "blocked"}
REMAINING_KINDS = {
    "engineering", "qualification", "external_service", "permissioned_model",
    "platform_deployment", "human_review", "fleet_capacity", "policy_decision", "native_client",
}
REVIEW_FIELDS = {
    "id", "implementation_state", "verification_state", "remaining_kinds",
    "remaining_detail", "next_action", "evidence", "rationale",
}


def read_json(root: Path, name: str):
    return json.loads((root / name).read_text())


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def evidence_file(root: Path, name: str) -> Path:
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError(f"Invalid evidence path: {name!r}")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or str(relative) != name:
        raise ValueError(f"Evidence must use a normalized repository-relative path: {name}")
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"Evidence is missing, outside the repository or not a file: {name}")
    return path


def source_identity(root: Path, baseline: dict) -> dict:
    """Verify original source bytes or exact reviewed operational annotations.

    No Git history or duplicate full brief is needed. Any unrecognized source
    or annotation-manifest change remains a hard failure.
    """
    annotations = []
    stage_hashes = [baseline["source_sha256"]]
    for name, expected in SOURCE_ANNOTATIONS:
        if digest(evidence_file(root, name)) != expected:
            raise ValueError("Versioned source annotation manifest changed")
        annotation = read_json(root, name)
        if (annotation["schema_version"] != "1.0.0" or annotation["source"] != baseline["source"]
                or annotation["original_sha256"] != stage_hashes[-1]):
            raise ValueError("Versioned source annotation does not bind the pinned source")
        inserted = annotation["inserted_utf8"].encode("utf-8")
        offset = annotation["byte_offset"]
        if (type(offset) is not int or offset < 0 or not inserted
                or len(inserted) != annotation["inserted_byte_count"]
                or annotation["current_sha256"] in stage_hashes):
            raise ValueError("Versioned source annotation geometry changed")
        annotations.append((name, expected, annotation, inserted))
        stage_hashes.append(annotation["current_sha256"])
    raw = evidence_file(root, baseline["source"]).read_bytes()
    current_sha = hashlib.sha256(raw).hexdigest()
    if current_sha not in stage_hashes:
        raise ValueError(f"Pinned historical/source input changed: {baseline['source']}")
    applied_count = stage_hashes.index(current_sha)
    original = raw
    for _, _, annotation, inserted in reversed(annotations[:applied_count]):
        offset = annotation["byte_offset"]
        if original[offset:offset + len(inserted)] != inserted:
            raise ValueError(f"Pinned historical/source input changed: {baseline['source']}")
        original = original[:offset] + original[offset + len(inserted):]
        if hashlib.sha256(original).hexdigest() != annotation["original_sha256"]:
            raise ValueError(f"Pinned historical/source input changed: {baseline['source']}")
    if hashlib.sha256(original).hexdigest() != baseline["source_sha256"]:
        raise ValueError(f"Pinned historical/source input changed: {baseline['source']}")
    latest = annotations[-1][2]
    return {
        "manifest": SOURCE_ANNOTATION, "manifest_sha256": SOURCE_ANNOTATION_SHA256,
        "pinned_historical_source_sha256": baseline["source_sha256"], "current_raw_source_sha256": current_sha,
        "operational_annotation_applied": applied_count > 0, "annotation_commit": latest["annotation_commit"],
        "byte_offset": latest["byte_offset"], "inserted_byte_count": latest["inserted_byte_count"],
        "applied_annotation_count": applied_count,
        "removed_annotation_byte_count": sum(len(item[3]) for item in annotations[:applied_count]),
        "annotations": [
            {"manifest": name, "manifest_sha256": expected, "annotation_commit": annotation["annotation_commit"],
             "previous_raw_source_sha256": annotation["original_sha256"],
             "current_raw_source_sha256": annotation["current_sha256"],
             "byte_offset": annotation["byte_offset"], "inserted_byte_count": len(inserted),
             "applied": index < applied_count, "scope": annotation["scope"]}
            for index, (name, expected, annotation, inserted) in enumerate(annotations)
        ],
        "original_requirement_bytes_verified": True, "scope": latest["scope"],
    }


def validate_reviews(historical: dict, reviews: list[dict], root: Path) -> None:
    original = {row["id"]: row for row in historical["requirements"]}
    if len(original) != len(historical["requirements"]):
        raise ValueError("Historical requirement IDs are not unique")
    seen = set()
    for row in reviews:
        if not isinstance(row, dict) or not REVIEW_FIELDS.issubset(row):
            raise ValueError("Review is missing required fields")
        ident = row["id"]
        if ident not in original or ident in seen:
            raise ValueError(f"Unknown or duplicate reviewed requirement: {ident}")
        seen.add(ident)
        if row["implementation_state"] not in IMPLEMENTATION_STATES:
            raise ValueError(f"Invalid implementation state: {ident}")
        if row["verification_state"] not in VERIFICATION_STATES:
            raise ValueError(f"Invalid verification state: {ident}")
        kinds = row["remaining_kinds"]
        if not isinstance(kinds, list) or any(not isinstance(k, str) for k in kinds):
            raise ValueError(f"Remaining kinds must be a string list: {ident}")
        if len(kinds) != len(set(kinds)) or not set(kinds).issubset(REMAINING_KINDS):
            raise ValueError(f"Invalid or duplicate remaining kind: {ident}")
        if row["implementation_state"] == "partial" and not kinds:
            raise ValueError(f"Partial requirement has no remaining work: {ident}")
        superseded = original[ident]["implementation"] == "superseded"
        if (row["implementation_state"] == "superseded") != superseded:
            raise ValueError(f"Superseded user instruction must remain distinct: {ident}")
        if superseded and (kinds or row["verification_state"] != "not_run"):
            raise ValueError(f"Superseded requirement is not an execution pass: {ident}")
        if original[ident]["packet"] in {"C1", "C2"} and "native_client" not in kinds:
            raise ValueError(f"Excluded native requirement lost its acceptance boundary: {ident}")
        if original[ident]["packet"] == "GATE" and (
            row["implementation_state"] != "partial" or row["verification_state"] == "local_pass"
        ):
            raise ValueError(f"Release gate cannot be promoted by this reconciliation: {ident}")
        if not isinstance(row["remaining_detail"], str) or (kinds and not row["remaining_detail"].strip()):
            raise ValueError(f"Remaining work requires an explanation: {ident}")
        for key in ("next_action", "rationale"):
            if not isinstance(row[key], str) or not row[key].strip():
                raise ValueError(f"Review requires nonempty {key}: {ident}")
        evidence = row["evidence"]
        if not isinstance(evidence, list) or any(not isinstance(name, str) for name in evidence):
            raise ValueError(f"Evidence must be a list of file paths: {ident}")
        if (not evidence and not superseded) or len(evidence) != len(set(evidence)):
            raise ValueError(f"Review requires unique, concrete evidence files: {ident}")
        for name in evidence:
            evidence_file(root, name)
    if seen != set(original):
        raise ValueError(f"Requirements missing review: {sorted(set(original) - seen)}")
    by_id = {row["id"]: row for row in reviews}
    for ident, prior in original.items():
        if prior["packet"] == "SCENARIO" and by_id[ident]["implementation_state"] == "implemented":
            incomplete = [dep for dep in prior.get("dependencies", [])
                          if by_id[dep]["implementation_state"] != "implemented"]
            if incomplete:
                raise ValueError(f"Implemented scenario still has incomplete dependencies: {ident}: {incomplete}")


def counts(rows: list[dict]) -> dict:
    return {
        "requirements": len(rows),
        "implementation": dict(sorted(Counter(r["implementation_state"] for r in rows).items())),
        "verification": dict(sorted(Counter(r["verification_state"] for r in rows).items())),
        "scope": dict(sorted(Counter(r["scope"] for r in rows).items())),
        "rows_with_remaining_work": sum(bool(r["remaining_kinds"]) for r in rows),
        "remaining_kinds": dict(sorted(Counter(k for r in rows for k in r["remaining_kinds"]).items())),
        "partial_base_requirements": sum(r["implementation_state"] == "partial" and r["packet"] != "SCENARIO" for r in rows),
        "partial_scenario_rollups": sum(r["implementation_state"] == "partial" and r["packet"] == "SCENARIO" for r in rows),
        "changed_implementation_rows": sum(r["implementation_state"] != r["historical_implementation_state"] for r in rows),
        "launch_qualified": sum(r["launch_qualified"] is True for r in rows),
    }


def scope_of(original: dict, review: dict) -> str:
    if original["packet"] in {"C1", "C2"}:
        return "native_client_excluded"
    if original["packet"] == "UX" or "native_client" in review["remaining_kinds"]:
        return "mixed_platform"
    return "backend_web_or_shared"


def input_names(baseline: dict) -> list[str]:
    return sorted({BASELINE, HISTORICAL, *(name for name, _ in SOURCE_ANNOTATIONS), baseline["source"], *baseline["preserved_inputs"], *REVIEWS, f"{DIRECTORY}/current_matrix.py"})


def queue_for(rows: list[dict], runtime: dict | None = None) -> list[dict]:
    """Categories overlap; row counts are never added as distinct requirements."""
    specifications = [
        ("restore-models", 0, "Restore the ten stopped model cells", None,
         "GPU allocation available; existing pinned containers, networks, broker and mounts intact.",
         "Check shared-device fences and idle work, resume only canonical cells grouped by GPU, then verify authenticated health, pins and bounded output/settlement.",
         "docs/dev/runbooks/resident-hardening.md"),
        ("engineering", 1, "Complete remaining supported profiles and measurements", "engineering",
         "Restored exact runtimes; approved read-only source/feature policy where required.",
         "Use each row's exact next action. Resolve measured readiness, general-web, preset or instrumentation gaps before enabling the affected profile.",
         "docs/dev/model-compatibility.md"),
        ("policy", 1, "Finalize finance and capability policy", "policy_decision",
         "Approved finance/channel rules and named policy owner.",
         "Bind explicit proration, spent-credit and dispute exceptions to versioned policy and canonical signed-event regression fixtures.",
         "docs/dev/verification.md"),
        ("services", 2, "Qualify real payment and supplier accounts", "external_service",
         "Registered products/accounts, scoped credentials, terms/region/rate approvals and bounded execution profile.",
         "Run authentic purchase/provider lifecycle, reconciliation and invoice campaigns under the existing caps; preserve unknown original attempts without resubmission.",
         "docs/dev/runbooks/provider-profiles.md"),
        ("permissioned-model", 2, "Resolve permissioned model prerequisites", "permissioned_model",
         "LTX access/license, exact approved component weights and compatible pinned runtime.",
         "Stage only the permissioned exact profile, then verify actual native conditioning, source rights, output, settlement and cleanup.",
         "services/workers/media/native/CONDITIONING.md"),
        ("platform", 2, "Apply and exercise staging security deployment", "platform_deployment",
         "Compatible managed workload identities, secret manager/KMS, encrypted database and deployment environment.",
         "Exercise renewal/revocation, restricted egress, encrypted storage and key recovery against the applied deployment.",
         "docs/dev/verification.md"),
        ("quality", 2, "Complete independent human and accessibility acceptance", "human_review",
         "Approved reviewer identities, licensed evaluation sets and representative locale/browser/device access.",
         "Run blinded quality, claim support, speech/music/Bengali, lip-sync, moderation and assistive-technology campaigns with separate denominators.",
         "docs/dev/verification.md"),
        ("qualification", 2, "Run representative per-profile release campaigns", "qualification",
         "Restored runtimes, frozen workload and explicit sample/quality/cost boundaries.",
         "Measure admitted/completed/partial/cancelled/failed outcomes and latency, goodput, GPU-seconds and cost; narrow engineering smokes cannot pass release targets.",
         "docs/tulshe-dev.md"),
        ("fleet", 3, "Measure production-scale capacity and recovery", "fleet_capacity",
         "Approved physical fleet, contracted overflow and isolated node/site failure environment.",
         "Exercise mixed load, full-free redemption, concentration, host drain and site recovery with measured SLO and economics.",
         "docs/dev/resource-admission.md"),
        ("native-excluded", 4, "Retain excluded native acceptance separately", "native_client",
         "Separate native-client scope plus platform SDKs/devices/store and push identities.",
         "Keep iOS/Android-dependent acceptance excluded from this backend/web pass; do not replace it with portable SDK or desktop evidence.",
         "docs/dev/backend-web-scope.md"),
    ]
    if runtime is not None and runtime.get("gpu_profile") == "two-a100":
        specifications = [item for item in specifications if item[0] != "restore-models"]
        if runtime.get("gpu_activation_blocked") or runtime.get("gpu_model_containers_running", 0) == 0:
            specifications.insert(0, (
                "activate-two-a100", 0, "Activate cold profiles on the two allowed A100s", None,
                "Sufficient free memory on A100 0/4; foreign allocations retained, no active jobs or device faults.",
                "Use the two-A100 controller to select one cold profile per physical device; never resume all historical model cells together. Verify exact readiness and new output separately.",
                "docs/dev/two-a100.md",
            ))
    elif runtime is not None and runtime.get("gpu_model_containers_stopped") == 0:
        specifications = [item for item in specifications if item[0] != "restore-models"]
    return [{
        "id": ident, "priority": priority, "title": title,
        "kind": kind or "operations", "dependency": dependency,
        "next_action": action, "runbook": runbook,
        "requirement_ids": [r["id"] for r in rows if kind in r["remaining_kinds"]] if kind else [],
    } for ident, priority, title, kind, dependency, action, runbook in specifications]


def build_report(root: Path = ROOT) -> dict:
    baseline = read_json(root, BASELINE)
    for name, expected in baseline["preserved_inputs"].items():
        if digest(evidence_file(root, name)) != expected:
            raise ValueError(f"Pinned historical/source input changed: {name}")
    verified_source = source_identity(root, baseline)
    historical = read_json(root, HISTORICAL)
    reviews = [row for name in REVIEWS for row in read_json(root, name)["rows"]]
    if any(set(row) != REVIEW_FIELDS for row in reviews):
        raise ValueError("Reconciliation inputs must contain only the declared review fields")
    validate_reviews(historical, reviews, root)
    by_id = {r["id"]: r for r in reviews}
    rows = []
    for original in historical["requirements"]:
        review = by_id[original["id"]]
        rows.append({
            "id": original["id"], "packet": original["packet"], "requirement": original["requirement"],
            "scope": scope_of(original, review),
            "implementation_paths": original["implementation_paths"],
            "depends_on": original.get("dependencies", []),
            "historical_implementation_state": original["implementation"],
            **review,
            "evidence_review": "later_evidence_reconciled" if set(review["evidence"]) - set(original["existing_evidence"]) else "historical_evidence_reviewed",
            "launch_qualified": False,
        })
    evidence_names = sorted({name for row in rows for name in row["evidence"]})
    inputs = input_names(baseline)
    historical_issues = [{"requirement_id": row["id"], "path": name, "issue": "missing historical reference; retained unchanged and replaced in active review"}
                         for row in historical["requirements"] for name in row["existing_evidence"] if not (root / name).exists()]
    report = {
        "schema_version": "2.0.0", "as_of": baseline["as_of"], "audited_commit": baseline["audited_commit"],
        "source": baseline["source"], "source_sha256": baseline["source_sha256"],
        "source_identity": verified_source,
        "scope": "Complete 193-row brief reconciled against bounded local evidence. Native-client acceptance is retained but excluded from active backend/web work.",
        "method": "Offline source/evidence reconciliation, not a fresh test run, model execution or production qualification. Row classifications are explicit reviews; counts and file digests are derived.",
        "state_definitions": {
            "implemented": "Source/local behavior exists within the stated bounded profile; remaining acceptance or deployment work can still exist.",
            "partial": "The complete stated row still has a capability, measurement or acceptance gap; read remaining_detail.",
            "superseded": "The separate Review step was replaced by the user's one-Create instruction; it is not a failed or executed requirement.",
            "local_pass": "Referenced historical tests cover the stated local behavior, without establishing production eligibility.",
            "bounded_pass": "Referenced historical tests cover a narrower portion; remaining limits stay explicit.",
            "blocked": "Relevant execution/acceptance needs a missing prerequisite; source or narrower evidence may exist.",
            "not_run": "No execution pass is credited for the stated row.",
            "remaining_kinds": "Overlapping dimensions, not mutually exclusive unfinished-feature counts.",
        },
        "historical_audit": {"path": HISTORICAL, "audited_commit": historical["audited_commit"], "summary": historical["summary"], "preserved": True},
        "runtime_observation": baseline["runtime_observation"], "historical_reference_issues": historical_issues,
        "inputs": [{"path": name, "sha256": digest(evidence_file(root, name))} for name in inputs],
        "evidence_inventory": [{"path": name, "sha256": digest(evidence_file(root, name)), "size_bytes": (root / name).stat().st_size} for name in evidence_names],
        "summary": counts(rows), "requirements": rows, "next_actions": queue_for(rows, baseline["runtime_observation"]),
    }
    validate_report(root, report)
    return report


def validate_report(root: Path, report: dict) -> None:
    baseline = read_json(root, BASELINE)
    historical = read_json(root, HISTORICAL)
    rows = report["requirements"]
    validate_reviews(historical, rows, root)
    if report["summary"] != counts(rows):
        raise ValueError("Report summary does not match its requirement rows")
    if any(row["launch_qualified"] is not False for row in rows):
        raise ValueError("Reconciliation cannot grant launch qualification")
    for key in ("as_of", "audited_commit", "source", "source_sha256", "runtime_observation"):
        if report[key] != baseline[key]:
            raise ValueError(f"Report changed pinned metadata: {key}")
    if report["schema_version"] != "2.0.0" or report["historical_audit"] != {
        "path": HISTORICAL, "audited_commit": historical["audited_commit"], "summary": historical["summary"], "preserved": True,
    }:
        raise ValueError("Historical audit identity changed")
    for row in rows:
        original = next(r for r in historical["requirements"] if r["id"] == row["id"])
        if (row["historical_implementation_state"] != original["implementation"]
                or row["requirement"] != original["requirement"]
                or row["packet"] != original["packet"]
                or row["depends_on"] != original.get("dependencies", [])
                or row["implementation_paths"] != original["implementation_paths"]):
            raise ValueError(f"Historical requirement was rewritten: {row['id']}")
        if row["scope"] != scope_of(original, row):
            raise ValueError(f"Incorrect requirement scope: {row['id']}")
    expected_evidence = {name for row in rows for name in row["evidence"]}
    inventory = report["evidence_inventory"]
    if len(inventory) != len(expected_evidence) or {e["path"] for e in inventory} != expected_evidence:
        raise ValueError("Evidence inventory does not match requirement references")
    if len(report["inputs"]) != len(input_names(baseline)) or {i["path"] for i in report["inputs"]} != set(input_names(baseline)):
        raise ValueError("Input inventory does not match the pinned audit inputs")
    for name, expected in baseline["preserved_inputs"].items():
        if digest(evidence_file(root, name)) != expected:
            raise ValueError(f"Pinned historical/source input changed: {name}")
    if report.get("source_identity") != source_identity(root, baseline):
        raise ValueError("Versioned source identity or annotation evidence changed")
    for item in [*report["inputs"], *inventory]:
        path = evidence_file(root, item["path"])
        if digest(path) != item["sha256"] or ("size_bytes" in item and path.stat().st_size != item["size_bytes"]):
            raise ValueError(f"Stale input or evidence digest: {item['path']}")
    expected_queue = queue_for(rows, baseline["runtime_observation"])
    if report["next_actions"] != expected_queue:
        raise ValueError("Queue does not match remaining requirement dimensions")
    for item in expected_queue:
        evidence_file(root, item["runbook"])


def render_markdown(report: dict) -> str:
    summary = report["summary"]
    lines = [
        "# Current requirement reconciliation", "",
        f"As of {report['as_of']}; product source `{report['audited_commit']}`. This is an offline review of preserved test evidence, not a new execution campaign.", "",
        "The full 193-row brief remains visible. iOS/Android-dependent acceptance is excluded from active backend/web work, not marked passed. Source implementation, bounded verification, runtime availability and production qualification are separate dimensions.", "",
        "The original audit remains unchanged at [remaining-requirements.json](remaining-requirements.json). Its 147 implemented / 45 partial / one superseded classification is historical; use the dimensions below for the reconciled state.", "",
        "The original 193-requirement source bytes remain pinned. Separately versioned December 3 and December 5 operational annotations record existing A100 0/4 authority, development-safety scope and the later local follow-up link; they grant no requirement or production pass. The JSON records current and historical brief hashes, both exact manifest hashes and ordered byte-removal proofs. The dated row classifications below remain unchanged; see [the December 5 local follow-up](../../../docs/dev/local-completion-20261205.md) for later bounded results and outstanding acceptance.", "",
        "## Derived counts", "", "| Dimension | Count |", "| --- | ---: |",
        f"| Requirements | {summary['requirements']} |",
    ]
    for key in ("implementation", "verification", "scope"):
        lines += [f"| {key}: {state} | {number} |" for state, number in summary[key].items()]
    lines += [f"| Partial base requirements | {summary['partial_base_requirements']} |", f"| Partial dependent scenario rollups | {summary['partial_scenario_rollups']} |", f"| Rows with any remaining work | {summary['rows_with_remaining_work']} |", f"| Production qualified | {summary['launch_qualified']} |", "",
              "Implemented means source/local behavior exists within the stated profile. It does not erase remaining qualification. Remaining categories overlap and must not be added as distinct requirements.", "",
              "| Remaining category | Rows |", "| --- | ---: |"]
    lines += [f"| {kind} | {number} |" for kind, number in summary["remaining_kinds"].items()]
    runtime = report["runtime_observation"]
    lines += ["", "## Dated runtime observation", "", f"At {runtime['observed_at']}, web/APIs and {runtime['managed_processes_running']} managed processes were running; {runtime['gpu_model_containers_stopped']} canonical GPU model containers were stopped. {runtime['qualification_effect']} GPU 3 is excluded. This dated availability snapshot does not promise future readiness.", "",
              "## Next actions", "", "Each category below links the exact affected requirement IDs in the JSON. Actions overlap and have explicit prerequisites; no estimate promises completion of an unqualified model or production campaign.", "",
              "| Priority / task | Prerequisite | Next action |", "| --- | --- | --- |"]
    lines += [f"| {q['priority']} / {q['title']} | {q['dependency']} | {q['next_action']} |" for q in report["next_actions"]]
    changes = [r for r in report["requirements"] if r["implementation_state"] != r["historical_implementation_state"]]
    lines += ["", "## Changes from the historical classification", "", "Both upgrades and corrections are explicit; unchanged implementation states may also have new evidence or remaining limits.", "", "| Requirement | Historical → reconciled | Reason |", "| --- | --- | --- |"]
    lines += [f"| {r['id']} | {r['historical_implementation_state']} → {r['implementation_state']} | {r['rationale']} |" for r in changes]
    lines += ["", "## Complete row index", "", "Concrete evidence files, SHA256 inventory, original source paths and row rationales are in [current-requirements.json](current-requirements.json). `local_pass` and `bounded_pass` always refer to the cited historical execution, not tests performed by this generator.", "",
              "| Requirement | Implementation / verification | Remaining work / next action |", "| --- | --- | --- |"]
    def cell(value: str) -> str:
        return value.replace("|", "\\|").replace("\n", " ")
    for row in report["requirements"]:
        detail = row["remaining_detail"] + " " + row["next_action"]
        lines.append(f"| {row['id']} | {row['implementation_state']} / {row['verification_state']} | {cell(detail)} |")
    lines += ["", "## Historical reference repairs", "", "Original files are preserved byte for byte. The active review replaces these unresolved historical file references with existing later evidence:", ""]
    lines += [f"- `{item['requirement_id']}`: `{item['path']}`." for item in report["historical_reference_issues"]]
    lines += ["", "Regenerate with `.venv/bin/python tests/verification/requirements/current_matrix.py`; check reproducibility and evidence integrity with the same command plus `--check`. Neither command starts services, changes profiles or executes model/provider calls.", ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify committed output, preserved inputs and evidence without writing")
    args = parser.parse_args()
    report = build_report()
    outputs = {
        ROOT / OUT / "current-requirements.json": json.dumps(report, indent=2) + "\n",
        ROOT / OUT / "current-requirements.md": render_markdown(report),
    }
    for path, content in outputs.items():
        if args.check:
            if not path.is_file() or path.read_text() != content:
                raise SystemExit(f"Stale or missing generated output: {path.relative_to(ROOT)}")
        else:
            path.write_text(content)
    print(json.dumps({"check": args.check, **report["summary"]}, indent=2))


if __name__ == "__main__":
    main()
