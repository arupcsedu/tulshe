# Native workloads through an isolated web client

`tools/performance_web.mjs` drives the ordinary composer in Playwright. It signs
in through the visible Alice/Bob development buttons, selects a declared native
model, fills original inputs, and clicks Create once. It never submits a direct
API POST, buys credits, starts a container, changes a model/runtime, or cancels
timed-out work. The target must be a separately owned `cpu-dev` stack connected
to approved native cells on physical A100s0 and4. Its development login and
engineering credit fixture do not establish authentic external identity/payment
or production qualification.

Install the repository's locked web dependencies/browser first. Prepare and
record the isolated stack's source HEAD, runtime/model pins, original container
fingerprints, database namespace, current GPU custody and restoration plan. The
operator must provision sufficient **engineering fixture credits in that owned
PostgreSQL scope** using the existing seed/ledger mechanism. Preserve balanced
journals and original main wallets. Use an approved Pro fixture when a same
workspace wave intentionally offers four concurrent jobs. Native local video
tiers may require a paid-plan entitlement; that fixture is not a fiat purchase.
This runner neither grants credits nor upgrades plans automatically.

The tracked pilot has four original cases, including one10-second instrumental
song, and permits no more than500 engineering credits in accepted quote maxima.
Quote maxima are a runner budget, not a purchase or a ledger reservation. It is a small
engineering pilot, not a load/SLO or human-quality acceptance test. Copy and
review the plan for a new campaign; keep failed/partial attempts and prior plans.

```sh
node --check tools/performance_web.mjs

TULSHE_NATIVE_WEB_LOAD=1 node tools/performance_web.mjs \
  --plan infra/gpu/web_workload_pilot.json \
  --output /PRIVATE/NEW-CAMPAIGN-DIRECTORY \
  --web http://localhost:5194 \
  --expected-head FULL_40_CHARACTER_SOURCE_HEAD \
  --parallel 4 \
  --clock-proof /PRIVATE/clock-proof.json
```

The output parent must exist and be operator-owned0700. The campaign directory
must be new. Inputs may be tracked public original fixtures; an optional clock
proof must be private0600. The local Git HEAD must match exactly and tracked
source must be clean. This proves local source identity; it does not prove which
source is loaded in a site/process. Bind the independently staged site/runtime
receipts when publishing evidence. The runner makes this distinction explicit.

`--web` is required; `--api-origin` defaults to the same origin for a proxied
site, which is the recommended configuration. If direct API GETs are needed,
use the **same hostname**, for example `--api-origin http://localhost:8054`
with `--web http://localhost:5194`. Cookies are scoped by hostname:
`localhost` and `127.0.0.1` do not share authentication even though both resolve
locally. A hostname mismatch is rejected before browser startup with
`LOOPBACK_COOKIE_HOST_MISMATCH`. Only explicit loopback HTTP(S) origins are allowed. Ports5173,8000 and8001
are refused even if supplied, protecting the normal main instance. All browser
origins and WebSockets are guarded. Direct harness API operations are scoped
GETs with redirects disabled.

Some isolated Vite proxies return a signed asset-content URL using the backend's
other loopback hostname. Explicitly declare this narrow compatibility case with
`--api-origin http://localhost:8054 --asset-origin http://127.0.0.1:8054` when
the web origin is `http://localhost:5194`. The alias must use the same protocol
and port as the explicitly declared API, and a different allowed loopback
hostname. It permits **only GET** on `/v1/assets/{id}/download-content` with one
each of bounded `expires`,64-hex `token` and64-hex `sid` parameters. General API
reads, authentication/mutations, other paths and WebSockets remain blocked on
that alias. A harness download also matches the exact already-scoped asset ID,
does not forward session cookies, and never records the signed query. Without
the explicit flag, the alternate origin remains blocked. No third-party
storage/provider origin is silently accepted.

