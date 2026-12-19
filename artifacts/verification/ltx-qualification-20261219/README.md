# Kubric qualification evidence, 2026-12-19

Four additional native resource cases completed eight optimizer updates on
physical A100 4. The camera diagnostic did not establish improvement. There are
zero completed T0–T9 techniques, source-human reviews, dataset closures or releases.

The original batch stopped during S07 preparation, before creating its native
container. Three foreign CUDA contexts outside Docker prevented GPU4 drain after
Story stopped. Story restoration remains pending under the original controller
fence. The new physical ownership precheck rejects those contexts before peer
eviction. No foreign worker was signalled or GPU reset.

| Record | Scope |
| --- | --- |
| [Source review](source-review-status.json) | Historical initial readiness; zero reviews, unchanged packet identity. Its nine-receipt count predates four new registrations. |
| [Camera development](camera-development.json) | Actual 240-video CPU comparison, conditional axes and negative qualification outcome. |
| [Cohort draft](cohort-draft.json) | Conditional power and workload planning; no admission or cohort freeze. |
| [CPU controls](cpu-controls.json) | Latest 260-pass host suite with seven skips; separate 18-pass CPU-image suite executes all seven tensor cases. |
| [Official inventory](official-evaluation-inventory.json) | Bounded current-dataset publisher metadata, not archive verification or new ingestion. |
| [Input isolation](probe-input-isolation.json) | Only four selected MP4 snapshots; no corpus-wide verification or sealed-test access. |
| [Resource plan](resource-screen-plan.json) | Original immutable 17-case engineering screen; no full-technique approval. |
| [Historical preflight](resource-screen-preflight-v2.json) | Failed early snapshot, superseded by later admission and partial results. |
| [Resource results](resource-screen-status.json) | Four successful cases, eight updates, S07 pre-admission failure and thirteen unexecuted cases. |
| [Dashboard registration](canonical-resource-registration.json) | Four new resource receipts; thirteen receipts and eleven resource profiles total. |
| [CPU runtime refresh](runtime-refresh.json) | Historical CPU-only stopped-cell replacement, before the subsequent resource batch. |
| [Checkpoint protocol](checkpoint-protocol.json) | Tested source, CPU tensors and frozen five-profile protocol; zero broader native resume operations. |
| [Web retention](web-retention.json) | Live expiry behavior and corrected measurement message; no new generation or expired-content bypass. |
| [Recovery state](recovery-state.json) | Original Story restoration and foreign GPU4 dependency at the stated observation time. |
| [Independent preservation audit](final-preservation-audit.json) | Eighteen preservation assertions pass; GPU4 native readiness remains false. |
| [Historical inventory disclosure](historical-host-disclosure.json) | Foreign container absent before this task's mutations; cause unknown and separate from later preflight changes. |
| [Release readiness](release-evaluation-readiness.json) | Explicit incomplete gates; neither a release nor a completed no-release stage closure. |

These are sanitized summaries. Hashes identify private operator-retained evidence;
the summaries alone cannot reverify unpublished raw data, operator receipts or
checkpoint state. They contain no raw clips, weights, optimizer checkpoints,
database, secrets or credential profiles. Host snapshots describe their recorded
times; an earlier healthy/preflight snapshot does not establish current GPU health.

See the [full report](../../../docs/verification/ltx-qualification-20261219.md)
and [next-stage plan](../../../docs/dev/ltx25-dataset-curriculum-plan.md).

## Rebuilding the exact source

The four successful native cases used source commit
`9fdbfe836dfbb9566d6f863870507ac427de22c8`, preserved on
`verification/ltx-probe-inputs-20261219`. The new ownership/interruption/comparator
protocol uses `17b7ebf7d6301e409da9cea77b29c59bf5014610`, preserved on
`verification/ltx-resume-qualification-20261219`. Main contains the merged changes
and additional evaluator files; use the recorded commit to reproduce each image's
exact source closure. Both image records are in [probe image sources](probe-image-sources.json).
Future native admissions use the newer physical-ownership guard and a separately
verified plan. The older source is retained to reproduce the original evidence,
including its documented pre-eviction ownership gap.

```bash
git fetch origin main verification/ltx-probe-inputs-20261219 verification/ltx-resume-qualification-20261219
git worktree add --detach /tmp/tulshe-resource-source 9fdbfe836dfbb9566d6f863870507ac427de22c8
git worktree add --detach /tmp/tulshe-resume-source 17b7ebf7d6301e409da9cea77b29c59bf5014610
```

Use the [resource-input runbook](../../../docs/dev/ltx-resource-probe-inputs.md)
and [interruption runbook](../../../docs/dev/ltx-interrupted-resume-qualification.md)
to prepare a fresh machine. Licensed base components, a verified dataset import,
owner-private configuration and actual GPU ownership are still required. Docker
builds can produce different image IDs; bind any new qualification to its actual
new image and source record. Do not copy this machine's private operator receipts
to claim a different machine is qualified, or repeat an uncertain original action.

`SHA256SUMS` covers every public file in this evidence directory except itself.
