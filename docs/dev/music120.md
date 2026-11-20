# Fixed 120-second native music engineering profile

The web client now supports an explicit two-minute ACE-Step profile. Two actual
120-second outputs passed playback, download, full decode, accounting and cleanup
checks on November 20, 2026. An existing 23 MB output also passed a CPU editor
export without reupload or another model call. This is a local engineering
profile; human quality and production performance remain unqualified.

## Public contract

| Field | Value |
| --- | --- |
| Capability | `song-acestep15-120` |
| Route | `native-acestep-music-120` |
| Release | `acestep15-turbo-19671f40-native-120-v1` |
| Duration / steps | Fixed 120 seconds / 8 diffusion steps |
| Language / conditioning | ASCII English prompt, optional original lyrics and style |
| Text limits | Combined prompt and style 500 characters; lyrics 4,096 characters |
| Other parameters | Seed 0–2,147,483,647, default 42; BPM 30–300, default 120 |
| Output | WAV, PCM16, 48,000 Hz, stereo; maximum 23,040,044 bytes |
| Acceptance | Full strict decode; actual duration at least 119.9 and at most 120 seconds |
| Execution budget / pool | 600 seconds / `gpu-media` on physical GPU4 |
| Price | 100 provisional engineering credits, introduced at `price_2026_11_v4`; unchanged in current `price_2026_11_v5` |
| Eligibility | Creator plan or higher; workspace allowance can fund the native route |
| Routing | Explicit selection; `auto_eligible:false`, `qualified:false` |

Source defaults keep `TULSHE_MUSIC_120_ENABLED` off. The reviewed local runtime
explicitly enables it in private service configuration. Capability fixtures may
request `include_disabled=True` with supplied health metadata; generating contract
fixtures does not enable the route or contact a model. The separate 60-second
capability remains 50 credits with its existing model, duration, steps and runtime
configuration. Accepted older pricebook envelopes retain their recorded caps.

## Frozen pins

| Component | Pin |
| --- | --- |
| Model | `ACE-Step/Ace-Step1.5` |
| Checkpoint revision | `19671f406d603126926c1b7e2adc169acbcade22` |
| Checkpoint digest | `70e07c353fbbfe2bc5b62743c8cee48a11c530d55765e52d746dbf9dba17c106` |
| Upstream source revision | `ca1e85fe9430179831e6bc6be790c332190a3866` |
| New runtime image | `sha256:f8d43e84032dfae06ed5a43d625446d2da0625c211665836d0403dc4c5932c20` |
| Adapter digest | `1ca5b0f543f63070536491688e3f663334061c461348427adc8f65494c25c36e` |
| Unchanged 60-second base image | `sha256:940559207c273584914403c08a3cd90d4d00ce8211db85c6c0baa3acff21841b` |
| Isolated decoder image | `sha256:036541449bce52ee2c5243deb1314fd1d3bbf91f8adcbbbb9fd712b78eaab7ff` |

The source-only image adds new modules under `/opt/tulshe` to the exact existing
60-second image. It uses the same read-only checkpoint snapshot and performs no
model download. CPU-only import and full checkpoint digest gates precede startup.
The first packaging attempt targeted the wrong import directory and failed its
CPU import gate before any model invocation. Its receipt and retained image are
recorded in `build-history.json`; the corrected build above passed.

## Runtime controls

`infra/gpu/music120_runtime.py` owns the new `tulshe-music-120-gpu4` container,
internal `tulshe-music-120-private` network and loopback proxy on port 18111.
Private state resides under `.data/music120-runtime/`; `runtime.json` and
`service.token` are mode 0600. `TULSHE_MUSIC_120_RUNTIME_FILE` can select a trusted
private configuration file. Never publish token files or full container
environment/command dumps.

The cell runs as the existing nonroot media user with a read-only root, dropped
capabilities, no new privileges, bounded CPU/RAM/PIDs and only scoped mounts.
Only its state and the shared GPU4 mutex directory are writable. Its private API
requires authentication, validates workspace ownership and preserves ambiguous
submission semantics: one inference submission, followed by status checks rather
than inference retries.

