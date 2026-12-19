# Kubric camera diagnostic and human review

The CPU camera evaluator is implemented and exercised on actual Kubric Tiny
validation clips, but **failed qualification as a release-quality camera metric**.
These results measure the evaluator on original dataset videos, not the quality
of LTX-2.5 or a trained Tulshe model.

A separate [temporal diagnostic](kubric-temporal-camera-diagnostic-v2.md) was
implemented and exercised on 2026-12-19. It also remains unqualified: its
development comparison did not demonstrate improvement, and unknown intrinsics
remain ambiguous. The [new report](../verification/ltx-qualification-20261219.md)
preserves both methods and their different coverage contracts. Neither result
is a qualified primary metric for the training matrix.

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
  --expected-manifest-digest TRUSTED_REGISTERED_MANIFEST_SHA256 \
  --output /raid/arup/tulshe/.data/datasets/kubric5d/NEW_REPORT.json \
  --workers 4
```

Use the implementation checkout while it remains isolated in a worktree.
Dependencies are CPU `opencv-python-headless==4.12.0.88` and `numpy==2.2.6`.
Reports refuse overwrite. Optional `--maximum-records` produces an explicitly
partial diagnostic, never release qualification.

The expected digest is now required by both the CLI and Python `calibrate`
function. Obtain it from the trusted registered dataset-import receipt or an
independently pinned operator record. Copying a self-declared digest from the
same mutable manifest does not authenticate its validation cohort. The input
guard checks this pin before opening validation records or assets, then opens
only selected validation video/pose inputs and their source metadata. It does
not reopen train/test records, reference images or the archive. Historical
failed reports and their source pins remain unchanged.

In older reports, `test_records_used=0` describes scored records. The previous
import revalidation still read corpus files, so that field is not an attestation
that sealed files were never opened. New reports carry an explicit input scope.

Selected video and pose bytes are copied through root-anchored, no-follow
descriptors into a fresh private temporary directory and checked against their
trusted provenance hashes. Scoring opens these copies, preserving the original
relative camera filenames. A later source rename, symlink swap or byte change
cannot redirect scoring. Temporary copies are bounded to 4 GiB per run and
removed on success or failure; successful cleanup precedes report publication.

## Concrete human source-review packet

The private packet contains twelve diverse validation examples across six scene
groups, with at most two views of a scene. It includes unmodified 10fps source
videos, ordered 17/49-frame derivatives explicitly encoded on the metadata 24Hz
timeline, geometry captions/labels, pose arrays, provenance, a local HTML viewer
and a rubric. All 24 derivative frame counts/rates and 67 packet file hashes
were checked.

The current packet is **review-packet-camera-v3.zip**, 18,624,403 bytes, with ZIP
SHA256 `338bf9d4076fa2f766509d53867f6bf59ea386678c748fd98fbe9264ffe5a83a`
and packet digest
`68ae76aeab9fb102db7863e6993dd599f1775a00740caa2840eff83ab6f75243`.
Its 68 ZIP members include `NOTICE.md` with exact publisher author attribution,
the two publisher-requested citations, upstream URLs and Tulshe's transformation
notices; the unchanged verified `Licenses/CC-BY-4.0.txt`; and source-document
URLs/revision/checksums in `source-provenance.json`. The HTML viewer and README
link these notices. Keep the notices with copies. The previous v2 evidence is
preserved unchanged.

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

### Submit your own source assessment

1. Sign in with your own Tulshe account in the campaign workspace. Reviewers
   need owner, admin or editor membership and recent identity verification;
   staff status is unnecessary. The campaign operator cannot self-review.
2. Open **Model lab → Dataset campaigns → Kubric-5D Tiny**, download the
   checksum-verified packet, unzip it and open `index.html` locally. Read the
   timing policy, attribution and rubric before assessing the clips.
3. Complete all 24 rows in `review-blank.json`. Keep the sample IDs, frame counts
   and dataset digest unchanged. Record your observations, uncertainty and
   corrections; leave unavailable answers blank only with an explanation.
4. Under **Independent source review**, load that completed JSON, choose your
   own overall decision and provide your own attestation. Blank forms cannot
   be submitted. Overall approval requires every window to be approved.
5. Select **Submit my source review** once. If the acknowledgement is lost,
   use **Refresh source reviews** to recover the original record. Uploaded
   notes are not placed in browser storage. The server encrypts the assessment,
   binds it to your account and the exact packet, and keeps it immutable.

The displayed review totals count actual submitted records. A source review
does not automatically qualify the camera metric, complete a technique or
approve a trained model/release. Independent blinded model comparisons occur
later, using their own evaluation protocol.