Plans have `schema_version`, `campaign_id`, `max_total_credits` and `waves`.
There are at most40 distinct cases,10 waves and10 cases per wave. `--parallel`
is1–10 (default4); larger waves are offered in bounded batches. A case names
`id`, `user` (`alice`/`bob`), allowlisted `capability`, matching creation `group`,
original `prompt`, and declared `parameters`. Optional `lyrics`, `style`,
`timeout_seconds` and `end_to_end_seconds` stay bounded. Text/research/media
cohorts are separated by capability. The allowlist excludes fixture models,
paid external providers, reference editing and arbitrary private releases.
Research entries require a genuine declared model route; extractive CPU research
must be measured separately and must not be relabeled native GPU inference.

Optional lyrics are accepted only for the native ACE song IDs, with an explicit
English profile, ASCII English operator-authored text and a16,000-byte plan
ceiling. The current model's smaller declared lyric limit still applies during
preparation. Other capabilities reject that field. The runner fills the ordinary
`Song lyrics` control and verifies the same bytes in the quote request. An
original English verse/chorus may produce a separately labeled native lyrical
sample; only an independently registered competent person's actual listening
and timed section observations can establish lyric-order/quality evidence.
No Bengali support, private corpus, performer/reference authorization or human
acceptance is inferred from this input option. Keep supplied provenance/license
notes with each reviewed original evaluation plan. The tracked pilot remains
instrumental; it does not manufacture a vocal observation.

Every planned case is saved before browser startup, with null times, zero
quote/job POSTs, `not_offered/not_started`, null canonical/usage and null output
measurements. Preparation failures and cases skipped after an unresolved attempt
remain in the planned denominator. Each offered case has an exclusive `.intent`
file before its click. The context intercepts at most one quote and one job POST,
checks native scope/pins and requested values, and blocks other mutations apart
from the normal login and at most one composer-created project. A changed-term
dialog, lost response or uncertain submission is never answered by a second
click, new key, cancellation or reinference. The campaign stops offering further
work after unknown admission/timeout. Reconcile existing job/action IDs from
saved receipts with canonical GET/owned database evidence; preserve unknowns.
The runner deliberately has no resume/replay mode.

`input.json` matches `infra.performance_report` case fields. `raw.json` retains
private original inputs, quote/canonical snapshots, declared runtime/model pins,
derivation notes, counters and bounded error codes. All evidence files/intents,
screenshots and validated artifact copies are private0600. Session cookies and
signed download URLs are never written to evidence or console. A raw report
contains private content and must never be committed or published directly.

First visible text is detected by a DOM MutationObserver on `.text-output`,
excluding the Copy button. An exposed-function callback is timestamped by the
**Node driver** with `process.hrtime.bigint()/1e9`. It includes browser-to-driver
callback delivery delay, and is a client-visible observation, not an internal
model-token timestamp. No browser `performance.now()` clock is combined with
host measurements. The Linux boot UUID is recorded. Optional `clock-proof.json`
must bind the same UUID and an independently collected bracket
`python_before <= node_hrtime <= python_after`, with
`same_monotonic_origin_bracket_verified:true`; its provenance remains external.
Without that proof, shared Python/Node origin verification is absent.

Canonical GET polling is1500ms, bounded by the case timeout. There is no extra
200ms diagnostic poll. Text TTFT targets are2.5seconds; other modes have null
TTFT targets. A nontext asset-ready timestamp means verified delivery, not a
token time. Authoritative token usage is copied only when the server says it is
authoritative and integer input/output/total counts agree; a missing total can
be derived from the checked input+output sum and is labeled in the raw report.
Missing usage stays null, never zero fabricated from null values.

For each output asset the runner fetches its scoped metadata, requests
`/v1/assets/{id}/download`, validates the returned URL, then streams at most the
declared bounded bytes into a new private file. MIME type, exact size and SHA256
must match. It does not assume an `asset.download_url`. `finished_at` is recorded
after terminal canonical state and all required downloads, so successful
end-to-end latency includes delivery. `first_output_at` cannot follow it.
Native correctness here means structural output/accounting/checksum delivery;
it does not establish speech intelligibility, musical quality, source support,
safety, actual fiat cost, hardware saturation, request kernel attribution or
production tail latency. Join separately collected execution/hardware evidence
with the offline reporter; this runner leaves those evidence arrays empty.
