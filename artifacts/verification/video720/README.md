# Main web upscaled 720p engineering verification

The single actual main Chromium canary passes at
[`actual-web/20261120T143427Z-2f77fb/result.json`](actual-web/20261120T143427Z-2f77fb/result.json),
with **36/36 canonical checks** and unchanged executed source at product commit
`6349709e4c7f43e09db2945979a5458a8f668f30`. The preceding
[`smoke.json`](actual-web/20261120T143409Z-5f78d3/smoke.json) verified the actual
main UI, fixed controls, explicit selection, 225-credit/v5 terms, 15-minute bound,
H.264/AAC browser support, no file attachment control and exclusion of this
profile from Auto routing, without creating a
project, quote or job.

Alice created **Engineering canary - upscaled 720p -
20261120T143427Z-2f77fb** (`project_5ea3b1b8e09946f1828bc80253fe0c00`), explicitly
selected the upscaled engineering model and submitted the original CC0 fixture
prompt. Exactly one Create admitted `job_d199219c069d46dca13744176034c5ce`.
One durable native intent, one outbox attempt and one settlement charged 225
existing workspace credits, changing Alpha's available balance from 2,540 to
2,315 with zero held credits. No funding or rights mutation, generation retry,
fixture endpoint or service restart was used by the canary.

The output is a 1,814,767-byte MP4, SHA-256
`1452e50051d9407ab17a0f92b3725a3e4c39b57b7a278fc81449a6a4b5e133a4`.
Chromium completed normal-speed playback and the ordinary download matched its
accepted checksum. Separate confined full decode verified **1280 × 720,
121 frames at 24 fps, H.264, stereo 44.1 kHz AAC**, with a 5,042 ms video track.
The browser reports approximately 5.062 seconds for the complete audiovisual
container. No Review button appeared.

The exact pipeline generated a **768 × 432** base with audio, ran **2× SR to
1536 × 864**, then used CPU Lanczos downsampling to **1280 × 720**. Metadata
records one chain, ten base transformer evaluations and twelve SR evaluations
over six tiles, all 32 compiled SR blocks, exact stage-frame/source-audio hashes
and fixed seed 42. The child was reaped, drained and not forcibly killed. Native
chain wall time was 265.826 seconds; child wall time, including its surrounding
work, was 285.858 seconds. These are single-output wall times, not GPU kernel
time or a latency percentile.

Torch peak allocated/reserved memory was 26,941,067,264 / 29,802,627,072 bytes,
under the declared 28 GiB ceiling. The minimum recorded device-free observation
was 7,898,923,008 bytes. The effective allocator was native with expandable
segments and CUDA graphs off. All eleven existing resident cells retained their
exact IDs/images/configuration hashes; the new scoped runtime was attested
before/after and operational controls were unchanged.

The exact source-only runtime image is
`sha256:e4d14c77bc9d73843618037d4e6bdbc6c4e1837581afbfd48311d11049d78809`;
the adapter/source digest is
`da5ce31e001554d829c6522b9a8a40f3f901aa2c3f98d983ca3e238f5871e71d`.
The combined checkpoint
`df361605f4b647d7da14852c7e9e6e82f19aac9444d2d12846a16456c7795c91`
and the separate base/SR pins agree across the displayed capability, quote,
canonical accepted job and output manifest. Missing or contradictory output
component provenance was found during API review and corrected before this run;
the root API regression includes negative cases for both.

Canonical runtime purge completed. A subsequent scoped native status read confirms
`artifact_purged:true`, `purge_requested:true` and no encoded video/audio payload.
The validated project artifact remains available through normal scoped preview
and download. Evidence retains metadata and hashes; downloaded bytes and browser
diagnostics remain in ignored private custody, with traces, snapshots, screenshots,
service/session tokens and raw generated text omitted.

Supporting receipts are [build](build.json), [startup](startup.json),
[startup control restoration](startup-control-receipt.json) and
[65-case independent CPU/lifecycle review](independent-lifecycle.json).
The earlier successful allocator engineering qualification remains
[`video-sr/allocator-20261120/result.json`](../video-sr/allocator-20261120/result.json);
the original failed resource-cap receipt remains
[`video-sr/actual-20261120/result.json`](../video-sr/actual-20261120/result.json).
None is relabeled or overwritten.

The profile remains default-off in source, explicitly enabled as an engineering
option on main, Creator or higher, allowance eligible, excluded from Auto and
`qualified:false`. This is **upscaled compatibility and main-web delivery
evidence**. Native 720p, six-second/1080p profiles, representative P95/yield,
human visual/audio quality, lip-sync, delivered cost and production/fleet
qualification remain open. The CC0 license applies only to the original canary
prompt; arbitrary user prompts retain their own rights and are excluded from
training. See [the runbook](../../../docs/dev/upscaled720.md).
