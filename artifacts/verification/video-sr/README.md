# Bounded video super-resolution engineering qualification

This packet tests the documented 768×432 base → 2× SR → CPU Lanczos 1280×720 route. It does not claim native 720p generation, production availability, visual quality approval, or 1080p/6-second support. Public application capabilities remain unchanged.

## Original run: failed at the fixed allocation limit

`actual-20261120/result.json` and its two executed source files are immutable. The one admitted chain completed all 10 base transformer evaluations and the first tile's two compiled SR evaluations, then failed in the first SR VAE decoder RMSNorm. No finished 720p file was produced. No generation retry occurred.

The error requested 6.00GiB while reporting 17.37GiB allocated and 10.02GiB reserved-unused under the 28GiB process limit. The device still had 7.46GiB free. These figures do not establish a hardware capacity failure: the native allocator limit includes reserved memory, and the failed process did not save a fragmentation snapshot. Exact allocator and decoder source inspection is recorded in `allocator-analysis/`.

The 178.919-second maintenance window retained all 11 native cells with identical configurations, restored the previous model controls, confirmed CUDA drain and removed the exact candidate. No device fence remained. `independent-review.json` contains the separate closure check. The actual telemetry and partial counters are in the original receipt; no partial-frame or audio preservation claim is made for an interrupted chain.

## Separately authorized allocator experiment

The new profile is `base-sr-upscaled720-native-expandable-v1`. It adds only `PYTORCH_ALLOC_CONF=expandable_segments:True` to the launch environment, requires the native allocator and parsed expandable setting, and explicitly keeps CUDA graph capture off. Compiled Flex/NABLA remains mandatory, with a guard that aborts before a dense eager fallback.

The source binds the exact experimental mode into the request. New receipts archive the changed controller/worker, reused host helper sources, and verified hashes of the original failed receipt and sources. No precision, model, geometry, steps, tiling, audio, or decoder chunking changes are permitted. Only one additional chain is authorized, after fresh CPU compatibility and independent guards; a failure ends same-preset GPU retries.

The new strict CPU proof is `cpu-allocator-20261120/result.json`:15.081 seconds, exit0, exact frozen worker/controller, all component/loading/scheduler/isolation checks passed, no CUDA initialized and zero generation chains. Independent review passed126 tests; the owned tests passed35, for161 distinct CPU tests. `allocator-independent-review.json` verifies identical model invocation ASTs and exactly one changed launch environment variable. The single authorized GPU chain passed. `allocator-20261120/result.json` records289.955 seconds total and272.216 seconds worker time,10 base and12 SR evaluations across six tiles. Peak Torch allocation was26,941,067,264 bytes and reservation29,802,627,072 bytes, below the28GiB cap. All482 physical-device samples stayed above2GiB headroom (minimum7533MiB). The allocator reported zero OOMs and88 internal allocation retries; those are allocator operations, not additional model-generation attempts.

`allocator-20261120/sample-upscaled720.mp4` is the verified1,814,767-byte result (SHA256 `1452e50051d9407ab17a0f92b3725a3e4c39b57b7a278fc81449a6a4b5e133a4`). The full offline decoder accepted1280×720,121 H.264 frames at24fps,5.041667 seconds video and5.061995 seconds44100Hz stereo AAC. Source/base/SR/final hashes and dtype/shape/audio provenance appear in the receipt and `allocator-summary.json`. All11 native configurations and prior controls were restored; CUDA drain was confirmed, the candidate was removed and no fence remained.

This demonstrates one successful allocator-profile engineering chain. It does not establish production reliability or quality. The original result remains failed and immutable; `index.json` points to both experiments separately. No further GPU call is planned.

## Fixed envelope and provenance

- Same immutable image `sha256:e3786343524994ac89040b248ff381d6ca711918c527ae750e0a9fc2e1c00649`; no dependency installation or runtime image changes.
- Base revision `4c487e8b4aeeb9059e5a77905aa2ddb59ec28f81`; SR revision `3d6672923a4dfcd387961864654e123dd53b8ee4`. Full tensor byte/hash verification occurs before launch.
- Original CC0 sailboat prompt, BF16, seed42, 121 frames, 24fps, base10 steps, SR2 steps per each of six tiles, generated base audio retained for a completed result.
- GPU4 only; 28GiB per-process Torch limit, at least34GiB free before admission and2GiB live headroom. Cooperatively cancel at825s, force at850s, and require total maintenance/cleanup/control restoration within900s.
- All11 existing native cells stay running. Owned model admission is paused/drained under the common maintenance/device fences; prior controls are restored only with matching ownership.
- Offline network, nonroot/read-only container, exact scoped model/source/request mounts, private caches, no project database or signing keys in the candidate. A durable attempt marker prevents replay. Unconfirmed CUDA drain preserves a device fence.
- Successful output must pass full offline decoding, exact121-frame H.264 geometry and AAC sample-rate/stereo/duration checks, SHA/size checks, and base/SR/final-frame plus source-audio hashes. GPU kernel seconds remain null.

## Staging and CPU evidence

`staging/receipt.json` records anonymous public MIT SR staging: three tensors,17,451,303,820 bytes, exact SHA/size verification,156.248 seconds, zero retries. No additional download is used for the allocator experiment.

`cpu-20261120-frozen/result.json` is the original current-worker strict CPU compatibility proof: all SR components loaded with no missing, unexpected, mismatched or error keys; the pinned two-evaluation scheduler and geometry matched, no CUDA initialized and zero generation chains. Earlier unsuccessful CPU setup receipts remain preserved. `codec-20261120-bounded/` independently verifies the pinned encoder/audio conversion and full decoder with synthetic frames; this is a codec check, not model output or a substitute for the failed actual chain.
