# Exact prospective calibration inventory

`tools.ltx_calibration_plan` reads authenticated train/validation metadata only.
It enumerates 24 seed42 screening configurations and all 24 possible selected
recipes at each repeat seed43/44. The current matrix registrar requires exact
coverage for all 72 alternatives before the validation winner is known. Only
26 training actions are selected for the scientific campaign. The four T0
controls use the baseline without optimizer updates.

An explicit request supplies the private training root/import/digest, exact
training-validation sample IDs, the complete execution envelope and inference
case counts. Every bound must be supplied; the tool never raises a ceiling or
selects an optimizer-step budget. The output is a private, create-only JSON
requirements document containing exact native config digests, not admission or
measured calibration. No model, GPU, database, approval or sealed test media is
accessed.

```bash
python -B -m tools.ltx_calibration_plan \
  --request /absolute/private/request.json \
  --output /absolute/private/new-requirements.json
```

The request schema is `ltx-exact-calibration-plan-v1-request`, with exactly these
keys: `schema_version`, `training` (`root`, `import_id`, `manifest_digest`),
`training_validation_ids`, `execution_envelope` and `counts`. The envelope uses
`max_steps`, `max_wall_seconds`, `max_pipeline_wall_seconds`,
`max_storage_bytes`, `max_peak_vram_bytes` and one `physical_devices` value0/4.
Counts are `validation_groups`, `cameras`, `generation_seeds`, `final_groups`,
`reliability_pairs` and `safety_cases`. These counts do not certify independent
groups, statistical power or safety-case authority.

For 200 validation groups, one camera and one generation seed, the actual
30-comparison schedule contains 10,400 paired candidate/baseline requests plus
800 baseline-only T0 requests. Six thousand parents and the outer comparison
allowances produce a quoted credit ceiling of 3,609,600. A scenario with 200
final pairs, 368 separate operational pairs and 300 allowed safety cases adds
479,660 credits, before unspecified operational/safety coordinator, evaluator,
calibration, failure, storage and human overhead. Credits are quote ceilings,
not actual charges or USD operating cost. None is automatically funded.

Exact full-record calibration cannot be inferred from a four-record pilot,
shorter step budget, another device/runtime or smaller input snapshot. The
prospective engineering producer must remain separate from scientific admission
and preserve `qualification_only=True`. Qualified endpoints, measured scene
variance, independent reviews, operating costs, moderation and release rights
remain genuine gates. No 72-case batch is authorized by creating this document.

## One prospective full-input engineering action

The local operator entry point is
`services.model_lab.campaign_native.execute_prospective_calibration`. It requires
a profile path, a metadata plan path, independently pinned SHA256 values for both,
one exact `case_id` (for example `S02-seed42`) and a fresh `native_action_id`.
It recomputes all plan alternatives against the authenticated complete
train/validation records before making the original namespace. It records a
signed single-action preparation admission and exact retained plan before base
verification or full input copying, then uses the existing bounded snapshot,
controller mutex, physical UUID, native custody, cancellation, drain, restore
and signed telemetry path. Full snapshot bytes remain capped by the approved
profile. A measured peak above the plan's memory ceiling cannot obtain a
successful receipt.

```python
from services.model_lab.campaign_native import execute_prospective_calibration

result = execute_prospective_calibration(
    approved_profile_path, approved_plan_path,
    expected_profile_sha256=independently_approved_profile_sha256,
    expected_plan_sha256=independently_approved_plan_sha256,
    case_id=one_approved_case_id,
    native_action_id=one_fresh_action_id,
)
```

This executes exactly one fresh engineering action, never a batch or a resume.
Existing namespaces are status-only; an uncertain CUDA start retains its original
snapshot and fence. It sets `qualification_only=True` and leaves all scientific
campaign/run/workspace scope fields empty. The engineering registrar rechecks the
signed original admission, retained plan, full record/video scope, exact config,
peak envelope and all original custody/telemetry proofs. A scientific result
registrar rejects the engineering receipt.

The default `execute_engineering` retains its original four-record selection.
The exact older metered host at `de44e0b4…` is archived as
`campaign_native_v2.py` and selected for read-only verification only by that fixed
source hash. Its genuine telemetry stays measured; the earlier v1 host retains
unknown pipeline/GPU reservation fields. Unknown source hashes and arbitrary
module paths are refused. New execution requires a newly created source-pinned
profile; the existing portable creator binds the current host source and its
fixed prospective helper hashes without adding or widening any profile caps.

No new native run is established by CPU tests. Actual full-input calibration
must wait for an independently reviewed finite configuration, available owned
GPU, valid profile and budget. A four-record native telemetry check remains a
separate first verification step.
