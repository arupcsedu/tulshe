# Original pre-send rollover reconciliation

Docker may return the same `Mounts` entries in a different order. The rollover
snapshot comparison now sorts that list alone; it still compares every mount
property, all other inspection fields and exact applied bytes.

`infra.gpu.private_ltx_rollover_recovery` is an explicit operator tool for an
original GPU0 rollover which durably wrote only `intent.json` and
`original-applied.json`, then fenced before `rename-sent.json`. It cannot recover
a sent/uncertain rename, choose a new container or start/stop/delete anything.
It keeps the original journal and original container/profile files. It finishes
the original rename and removes only the optional `private-ltx-eval-gpu0` record.

The private owner-only plan has exactly these fields:

```json
{
  "schema_version": "tulshe-private-ltx-presend-recovery-v1-plan",
  "deployment_root": "/absolute/deployment",
  "expected_record_sha256": "<original-record-sha256>",
  "gpu_uuid": "<physical-GPU0-UUID>",
  "original_intent_sha256": "<original-intent-file-sha256>",
  "original_applied_sha256": "<original-applied-file-sha256>",
  "expected_fault_sha256": "<exact-original-controller-poison-file-sha256>",
  "expected_marker_sha256": "<exact-original-padded-maintenance-file-sha256>",
  "original_sources": {
    "infra/gpu/private_ltx_rollover.py": "<original-intent-helper-pin>",
    "infra/gpu/two_a100.py": "<original-intent-controller-pin>"
  },
  "recovery_sources": {
    "infra/gpu/private_ltx_rollover_recovery.py": "<frozen-recovery-helper-pin>",
    "infra/gpu/private_ltx_rollover.py": "<frozen-corrected-rollover-pin>",
    "infra/gpu/two_a100.py": "<frozen-controller-pin>"
  }
}
```

Compute `recovery_sources` with `sources()` from the frozen recovery checkout.
Supply the independently checked **whole plan file SHA256** externally; a digest
stored inside the plan would not establish that pin. Do not modify or delete
the original journal, fault or maintenance marker to make a retry possible.

Run from the frozen checkout with its imports first, using its normal trusted
Python environment. Validation reads private metadata and source bytes only:

```bash
python -m infra.gpu.private_ltx_rollover_recovery \
  --plan /private/recovery-plan.json \
  --expected-plan-sha256 CHECKED_FILE_SHA256 --validate-only
```

The same command without `--validate-only` performs the explicit reconciliation.
It requires the controller exclusive lock and GPU0 lock. It authenticates the
existing maintenance fence under the shared PostgreSQL admission lock, then
checks idle jobs, all owned GPU0 cells cold, physical UUID and actual CUDA drain.
The original fault and padded owner marker remain until the original rename,
applied publication and recovery receipt are committed and rechecked. Their
exact bytes and inode/size/mtime identities are rechecked before removal, under
the admission lock, with the marker removed last.

Any `presend-recovery-v1` directory, including an empty or partial one, is
status-only. No second rename is attempted. Any post-claim failure retains the
original fences where possible; changed owners/faults are never overwritten.
A committed receipt followed by uncertain release still requires status-only
inspection. No GPU4 state is changed and no model can be admitted by this tool.

CPU tests use only fake Docker and mocked DB/hardware boundaries. Actual live
reconciliation must have its own retained operator receipt; CPU controls do not
establish that a real rename or physical drain completed.
