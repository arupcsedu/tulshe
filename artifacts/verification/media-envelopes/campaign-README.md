# Warm60-second native music technical campaign

A frozen cohort of **200 public API jobs** completed on the unchanged ACE-Step1.5
GPU4 runtime:100 instrumental and100 original-English-lyrics outputs. Captions,
instruments,tempo and seeds vary; the lyrical half reuses the same original CC0
lyric fixture. Offered concurrency is one,with the other model cells resident.
No model/inference attempt was retried and no paid provider or purchase was used.

| Measurement | Actual result |
| --- | --- |
| Planned / admitted / technically valid |200 /200 /200 |
| Failed /partial /cancelled /timed out /not admitted |0 /0 /0 /0 /0 |
| Unique retained output SHA256 values |200 |
| Artifact contract |60s stereo48kHz PCM16 WAV,unchanged8 steps |
| Wilson95% technical-yield interval |98.1155%–100% |
| Warm admission-to-terminal client P50 /P95 /maximum |3.8396s /4.4477s /4.7242s |
| Total campaign elapsed |997.387s |
| Requested audio /engineering credits |12,000s /10,000 |
| Sampler GPU4 device peak /minimum free |39,143MiB /42,010MiB |
| Final synthetic wallet available /held |0 /0 |

The predeclared limits were200 submission intents,12,000 requested audio seconds,
10,000 engineering credits and1,800 wall seconds. Admission would stop at28minutes
to leave a cleanup tail. All200 finished in this run; no remaining sample was
silently omitted. The original synthetic grant was an auditable balanced
engineering fixture,not fiat revenue.

Every output passed canonical validation,downloaded size/SHA256,complete independent
PCM reading and a fresh full decode in the exact pinned offline decoder. An
independent audit rechecked all200 accepted input/model/seed/step bindings,retained
file hashes,one outbox attempt,one settlement journal,cleared execution leases and
completed runtime purge. All200 output hashes are distinct. Actual generation
wall time and Torch peak allocations remain per manifest; kernel GPU-seconds and
landed cost remain unknown.

The driver-end snapshot recorded the last three purge acknowledgments pending.
Those durable acknowledgments completed normally16.7–26.1seconds after their
terminal states. The original snapshot is preserved; the later read-only audit
and dated cleanup follow-up confirm all200 purges done,zero pending global purges,
zero held credits and balanced journals. No output or financial outcome was
retroactively reclassified.

This passes the **bounded warm-cohort technical-yield threshold** with a Wilson
lower bound above98%,and the observed latency values are below100seconds. A
Wilson interval is conditional on an IID/binomial Bernoulli-trial model.
Independence and identical distribution for a production population were not
established. Frozen benign requests and correlated/shared-host failures do not
establish a representative production population. CPU/web
CI overlapped part of the observed shared-host run. No human lyric ordering,
intelligibility,Bengali,blind promotion,safety,production-like peak/failure capacity
or cost qualification follows. Existing models stay `qualified:false`.

The main API/workers were kept running while separately owned candidate source
was in flight; these results measure the unchanged native/runtime path and are
not relabelled as end-to-end verification of a later application reload.

Evidence:

- [Frozen plan](campaign-plan.json).
- [Original complete driver record](campaign.json),including the initial pending purges.
- [Independent full cohort audit](campaign-independent.json).
- [Final cleanup observation](campaign-final-cleanup.json).
- [Explicit IID/binomial qualification limits](campaign-qualification.json).

Private WAVs,original event log and device samples remain under
`.data/media-envelopes/campaign/`; large audio bytes are not committed. The driver
`tests/verification/media_envelopes/campaign.py` prints a zero-call plan by default;
`--run` is a deliberately guarded one-campaign action and refuses an existing
execution marker. Its nine CPU-only tests cover hard caps and statistical
accounting. The no-generation audit command is:

```sh
.venv/bin/python tests/verification/media_envelopes/verify_campaign.py
```
