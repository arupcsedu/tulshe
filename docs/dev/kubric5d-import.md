# Kubric-5D Tiny import

This is the first external dataset in the
[sequential curriculum](ltx25-dataset-curriculum-plan.md). It does not unlock
Multiface, DL3DV or FineVideo and does not qualify training or release by itself.

## Reproduce the import

Use private dataset storage outside Git. The importer requires Python 3.12,
NumPy and software FFmpeg/FFprobe, but no CUDA, credentials or GPU service.

```bash
cd /raid/arup/tulshe
python3 -m venv .data/datasets/kubric5d/venv
.data/datasets/kubric5d/venv/bin/python -m pip install \
  -r ml/ltx_lab/kubric-requirements.txt
.data/datasets/kubric5d/venv/bin/python -m ml.ltx_lab.kubric download \
  --root /raid/arup/tulshe/.data/datasets/kubric5d
.data/datasets/kubric5d/venv/bin/python -m ml.ltx_lab.kubric import \
  --root /raid/arup/tulshe/.data/datasets/kubric5d \
  --ffmpeg /raid/arup/tulshe/.tools/ffmpeg-7.0.2-amd64-static/ffmpeg \
  --ffprobe /raid/arup/tulshe/.tools/ffmpeg-7.0.2-amd64-static/ffprobe
```

Use the corresponding checkout directory while this implementation is isolated
in a worktree. FFmpeg paths are explicit operator inputs, not request fields.
The downloader uses a fixed HTTPS URL and SHA256, resumes its own `.part` file
and only promotes the exact expected 2,174,459,703-byte archive. Published pin:
`2c4586adb1b111d4df90ca10de7aef258866147ca4c1f862d90db9a3c8553ad6`.

The importer rejects archive traversal, links, devices, duplicate members and
expansion beyond its bounds. All camera/metadata checks and all-frame video
decoding must succeed. An exception prevents manifest publication. It records
raw-source hashes, original frame-zero references, derivative hashes and a
code-bound immutable manifest in `imports/IMPORT_ID/manifest.json`.

Verify an existing receipt and every live imported source/derivative:

```bash
.data/datasets/kubric5d/venv/bin/python -m ml.ltx_lab.kubric verify \
  --root /raid/arup/tulshe/.data/datasets/kubric5d \
  --import-id IMPORT_ID
```

`verify_import(root, import_id)` is the read-only server-side interface for the
curriculum registry. It checks the manifest, code identity, archive, all split
file hashes, raw video/NPZ/metadata and PNG hashes, unique sample identities and
cross-split duplicate audit. It does not accept caller assertions of completion.

## Data and split interface

The import contains 100 scenes and 1,600 camera clips. Deterministic scene-grouped
development splits have 70/15/15 scenes (1,120/240/240 records). All views and
windows from a scene stay in one split. JSONL files are
`imports/IMPORT_ID/{train,validation,test}.jsonl`; relative media paths resolve
against the private dataset root. Training must never consume `test.jsonl`.

Records include source video/pose paths, `sample_id`, `group_id`, `split`,
minimal/structured captions, reference PNG, dimensions/frame count, explicit
timestamps, container frame rate and provenance hashes. `camera_windows["17"]`
and `["49"]` describe the selected first 17 or 49 frames. A shorter-window
structured caption must use its corresponding camera observation, not the
complete 60-frame caption.

The published NPZ format is:

- `camera`: 60 string identifiers.
- `timestep`: integer frame indices 0 through 59, **not seconds**.
- `intrinsics`: 60x3x3 pinhole matrices in pixels.
- `extrinsics`: 60x4x4 cam2world matrices; metadata says `metric: false`.

The importer checks finite values, positive focal lengths, valid rotations,
homogeneous transforms, source identifiers and exact frame alignment.

## Timing discrepancy and quality limits

The actual Tiny MP4 containers inspected during import run at **10fps**, while
the official README and per-scene metadata declare **24fps** for 60 frames.
Neither fact is discarded. Records preserve the container rate, declare
`metadata-frame-index-24hz-not-container-playback`, and assign frame-index/24
timestamps to the metadata timeline. No resampling or source overwrite occurs.
Downstream training must decode ordered frame indices; it must not apply an
FFmpeg `fps=24` filter to the 10fps source, which would duplicate frames.
Production derivatives require explicit reviewed 24Hz encoding. Timing policy
review remains an explicit qualification item.

Camera captions conservatively describe numerical azimuth, radial/elevation,
orientation and focal-length changes. They do not claim the original generator
trajectory class, metric meters, specific object identities or numeric
trajectory conditioning. The published archives contain no object asset IDs or
per-camera trajectory-name JSON, so geometry-only captions still require visual
review and scene separation does not prove unseen-object separation.

Exact MP4 duplicates across splits block import. First-frame dHash distance at
most four is a review flag, not a definitive near-duplicate detector. Zero flags
does not establish that all perceptual duplication is absent. Frame-zero
references may show recurring assets; independent broader leakage review is
still required.

The manifest explicitly reports `training_ready: false`, provisional splits,
pending visual/timing reviews and `release_qualified: false`. These remain true
limits even after successful file validation. A powered release cohort, native
recipe qualification, all techniques, production evaluation and independent
review are separate curriculum gates.

## Provenance and rights

The importer snapshots the official README at revision
`9272f3620382908d294516f24114dafb7dbeff7d` and the CC BY 4.0 legal text.
Published dataset archives are CC BY 4.0; generation code is CC BY-NC 4.0, with
separate bundled-component notices. This importer does not copy or execute the
generation code. Keep attribution and verify adapter/base distribution scope
independently. See the [official dataset source](https://github.com/TRI-ML/Kubric-5D).

Do not commit the downloaded archive, private media, reference images or local
environment to the public repository. Commit importer code and sanitized
counts/digests only.
