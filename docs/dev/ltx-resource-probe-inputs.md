# Selected-video inputs for Kubric resource probes

`infra.gpu.ltx_campaign_probe` is an operator-only resource prerequisite runner.
It does not admit a curriculum trial, complete a T0–T9 technique, qualify model
quality, supply human review or release an adapter.

Runs now require `--expected-manifest-digest` from the trusted registered import
receipt or an independently pinned operator record. Do not copy a self-declared
digest from a mutable manifest and treat it as authentication. Build a new probe
image after this source change; old image records fail the exact source check.

The new input helper reuses the evaluator's root-anchored, no-follow manifest
checks. It authenticates source documents and validation JSONL metadata, then
authenticates train JSONL against the same immutable manifest. It validates
group separation and selects exactly one sorted view from each of the first
two train and two validation groups, matching the previous resource selection.
All original record bytes, relative paths, captions, provenance and run config
digests are preserved.

Only those four selected videos are opened and copied into a fresh owner-private
snapshot below the run's private output directory. Directories are 0700 and
video files 0600. Copying is bounded to 1 GiB, uses root-anchored no-follow
descriptors and checks pinned video hashes. The child receives this snapshot
read-only at `/dataset`; the complete original corpus is never mounted.
No test JSONL, sealed media, archive, pose arrays, reference images or source
scene metadata files are opened by this helper. Source documents and the two
train/validation JSONL files are metadata inputs, not training video selection.

The frozen input-scope receipt is hashed into the original native intent. The
child rehashes all four selected video files before CUDA namespace checks or
model work. The existing `campaign_engine.source_video` also rehashes each needed
video before decode. First-frame conditioning comes from the selected video's
latents and does not require opening the importer's reference PNG files.

An existing nonempty run namespace is always status-only. It cannot be reused
for another attempt, even if its original intent is incomplete. The snapshot
context spans the original native operation, including CUDA drain and prior
profile restoration. Cleanup writes a separate immutable
`dataset-input-cleanup.json`; it never edits the native result or receipt.
Snapshots are removed before native admission or after confirmed original CUDA
drain. If a start may have occurred and drain is uncertain, snapshots are
retained with a status-only receipt for that same original operation. No
replacement GPU operation is admitted. Resolve the original controller custody
and drain before manually cleaning those retained inputs.

Synthetic checks cover selection-before-media access, missing/untrusted pins,
tampered/cross-split metadata, changed hashes and symlinks/hardlinks, source-path
swaps after copying, immutable configuration identity, copy budget and cleanup
on pre-admission/drained/uncertain outcomes. A fake native-container boundary
checks the actual generated read-only mount without creating a container.
Mutated snapshot bytes fail both the actual engine source-video helper and the
child before any CUDA identity or model invocation. The existing ownership,
resume, stop/drain, fault-fencing and restoration tests remain required.

```bash
.venv/bin/python -m pytest -q \
  infra/gpu/test_ltx_probe_inputs.py \
  infra/gpu/test_ltx_campaign_probe.py
```

These are CPU engineering controls. Native resource qualification still requires
actual completed updates and verified drain/restoration under the exact rebuilt
image, using physical A100 4 and preserving GPU 0's resident service. This guard
does not erase historical corpus-wide import reads or qualify a scientific
training/evaluation split.
