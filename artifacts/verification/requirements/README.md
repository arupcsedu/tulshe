# Requirement audit index

[Current reconciliation](current-requirements.md) and its
[machine-readable matrix](current-requirements.json) review every original
requirement against the later accepted evidence as of November 20, 2026. The
product-source baseline is `0567c67`. The report is an offline evidence review;
it does not rerun application tests, start containers or qualify a release.

The November 20 classification is **145 implemented, 47 partial and one
superseded**. The partial rows contain **32 base requirements and 15 dependent
scenario rollups**, including excluded native and release qualification work.
Six earlier gaps are closed and eight overstated classifications corrected.
The audit tool passes **51 focused checks**; see the
[check record](current-audit-check.json). These passes are separate from the
preserved application acceptance results.

The original [193-row JSON](remaining-requirements.json),
[Markdown](remaining-requirements.md), [checkpoint risks](checkpoint-risks.md)
and accepted-update input remain byte for byte unchanged. Their 147 implemented,
45 partial and one superseded classifications describe an earlier whole-product
checkpoint. Two references to the nonexistent `q11/run.json` remain in that
historical record; the current matrix uses existing evidence instead.

Read each current row along separate dimensions:

- `implementation_state`: source/local behavior, incomplete stated requirement,
  or the superseded separate Review step.
- `verification_state`: the scope of referenced historical execution. A bounded
  pass can leave substantial qualification work outstanding.
- `remaining_kinds` and `remaining_detail`: overlapping engineering, human,
  vendor, policy, platform, capacity and other prerequisites. An implemented row
  can still have remaining acceptance work.
- `scope`: backend/web or shared, mixed-platform, or excluded native-client
  acceptance. Excluded iOS/Android requirements stay visible.
- `launch_qualified`: false for every row. No production qualification is granted
  by this reconciliation.

The dated runtime observation is independent of those test outcomes: the web,
APIs and core services remained running while the ten GPU model containers were
stopped. A restored container needs authenticated readiness and bounded smoke
checks before its route is available again.

The current JSON contains reviewed rationales, concrete file references and their
SHA256 inventory, derived counters, classification changes, repaired references
and a prioritized dependency queue. Category counts overlap; they cannot be
added together to produce a remaining-feature count. The [execution queue](../../../docs/dev/execution-queue.md)
also states the next actions.

To regenerate after reviewing the two explicit reconciliation inputs:

```sh
.venv/bin/python tests/verification/requirements/current_matrix.py
make requirements-check
```

`--check` validates input/evidence hashes and reproducibility without writing.
The tests exercise incomplete/invalid reviews, misleading state transitions and
evidence-integrity failures using synthetic files; their passes are tool checks,
not new application acceptance results.

`tests/verification/requirements/build_matrix.py` is the historical builder.
It now requires a separate `--output-dir` and refuses the preserved artifact
directory. Its output reconstructs an old classification; it is not the current
audit. Use `current_matrix.py` for current status.
