# Once-only recovery of the original S07 Story profile

`infra/gpu/ltx_probe_recovery.py` restores the exact original Story LTX container
after S07 failed during preparation, before any native container start. It is an
operator tool. It has no HTTP endpoint, training command, device override, model
selection, polling loop or arbitrary shell command. Importing it performs no
deployment calls.

The approved case is fixed to action
`kprobe_15c19383ccfc01d91f3d308d8a744524`, physical GPU 4 UUID
`GPU-65be4c86-ba09-d1e9-808c-982249492645`, and prior profile `story-ltx`.
GPU 0 is not changed. This tool does not qualify training, start generation,
retry S07, complete T0–T9, approve release or supply human review.

## Integration API

```python
from infra.gpu import ltx_probe_recovery as recovery

plan = recovery.validate_plan(private_plan_path, independently_approved_sha256)
status = recovery.check(plan)
# Only an operator scheduler decides when to call the one-shot restoration.
result = recovery.reconcile(plan, fresh_attempt_path)
```

`validate_plan` only reads private metadata and source bytes. Its returned mapping
contains `_plan_path` and `_plan_sha256`; callers must preserve the mapping.
Every later call revalidates the external plan hash, original evidence hashes
and source hashes. Changing the returned mapping is rejected.

`check` makes read-only Docker inspections and actual physical GPU queries. It
does not acquire the admission maintenance marker, clear a fault, create an
attempt or start a container. A `ready` observation is advisory and cannot reserve
the device. Runtime configuration is loaded privately from the approved
deployment root; it is never printed.

| Status | Meaning |
| --- | --- |
| `blocked_foreign` | A foreign Docker allocation or actual compute contexts remain. |
| `blocked` | Identity, physical readiness or a runtime query failed. |
| `ready` | The read-only checks passed at the observation time. |
| `status_only` | Existing restoration or partial-attempt evidence forbids another start. |
| `already_restored` | The committed receipt and current original running container agree. |
| `restored` | The one-shot restoration completed and its receipt was durably written. |

Malformed plans or changed pinned inputs raise a validation error. A scheduler
must fail closed on exceptions, unknown status values and missing fields.
`new_training_requests` is always zero.

The CLI exposes the same operations:

```sh
python -m infra.gpu.ltx_probe_recovery check \
  --plan /private/recovery-plan.json --expected-plan-sha256 APPROVED_SHA256

python -m infra.gpu.ltx_probe_recovery restore-once \
  --plan /private/recovery-plan.json --expected-plan-sha256 APPROVED_SHA256 \
  --attempt-dir /private/qualification/original-profile-recovery-1f3d308d8a744524/attempts/window-2
```

The plan and directories in these examples are placeholders. No command obtains
approval by calculating a hash from an unapproved local file. The external hash
and exact source closure must come from the operator's reviewed authority.

## Private plan schema

The JSON object has exactly these keys:

```json
{
  "schema_version": "tulshe-ltx-probe-recovery-plan-v1",
  "deployment_root": "/approved/deployment",
  "original_operation_dir": "/private/qualification/resource-probes-v1/s07-2updates",
  "legacy_reconciliation_root": "/private/qualification",
  "recovery_root": "/private/qualification/original-profile-recovery-1f3d308d8a744524",
  "native_action_id": "kprobe_15c19383ccfc01d91f3d308d8a744524",
  "device": 4,
  "gpu_uuid": "GPU-65be4c86-ba09-d1e9-808c-982249492645",
  "prior_profile": "story-ltx",
  "prior_record": {},
  "original_files": {
    "inputs/intent.json": "APPROVED_SHA256",
    "host-failure.json": "APPROVED_SHA256",
    "custody-intent.json": "APPROVED_SHA256",
    "dataset-input-cleanup.json": "APPROVED_SHA256"
  },
  "fault_bytes_hex": "APPROVED_EXACT_CANONICAL_BYTES_IN_HEX",
  "fault_sha256": "APPROVED_SHA256",
  "sources": {
    "infra/gpu/ltx_probe_recovery.py": "APPROVED_SHA256",
    "infra/gpu/two_a100.py": "APPROVED_SHA256"
  }
}
```

`prior_record` must be the complete original custody record, including its exact
container ID, immutable image, fingerprint, original identity and assigned device.
The actual original files must agree with the plan and each other: failed
preparation, peer eviction sent, no native start or container, prior drain and
restoration unconfirmed, and selected input snapshots removed. The original
output directory must remain empty and no `container.json` may exist.

The canonical fault bytes are the sorted compact JSON of
`{"reason":"kubric_probe_cuda_or_restore_unconfirmed","native_action_id":"kprobe_15c19383ccfc01d91f3d308d8a744524","container_id":null}`
followed by a newline. Their SHA and bytes are both checked.

All metadata files are bounded, owner private, regular, single-link files.
Directories are owner private; symlink paths and ambiguous paths are rejected.
Source files may use normal repository permissions and must match the approved
hashes. The required helper and controller source paths cannot be omitted.
Additional source closure entries can be supplied. The scheduler must pin its
own sources and dependencies in its outer authority as well.

