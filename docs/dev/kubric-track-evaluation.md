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
python -m tools.ltx_camera_v4 \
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
