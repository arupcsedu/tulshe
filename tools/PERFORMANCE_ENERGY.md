# Guarded GPU energy observations

This opt-in tool observes only physical NVML indices0 and4, requires their exact immutable UUIDs, and never imports CUDA or models. Root supplies identities from an independently reviewed host observation. No hardware is queried at import or without opt-in.

```sh
TULSHE_NATIVE_ENERGY_SAMPLE=1 .venv/bin/python tools/performance_energy.py \
  --output .data/PRIVATE-EXISTING-PARENT/new-energy-session \
  --gpu0-uuid GPU-REPLACE-EXACT-UUID --gpu4-uuid GPU-REPLACE-EXACT-UUID \
  --seconds 1800 --interval 0.5 --max-gap-seconds 2
```

The parent must already be owned/private0700; the session is new0700 and files0600. Stop with SIGINT/SIGTERM or create a private regular0600 `stop` file inside that exact session. Do not reuse a session directory. Runtime maximum7200seconds and20000samples per GPU are checked before probing. A separate owned CPU observer bounds native NVML calls; it is the only child process this tool terminates on timeout. It performs no CUDA work.

`samples.ndjson` retains private UUID/boot identity, read brackets, host monotonic/wall observations, raw NVML status codes, cumulative millijoules and sampled milliwatts. `manifest.json` records status, source/sample hashes, planned/observed windows, errors, reset/unsupported/identity/gap statuses and two distinct measurements: cumulative-counter delta and sampled-power trapezoids. Null means unavailable; neither method fills missing values with zero. Counter result requires the same observed boot/device, nondecreasing successful counters and bounded sample gaps. The tool cannot exclude every reset occurring unseen between successful observations. Power integration never extrapolates beyond retained samples. Wall-clock adjustments are disclosed; monotonic time remains the measurement axis.

These are GPU electrical observations for the entire sampling window, including idle and unrelated work. They are not per-request or per-process attribution, kernel time, node electricity, cooling/PUE, an invoice, actual cost, or economic/production qualification. Public stdout contains only counts/status/hash metadata, with UUIDs and boot IDs retained privately. Never publish the raw session without a separate whitelist projection.

Injected tests do not load NVML:

```sh
.venv/bin/python -m pytest -q tools/test_performance_energy.py
```
