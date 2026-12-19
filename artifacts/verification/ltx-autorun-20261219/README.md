# Bounded automatic prerequisite queue

The worker was observed running and waiting for original Story restoration.
GPU4 has three foreign contexts, Story remains fenced and zero new native
operations have run at this snapshot. The queue is bounded to eight hours and
28 planned engineering operations/66 updates after its prerequisites pass.

[Verification](verification.json) records the source, CPU controls, private-plan
hashes, actual waiting observation and unfinished scientific/application gates.
[Full report](../../../docs/verification/ltx-autorun-20261219.md) and
[operator runbook](../../../docs/dev/ltx-qualification-automation.md) describe limits,
status and stopping future admissions. It does not implement the entire T0–T9
campaign or replace human review.

These are sanitized snapshots. Raw datasets, weights, checkpoints, credentials,
runtime configuration and private operator evidence are excluded. Hash references
alone do not reverify unpublished evidence or establish model quality. Check
current private status rather than treating this timestamped waiting record as
a later completion report. `SHA256SUMS` covers both public files except itself.
