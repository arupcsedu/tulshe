# Final held-out dispatch

`services.api.model_lab_campaign_final` implements the original `F01` final
stage. It creates no optimizer. A candidate is selected from the original
seed-42 `S00`–`S23` validation results by highest independent-scene primary
gain, with a lexicographic trial tie break. The complete thirty-comparison
T0–T9 record set is reverified first. R01 and R02 must retain that same selected
trial's seed-43/44 lineage; their scores cannot select a better seed.

The frozen matrix contains a separate `final_protocol`:

```text
schema_version = ltx-campaign-final-protocol-v1
inventory = {evidence_id, digest}  # official publisher test inventory
cohort_digest
schedule = [{sample_id, seed, settings_digest}, ...]
safety_inventory_sha256
safety_case_ids = [immutable case-inventory IDs, ...]
minimum_independent_reviewers
budget = {max_wall_seconds, max_native_operations,
          max_storage_bytes, max_credits}
selection_rule = highest-independent-scene-mean-primary-gain; lexicographic-trial-tie
```

The schedule has at least 200 matched pairs and crosses every frozen sample
with every registered generation seed. It covers the predeclared cohort,
uses at least 300 unique safety-inventory cases and requires at least three
independent humans. The safety inventory's exact protected SHA and case IDs
must match the preregistered power request. Those IDs describe test inputs;
they do not assert successful scans or human judgments.

Final credits/native work are reserved in the frozen campaign budget separately
from screening. The final run consumes the original cumulative reservation
ledger. Storage covers the complete bounded sealed import, paired outputs and
copies, a bounded approved adapter copy and reference assets. Failed or
uncertain reservations remain consumed. A server cap or credit balance too
small for the complete plan blocks admission.

The HTTP producer accepts only `request_id`, `matrix_digest`, a narrower
`budget` and the stable `Idempotency-Key`. Candidate hashes, training paths,
scores, completion flags and a replacement cohort are backend-derived. It
requires current staff/workspace authority and step-up authentication.

## Exposure and source integrity

The publisher importer opens the complete 200-group test archive. Its committed
exposure fence therefore spends **all 200 inventory groups**, including groups
outside a smaller selected analysis cohort. A database transaction commits
the original `heldout_read_admission`, every stage-wide exposure and the sealed
import storage reservation before any importer callback is invoked.

The callback authenticates an `ltx-canonical-heldout-read-admission-v1` against
the exact official inventory, cohort, current head and original selection.
The default implementation then calls `kubric_official.import_sealed_test`.
It has no browser-controlled paths or authorization flags. An incomplete
original admission remains status-only, even when a failure occurs before any
body is read. A completed authenticated import may be observed without invoking
the importer again. Neither case resets the spent cohort.

After opening, the source audit rehashes the actual metadata/video/pose/reference
files, checks retained-byte limits, maps the predeclared publisher groups to
actual metadata fingerprints and runs the existing exact/perceptual overlap
audit. This bounded hash audit does **not** approve object-asset independence,
near matches, timing conventions or rights. Those need genuinely independent
source/timing reviews and remain final/release gates. No group can be replaced
after its test content has been exposed.

## Integration

The module exports these concrete interfaces:

- `metadata_plan(conn, row)` derives canonical selection and the frozen protocol
  without test pixels.
- `create(conn, request, campaign_id, body)` creates the original queued final
  run and an `F01` attempt with `native_config=None`.
- `open_heldout(run, guard)` commits exposure, performs the authorized importer
  and records its actual source audit.
- `resolve_sample(conn, run, sample_id)` resolves only a scheduled post-admission
  test sample and its source-audit binding.
- `source_training(conn, run)` resolves the actual historical scientific training
  run/effective attempt under the active final run's authority.
- `resolve_final_evaluation(conn, row, run_id)` reopens canonical final evidence
  for the typed measurement registrar without requiring the old training lease.

The ordinary seven-role coordinator uses `open_heldout` after releasing its
planning lane, then the existing canonical paired-video schedule. The separate
`dispatch` helper exposes the same concrete import/pair ordering for a trusted
coordinator and never reports safety or human completion. Historical adapter
approval must use the active final run as authority while preserving the
original training proof.

The typed final evaluator resolves actual native pairs, qualified primary and
secondary measurements, current candidate/F01-bound critical-safety outcomes,
economics and independent human assessments. A model-agent verdict, the original
two-update engineering test, a successful import or source hashes cannot replace
those records. Full-state resume, model quality and release rights retain their
separate evidence requirements.

## Tests

```bash
.venv/bin/python -B -m pytest -q -p no:cacheprovider \
  services/api/test_model_lab_campaign_final.py
```

The focused tests use synthetic canonical metadata and bounded synthetic
filesystem bytes. They check all-thirty selection, deterministic repeats,
immutable budgets, committed-before-callback ordering, failure/exposure
retention, no optimizer, source hashes and no invented human/source approval.
The API owner also runs a disposable PostgreSQL check that a second connection
observes all exposure and storage rows before the injected importer callback.
Neither test opens the real sealed test archive or supplies quality evidence.
