# Video scene coverage follow-up — December 12, 2026

The V4 grouped-scene correction is activated in the ordinary web client.
Two fresh one-second native canaries completed on physical **A100 4**:
LTX prompt-only video/audio and Wan video whose single accepted shot retained
all three source Scene contents plus their shared negative instruction.
Each used one **Create**, one cold automatic preparation, one quote, one job
and **225 test credits**. Both outputs passed full strict CPU decode, browser
playback/download hash checks, canonical SQL/lease checks and private-payload purge.
Both profiles remain **`qualified:false`**; semantic rendering and quality are unqualified.

The [sanitized summary](../../artifacts/verification/video-scene-coverage-20261212/summary.json) records exact formats, pins, timing scopes
and private receipt hashes. The [source map](../../artifacts/verification/video-scene-coverage-20261212/source-map.json) binds public source
and documentation to V3 baseline `b81d27f`. Verify its Git blobs after publication.

## What changed and what was verified

V3 selected Scene/Shot lines into `ceil(duration_seconds / 5)` Wan slots and could
omit lines when more scenes than slots were supplied. V4 groups contiguous source
scenes into timeline slots in source order. Shared style, camera and negative
instructions accompany each Wan shot. The regression uses three explicit scenes
for one slot; all three contents and the shared constraint are present in the
approved host plan accepted by the actual pinned Wan binding, and its hash matches
the native output manifest. This proves prompt-plan retention, not that a human
judged all requested visual semantics to be rendered. The planner makes zero model calls.

LTX retains its original prompt and uses native temporal video/audio carry.
Wan generates at most five-second shots and uses the preceding final frame as
image conditioning for later shots. Optional master WAV conditions LTX generation;
Wan adds its selected excerpt during composition only. No source is required for
these profiles. The web UI accepts 1–30 whole seconds with one Create and automatic
cold loading. [Current setup instructions](video-prompt-duration-setup.md) retain
exact base-image, external-weight, configuration and preparation prerequisites.

| V4 ordinary-web canary | Format | Frames / seconds | Bytes | Native binding seconds | Endpoint seconds | Charge |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| LTX prompt only | 768 × 512, H.264 + AAC | 24 / 1 | 52,174 | 305.775 | 366.136 | 225 |
| Wan three scenes in one shot | 1280 × 704, H.264, silent | 24 / 1 | 98,271 | Not recorded | 241.007 | 225 |

The recorded LTX `native_completion_seconds` is binding completion wall time:
native execution plus probing, duration transcoding, output validation and finalization.
It is not an isolated native subprocess interval. The separate `completion_seconds`
is runtime/endpoint scope. Durable attempt lifetimes include setup, validation and settlement. None
of these fields establishes GPU kernel time, representative throughput, SLOs or fiat cost.

## Version boundary and retained V3 evidence

The [V3 report](video-prompt-duration-20261212.md) retains its five native video
cases, including both complete 30-second outputs, reference/WAV conditioning and
Auto, plus a supporting text0 request. V3 spent 1,145 test credits and ended at
56,645 available. Its source, images, failures, counts and public artifacts retain
their original version and scope. The V4 check confirms unchanged native binding,
client and runtime bytes and identical plans for those accepted V3 prompts.
**V4 did not repeat a 30-second forward run.** Its additional native evidence is
the two one-second activation/scene-coverage canaries. Wan composition does not
establish one uninterrupted thirty-second forward pass or seamless transitions.

## Accounting, cleanup and retained failures

The two V4 canaries spent **450 test credits**: two jobs, two quotes, four journals
and eight postings were added, with zero fiat-event delta. Final wallet:
**56,195 available, zero held**. All fourteen quiet invariants were zero, runtime
purges were acknowledged, all seventeen services were coherent and healthy,
migration045 was present among forty-four migrations, and eleven preparation
profiles matched the sealed deployment. Only physical A100s **0 and 4** are
registered; the final running topology is text0/storyWan4. The unrelated port18120
listener retained its original process epoch. No credits were granted by this campaign.

The first V4 browser observer timed out waiting for the Model control before
Create. Its retained receipt has zero Create, preparation, quote, job and generation
retry counts. Only its observation timeout changed from the implicit five-second
bound to thirty seconds. Fresh v2 observers ran both original canaries; no accepted
generation was retried. The earlier V3 token/occupied-port refusals and observation
coordinator interruption remain in the historical report. Both verified V3 media
cells were archived stopped with their private attempt records; retirement receipts
record zero deleted resources and zero new native dispatches. These are retained
failure denominators, not removed or relabelled successful attempts.

## CPU evidence and rebuild boundary

**779 current V4 CPU tests passed**, with zero failures, errors or skips. The
recorded scope covers source-scene grouping, native validation/client/bindings,
placement and fake-Docker installer/controller controls. Actual service bytes
match all 604 files in the prebuilt candidate, both image package/source/full-weight
CPU gates passed, and exact V4 source/image pins match the native receipts. These
CPU checks make no actual GPU inference or container-lifecycle calls. Historical
V3 API/owned-PostgreSQL/frontend/contract scopes remain separate and overlap;
they are not added to 779 as unique-test coverage.

Git contains source, SQL migrations, schemas, locks, exact manifests, tests and
setup instructions. Licensed weights, accepted-license records, credentials,
private configuration, database state, raw media and exact base-image layers are
external rebuild prerequisites. Public source hashes do not reproduce those assets.

## Remaining acceptance

Native cancellation/source withdrawal was not exercised in this GPU matrix;
its CPU and owned-database fixtures remain separate. Independent visual/research
quality, Bengali listening/lyric order, lip-sync and human screen-reader evaluation
remain open. Qualified moderation, authentic provider/payment/identity flows,
managed secrets/KMS and production finance/cloud recovery need their actual
human/vendor/policy resources. Representative concurrent GPU-time and fiat-cost
validation, production load/recovery and large-fleet acceptance remain separate.
Neither this follow-up nor the original eight workstreams/193-requirement brief
is declared fully complete by these bounded video results.
