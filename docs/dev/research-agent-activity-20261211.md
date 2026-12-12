# Research Auto, visible activity and media preparation — December 11, 2026

The reported Research Auto attempt selected the frozen fictional corpus even
though live research was enabled. The server now selects the existing live
English Wikipedia profile. Simple and Standard use Brief; Advanced uses Deep
when entitled and discloses a Brief fallback otherwise. Preview and quote share
the same destination, price, source scope and data-handling terms. See
[ADR0028](decisions/0028-live-research-auto.md), which supersedes the earlier
explicit-only restriction in ADR0005.

The question, limited to 512 characters, goes to English Wikipedia. The report
contains captured summaries, source attribution and bounded citation checks.
It does not provide arbitrary-web search, independent corroboration or model
synthesis. Existing source, attempt, publication, license and retention rules
still apply. On the two-A100 installation, unavailable live research produces
an unavailable result rather than silently selecting a fictional corpus.
Attached workspace files keep their separate local research route.

The reviewed NASA/National Weather Service collection has five literal pages.
It remains an explicit option, alongside separately gated model-assisted
research. Those five pages are not presented as general web coverage.

## Reported agent activity

Text, research and media jobs can retain bounded plans, action states, tool
names, evidence references and concise decision summaries. These records report
actual accepted dispatch intents, attempt reservations, returned usage and
publication checks. A reserved search/page budget is not reported as a successful
retrieval. Citation checks do not claim semantic entailment or complete coverage.
Private model reasoning and raw tool output are excluded from the closed schema.

Activity shares the job's durable event cursor. Reconnects reload the canonical
snapshot and resume the original stream; a page reload does not create a new
generation request. Snapshots keep the latest state of at most 64 distinct
steps, while retained SSE history preserves their sequence. Older responses and
duplicate events cannot reopen a terminal job or overwrite newer activity.

Required-safety deployments withhold intermediate activity until an output is
published. Held, failed, cancelled, expired or withdrawn content is hidden from
job snapshots, event replay and account exports. A fresh approved release of the
same held result can reveal its completed activity without another inference.
Activity follows the same workspace access and retention boundaries as output;
malformed records and private extra fields are not rendered or exported.

## Grounded media planning and model selection

A separate **rule-based** media planner checks cues in the accepted prompt/style,
lyrics presence, fixed controls and supplied reference roles. Its model-call
count is **zero**. Cues retain original text spans, including negations; missing
details stay unspecified. It does not inspect uploaded images/audio, understand
their contents, evaluate lip-sync, invent a scene or rewrite the generation
input. Its activity summary reports cue categories and checks without copying
the full prompt, lyrics, consent evidence or private paths.

Native model pickers show compatible ready models and reviewed cold profiles
that can be prepared. Development fixtures, unavailable unsupported profiles and
incompatible tasks are removed from that list on the two-A100 deployment.
Explicit-only reference, private and provider lanes remain explicit. An accepted
quote keeps its original model identity, inputs and terms even if the displayed
list later changes.

## Explicit WAN S2V and the LTX dependency

