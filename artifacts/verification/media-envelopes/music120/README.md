# Two-minute native music proof

Two actual public Chromium outputs passed on November 20, 2026: fixed 120 seconds,
eight diffusion steps, English original fixtures, 48 kHz stereo PCM16 and
23,040,044 bytes each. Both played fully at normal speed and downloaded with
matching SHA-256. `actual-web.json` records independent complete decode, exact
accepted pins, one inference intent/outbox/100-credit settlement per job,
acknowledged private purge and zero final financial drift/holds.

`editor-reuse.json` independently verifies one CPU-only five-second WAV excerpt
from the existing 23 MB source: exact original PCM at a one-second offset, download
SHA, one five-credit settlement, no large source upload and no new model call.
The first fixture selector timeout occurred before export admission and remains
in the private browser report; the corrected combobox selector passed.

`build.json`, `startup.json`, `isolation.json` and `build-history.json` preserve the
source-only image, full checkpoint gate, CPU packaging failure/correction,
authenticated startup and 22 successful isolation/pin checks. The old 60-second
cell's exact image and configuration were preserved.

Raw WAVs, service credentials, traces and device sample lines are private under
`.data/music120-proof/` and `.data/music120-runtime/`. Public receipts contain
hashes and bounded synthetic proof metadata, not credentials or audio bytes.
Read-only collectors under `tests/verification/media_envelopes/` can recheck the
retained outputs without model calls. Opt-in browser generation specs admit work
and are not part of default CPU CI.

Native generation wall time was 4.339 / 3.461 seconds. Device telemetry began after
the first generation; its 46,161 MiB sampled peak is shared-device evidence with
incomplete first-generation coverage. Kernel GPU-seconds and measured delivered
cost remain null. This two-case local engineering proof does not qualify human
lyric intelligibility/order, Bengali, quality, safety, production P95/yield or a
fleet release. The separate 200-case 60-second cohort does not qualify this new
profile. See [`docs/dev/music120.md`](../../../../docs/dev/music120.md) for exact
pins, limits and rollback.