Startup requires a coordinated drained media pool, no active music training
verification, an unlocked shared device and no device poison fence. It verifies
the exact old cell identity and configuration, requires 12 GiB free before loading
the additional cell and guards a 2 GiB free floor during startup. The generator
checks cancellation and the 2 GiB live free-memory floor before every denoiser
forward. Existing shared GPU4 locking, CUDA drain and persistent fault fencing
remain in effect. It refuses an existing new cell instead of replacing or
replaying it. Startup alone leaves the public capability disabled.

Run commands from the project root. These are maintenance commands, not automatic
recovery instructions for an already running cell:

```sh
.venv/bin/python infra/gpu/music120_runtime.py build
.venv/bin/python infra/gpu/music120_runtime.py start --maintenance-confirmed
```

Do not start while other GPU4 work is active. Do not clear a device fence or stop
an unrelated container to force startup. Coordinate public flag changes and
API/worker reloads with accepted jobs and pending cleanup.

## Verification receipts

Evidence lives under
[`artifacts/verification/media-envelopes/music120/`](../../artifacts/verification/media-envelopes/music120/):

- `build.json`, `startup.json`, `build-history.json`: exact source/image/checkpoint
  receipts and CPU packaging history. Startup took 24.953 seconds, including a
  reported 5.034-second model load; no generation was requested by startup.
- `isolation.json`: all 22 live authentication, device, isolation and pin checks
  passed; the old 60-second image and complete configuration remained unchanged.
- `actual-web.json`: two real Chromium jobs, one instrumental and one original
  lyric fixture, each 120.000 seconds, 23,040,044 bytes and full PCM16 stereo
  decode. Each used one Create, one inference intent, one outbox attempt and one
  100-credit settlement, then acknowledged native payload purge. Both played to
  the end at normal speed and downloaded with matching SHA-256. Global financial
  reconciliation and pending-purge counts were zero at the audit.
- `editor-reuse.json`: one five-second CPU WAV export from the existing
  23,040,044-byte generated source, starting at one second. All 960,000 PCM bytes
  matched the original excerpt. There was one five-credit settlement, no source
  reupload, no new inference intent and no original-source mutation. The initial
  browser fixture's exact-label selector timeout is retained separately; it
  admitted no export and was fixed by selecting the associated combobox.

The native generation wall times were 4.339 and 3.461 seconds, with eight actual
denoiser forward checks each. These exclude queueing, validation, transfer and
playback. Shared-device telemetry began after the first generation; its sampled
46,161 MiB peak therefore does not establish the first job's device peak. The
per-forward headroom receipts are separate. Kernel GPU-seconds and measured
delivered cost are unmeasured (`null`).

The verification collectors only read existing outputs and canonical state:

```sh
.venv/bin/python tests/verification/media_envelopes/collect_music120.py
.venv/bin/python tests/verification/media_envelopes/collect_music120_editor.py
```

The opt-in browser specs `backend-music120.spec.ts` and
`backend-music120-editor.spec.ts` are skipped by default. Re-running the first
would create new model work and require a separately bounded execution plan;
re-running the editor spec would create another export. Use the collectors for
retained-proof checks. Private WAV files and raw browser traces remain under
`.data/music120-proof/` and are excluded from Git.

Two successful outputs establish this bounded implementation check. They do not
establish a 120-second P95, production yield, lyric intelligibility/order,
human listening quality, Bengali support, safety evaluation, fleet acceptance or
production pricing. The separate 200-job warm 60-second technical cohort does not
qualify this new 120-second release.

## Rollback

Disable `TULSHE_MUSIC_120_ENABLED` in the owned private service configuration and
coordinate API/worker reloads so no new 120-second quote/admission is offered.
Drain accepted jobs through their recorded route and maximum; wait for settlement
and private purge acknowledgments. Then stop only the owned new cell and its
identity-checked proxy if removal is required. Retain its image, private receipts
and state for diagnosis. Keep the canonical 60-second cell and configuration.
Do not reroute accepted work, retry an ambiguous inference or clear a CUDA poison
fence as part of rollback.
