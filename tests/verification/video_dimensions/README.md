## CPU decoder preflight

Run this check before native video qualification. It uses the existing pinned
CPU decoder and broker to create six synthetic blue-video/tone inputs, validate
their 25-frame native geometry, apply the exact production crop and audio trim,
and fully decode the six 24-frame outputs. Four additional controls compare the
plain and explicit crop-anchor recipes. This catches a running broker that
reports ready but still holds an older recipe schema in memory.

From a normal project checkout:

```bash
.venv/bin/python tests/verification/video_dimensions/decode_preflight.py \
  --output /absolute/project/.data/decode-preflight-NEW
```

The default broker directory and decoder pin are under the current checkout's
`.data`. When using a separate worktree, select the existing installation
explicitly:

```bash
.venv/bin/python tests/verification/video_dimensions/decode_preflight.py \
  --broker-directory /absolute/installation/.data/conditioned-runtime/broker \
  --decoder-runtime /absolute/installation/.data/decode-runtime.json \
  --output /absolute/installation/.data/decode-preflight-NEW
```

All paths must be absolute and canonical. The output directory must be new and
its parent must exist. The broker directory must be owned by the current user
and private (`0700`), with its existing owned `token` file (`0600`) and
`broker.sock` Unix socket. The pinned decoder image must already be cached;
the tool never builds or downloads it. The broker itself must already be running.

An existing `pid` record is checked against the current owned process identity.
An optional private `owner.json` may bind `pid`, `start_ticks` and
`source_sha256`; it is checked when present. The legacy name `ownership.json`
is also accepted. If both files exist, their JSON contents must agree. A fresh
installation does not need these optional records. Observed source hashes alone do not establish which
schema an older process loaded, so the real broker transcodes determine success.

The tool clears inherited application, provider, proxy and database settings,
sets empty CUDA visibility and `NVIDIA_VISIBLE_DEVICES=void`, and never loads an
application environment file. It makes no model, database or provider calls,
does not restart services, and performs no GPU activation. Only nonce-owned,
confined CPU decoder containers are used. Public stdout contains only the pass
status, counts and private result path.

Each run retains its synthetic MP4s and full per-step receipts in a private
directory, including failures. It returns zero only after all six format
controls and four filter controls pass while the broker identity stays stable.
Inspect `result.json` on failure; after approved maintenance, use a different new
output directory. Passing establishes CPU decoding and broker compatibility;
native GPU generation and media quality still require separate qualification.

## Main web canaries

This opt-in canary uses the existing main web/API (`localhost:5173/8000`), Alice
in `workspace_alpha`, and one new identifiable fictional studio-scene chat.
Each selected-capability run verifies all six published dimension controls, then
creates at most one 1-second video: LTX 720p portrait by default, or WAN 1080p
landscape with `--capability video-wan22`. Each capability accepts only its
reviewed v2 release and exact runtime, adapter and checkpoint pins supplied by
the coordinator. The two original prompts are CC0 fictional studio scenes.

The maximum budget per capability is 120 planner credits plus 225 video credits,
funded by existing credits: two browser video jobs and at most 690 credits in
total. A global runner lock prevents concurrent runs; a retained original paid
intent blocks another fresh run of the same capability. It never grants credits,
downloads weights, uses customer assets or retries a paid intent. A durable
intent precedes each paid click; duplicate browser mutation requests are blocked. Browser traffic is
restricted to the two main local origins. The fictional creative plan must
contain no external sources or factual claims.

The actual quote response is intercepted and checked against the 225-credit
price, exact release/image/checkpoint/adapter pins and all seven normalized
parameters before the UI receives it. Job admission is blocked until that
specific quote passes the gate.

A cold model must have a preparation descriptor accepted by the application's
current `canPrepare` policy. After the scene proposal is approved, the canary
allows exactly one idempotent model-preparation POST for that selected capability.
Its original receipt and read-only status updates are retained; generation and
reserved credits must both remain zero. The preparation POST is blocked before
the approved generation intent. The canary performs no direct service lifecycle
operations and never restores preparation permission during observation.

After deployment and native qualification, the coordinator can run:

```bash
.venv/bin/python tests/verification/video_dimensions/main_canary.py --smoke \
  --expected-image sha256:EXACT_DEPLOYED_IMAGE \
  --expected-checkpoint EXACT_CHECKPOINT_SHA256 --expected-adapter EXACT_ADAPTER_SHA256

.venv/bin/python tests/verification/video_dimensions/main_canary.py --smoke \
  --capability video-wan22 --expected-image sha256:EXACT_WAN_IMAGE \
  --expected-checkpoint EXACT_WAN_CHECKPOINT_SHA256 --expected-adapter EXACT_WAN_ADAPTER_SHA256
```

Replace `--smoke` with `--run` for one paid canary per capability, after the
coordinator records the bounded two-job campaign intent. First finish the native
12-format matrix, then the LTX web run, then the WAN web run from its published
cold state. The coordinator restores LTX after the WAN native artifact is purged.
The canary does not perform that restoration. Both modes require actual pins.
The smoke mode creates no chat, plan, quote, preparation or job. If interrupted
after paid intent, preserve its private state; use `--observe-only .data/video-dimensions-main-canary/RUN`
only after the original job acknowledgement is retained. Observation takes the
capability, input and pins from the original state; CLI overrides cannot change
that original identity. A lost acknowledgement
requires read-only canonical recovery by the coordinator, never a repeat click.

The private run folder retains raw receipts, browser progress/playback evidence,
budget reconciliation and the checksum-verified MP4. The coordinator must also
perform an independent confined decode confirming the selected 720×1280 or
1920×1080 geometry, 24 frames at 24fps, one second, and audit the canonical single inference intent, planner budget,
settlement and cleanup. Browser success alone does not mark those checks passed.
