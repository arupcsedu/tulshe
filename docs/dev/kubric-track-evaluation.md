# Cycle-checked temporal camera diagnostic

`ml.ltx_lab.kubric_track_evaluation` is an opt-in CPU development diagnostic.
It leaves the v1/v2/v3 methods, importer, previous reports and campaign
qualification gates unchanged.

The method preserves all balanced mutual SIFT correspondences from v3, then
adds tracks in the unused per-cell capacity. A track must survive every short
baseline with forward/backward checks and the complete reverse sequence with
subpixel cycle closure. The same full-frame/peripheral v3 geometry gates still
apply. No correspondence source is evidence of independently identified static
background. Full-sequence flow also detects an excursion which returns at both
the midpoint and endpoint; such a sequence abstains instead of becoming static.

The recovery API is `recover_sequence(frames, intrinsics,
intrinsics_known=True, seed=191219)`. Inputs are 17 or 49 grayscale uint8
frames and declared intrinsics. Ground-truth poses, scene labels, world axes,
subject locations and camera commands are excluded. The coordinate contract is
the initial optical frame: x right, y down, z forward. Rotation and an endpoint
unit displacement direction are conditional diagnostics; unit directions are
never summed into a metric path. Unknown intrinsics remain ambiguous.

The preregistered comparison uses all 240 previously exposed Tiny validation
records, both windows, known and assumed intrinsics, and both fixed source-axis
hypotheses separately. All 960 observations, including failures, remain in the
denominator. Fifteen scene groups, not windows or views, are the independent
clusters. The two deterministic scene folds are development and regression
checks within already exposed data, with no fresh holdout claim. The old v3
report supplies the fixed baseline; the new runner never selects the better
source-axis hypothesis after seeing results.

Synthetic controls cover both signs of rotations and translations, noncommuting
rotation, declared focal changes, translation plus focal change, unknown K,
low contrast, moving foreground, returning paths, injected cycle drift,
featureless and invalid inputs. They precede any new semantic benchmark reads.
The engineering goal is an absolute five percentage point improvement in
known-K all-window rotation success while maintaining at least 95% accepted
rotation precision, for both predefined folds and their union. It is separate
from the primary camera-command qualification.

Before reading validation assets, create a private source freeze through
`tools.ltx_camera_v4.freeze` using external SHA256 pins for the original
preregistration, control receipt and existing v3 report. `sources()` binds the
method, tests, runner and inherited source closure. The runner authenticates
the frozen source and manifest, snapshots only the selected validation videos
and poses through `kubric_validation_scope.prepare`, and cleans the private
snapshots before publishing its original report. Training records/media,
sealed-test records/media, references and the source archive are excluded.

```bash
OPENCV_FFMPEG_THREADS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
python -c 'import cv2; cv2.setNumThreads(1); from tools.ltx_camera_v4 import main; main()' \
  --freeze /private/source-freeze.json \
  --expected-freeze-sha256 EXTERNALLY_VERIFIED_SHA256 \
  --output /private/new-original-report.json
```

Execution uses two CPU workers and a 2400-second deadline checked between
bounded record computations. No GPU, model call, service change or database
write is performed. A failed original is retained, with no automatic replay.

`qualification_for_registration(report)` checks the method/source, complete
960-observation identity set and scene scope, then returns an explicit negative
primary qualification. Positive caller flags cannot override it. Independently
established background, archive optical-axis conversion, world/subject-anchor
coverage and fresh generated unknown-intrinsics assessment remain missing.
Conditional rotation gains cannot qualify camera-command quality or a release.

## Frozen development result, December 20, 2026

Source commit `789afa511d95575ee4f2901f8bef42097dd80626` passed 155 CPU
controls: 43 new controls and 112 inherited controls. An independent agent
repeated all 155 with zero failures or skips. The independent source review
found no material threshold, leakage or qualification issue. These are software
controls, with no substitution for human or scientific qualification.

The designated resource-corrected run completed all 960 observations in
507.08 wall seconds. All 240 captures reported one FFmpeg decoder thread and
CPU decoding, with no mismatches or decode failures. Verified snapshots were
cleaned up. The original 499.67-second run and its four decode-failure
observations remain retained. The source, 240-record cohort, folds, seeds,
geometry gates, thresholds and both axis hypotheses stayed fixed.

| Known-K result, 480 observations | v3 baseline | v4 designated result |
| --- | ---: | ---: |
| Accepted conditional geometry | 55 | 116 |
| Rotation within 5°, published-c2w hypothesis | 55 | 116 |
| Accepted rotation precision, published-c2w | 100% | 100% |
| Rotation within 5°, Blender-to-optical hypothesis | 48 | 78 |
| Accepted rotation precision, Blender-to-optical | 87.27% | 67.24% |

Under the preregistered published-axis engineering criterion, all-window
rotation success increased from 11.46% to 24.17%, a 12.71 percentage point
gain. Both previously exposed scene folds passed the fixed five-point gain and
95% accepted-precision engineering goal. The alternate axis results are
retained separately; no convention is selected from the better score.
Assumed-intrinsics inputs still produce zero accepted camera estimates out of
480. Primary camera-command qualification remains false, with zero primary
coverage. These results do not establish an improvement in generated videos.

The resource correction was preregistered before the corrected reads. The
initial launch added a four GiB virtual-address-space limit beyond the original
snapshot cap; initial worker-allocation and H264 decoder errors affected one
clip. The corrected launch kept that limit and explicitly set both OpenCV
workers and `OPENCV_FFMPEG_THREADS` to one before decoding. A synthetic-only
probe verified the installed decoder's reported thread settings. A runtime
guard checked `CAP_PROP_N_THREADS == 1` and CPU acceleration before each actual
capture read, returning the unchanged capture to the frozen decoder. The
corrected report was designated before its results; the unused intermediate
resource plan and original output remain preserved.

The sanitized result and immutable report/control/resource pins are in
[`artifacts/verification/ltx-camera-v4-20261220.json`](../../artifacts/verification/ltx-camera-v4-20261220.json).
Full per-record reports, private paths and video/pose snapshots are excluded
from Git. The old v1/v2/v3 sources and reports remain unchanged.
