# Fixed answer JSON — November 24

The later [public SGLang report](public-sglang-20261124.md) supersedes this packet's
public-SGLang-source gap; all dated receipts below retain their own original scope.

This packet adds one bounded backend/web feature from [the development brief](../tulshe-dev.md):
`parameters.output_preset="answer-json-v1"`. Its only permitted value is an object
with one required `answer` string, at most 4096 characters, and no additional
properties. Plain text remains the default. The web composer shows an optional
Response format control only when the selected capability advertises the preset;
creation uses the existing single action.

Application product: `cd904e47d5bb6843e9db0b12543826d1e089d2bc`, from isolated
candidate `e45d529081dfeaf36e64e27f7d2099cb70afb731`. CI/package integration:
`62a77e1910ad38c2154dab002cf46672bcfc746c`. The [integration receipt](../../artifacts/verification/fixed-json/integration.json)
proves application/CI/contract/test source equivalence with isolated code
`8e5d109e37ab6ee4674d85de6979bc9426dbe394`; metadata/history differ. Baseline was
`6e5e3927ba29f41f475f369537cb9250b8d75e2a`.

The corrected local backend was reloaded at zero active work and all 15 managed
services are healthy. Native and synthetic JSON remain default-off in main.
This report supersedes the fixed-JSON source gap in [the November 23 inventory](recursive-execution-20261123.md).
Each pushed head's attached GitHub check supplies its hosted outcome; prior
receipts retain their exact sources. The first JSON head `3553403` failed during
Python collection, as recorded below, and is not passing integration evidence.

## Implemented behavior

[API binding](../../services/api/fixed_json.py) and
[quote/admission](../../services/api/jobs.py) freeze the preset, schema, parser
profile, runtime settings, tokenizer policy/evidence and model/engine pins into
the accepted quote and job. The inference intent binds that profile too. Fresh
checks run at quote, admission, execution and publication; full-request
tokenization includes the fixed schema instruction before any hold is created.
Changes to context/token ceilings, reserved overhead, concurrency or template
settings invalidate the qualified profile.

The [worker](../../services/api/worker.py) buffers JSON and publishes only a
complete validated canonical result through the existing `result` event:
`structured_output={value,output_profile}` and matching `result.text`. Malformed,
truncated, cancelled or withdrawn output produces no usable partial JSON or token
events. Cancellation releases the hold once; legacy text stop is normalized to
cancellation for these jobs. Publication also rechecks the profile when a held
safety result is later released. Lease fencing and durable no-repeat inference
intents remain in force.

[Engine/profile helpers](../../services/workers/fixed_json.py),
[TextClient](../../services/workers/text_client.py) and the
[private tokenizer](../../services/workers/text_tokenizer.py) enforce the exact
request protocol. [Contracts](../../contracts/openapi.json) and generated SDKs
carry optional quote/job profiles and structured results. The
[web renderer](../../apps/web/src/StructuredOutput.tsx) displays and copies complete
JSON as text, preserves Unicode, and treats HTML as data across history/reload.

## Qualification and enablement

Native JSON is **default off**. An enabled, available interactive native text
route needs an exact operator-qualified parser profile and a separately qualified
`fixed_json_profile`, including matching pins, settings digest and evidence.
Its authenticated tokenizer must explicitly enable `/tokenize/fixed-json` with
`--fixed-json-config`, validate the full request and match the accepted profile.
The new private profile cannot be inferred from health checks or populated from
synthetic test qualification facts. Dedicated-cache JSON, arbitrary schemas,
tools, reasoning modes and caller-supplied output profiles remain unavailable.

