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
