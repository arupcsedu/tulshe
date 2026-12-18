# Kubric camera diagnostic and human review

The CPU camera evaluator is implemented and exercised on actual Kubric Tiny
validation clips, but **failed qualification as a release-quality camera metric**.
These results measure the evaluator on original dataset videos, not the quality
of LTX-2.5 or a trained Tulshe model.

## Executed calibration

Method `kubric-orb-essential-camera-diagnostic-v1` uses mutual ORB matches,
spatially distributed RANSAC inliers, an essential matrix and positive-depth pose
recovery. A stationary-background majority can identify small foreground motion
without declaring camera movement. Weak features, insufficient rigid support,
bad depth support and decode failures remain failed evaluations in denominators.

The run used all 240 validation clips in 15 scene groups, each at 17 and 49
frames, with known and assumed intrinsics evaluated separately: 960 evaluations
total. Seven scene groups formed the calibration fold and eight the assessment
fold. No sealed test clips were used. There was no parameter search to select a
favorable assessment score. Preliminary private revisions are retained; the
final source-bound report includes whole-path truth handling, decode-failure
accounting and both binary/coarse-type confusion tables.

| Independent assessment condition | Coverage | Pose success | Coarse type/direction accuracy |
| --- | --- | --- | --- |
| Published per-frame intrinsics | 58.2% | 40.6% | 35.2% |
| Assumed focal length and centered principal point | 60.2% | 38.7% | 34.8% |

Each condition has 256 window evaluations across eight scene groups. The known-K
type/direction scene-clustered 95% interval is approximately 26.6–44.1%; assumed-K
is 26.6–43.0%. Views/windows are not counted as independent scenes. Major failure
causes were insufficient mutual matches and poor spatial distribution of rigid
inliers. The validation cohort contained **no focal-length-change examples**, so
zoom handling remains unqualified. Total CPU wall time was approximately 64.7s;
no GPU was used.

The [sanitized report](../../artifacts/verification/ltx-kubric-curriculum-20261218/camera-diagnostic.json)
contains full aggregate confusion, failure counts, grouped intervals and source
hashes. Per-clip records remain in private dataset storage. The native training
orchestrator must not relabel this diagnostic as a qualified primary metric.

## Remaining domain limitations

- Known intrinsics improve an upper-bound diagnostic but are unavailable for
  arbitrary generated clips. Assumed intrinsics do not solve that mismatch.
- Coarse world-axis type/direction calibration uses the known initial camera
  alignment. It does not establish a corresponding image-only production input.
- A rigid moving foreground object can dominate feature matches; distributed
  support cannot guarantee that recovered motion belongs to the background.
- Endpoints do not measure full trajectory coherence. Ground-truth motion checks
  the full source path so a camera returning to its start is not labeled static.
- The small scene cohort and absent zoom examples cannot establish broad
  camera-command validity. These scores cannot qualify a model release.

Next evaluator work needs stronger temporal/background tracking, a declared
generated-camera coordinate convention, focal-change evidence and independent
human validation before registering a release metric. A larger evaluation
selection can remain within the Kubric stage; later datasets stay locked.

## Reproduce the CPU evaluator

```bash
cd /raid/arup/tulshe
.data/datasets/kubric5d/venv/bin/python -m pip install \
  -r ml/ltx_lab/kubric-evaluation-requirements.txt
.data/datasets/kubric5d/venv/bin/python -m ml.ltx_lab.kubric_evaluation \
  --root /raid/arup/tulshe/.data/datasets/kubric5d \
  --import-id IMPORT_ID \
  --output /raid/arup/tulshe/.data/datasets/kubric5d/NEW_REPORT.json \
  --workers 4
```

Use the implementation checkout while it remains isolated in a worktree.
Dependencies are CPU `opencv-python-headless==4.12.0.88` and `numpy==2.2.6`.
Reports refuse overwrite. Optional `--maximum-records` produces an explicitly
partial diagnostic, never release qualification.

## Concrete human source-review packet

The private packet contains twelve diverse validation examples across six scene
groups, with at most two views of a scene. It includes unmodified 10fps source
videos, ordered 17/49-frame derivatives explicitly encoded on the metadata 24Hz
timeline, geometry captions/labels, pose arrays, provenance, a local HTML viewer
and a rubric. All 24 derivative frame counts/rates and 64 packet file hashes
were checked.

`review-blank.csv` and `review-blank.json` contain 24 **blank human assessments**.
Reviewer identity, attestation and final decisions are unset. This source-data
review does not replace blinded baseline/candidate evaluation after training.
The packet and raw media remain private, outside Git.

Rebuild a new packet, preserving existing reviewer files:

```bash
.data/datasets/kubric5d/venv/bin/python -m ml.ltx_lab.kubric_review_packet \
  --root /raid/arup/tulshe/.data/datasets/kubric5d \
  --import-id IMPORT_ID \
  --output /raid/arup/tulshe/.data/datasets/kubric5d/NEW_REVIEW_PACKET \
  --ffmpeg /raid/arup/tulshe/.tools/ffmpeg-7.0.2-amd64-static/ffmpeg \
  --ffprobe /raid/arup/tulshe/.tools/ffmpeg-7.0.2-amd64-static/ffprobe
```

Reviewers inspect caption truth, camera versus object movement, direction,
timing-policy interpretation, uncertainty and required corrections. Agents do
not supply human verdicts. Timing derivatives use `settb=1/24,setpts=N`; no `fps`
filter duplicates source frames. Originals remain unchanged and H264 review
copies are explicitly lossy.
