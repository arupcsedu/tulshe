# Camera diagnostic v3: scope and reproducible evaluation

This opt-in CPU diagnostic adds mutual SIFT matching, balanced spatial support,
separate full-frame/peripheral estimates and gated eight-point refinement of
accepted essential geometry. It does not change the importer, original camera
labels, v1/v2 source or historical reports. A recovered optical endpoint is not
a verified world-camera command or a qualified release metric.

```python
from ml.ltx_lab.kubric_command_evaluation import recover_sequence

result = recover_sequence(
    grayscale_frames,        # 17 or 49 uint8 frames
    per_frame_intrinsics,    # (N,3,3), or one constant (3,3) matrix
    intrinsics_known=True,
    seed=191219,
)
```

The recovery API accepts no truth poses, initial world alignment, source motion
labels or subject anchors. It declares initial optical coordinates: x right,
y down, z forward. Camera displacement remains an endpoint unit direction; no
unit translations are added into a metric trajectory. Conditional yaw, pitch,
roll, truck, elevation and dolly labels use this frame. Known focal changes
remain separate; simultaneous camera movement is marked as compound. World
orbit is not inferred without a subject/world anchor.

Matches must be mutual under a fixed descriptor-ratio test and unique in both
images. Per-cell caps prevent one textured region from consuming the budget.
The same existing conservative geometry gates run on all balanced matches and
on matches in the peripheral region in both frames. Conflicting motion or
rotation/direction estimates cause abstention. Agreement is not proof that the
rigid support is background: an independently moving object can occupy the
whole image. `background_assignment_verified` and `camera_command_qualified`
therefore remain false.

