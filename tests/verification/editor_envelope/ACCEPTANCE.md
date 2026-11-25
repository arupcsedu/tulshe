# Prepared editor envelope campaign

This is packet 4. Importing the Python package starts nothing. The coordinator
and Playwright configuration reject execution without
`TULSHE_EDITOR_ENVELOPE_EXECUTION_RELEASE=1`. The coordinator also requires the
reviewed committed source, an explicit disposable loopback PostgreSQL DSN,
existing cached Node dependencies, an existing pinned offline decoder image and
the exact reviewed version-3 plan. It creates no database container, downloads
no tools or models, calls no providers and restarts no shared application.

The coordinator must release this campaign only after packets 2 and 3 finish.
Set `TULSHE_EDITOR_ENVELOPE_PLAN` to
`/raid/arup/tulshe/.data/editor-envelope-20261124/plan-v3.json` and
`TULSHE_EDITOR_ENVELOPE_PLAN_SHA256` to
`4beade7a6ade2e2cbf6295b8120a429650246c69878a4947e3a14c5af1259634`.
Supply the owned database in `TULSHE_VERIFY_DATABASE_URL` and the existing
decoder pin in `TULSHE_EDITOR_ENVELOPE_DECODE_RUNTIME_FILE`. The entry point is
`python -m tests.verification.editor_envelope.browser run`. There are no retries.

One Chromium case records eight completed milestones:

1. Upload sixteen new distinct 320×256 CC0 PNGs and one new stereo U8 WAV
   through the actual public API. The WAV is exactly 17,280,044 bytes, 48 kHz,
   8,640,000 frames, with distinct deterministic signals in its two channels.
2. Use the actual editor UI to build sixteen 11.25-second clips, 100 unique
   captions, a 1920×1080 canvas and the immutable master. Prove that the next
   clip/caption controls are disabled, then save and reload the exact revision.
3. Independently PUT six invalid timelines through the public project endpoint:
   seventeen clips and 101 captions must return 422 `invalid_request`; 180001 ms
   returns `timeline_limit`, odd/excessive dimensions return `invalid_dimensions`,
   and a still-image trim returns `invalid_trim`. Each rejected write must leave
   the saved snapshot and revision unchanged. Save a valid no-master timeline,
   then quote WAV through the public project export endpoint and require 422
   `audio_source_required`. Restore the exact master timeline at its new revision
   and reload that final version in the actual browser before either export.
   Bind both exports and the receipt to the restored response. All seven
   rejections must create no job, reservation or wallet change. MP4 without a
   master is valid and is not mislabeled as a negative.
4. Submit one MP4 export through the browser and download its actual result;
   require one five-credit charge.
5. Submit one WAV export of the same saved snapshot through the browser and
   download its actual result; require one five-credit charge.
6. Download all seventeen originals through public authenticated links and
   independently hash their actual bytes.
7. Pause the owned worker after both exports finish. Submit a third job through
   the browser, observe its actual queued state and use public UI cancellation;
   require zero charge, five-credit release and no result. This deliberately
   proves queued cancellation and makes no mid-encode claim.
8. Require three terminal jobs, exactly three settlement/release journals, two
   result events, zero held credits, no pending outbox, inference intent,
   runtime purge, model import or outbound HTTP. Observe production attempt,
   decrypted-plaintext and decoder staging cleanup before deleting harness data.

After the browser case, a separate owned verifier strictly decodes the complete
actual MP4 and WAV in the existing pinned offline sandbox. It checks 4,320 video
frames, 1920×1080, 24 fps, 180 seconds, AAC at 48 kHz stereo, all lineage and
master checksums, order/trim/duration, all 100 captions and the saved revision.
Captioned MP4 must report `caption_mode="burned_in"`; audio-only WAV retains
the timeline captions as metadata and must report `caption_mode=null`.
It samples each clip's corner and visible beginning/middle/end caption on/off
regions. It streams every WAV output sample against the uploaded master using
`(unsigned_byte - 128) << 8`, comparing 17,280,000 samples. AAC is lossy and is
never claimed identical to PCM. Whole-media probe and FFmpeg deadlines remain
45 and 180 seconds; the output ceiling remains 128 MiB.
Both PNG samplers explicitly bound their output encoder to two threads, as
confirmed by the independent tiny repro under the unchanged 64-PID sandbox.
Their frame selections, crops, tiles, dimensions and pixel checks are unchanged.

Every run owns a unique schema, loopback listeners, API/Vite/Chromium processes,
private scratch and exact recorded decoder names. The proof records application
leftovers before any harness deletion, hashes all retained diagnostic files and
all disposable media, seals `before-disposal.json`, then deletes the known-owned
large originals/downloads/scratch and ephemeral encrypted fixture objects/keys.
The encoder's shared-memory concat directories are observed by their exact
returned path, device, inode and owner. They must already be absent for a pass;
failed-run cleanup removes only still-identical recorded directories, never a
global prefix match. Docker's exact-name absence diagnostic is checked without
case sensitivity; daemon/permission/transport errors never establish absence.
The caller separately disposes the dedicated database container, network and
volume. Failed runs remain failed even if cleanup succeeds.

Process metrics are sampled observations of the owned API process and Chromium
descendants, using the shared packet-3 sampler. Docker-daemon codec CPU/RSS is
excluded; its source pins and enforced cgroup limits are recorded separately.
This single deterministic workload does not qualify all complex media, total
system memory, production latency or concurrency throughput.
