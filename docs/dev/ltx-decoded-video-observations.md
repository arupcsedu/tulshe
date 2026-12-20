# Bounded decoded-video CPU observations

`tools.ltx_video_observations.observe_frames` is an executable engineering
report producer over already-decoded, in-memory `N,H,W,3` uint8 RGB frames.
It opens no media, archive or dataset files, performs no model/GPU/database or
network operation, and accepts no human rating or positive qualification flag.
Use the existing numerical Python environment containing NumPy and OpenCV.

The caller supplies exact experiment/job/sample/variant/seed and configuration,
prompt, settings and encoded-artifact digest claims. The report hashes every
decoded frame and binds those claims, its numerical policy and used source
files. **These hashes do not authenticate canonical jobs or prove that the
frames came from the claimed encoded artifact.** A trusted decoder/asset bridge
must independently verify actual retained bytes, current authority, rights,
retention and scope before supplying frames. That bridge is not added here.

The bounded producer records:

- Exact adjacent frame duplicates, normalized RGB differences and second
  differences, with all pairs/triplets retained. These are photometric facts.
  Static output, correct object/camera motion, lighting and scene cuts confound
  quality interpretations; no ranking or temporal-quality score is produced.
- Supplied monotonic presentation-timestamp intervals. Missing timestamps stay
  unknown. Irregular timestamps do not become a constant frame rate. The PTS
  span is distinct from nominal `N / fps` coverage, which is not independently
  verified container duration. No frame duplication or resampling occurs.
- Optional reuse of the unchanged v4 camera diagnostic on the two fixed
  overlapping 17/49-frame prefixes when declared intrinsics are available.
  Every attempted prefix, including failures or insufficient frames, remains
  in the report. There is no selection of a better prefix. Unknown K causes
  abstention; no focal length is assumed. Declared K is not independently
  authenticated, and conditional optical recovery establishes neither static
  background nor world/subject anchors or full-clip trajectory/coherence.

The input bounds are 2–240 frames, at most 1,048,576 pixels per frame,
32–2048 pixels per dimension and 192 MiB of uint8 input. Larger inputs fail
explicitly; no hidden crop or frame subsampling makes them fit. Computation
uses per-frame temporary arrays rather than a whole float copy of the clip.
These are input bounds, not a measured hard runtime/RSS guarantee.

`primary`, `prompt_adherence` and `temporal_stability` remain **unavailable**
with null scores and `qualified:false`. Semantic prompt judging, generated-domain
calibration and independent reference labels are absent. The report also keeps
canonical-binding, encoded-byte verification, quality and release flags false.
`validate_report` checks the report/source digest and refuses positive endpoint
or camera flags. It provides no signature or provenance authentication; someone
able to replace a report can also replace its self-digest. The current primary
registration reader rejects this distinct schema.

No existing recovery/scoring policy, importer, training image, API source
closure, scientific authority, phase timer or campaign admission is changed.
The v4 frozen benchmark remains development-only and unqualified. This tool
does not turn CPU controls into a qualified camera method or powered cohort.
The remaining work includes the trusted canonical artifact/decode bridge and
bounded evaluator dispatch, independently established background/axis/anchor
and unknown-K applicability, executable qualified prompt/temporal methods,
independent labels, and actual calibration/runtime/budget measurements.
Imported camera modules must be actual modules at the exact pinned checkout
paths, with the same shared geometry dependency, before any geometry call.
A module cached from another checkout is rejected rather than attributed to
this tool's source pins.

Run original in-memory controls only:

```bash
.data/datasets/kubric5d/venv/bin/python -B -m pytest -q -p no:cacheprovider \
  tools/test_ltx_video_observations.py
```

The controls cover analytic frozen/flash/linear-lighting/moving-object pixels,
timestamps and RGB identity, bounded and immutable inputs, missing K and
invalid inputs, one existing procedural rotation through actual v4 recovery,
fixed-prefix failure retention, and rejection of caller qualification claims.
They read no corpus, sealed media, generated video, model weights or reviews.