The installed [Wan2.2 S2V](https://huggingface.co/Wan-AI/Wan2.2-S2V-14B/tree/dab4e9c55bbe4c8c4d03db1c2c98c7f0ac9c454b) performer cell belongs to physical GPU **4**, controller
profile `wan`. Its exact capability is `video-wan22-performer`, with cold profile
`wan22-performer-v1`; it is an explicit choice. It requires the supported
reference image, master audio and performer-consent evidence. It does not become
plain text-to-video, does not enter Auto and remains `qualified:false`.

Migration043 extends the closed preparation mapping to that one WAN profile on
GPU4. Together with the existing seven profiles, the inventory supports eight
exact capability/profile/device pairs. The optional `TULSHE_WAN_PREPARATION_ENABLED=1` flag and matched
process configuration must be enabled before an installed WAN cell is advertised
as preparable. Preparation creates no generation, quote, credit reservation or
charge. The existing pending-deletion guard, device protection, activation-intent
and uncertain-outcome rules still apply. Main deployment application and final
inventory evidence belong to the operator campaign.

[LTX2.5](https://huggingface.co/Lightricks/LTX-2.5/tree/49b093a39c19169a8a81721dcc541e07e945232f) remains publicly gated. Inspection did not find an approved local LTX weight
directory, runtime configuration or credential profile for this deployment.
Execution requires licensed model assets/access plus the exact reviewed local
runtime/configuration and compatible installed cell. Access is currently an
external dependency; no weights are substituted or downloaded by this change.

## Reproducible CPU verification

Run from the repository root using its Python environment, local Docker Unix
socket and the already cached PostgreSQL image pinned by
[owned_postgres.py](../../tests/verification/owned_postgres.py). The harness does
not load the main private runtime environment, use port55432, activate GPUs or
run native models. It creates its own nonce-owned database, volume and network,
then verifies their cleanup.

```bash
.venv/bin/python tools/verify-agent-activity.py
```

The default run includes the 19 durable activity cases, four worker/safety
publication cases, account-export cases and the owned model-preparation suite.
Suites may be selected explicitly:

```bash
.venv/bin/python tools/verify-agent-activity.py --suite activity --suite worker
.venv/bin/python tools/verify-agent-activity.py --suite export --suite preparation
```

Each run creates a new private directory under `.data/agent-activity-cpu/` with
pytest logs/XML, source hashes, final database custody and `result.json`.
`--output` accepts only a new canonical directory inside project `.data`.
Connection strings and credentials are not printed; private logs and generated
credentials are not publication artifacts. Failures remain preserved for review.
Passing CPU controls establish these application boundaries using synthetic
fixtures; they do not establish native media quality or real-source availability.

## Main web verification

The main web client completed six original Auto creations. Each accepted exactly
one quote and one job; no generation was retried.

| Task | Accepted scope/result | Activity | Charged test credits |
| --- | --- | --- | --- |
| Brief | Two captured Wikipedia sources; partial report | Four recorded rows | 80 |
| Deep | Two captured Wikipedia sources; partial report | Four recorded rows | 350 |
| Text | Native Qwen3.5 9B; correct answer; authoritative 24 input / 7 output tokens | Two recorded roles | 20 |
| Music | Native ACE-Step; 10-second PCM16 WAV, stereo 48 kHz | Three recorded rows | 50 |
| Image | Native FLUX.2 Klein; 256×256 PNG | Three recorded rows | 20 |
| Video | Native Kandinsky SD; 864×480 H.264/AAC, 121 frames at 24 fps | Three recorded rows | 225 |

Both research checks displayed the actual activity, opened retained source
passages through evidence buttons and replayed the SSE activity. The partial
state reflects the bounded encyclopedia source profile; these checks do not
establish complete coverage, independent corroboration or research quality.
Research and text were reopened and reloaded against the final frontend without
creating another quote or job. Text used physical GPU0; image used GPU0; song
and video used GPU4. Media rendered or played in the browser, downloaded bytes
matched canonical hashes, and all three files passed full CPU FFmpeg decoding.
Image and video each loaded their approved cold model from one Create click.
The scene-planner records correctly disclose rule-based processing and zero
model calls. These checks establish functional behavior, not perceptual quality,
lyric fidelity, semantic scene understanding or lip-sync qualification.

The browser also prepared the stopped WAN S2V profile once. Its original durable
activation intent and an independent authenticated health check agreed on
physical GPU4 and the exact installed model/runtime pins. Reference-image,
master-audio and consent fields were visible; Create remained disabled without
them. Quotes, jobs, inference intents, leases and financial counts did not change.
This preparation spent zero credits and performed no generation. It does not
establish a completed full 40-step WAN output or human quality/lip-sync acceptance.

The final backend suite passed 154 cases and generated contracts validated
130 schemas, 14 fixtures, 157 shared snapshots and four exact price vectors.
The portable owned-PostgreSQL harness passed all 74 cases with zero skips;
its database, volume and network were removed. Five harness boundary tests,
141 frontend methods, 15 intercepted App browser cases and the production build
passed. The App checks include keyboard/focus recovery and zero axe violations
in the tested activity panel. Counts overlap and are not a unique sum.

An older export test originally supplied a scanner-policy fixture inconsistent
with the active policy. Its legitimate publication hold was retained; the test
fixture was corrected, with production safety checks unchanged. An early
research browser locator selected a hidden details paragraph rather than the
visible data-handling terms, and an early text verifier expected three roles
where two actually ran. The original text job was reopened and verified without
another inference. The first WAN browser attempt timed out during catalog
loading before any preparation was posted; the new attempt used the same
30-second initial readiness wait as the other browser checks. Those observations and all original records remain private
and preserved. Native media and earlier campaign records were not overwritten.

Migration043 and the new eight-profile inventory are deployed. Final WAN
preparation, default-model restoration and accounting postflight are recorded
with the [sanitized verification evidence](../../artifacts/verification/research-agent-activity-20261211/summary.json).
The ready defaults are restored to text on GPU0 and music on GPU4. All 17
supervised services are healthy, all 14 accounting/idle invariants are zero,
and no runtime deletion or credit hold remains. The six creations consumed
745 test credits; the available test balance is **58,610** with zero held.
Preparation and restoration created no quotes or jobs and spent no credits.
No fiat event was added.
Private runtime settings, credentials, database records, prompts, browser images
and generated media remain outside Git. LTX assets/access and independent human
quality assessments remain external dependencies. GitHub CI repair/watching is
still skipped as requested.
