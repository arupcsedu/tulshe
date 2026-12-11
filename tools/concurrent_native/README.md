# Bounded native web concurrency verification

These are explicit engineering harnesses for a local Tulshe web/API instance on
`localhost:5173` and `localhost:8000`. They use the normal web client to submit
original CC0 prompts. They require a clean pinned Git checkout, private device
and clock inputs, a fresh read-only instance preflight, and a separately owned
NVML observation session. The existing general browser harness is unchanged.

The fixtures deliberately bind Alice's development workspace and the physical
GPU indices 0 and 4. They are bounded campaign reproductions, not a general load
driver. Configure real device UUIDs privately; the committed template contains
invalid placeholders. Never commit the resulting configuration or credentials.

`original_attempt/` preserves the exact first four-case source and its plan.
That invocation completed one video, then refused the first text job at its
final activity gate. Its second wave was never offered. Preserve its original
intents and results; do not replay it to continue that campaign.

`continuation/` contains a separate, explicitly approved one-pair source for the
original never-offered `wave2-video` and `wave2-text` definitions. Its preflight
requires 430 available credits, zero held credits, no unfinished work and healthy
services. Its own limit is two quotes, two jobs and 245 quoted credits; expected
cost is 225 video credits plus 20 text credits. Across the first actual attempt
and this continuation, the campaign limit is four quote POSTs, three job POSTs
and 470 credits. The unused original text quote remains preserved.

Both plans use native Kandinsky video at 1280×720, five seconds, ten inference
steps and seed 42. The text prompt contains 320 original short rows and caps
output at 512 tokens. About 4K input tokens is an estimate; authoritative usage
must come from the actual engine result. The original prompts and dataset are
dedicated under CC0-1.0.

Every quote/job dispatch has an fsynced before-send journal entry and a maximum
of one POST. There are no POST retries, credit grants, model preparations, job
cancellations or direct model calls. Unknown, accepted, refused and unoffered
operations remain separate in the evidence. Browser callback timestamps are
host observations, not server timing or TTFB. Offered-at latency includes the
deliberate activity wait; submitted-at latency is separate.

Before text Create, the harness requires the peer video to be accepted, still
processing, unfinished and nonterminal, with a canonical observation no older
than two seconds, plus a recent positive device 4 NVML utilization sample after
video submission. After the text job's before-send journal is fsynced, the
continuation permits at most ten seconds of read-only scoped video GET and NVML
observations. Only stale or idle observations may be retried. Terminal states,
malformed data, wrong identity/boot/device, and transport errors halt the
dispatch. Fresh peer and sample checks immediately precede the sole job POST.

The NVML observer samples utilization, memory, power and cumulative GPU energy
every 0.25 seconds, for at most 1800 seconds. Unsupported readings remain null.
It imports no CUDA or model APIs and uses the pinned energy helper's owned-child
cleanup. Its gate binds an owner, boot ID and exact UUIDs; a closed gate cannot
release another admission. Positive samples and overlapping request intervals
do not prove simultaneous kernels, exact per-request GPU time, per-request
energy, operating cost, quality, production reliability or an SLO.

## CPU checks

Run from the repository root with Node 22 and Python 3. No browser, native worker
or hardware sampler is started by these focused synthetic tests:

```bash
node --test tools/concurrent_native/original_attempt/test_concurrency_policy.mjs
node --test tools/concurrent_native/continuation/test_continuation_policy.mjs
python3 tools/concurrent_native/test_nvml_source.py
```

The browser imports `tools/performance_timing.mjs` only after checking SHA256
`7f5fcbb3d20eb145b88688452bdd6b96a22bc91a7abdb34f889e7a7694b917c7`.
The observer loads `tools/performance_energy.py` only after checking SHA256
`56fa3eb5aa51540e960247b7a0c0b87c731da1aa56f99166d5ccdb3cf441d74c`.
The existing web app's Playwright package supplies Chromium. Normal deployment,
model access and approved physical device availability remain prerequisites.

## Explicit one-pair invocation

The operator must reconcile the first invocation before using this continuation.
Create fresh owned 0700 evidence parents and 0600 input files. Set the variables
below to canonical paths and exact hashes for the current approved instance.
The preflight and same-boot Python/Node monotonic bracket are external read-only
evidence; the harness does not manufacture passing values.

Start exactly one observation session in its own terminal:

```bash
TULSHE_CONCURRENT_NVML_SAMPLE=1 "$TULSHE_PYTHON" \
  "$TULSHE_PROJECT_ROOT/tools/concurrent_native/nvml_activity.py" \
  --root "$TULSHE_PROJECT_ROOT" \
  --device-config "$TULSHE_DEVICE_CONFIG" \
  --device-config-sha256 "$TULSHE_DEVICE_CONFIG_SHA256" \
  --output "$TULSHE_SAMPLER_OUTPUT" --seconds 1800
```

Wait for its atomic `gate.json`. Run the web campaign once into a new output:

```bash
TULSHE_NATIVE_WEB_LOAD=1 \
TULSHE_CONCURRENT_MAIN_WEB_LOAD=MAIN_ALICE_ONE_PAIR_MAX245_AFTER_ORIGINAL \
TULSHE_CONCURRENT_PROJECT_ROOT="$TULSHE_PROJECT_ROOT" \
  "$TULSHE_NODE" \
  "$TULSHE_PROJECT_ROOT/tools/concurrent_native/continuation/performance_web_main.mjs" \
  --main-approval MAIN_ALICE_ONE_PAIR_MAX245_AFTER_ORIGINAL \
  --plan "$TULSHE_PROJECT_ROOT/tools/concurrent_native/continuation/plan.json" \
  --output "$TULSHE_BROWSER_OUTPUT" --parallel 2 \
  --web http://localhost:5173 --api-origin http://localhost:8000 \
  --asset-origin http://127.0.0.1:8000 \
  --expected-head "$TULSHE_EXPECTED_HEAD" \
  --clock-proof "$TULSHE_CLOCK_PROOF" \
  --device-config "$TULSHE_DEVICE_CONFIG" \
  --device-config-sha256 "$TULSHE_DEVICE_CONFIG_SHA256" \
  --gate "$TULSHE_SAMPLER_OUTPUT/gate.json" \
  --main-preflight "$TULSHE_MAIN_PREFLIGHT" \
  --main-preflight-sha256 "$TULSHE_MAIN_PREFLIGHT_SHA256"
```

Keep the original `input.json`, `raw.json`, case intents, dispatch journal,
sampler manifests and samples private. Signed downloaded assets are byte/hash
checked. Close only this observer using its owned process signal, or its private
`stop` file containing the exact session owner. Completion and accounting require
separate read-only SQL/ledger and CPU media verification; source-only tests and
sampler observations cannot replace those checks.