## Stable custody and separate watch windows

`legacy_reconciliation_root` must be the original operation's grandparent.
`recovery_root` is fixed beneath that root using the action's suffix. A later
plan cannot relocate custody into a new restoration namespace.

The stable root holds `restore-intent.json`, `restore-receipt.json` and, on
failure, `restore-failure-intent.json` and `restore-failure.json`. The failure
intent records post-intent uncertainty before fault handling, even if fault
creation later fails. Every file is exclusive-create and fsynced,
including its containing directory. New attempt names are children of
`recovery_root/attempts/`, with their own intent, receipt or failure. The attempt
directory must not already exist. It is created only after readiness passes
under the controller lock and admission maintenance.

An existing unresolved stable intent, any failure record, a partial attempt
directory or incomplete attempt intent is **status-only**. A new attempt name or
new scheduler window cannot bypass it. An authenticated completed global receipt
must agree with the attempt's evidence and current physical UUID, exact original
running container and absent fault before `already_restored` is returned. That
status never starts the container again. If the original stops later, the receipt
alone does not authorize a new start.

The previous one-hour watcher's `s07-reconciliation-blocked.json` is retained
unchanged. It does not imply a restoration intent and does not consume a later
restoration opportunity. An existing legacy `s07-reconciliation-intent.json`,
`s07-reconciliation-receipt.json` or `s07-reconciliation-failed.json` makes this
helper status-only, because that older operation must first be reconciled.
The scheduler must independently prove that the earlier watcher has exited,
using process identity rather than a PID alone. The helper does not terminate or
manage watcher processes.

An outer scheduler may poll `check` on a bounded schedule, outside controller and
admission locks. Each watch window needs its own private timeout/exit evidence.
It must preserve prior timeout records and use an exclusive supervisor lease to
avoid duplicate polling processes. Waiting and later native-work budgets are
separate. A timeout never authorizes fault clearance or native admission.

## Mutation boundary and failure behavior

Restoration acquires the existing controller exclusive lock and GPU 4 admission
maintenance. It repeats source, original proof, exact fault, original action
label/name absence, own-namespace original-driver absence, applied prior record,
container attestation, all-owned-GPU4-stopped, foreign Docker allocation, actual
GPU UUID, actual compute-context emptiness, strict drain and free-memory checks.
The `/proc` check is only an additional own-namespace observation; physical
clearance always comes from the actual device query and drain check.

Only then are the per-attempt and stable once-only intents written. All checks
are repeated after the stable intent and before removing only the exact pinned
fault. The fault's directory is fsynced. The existing controller activates only
the original `story-ltx` record and performs its own strict drain and readiness
checks. A final exact running-container attestation precedes both receipts.

Every post-intent body failure, including cancellation, write failure, loss of
activation acknowledgement or fault-directory fsync failure, attempts durable
re-fencing before admission maintenance exits. The durable padded admission
marker remains on all body failures, including failed re-fencing. A later
maintenance-exit failure also attempts re-fencing while the controller lock
remains held. Another existing fault is never overwritten.
The current fault's exact SHA is recorded in the failure receipt, including a
different fault created by the activation controller.

Before removing the fault, the helper durably appends whitespace to its own
captured maintenance marker, retaining the same owner and inode. It never
truncates the marker back to its old bytes. The existing controller's exact-byte
cleanup check prevents marker removal after a crash or failed re-fencing. The
helper recognizes only that exact expected cleanup error, together with the
same inode, owner and padded bytes. Unexpected cleanup failures are errors.

Only after a fully committed successful restoration, outside that context but
still under the controller lock, does the helper repeat plan, receipt and current
prior-container validation and explicitly unlink the exact owned padded marker.
An unlink-acknowledgement failure records status-only uncertainty, attempts
re-fencing and recreates its own retention marker only if no marker exists.
Another owner's marker is never changed or replaced. A committed receipt with a
retained maintenance marker, later failure record or partial extra attempt is not
accepted as current success. Such evidence requires status reconciliation.

Failure evidence makes the operation status-only. A failure after an original
container start can leave that original running behind a fault: this is an
uncertain result requiring observation, never permission to retry.

Foreign processes are never signalled, stopped or reset. Read and parse failures
never count as an empty device. No training retry or native admission occurs.

## CPU verification

```sh
python -B -m pytest -q -p no:cacheprovider infra/gpu/test_ltx_probe_recovery.py
```

The tests use synthetic private metadata and mocked runtime boundaries. They
exercise exact identity and source changes, strict parsing, foreign-context
races, duplicate and partial namespaces, once-only restoration, actual-state
success checks, symlinks, FIFO rejection, receipt and fsync failure, and
re-fencing before maintenance exit, retained admission on failed re-fencing and
final cleanup acknowledgement failures. They are not a live restoration claim.
