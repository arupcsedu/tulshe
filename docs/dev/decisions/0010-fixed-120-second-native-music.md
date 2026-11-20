# ADR 0010: Separate fixed 120-second native music profile

Status: accepted for local backend/web engineering verification.

The existing ACE-Step native route declares a maximum of 60 seconds. Raising that
limit in place would change an already pinned model envelope, its accepted quotes
and its validation assumptions. Add a separate explicit 120-second release,
`acestep15-turbo-19671f40-native-120-v1`, with capability
`song-acestep15-120` and route `native-acestep-music-120`.

Keep the existing checkpoint and eight diffusion steps. The new public parameters
fix duration at 120 seconds and retain bounded English ASCII prompt, lyric, style,
seed and tempo inputs. Require full decoded PCM16 stereo output at 48 kHz, at
least 119.9 seconds and at most 120 seconds / 23,040,044 bytes. Retain a 600-second
execution ceiling and the shared physical GPU4 admission pool.

Publish the new SKU at 100 provisional local engineering credits under
`price_2026_11_v4`, available explicitly to Creator and higher plans. Native
workspace allowance remains eligible funding. Keep the old 60-second SKU at
50 credits, preserve accepted older pricebook envelopes, exclude the new profile
from Auto and retain `qualified:false`. Its source feature flag is off by default;
the reviewed local runtime enables it explicitly for bounded verification.

Build a separate immutable source-only runtime from the exact existing media
image. Do not replace the old cell, weights or configuration. Require CPU import
and checkpoint gates, private authentication and exact image/adapter/release pins.
Use the established GPU4 mutex, cancellation, CUDA drain and fault fence; check a
2 GiB live free-memory floor before every denoiser forward. A single durable
inference intent governs submission, followed by canonical validation, exactly-once
settlement and acknowledged private payload cleanup.

Two actual public web jobs each produced a complete 120-second WAV, played at
normal speed and downloaded with verified SHA-256. Independent decode and ledger
audits passed. A five-second CPU editor export reused the 23 MB generated asset
directly and preserved its exact PCM excerpt without another model call. Runtime
pins, controls, receipts and rollback are documented in
[`../music120.md`](../music120.md).

These observations accept the local implementation envelope. Two samples do not
qualify lyric quality, Bengali, production P95/yield, safety, delivered cost or a
fleet release. The earlier 60-second cohort applies only to its recorded release.
Rollback disables new admissions, drains accepted work and purges, then removes
only the owned new cell if required; it never silently changes an accepted route
or replays inference.