For an already accepted nonplanar essential fit, refinement uses its robust
inliers in calibrated coordinates, projects the fitted matrix onto equal
nonzero singular values, and repeats positive-depth, both-frame support and
parallax checks. It is accepted only when the median epipolar residual does not
increase beyond the frozen tolerance. The OpenCV API's eight-point and
calibrated-coordinate contracts are documented in its
[calibration reference](https://docs.opencv.org/4.9.0/javadoc/org/opencv/calib3d/Calib3d.html).
The experiment pins the actual installed OpenCV 4.12.0 and NumPy 2.2.6 versions.

The first prefreeze analytic backward-translation control exposed a 9.8302°
direction error. Refinement reduced it below the independently specified 0.1°
noiseless-control tolerance. The failed prefreeze test and subsequent controls
are retained in the private development history. This is not a benchmark or
model-quality improvement claim. Thirty-five new cases and seventy-seven
existing camera/input regressions passed before the corpus experiment.

Initial-to-midpoint and initial-to-endpoint comparisons detect an observed
return to the initial view. They do not observe every possible path between
anchors. `temporal_aliasing_unresolved` remains true and no full trajectory or
coherence claim is made. Unknown intrinsics always abstain from camera-command
output, even when a conditional numerical fit exists.

## Frozen validation experiment

`tools/ltx_camera_v3.py` freezes source hashes, method policy, benchmark policy,
control receipt, package versions and an externally supplied manifest SHA256
before opening media. It reuses the root-anchored validation-only snapshot
guard. The cohort is all 240 already-exposed Tiny validation videos: fifteen
scene groups, sixteen views per group, 17/49-frame windows and known/assumed-K
conditions, giving 960 retained observations. It opens no training or sealed
test media, reference image or archive. Snapshot cleanup is recorded.

This experiment preserves the historical Tiny raw-frame-index contract and
its metadata-24Hz/container-10Hz distinction. It makes no elapsed-time or speed
claim and does not mix newly imported official evaluation scenes into the
cohort. Its two-worker CPU deadline is 2,400 seconds. No model or GPU is used.

The frozen private plan SHA256 is
`313a4ee71484a7b84e29ac7987b91b9962ce5cd228eb68b07c1b820d7a9ec207`.
The method policy digest is
`5c46158a1602bc1644ce9c1412eb6ac12963f2622e85b198dba57c362b8590a2`.
These identify this particular development experiment, not a transferable
qualification or authorization to repeat it.

Assessment reports v1, v2 and v3 endpoint coverage and rotation results with
all failures in the denominator. V2 requires every short segment; v3 checks
direct endpoint geometry with a midpoint diagnostic. These are explicitly
different coverage contracts. Scene groups remain the clustering unit.
Conjugation-invariant rotation-angle error is separate from full rotation
error under both fixed archive-axis hypotheses. Neither convention is selected
for scoring advantage.

The independent source-axis audit evaluates published poses and intrinsics
against peripheral image correspondences using epipolar or rotation-transfer
residuals. Poses enter assessment only, never recovery. Image compatibility
does not establish the publisher's missing archive-axis conversion, so the
audit never marks the source contract verified.

### Measured result: candidate remains unqualified

The frozen run completed all 960 observations in 617.91 CPU seconds and removed
the private snapshots. The full private report SHA256 is
`68355d6bf65e9c0ddc0d29d155b742c60259817c8b2f1138e6f3284639150420`.
Its source commit is `4a186b97fb7f3b067cce58bce85ec0b90dc02679`.
The committed aggregate receipt is
[`artifacts/verification/ltx-camera-v3-20261219.json`](../../artifacts/verification/ltx-camera-v3-20261219.json).
It contains no video, pose arrays, private paths or credentials.

For the 480 known-intrinsics windows, all failures remain in the denominator:

| Diagnostic | Recovered rotation | Within 5°, published-c2w hypothesis | Within 5°, Blender-to-optical hypothesis |
| --- | ---: | ---: | ---: |
| v1 ORB endpoint | 273/480 | 217/480 | 165/480 |
| v2 complete short-segment sequence | 234/480 | 207/480 | 94/480 |
| v3 mutual-SIFT two-region endpoint | 55/480 | 55/480 | 48/480 |

The stricter candidate **reduces coverage**. Its 55 accepted windows span all
fifteen exposed scene groups, but their high conditional rotation precision
does not compensate for the omitted windows. Median accepted rotation error is
0.059°/0.063° under the two fixed hypotheses; the accepted subset was selected
by different geometry gates from v1/v2. Of 430 windows with material translation,
v3 emits 34 directions; 34/430 and 1/430 respectively meet the 30° tolerance.
This is conditional optical geometry, not a verified world-camera command.

Known-K outcomes include 162 insufficient-match abstentions, 258 insufficient
two-region geometry abstentions and five foreground/multibody conflicts.
Unknown-K runs always abstain from camera-command output. Under both fixed
axis hypotheses many source/image epipolar checks fit: the median audit
residual is 0.111/0.165 pixels over 237 available known-K observations. This does
not independently identify the archive conversion or background support.

The primary qualifier fails coverage and command accuracy, independently
identified background, verified archive axes, world-orbit/subject anchors and
fresh generated unknown-K assessment. No thresholds were changed after this
run, and no successful camera qualification, model improvement or release
approval is claimed. The tested backward-direction refinement remains an
engineering improvement; this broader candidate is retained as a failed
qualification attempt rather than replacing the existing metric.
The registration adapter reports zero primary coverage because these outputs
are explicitly conditional diagnostics; verified primary command truth is
unavailable. Its zero primary accuracy is an admission-gate value, not an
estimate that every model-generated camera movement is incorrect.

## Typed registration

`qualification_for_registration(report)` requires the exact method/policy,
source-hash structure, passed frozen controls and the complete unique
960-observation/15-scene/16-view denominator. It recomputes primary command
coverage and correctness instead of trusting a supplied `qualified` flag.
Current background identity, archive-axis verification, world/subject anchors
and fresh generated-unknown-K applicability are unsupported requirements;
report JSON cannot turn them true. The returned primary qualification is
blocked even if narrower optical diagnostics improve. A future qualified
method needs independently supported capabilities and a new source/policy
version; this adapter is not a generic positive-verdict parser.

Run CPU controls with:

```bash
python -B -m pytest -q -p no:cacheprovider \
  ml/ltx_lab/test_kubric_command_evaluation.py \
  ml/ltx_lab/test_kubric_temporal_evaluation.py \
  ml/ltx_lab/test_kubric_evaluation.py \
  ml/ltx_lab/test_kubric_validation_scope.py
```
