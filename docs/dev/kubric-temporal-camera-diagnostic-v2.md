# Short-baseline optical camera diagnostic v2

This opt-in CPU implementation is an engineering candidate. It is **not a
qualified camera-command metric**. It does not change the failed v1 diagnostic,
its policy, its historical scores, the importer or any campaign gate. No corpus
videos were used to develop its synthetic controls.

Method: `kubric-lk-short-baseline-optical-diagnostic-v2`.
Source: `ml/ltx_lab/kubric_temporal_evaluation.py`.
The complete fixed policy and its canonical SHA256 are available as `POLICY`
and `policy_digest()`. Freeze both source and policy before a declared dataset
comparison. Do not tune on the already exposed assessment results and call them
independent qualification.

## Input and coordinate contract

```python
from ml.ltx_lab.kubric_temporal_evaluation import recover_sequence

result = recover_sequence(
    gray_frames,             # exactly 17 or 49 uint8 grayscale frames
    intrinsics,              # (N, 3, 3), or one constant (3, 3) matrix
    intrinsics_known=True,   # False for guessed/assumed K
    seed=1729,
)
```

The recovery API accepts pixels, declared pinhole intrinsics and a random seed.
It receives no ground-truth pose, world scene origin, target command or semantic
label. Images are bounded to 1,048,576 pixels and 2,048 pixels per dimension.
Intrinsics must be finite positive-focal pinhole matrices with zero skew.
Inputs are arrays; this module itself opens no files and performs no downloads.

Coordinates are optical-camera **x right, y down, z forward**. A relative
rotation maps the initial camera's rays into the final camera's coordinates.
The displacement direction is the camera center's movement expressed in the
segment's initial camera coordinates, the opposite of image motion for a
lateral translation. Directions have unit norm and no physical scale.

Kubric's published `cam2world` name alone does not establish whether the archive
uses these optical axes or Blender-style axes. Any assessment against archive
poses must resolve that provenance, or preregister separate explicit convention
hypotheses without selecting the favorable one afterward. This implementation
does not silently introduce a ground-truth sign flip. The initial optical frame
also does not supply a world-origin anchor for orbit or elevation semantics.

## Fixed temporal and geometry policy

- Segments are `[0,4], [4,8], ...`, giving four segments for 17 frames and twelve
  for 49. There is no best-window selection. Every segment is retained.
- Each segment starts with at most 24 Shi–Tomasi corners in each of nine image
  cells, 216 total. Corners are tracked through every intervening frame with
  pyramidal Lucas–Kanade flow. Backward consistency must be at most 0.75 pixels;
  tracked photometric error is bounded. A surviving track spans the complete
  four-step segment. No endpoint-only replacement hides an occluded middle.
- Both starting and ending positions must cover at least six grid cells and a
  convex hull covering 20% of the image, with at least 32 surviving tracks.
- Pinhole normalization uses each endpoint's own declared K. A stationary-ray
  fraction of 80% at 0.35 pixels is a thresholded image diagnostic, not proof of
  physically zero translation. If intermediate median tracked flow exceeds
  that threshold while endpoints return, the segment is ambiguous rather than
  static. Pixel path lengths are not metric camera paths.
- A fixed 128-hypothesis bearing-rotation model fits SO(3), requiring distributed
  support from 80% of tracks. It can represent pure rotations without inventing
  translation. A rotation fit does not exclude small or planar translation.
- Other cases use a fixed essential-matrix RANSAC, distributed positive-depth
  support and at least 0.6 pixels median rotation-compensated parallax. A
  homography explaining 90% of tracks leaves planar/focal geometry ambiguous.
  The fixed positive-depth cap is **200 unit baselines**, not 200 meters or any
  world scale. This explicitly replaces OpenCV's implicit 50-baseline default
  for the candidate's short baselines. Positive-depth support still needs at
  least 32 tracks and 65% of matched tracks, distributed in both frames.
- Only rotations are composed. A segment displacement direction remains in
  that segment's initial frame. The API never sums independently normalized
  translations into an endpoint displacement or a metric trajectory.
- OpenCV thread/OpenCL configuration is initialized once for CPU use. Seeded
  OpenCV geometry calls are serialized; bearing hypotheses use their own
  deterministic NumPy generator. Repeated parallel controls match.

## Results and ambiguities

Each item in `segments` includes `start_frame`, `end_frame`, `status`, `reason`,
tracking lifetimes/survivors, distributed support, available model counts,
`relative_rotation` and
`camera_displacement_direction_in_initial_frame`. A
`cumulative_relative_rotation` is available only while every preceding segment
has a recovered rotation. A missing segment is not replaced or skipped.

The top-level rotation is available only for a completely recovered sequence.
`cumulative_rotation_travel_degrees` sums rotation angles as an unscaled rotation
diagnostic; it is not a translation trajectory. The sequence observes motion
across all segments, so returning to the initial orientation does not erase
intermediate movement. When motion returns within each short segment, tracked
intermediate displacement retains ambiguity instead of declaring static.

With assumed K, each geometric output is explicitly conditional. Segment
`status` becomes `ambiguous`, `predicted_motion` is unset, and
`conditional_status`/`conditional_predicted_motion` retain the numerical model's
original result for separately labeled diagnostics. Conditional rotations or
directions must not be reported as recovered physical camera motion.

`background_assignment_verified` and `qualified` are always false. Distributed
rigid support can belong to a large moving foreground object, and a good
numerical fit does not identify background. Static or pure-rotation fits do not
resolve low-parallax ambiguities. Unknown focal changes, world-orbit semantics,
metric speed and full camera trajectory coherence remain unqualified. These
limitations must remain in denominators and in any comparison report.

## Synthetic controls executed

Run using the existing pinned CPU environment:

```bash
/raid/arup/tulshe/.data/datasets/kubric5d/venv/bin/python -m pytest -q \
  ml/ltx_lab/test_kubric_temporal_evaluation.py
```

The suite contains 33 passing cases. Analytic original 3D points verify signed
camera translations, positive-depth geometry, pure rotations, fixed and changing
intrinsics, planar ambiguity and low parallax. Original rendered markers verify
nonplanar image tracking and camera direction. Original textured images verify
17/49-frame schedules, pure rotations, return paths across and within segments,
small moving foreground, focal changes, middle-frame occlusion and featureless
failures. Invalid input, both-frame support and parallel reproducibility cases
exercise fail-closed behavior. No copied video or external model is involved.

During synthetic development, an additional rendered translation control first
failed because OpenCV's implicit positive-depth cap discarded short-baseline
points. The fixed 200-baseline policy was set and all controls rerun **before**
corpus access. The original failed v1 results are unchanged. Passing this suite
does not supply real-data calibration, independent human review, a powered
cohort or permission to activate the T0–T9 matrix or release a model.

Any next validation comparison must use the existing trusted-manifest,
validation-only snapshot guard. It must freeze source/policy and axis hypotheses,
retain all failures, separately label known versus assumed intrinsics, group
uncertainty by scene and preserve the prior failed reports. The existing 15
validation scenes have already been exposed; a rerun is development/regression
evidence, not fresh independent qualification.
