# Existing upscaled video → two-second CPU editor export

[`20261120T145148Z/result.json`](20261120T145148Z/result.json) passes **29/29
checks** against the actual main Chromium UI at product commit `6349709`.
The opt-in verification source is
`tests/verification/video720/editor_reuse.{py,spec.ts}`; no application source
changed for this proof.

Alice opened existing project `project_5ea3b1b8e09946f1828bc80253fe0c00`, added
the generated video `asset_83765ce9e6f14c4a9afaaacf332faeea` to its timeline,
trimmed an exact window starting at **1,000 ms** with **2,000 ms duration**, and
saved timeline revision 2. The ordinary UI quoted the existing fixed five-credit
MP4 export before one Export click. One CPU job,
`job_ab370b2a13cb46fdab4e18a87a6bdcde`, completed with one outbox attempt and
one five-credit settlement. Alpha's existing balance changed from 2,315 to
2,310, with zero held credits and no funding mutation.

Confined full decode verified **1280 × 720, 48 H.264 frames at 24 fps** and
stereo **48 kHz AAC**, with both video and audio track durations exactly
**2.000000 seconds**. Normal-speed browser playback completed, and the ordinary
download matched SHA-256
`5c424fb90594c46767d6ea9bb66ef41aa780f487713b98dc42e17f1e4df93fe8`
for the 593,964-byte MP4. Its manifest correctly declares `synthetic:false` and
`originals_immutable:true`. Source lineage records the exact original asset ID,
SHA, trim window and timeline revision; derived retention does not extend the
source's expiry. No Review button appeared.

Authenticated source downloads before and after the export both matched the
original SHA-256
`1452e50051d9407ab17a0f92b3725a3e4c39b57b7a278fc81449a6a4b5e133a4`.
The original source manifest, status and byte count also remained unchanged.
The [original generation receipt](../actual-web/20261120T143427Z-2f77fb/result.json)
is byte-identical to its pre-export hash. All eleven existing resident cells
retained their exact identities and configurations.

There were **zero uploads and zero new model inference intents**: the global
intent count stayed 36, and the CPU export has no inference-intent row. Native
scratch purge is not applicable to this editor job. Its ordinary project export
asset remains available. The original model output was generated once; this proof
does not regenerate, reupload or extend its model/profile qualification.

`--run` is separately opt-in and refuses an existing export intent or a nonempty
initial timeline. `--observe-only` and `--collect-only` inspect a retained run
without another export. Browser traces, snapshots, video recordings and screenshots
are disabled; downloaded bytes stay in ignored private custody. This verifies a
CPU composition of an existing engineering artifact, not human video/audio quality,
native 720p generation, six-second/1080p model support or production qualification.