The distinct CPU fixture requires **both** `TULSHE_PROFILE=cpu-dev` and
`TULSHE_FIXED_JSON_FIXTURE_ENABLED=1`, and only applies to
`text-standard / fixture-vllm / fixture-text-v1`. Its profile says
`synthetic:true`; its deterministic envelope checks are not native token counts.
It grants no native model, parser quality, latency or production qualification.
No model/GPU starts or paid calls occurred in this packet. The two-A100 policy
continues to permit only physical devices **0 and 4**; activation remains subject
to [the controller's custody, fault and foreign-allocation checks](two-a100.md).

## Evidence

| Packet | Observed result and scope |
| --- | --- |
| Owner engine/API regression | **139 passed**, no skips: 87 worker/parser/client checks and 52 disposable-PostgreSQL/API cases. [The receipt](../../artifacts/verification/fixed-json/engine-api-regression.json) records the exact command and stable 11-file hashes, with private XML/log digests. All tokenizer/engine transports were injected CPU fixtures. |
| [Independent public API](../../artifacts/verification/fixed-json/api-limits-final.json) | **25 passed**, no skips: discovery/default-off, authority denial, schema overhead, profile withdrawal, replay/one settlement, tenant boundaries, invalid/truncated output, cancellation and Unicode. Disposable schemas were removed; main application rows were not modified. |
| [Independent browser](../../artifacts/verification/fixed-json/browser-20261124T055104Z-e807a6.json) | **One actual Chromium journey with five acceptance checks**, using isolated PostgreSQL/API/web and the interactive worker with synthetic output. Lost-ack retry/reload, JSON copy/history, cancellation, invalid-output suppression and foreign denial passed. Completed/cancelled/failed jobs charged 20/0/0 credits; held credits ended at zero, with one result event and no token fragments. Owned processes/schema were cleaned up. |

[Web checks](../../artifacts/verification/fixed-json/web.json) pass the production
build and **342 unit tests in 15 files**, with all 81 inputs unchanged.
[Portable contracts](../../artifacts/verification/fixed-json/contracts.json) pass
**297 current-schema roundtrips**: 99 current snapshots per language, plus
88 previous-consumer snapshot reads per language.
The generated contract validates 102 schemas, 12 canonical fixtures and four
exact price vectors. Portable codecs do not qualify native app builds/devices.

The [zero-work deployment check](../../artifacts/verification/fixed-json/deployment.json)
reloads the two APIs, eight ordinary worker queues and two Temporal workers.
All 15 managed services remain alive; API/API-S3/web return HTTP 200. Model-cell
identity/start times, allowed A100 0/4 custody and the foreign allocation are
unchanged. The [dated current-state observation](../../artifacts/verification/fixed-json/current-state.json)
records zero active work, leases, held credits or financial drift. Both native
and synthetic fixed JSON are disabled in main; this packet's executable web
proof uses the explicit isolated synthetic fixture.

The [new CI-stage proof](../../artifacts/verification/fixed-json/ci-stage-local.json)
passes the same Chromium campaign on a fresh owned PostgreSQL 17.6 container,
plus 46 CI custody/runner guards. The stage verifies source/HEAD, synthetic
counters, schema absence and released ports before moving its receipt into the
uploaded reports. That owned container/volume was removed. Every hosted push now
runs the JSON browser campaign after the original two Chromium checks; local
`--no-browser` starts neither campaign. No-receipt or forced-timeout execution
fails with cleanup unverified rather than adopting unknown processes.

These packets overlap and are not added into one test total. The independent
first attempt is preserved in
[its receipt](../../artifacts/verification/fixed-json/api-first-candidate.json);
its sole failure was a verifier input-boundary assumption, corrected before the
earlier 23-case run. The subsequent 24-case packet adds an independent post-capacity
withdrawal check. A read-only review found that waiting for capacity could admit a
temporary hold after qualification withdrawal. Rechecking immediately after that
wait now returns `409 release_withdrawn` before any job, hold or posting; both
fixture and native-profile regressions pass. The [earlier 126-case receipt](../../artifacts/verification/fixed-json/engine-api-before-admission-review.json)
is historical evidence before those extra admission checks, not final acceptance.

A second read-only review found a larger qualified private runtime could admit
full-schema input above the smaller public quote limit. Preflight now uses the
same accepted input/output envelope and defaults as dispatch. Input count 8000
passes and 8001 fails against public 8000 even when runtime permits 9000; omitted
output uses the public ceiling, and invalid output types/ceilings fail before
tokenization. The final independent 25-case packet checks quote and admission
with no job/hold/posting/inference on rejection. The [prior 128-case receipt](../../artifacts/verification/fixed-json/engine-api-before-accepted-limit-review.json)
retains its earlier source and scope.

The [initial hosted JSON push](../../artifacts/verification/github-ci/hosted-3553403.json)
failed before execution: duplicate bare `test_api` module names caused one
collection error. The new package marker fixes that namespace. [Independent
collection repair](../../artifacts/verification/fixed-json/ci-collection-repair.json)
and [coordinator integrated collection](../../artifacts/verification/fixed-json/ci-collection-integrated.json)
pass: 2348 selected plus seven deselected controlled cases; deferred public
journeys collect 22 cases separately. Collection is not test execution. The
failed run preserves source/log/ZIP hashes and owned teardown; the corrected
source needs its own attached push check.
 The [independent tests](../../tests/verification/fixed_json/)
and [owner API cases](../../services/api/test_fixed_json_api.py) remain reproducible.
Native two-engine compatibility, representative schema validity/quality and
performance campaigns have not run for this new public feature.

## Remaining backend/web work

The [current requirement matrix](../../artifacts/verification/requirements/current-requirements.md)
still records **145 implemented, 47 partial and one superseded** across 193 rows.
The 47 partial rows contain 32 base requirements and 15 scenario rollups. The 19
engineering-tagged rows include overlapping gates/scenarios; they are not 19
missing endpoints. Song/speech bounded routes and FLUX image generation already
exist. Their quality/envelope/locale acceptance and optional Z-Image runtime proof
remain separate. Current audio catalogs are English-only; Bengali requires a
supported qualified model/profile and any necessary adapter/catalog integration
as well as native-speaker review. This
narrow feature does not complete those broader requirements or promote a route.

| Requirement IDs | Remaining source or engineering work; separate acceptance |
| --- | --- |
| `I1.structured`, `I2.structured`, `SCENARIO.LLM-01`, `GATE.api-text` | The one fixed preset now has public API/web integration. General structured schemas, tools/reasoning and public SGLang JSON integration remain absent. Exact native profiles, paired-engine semantics and representative schema/locale/quality/load acceptance remain unqualified. |
| `I4.synthesis`, `I4.audit`, `GATE.research`, `SCENARIO.RESEARCH-01` | Full general-web synthesis, semantic support/contradiction and independent corroboration remain beyond bounded extractive reports; reviewed source/search services and independent support/coverage/freshness evaluation are needed. |
| `I2.research27b`, `I2.profiles`, `I2.benchmark` | FP8 scheduler/first-forward diagnosis and supported public 64K integration remain open. Require an allowed available GPU and one complete authoritative stream before broader context/concurrency measurement. |
| `I3.av`, `I3.audio-video`, `GATE.video`, `SCENARIO.MEDIA-02` | Native 720p/1080p and LTX component/runtime paths remain incomplete or blocked. The existing upscaled720 engineering preset is separate. Compatible licensed runtimes, actual output and representative/human audiovisual assessment remain necessary. |
| `I6.media-training`, `I6.private-adapters`, `GATE.promotion` | Broader approved private adapters and modality training/full-state resume remain beyond the original CC0 CPU proof and bounded ACE mechanics; compatible rights-cleared trainer/base/runtime, real resume/serving and independent evaluation are needed. |
| `EXECUTION.gpu-reservation`, `P5.tracing`, `SCENARIO.ECON-01` | Per-attempt GPU-time and delivered-cost attribution remain incomplete. Process-window/device observations do not meter remote batched requests; actual failed/cancelled denominators, approved rates and representative fleet/vendor costs are required. |

External payment/provider accounts and authentic lifecycle evidence
(`P3.subscription-lifecycle`, `P3.chargeback`, `GATE.payments`), applied managed
secrets/KMS/encrypted storage (`P5.secrets`, `P5.encryption`), representative
fleet/site recovery (`P5.fleet`, `SCENARIO.OPS-02`), and human accessibility,
locale, music and safety evaluation (`C3.accessibility`, `I3.locales`,
`GATE.audio`, `GATE.promotion`) retain their own prerequisites. These are distinct
from the source gaps above. iOS/Android client/device/store acceptance is outside
this backend/web packet.

Next: run the full hosted workflow on the exact integrated pushed head. Keep native JSON disabled until its actual
qualified runtime/tokenizer evidence exists; continue the bounded source queue
without substituting CPU fixture success for that acceptance.

## Reproduce the bounded feature checks

Use the repository Python environment and an explicit local PostgreSQL DSN for
schema-isolated verification; never point these commands at production. Tests
create and drop only their own UUID schemas.

```sh
TULSHE_VERIFY_DATABASE_URL="$TULSHE_LOCAL_TEST_DATABASE_URL" .venv/bin/python -m pytest -q services/workers/test_fixed_json.py services/api/test_fixed_json_api.py tests/verification/fixed_json/test_api.py
TULSHE_VERIFY_DATABASE_URL="$TULSHE_LOCAL_TEST_DATABASE_URL" .venv/bin/python tests/verification/fixed_json/browser.py run
```

The browser harness starts and removes its own API, web and interactive worker,
sets both CPU-fixture flags in those processes and denies model/command calls.
No native profile is created by these commands. Genuine native activation also
needs the exact fixed-JSON tokenizer service configuration and independent
qualification evidence; enabling a fixture flag does not supply it.
