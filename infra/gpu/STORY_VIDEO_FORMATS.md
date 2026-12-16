# Selectable native video formats

The `video-ltx25` and `video-wan22` v2 releases accept these output formats.
The web composer displays resolution and aspect ratio beside duration. The
capability's `limits.output_formats` is the authority for the controls, planner,
approval, quote, native request and publication checks.

| Resolution | Aspect | Delivered pixels | Native pixels | Crop origin |
| --- | --- | --- | --- | --- |
| 480p | 16:9 | 854 × 480 | 896 × 512 | 20, 16 |
| 480p | 9:16 | 480 × 854 | 512 × 896 | 16, 20 |
| 720p | 16:9 | 1280 × 720 | 1280 × 768 | 0, 24 |
| 720p | 9:16 | 720 × 1280 | 768 × 1280 | 24, 0 |
| 1080p | 16:9 | 1920 × 1080 | 1920 × 1088 | 0, 4 |
| 1080p | 9:16 | 1080 × 1920 | 1088 × 1920 | 4, 0 |

480p uses conventional even, rounded 16:9 pixels. Native generation uses a
64-pixel grid accepted by both pinned models. Final video is cropped, without
spatial resizing or output upscaling. Crop origins match even chroma alignment.
WAN fits a reference image to the native grid while preserving its aspect ratio;
native-sized last frames supply continuity between shots. LTX retains its native
temporal carry. Neither engine promises exact face identity or semantic quality.

New public quotes and v2 private requests require `resolution` and `aspect_ratio`.
`width` and `height`, if supplied, must match the delivered format. Native grid
dimensions and crop positions cannot be selected by the caller. Changing a
format invalidates the previous scene proposal and reference crop approval.
Existing completed jobs and retained historical plan fields remain readable.

Generated output is limited to 64 MiB; source uploads remain limited to 20 MiB.
The story server owns this transfer limit and performs bounded regular-file
reads. Historical conditioned servers retain their original 20 MiB limit and
source identities; extending story video does not repin those separate routes.
Duration remains 1–30 integer seconds at 24 fps. Longer or higher-resolution
requests take more GPU time; a short format canary does not qualify maximum
duration, throughput, face fidelity, visual quality or operating economics.

## Rebuild and deploy

Follow [the offline source-layer builder](STORY_VIDEO_BUILD.md). Freeze the shared
native source closure before building **both** images. Use fresh private build
areas, `--models` for the complete offline weight gate, and preserve each
`image-readiness.json`. Default tags are `tulshe-story:ltx25-formats-v2` and
`tulshe-story:wan22-formats-v2`; immutable IDs and source digests are authoritative.
Do not edit an old readiness receipt to match a changed source.

The stopped installer intentionally refuses to replace existing authority. An
upgrade must first drain admitted jobs, active preparations/plans, open execution
leases, pending native purges and unexpired old video quotes. Fence admission
through the controller maintenance mechanism, pause application consumers, and
retain source/configuration/inventory snapshots and old image IDs. Stop and
rename only the exact registered story cells, archive their original private
directories, and remove only those two records from the controller registry.
Keep every unrelated cell and GPU 0 text service intact.

Stage each v2 cell with `infra/gpu/story_video.py stage --capability ...
--image-readiness ... --weights-root ...`. Publish the combined enabled runtime
using `story_video_spec.runtime_target()` with the new immutable image IDs and
canonical token paths. Generate a **new** preparation inventory with the existing
operator command, update its private runtime path, and restart the app processes.
Keep old tokens, journals, folders, images and containers private for rollback.
Never commit credentials, weights, runtime files or user media.

Activate under the normal controller's idle, foreign-allocation, physical drain,
memory and exact-health guards on physical A100 4. A100 0 supplies text planning;
no other GPU may be requested. Verify all six formats for each engine, including
full decode, dimensions, frame count, pinned provenance and source preservation.
Run a separate main-browser canary through proposal approval, admission,
progress, playback/download and credit settlement. Retain failed attempts; recover
their original receipt without automatically repeating inference.

For rollback, stop and drain exact new cells, retain them under new backup names,
restore old private folders to their original paths **before** starting old
containers, restore their registered IDs and runtime/inventory/source snapshots,
then activate the previously running profile through the guarded controller.
Release maintenance only after the restored identities and drained execution are
confirmed. Do not adopt an unknown container or overwrite another operator's
maintenance marker.
