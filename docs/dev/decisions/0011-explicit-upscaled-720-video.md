# ADR0011 — Explicit upscaled720p engineering video

Date:2026-11-20. Status: local engineering profile; production qualification open.

The brief requests fast five-second720p video and a larger quality preset. The
installed Kandinsky base checkpoint documents SD generation. Accepting larger
dimensions in a library does not establish a supported native720p preset. Its
separate public super-resolution checkpoint provides a supported upscaling path.

Expose a separate explicit `video-kandinsky720` capability on
`native-kandinsky-video-720`. Keep the existing SD route and its immutable cell.
The new profile fixes121 frames at24fps:768×432 base generation with generated
audio, ten base steps, two SR steps per tile across six tiles,1536×864 SR output,
then CPU Lanczos downsampling to1280×720. Seed42 is fixed. The composite checkpoint
digest binds both exact component manifests; the adapter and runtime image have
separate pins. User prompts are bounded384-byte ASCII descriptions, retain their
own rights, and are excluded from training. The public adapter does not import a
qualifier fixture or assign CC0 rights to a user's prompt.

The source defaults off, is never selected by Auto, and remains
`qualified:false`. Creator and higher plans can explicitly choose it for225
provisional first-party engineering credits under `price_2026_11_v5`, using
eligible allowance credits. Existing SKU amounts remain unchanged. The UI labels
the output as upscaled720p and displays the fixed envelope and900-second execution
bound. It rejects unsupported source files before admission.

One durable inference intent permits one base-plus-SR chain. The parent loads no
model or CUDA context. An isolated child inherits the physical GPU lock and uses
the qualified native expandable allocator, a28GiB per-process Torch cap and
headroom guards. Cancellation and deadlines terminate the owned child; an absent
clean drain receipt preserves a persistent device fence. Native payload deletion
must finish before cleanup acknowledges success. Canonical output is fully
decoded in the separate codec sandbox before encrypted publication and settlement.

The initial capped-memory failure and the successful allocator-only qualification
are preserved in [the SR evidence](../../../artifacts/verification/video-sr/README.md).
The public app adapter requires its own source-bound web canary. A successful
engineering output establishes neither native720 generation nor P95 latency,
visual quality, production yield, measured delivered cost, six-second output or
1080p eligibility. Those remain separate acceptance work.
