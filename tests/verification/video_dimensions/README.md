This opt-in canary uses the existing main web/API (`localhost:5173/8000`), Alice
in `workspace_alpha`, and one new identifiable fictional studio-scene chat.
It verifies all six published dimension controls, then creates at most one
1-second LTX 720p portrait video. It requires the deployed v2 release and exact
runtime, adapter and checkpoint pins supplied by the coordinator.

The maximum budget is 120 planner credits plus 225 video credits, funded by
existing credits. It never grants credits, starts services, downloads weights,
uses customer assets or retries a paid intent. A durable intent precedes each
paid click; duplicate browser mutation requests are blocked. Browser traffic is
restricted to the two main local origins. The fictional creative plan must
contain no external sources or factual claims.

The actual quote response is intercepted and checked against the 225-credit
price, exact release/image/checkpoint/adapter pins and all seven normalized
parameters before the UI receives it. Job admission is blocked until that
specific quote passes the gate.

After deployment and native qualification, the coordinator can run:

```bash
.venv/bin/python tests/verification/video_dimensions/main_canary.py --smoke \
  --expected-image sha256:EXACT_DEPLOYED_IMAGE \
  --expected-checkpoint EXACT_CHECKPOINT_SHA256 --expected-adapter EXACT_ADAPTER_SHA256
```

Replace `--smoke` with `--run` for the single paid canary. Both modes require
actual pins. The smoke mode creates no chat, plan, quote or job. If interrupted
after paid intent, preserve its private state; use `--observe-only .data/video-dimensions-main-canary/RUN`
only after the original job acknowledgement is retained. A lost acknowledgement
requires read-only canonical recovery by the coordinator, never a repeat click.

The private run folder retains raw receipts, browser progress/playback evidence,
budget reconciliation and the checksum-verified MP4. The coordinator must also
perform an independent confined decode confirming 720×1280, 24 frames at 24fps,
one second, and audit the canonical single inference intent, planner budget,
settlement and cleanup. Browser success alone does not mark those checks passed.
