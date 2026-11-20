# Explicit upscaled 720p engineering video

`video-kandinsky720` is a separate, default-off first-party engineering profile.
It generates a 768 × 432 audiovisual base, applies the two-times Kandinsky SR
model to produce 1536 × 864 frames, then downsamples on CPU with Lanczos to
1280 × 720. Its five-second preset has 121 frames at 24 fps, approximately
5.04 seconds of video. Audio comes from the generated base, with the pinned
encoder's mono-to-stereo policy before AAC encoding. This profile does not
establish native 720p generation, six-second or 1080p support, visual quality,
human audiovisual quality, production reliability, latency percentiles or cost.

The explicit model option describes its output as **upscaled 720p engineering
video**. It is excluded from Auto and remains `qualified:false`. The declared
profile requires Creator or higher, accepts existing allowance or purchased
workspace credits and has a provisional 225-credit maximum under
`price_2026_11_v5`. These credits are an engineering price, not a measured
production cost or a supplier payment.

Only an ASCII English text prompt of at most 384 bytes is supported. Files,
reference conditioning, lyrics and style inputs are unsupported. Controls are
fixed: width 1280, height 720, duration 5, base inference steps 10, SR steps 2
per tile across six tiles, and seed 42. The total native execution ceiling is
900 seconds; queueing and final file checks can add time. The UI hides file
attachment controls for declared text-only video profiles and rejects retained
incompatible attachments. Conditioned-video reference controls remain available
for their own compatible profiles.

The route is `native-kandinsky-video-720`, release
`kandinsky6-lite-sr-4c487e8b-3d667292-upscaled720-v1`. Combined checkpoint
`df361605f4b647d7da14852c7e9e6e82f19aac9444d2d12846a16456c7795c91`
binds both exact component manifests. Quotes freeze the full limits object,
including component pins. The web client requires those terms to match the
displayed capability, accepting JSON key reordering while rejecting changed,
removed or additional component pins. Source adapter and immutable runtime
image digests are also checked by the native bridge.

The source-only isolated worker loads and releases the exact base and SR models
for one serialized request. It shares the existing GPU-media slot and device
mutex, retains all eleven existing model cells, enforces the separately proved
native expandable allocator with CUDA graphs off, a 28 GiB Torch allocation
ceiling and a minimum live free-memory guard, then drains before releasing the
device. An uncertain accepted attempt is reconciled by its original ID and is
never submitted again as a new inference. Default-off flags and healthy exact
runtime pins remain prerequisites; startup does not generate a video.

User prompts retain their own provenance and rights and are excluded from
training. The public wrapper never applies the qualification fixture's CC0
license to arbitrary prompts. Model component licenses remain those of their
exact snapshots.

The preceding controlled engineering qualification passed once in
`artifacts/verification/video-sr/allocator-20261120/result.json`: the full
base/SR/CPU chain produced one fully decoded 720p H.264/AAC artifact with all
eleven resident cells preserved and controls restored. The original failed
resource-cap qualification remains independently retained at
`artifacts/verification/video-sr/actual-20261120/result.json`.

The opt-in main browser canary is
`tests/verification/video720/main_canary.py`. It uses existing Alice/Alpha
credits, a new clearly named project, the original CC0 prompt in `input.json`
and one explicit Create. Its `--smoke --expected-image <sha256-pin>` mode
checks the real main UI without a project, quote or job submission.
`--run --expected-image <sha256-pin>` is reserved for the coordinator's
single scheduled generation after source, API and runtime verification.
It checks normal-speed playback, the downloaded checksum, a separate confined
full decode, canonical pins, accounting, native purge and resident-cell custody.
`--observe-only` and `--collect-only` accept the retained private run folder
and never generate another video. Actual main UI smoke and the single generation
both passed at product commit `6349709`:
`artifacts/verification/video720/actual-web/20261120T143409Z-5f78d3/smoke.json` and
`artifacts/verification/video720/actual-web/20261120T143427Z-2f77fb/result.json`.
The latter has 36 canonical checks, one 225-credit settlement, normal-speed
playback, download checksum verification, full confined audiovisual decode and
acknowledged native purge. All eleven existing resident cells and controls were
unchanged. Its exact image/source pins, stage/audio witnesses and single-output
timings are documented in `artifacts/verification/video720/README.md`.

The main engineering option is enabled explicitly. The successful Alice canary
project is `project_5ea3b1b8e09946f1828bc80253fe0c00`; its existing result is
`job_d199219c069d46dca13744176034c5ce`. Open that project/job to play or download
the accepted artifact without another generation. No subsequent inference is
needed to inspect it. The public fixture used an original CC0 prompt; no generic
user prompt receives that license automatically.

Portable v5 contract evidence is
`artifacts/verification/recursive-20261120/contracts-v5.json`: 267 current
schema-validated roundtrips, 89 typed snapshots and 85 previous-consumer snapshots
per language. Kotlin JVM and Linux Swift checks are separate from native Android
or iOS SDK/device acceptance.

Native purge erases the worker's transient generated payload. The validated
project artifact remains available through its ordinary scoped preview and
download permissions. Browser diagnostics omit traces, page snapshots,
screenshots and service/session tokens; evidence retains metadata and hashes.

The completed main artifact also passes ordinary editor reuse without another
generation or upload. Alice saved revision 2 with a clip starting at 1,000 ms
for exactly 2,000 ms, then exported one MP4 for the existing fixed five-credit
CPU price. The exported video has 48 frames at 24 fps; both its H.264 video and
stereo 48 kHz AAC tracks decode to exactly two seconds. Source downloads before
and after match the original checksum, original provenance remains unchanged,
trim lineage is retained and derived expiry does not extend source retention.
The global inference-intent count remained unchanged. The separate 29-check
receipt is `artifacts/verification/video720/editor-reuse/20261120T145148Z/result.json`,
documented in that directory's `README.md`; the original generation receipt is
byte-identical. Verification-only `editor_reuse.py` is opt-in and refuses an
existing export intent; its observation/collection modes never submit another
export. This is CPU composition of an existing engineering output, not another
model generation or broader quality qualification.
