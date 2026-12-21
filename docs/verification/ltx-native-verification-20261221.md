# LTX native web verification — December 21, 2026 UTC

The current application completed a fresh native base/adapter comparison on
**physical A100 0**. Both videos passed full audio/video decoding, browser
playback to the end and authenticated download checksum checks. This is a
private serving diagnostic, not evaluator qualification or evidence of model
quality improvement.

[Machine-readable evidence](../../artifacts/verification/ltx-native-verification-20261221.json).
Executed source: `c0a6ce164ec1976d9f1f8108e3ab8642eb38e11f`.
Parent: `lab_abe472a7621b478da4f20b9289706158`.

## Actual execution

The real Model Lab **Private video comparison** panel admitted exactly one
request using the existing approved `private_gpu0_rank8_20261220_v7` pair.
Authentication used the application's configured local development login and
step-up endpoints. This does not qualify authentic external identity.

All seven application roles completed through nine actual Qwen3.5-9B calls.
The existing rank-8 adapter was served against LTX-2.5; no optimizer or new
training ran. Both variants used the same approved scene, seed 42, 30 first-stage
steps, five-second duration, 480p and 16:9 settings. Baseline completion, decode,
publication, native drain and restoration preceded candidate admission.

| Observed result | Baseline | Adapter candidate |
| --- | --- | --- |
| Native pipeline wall time | 433.82 seconds | 439.08 seconds |
| Delivered video | 854 × 480, 120 frames, 24 fps | 854 × 480, 120 frames, 24 fps |
| Duration and codec | 5 seconds, H.264 + AAC | 5 seconds, H.264 + AAC |
| Physical device | A100 0 | A100 0 |
| Full decode and browser playback | Passed | Passed |
| Download size and checksum | Passed | Passed |

Admission to parent completion took **1,178.31 seconds** (19 minutes 38 seconds),
04:04:30–04:24:08 UTC. This interval includes planning and native work; final
planner cleanup was checked separately. Pipeline wall time includes CPU work
and model loading. Neither number measures GPU kernel time or actual USD cost.

The repository's canonical-artifact CPU runner decoded both original retained MP4s,
verified all frames and presentation timestamps, and removed its snapshots.
Its receipt SHA-256 is
`703884379b9b2d008be483940ef59c0f614f5d6e1de0ff194cd4b81fa61c8ab8`.
A separate receipt check authenticated current authority and retained encoded
bytes; it did not recompute decoding. Decoder crop, scale and resampling were
disabled. The browser verification issued no mutation requests.

## Settlement, cleanup and preservation

The complete run settled **630 credits**: 450 for the two videos and 180 for
nine agent calls. No credits were released and no holds remain. The eligible
test balance changed from 47,755 to **47,125**. Credits are application accounting
units, not an operating-cost invoice.

All eleven original execution leases closed, all eleven outboxes completed,
both video payload purges were acknowledged, and both prepare/verify planning
cycles stopped and drained. Text jobs do not use the video purge queue. GPU 0
has no remaining compute context, running owned cell or new fault fence.

The original 37 scientific metadata rows, 38 curriculum receipts and 13 older
experiments retain their preflight hashes. The first private audit compared a
different Python serialization and stopped; a separate read-only audit using
the original PostgreSQL JSON representation matched all 88 rows. The failed
audit and diagnostic records remain private. No database row was rewritten to
resolve that mismatch, and no generation was retried.

There are now 14 experiments, 98 tasks, 89 agent calls and 1,147 jobs. Source
review submissions, campaign assessments, scientific campaign runs, final
cohorts and heldout exposures remain zero. Source, runtime, adapter and approval
pins were preserved. GPU 4 activity was observed but was not attributed to this
run or modified. Its original fault marker is unchanged. Research64k remains
stopped and indefinitely route-paused.

## Remaining qualification work

This ordinary private comparison is not a prospectively enrolled qualification
control or cohort. It cannot be relabeled afterward or supply a borrowed
baseline-only leg. Camera/prompt/temporal qualification, independent reviews,
genuine moderation and finance inputs, approved cohort and compute budget,
all T0–T9 experiments and release evaluation remain pending. No technique family
or release is newly qualified. Multiface, DL3DV and FineVideo remain locked
until Kubric closes.

The existing [dependency input guide](../dev/ltx-qualification-inputs.md) and
[perceived qualification workflow](../runbooks/ltx-perceived-qualification.md)
describe those separate requirements. Private sessions, keys, raw receipts,
operational profiles and retained media are excluded from Git. The sanitized
evidence is published with source and documentation; hosted CI repair remains
skipped as instructed.
