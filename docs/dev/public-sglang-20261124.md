# Public SGLang text — November 24

Public SGLang text and the fixed `answer-json-v1` preset now have backend/web
source integration. The product commit is
`3a80caf978e2ce132c8f47018ad21a4308976a27`; final integrated code is
`47d90ecad5d51bdecb66a21321643da0784da652`, including the date, shared-wire
fixture and prompt-file eligibility corrections. The isolated feature/CI candidate
is `c8ea343c58369f696f786e33b40d9ce6cc642016`; the small dated-collector correction
is `1c446fe0160eb44d159e6e868b601353d655078f`.

**Hosted Push CI passed for integrated `240d211`.** The
[exact run](https://github.com/arupcsedu/tulshe/actions/runs/45407276064) passed
2,517 Python tests with seven explicit skips, 354 web tests/build and all four
Chromium tests. The [receipt](../../artifacts/verification/github-ci/hosted-240d211.json)
binds artifact checksums, source custody and cleanup. The local results below
retain their own exact source scopes. This hosted success grants no native
runtime, model quality or GPU-performance qualification.

## Public behavior and boundaries

The explicit Texts model is `text-qwen38-27b`, route `native-sglang-text`, using
the pinned Qwen3.8-27B BF16 research runtime. Auto preferences are unchanged.
The existing standard text SKU remains **20 provisional engineering credits**,
with **8,000 input / 2,000 output tokens**. A private runtime's larger ceilings
do not enlarge the accepted public envelope. Plain and fixed-JSON preflight
enforce the quoted limits; the JSON count includes the exact schema instruction
and matches dispatch, including an omitted output-limit default.

[Discovery and qualification](../../services/workers/sglang_text.py) are independent
of Wikipedia, search and retrieval services. [API binding](../../services/api/jobs.py)
stores `text_profile_sha256` in capabilities, quotes and jobs, compares it at
admission, and binds it into the durable inference intent. The
[worker](../../services/api/worker.py) and [text client](../../services/workers/text_client.py)
use only the **research** configuration/token for this route. There is no
interactive-runtime fallback or automatic second inference after uncertainty.
The existing `gpu-research` pool/research queue shares physical **GPU0** with
the other GPU0 routes under the two-A100 admission, maintenance and fault fences.
GPU4 remains the separate media group.

The web uses its existing model selector, Response format, history and copy
surfaces; no new review step is introduced. The accepted profile digest is part
of quote equality. The fixed-JSON result retains the canonical complete-object
contract from [the fixed-JSON packet](fixed-json-20261124.md).

## Activation remains disabled

`TULSHE_SGLANG_TEXT_ENABLED=1` alone grants no authority. The private research
configuration needs an exact, independently supported `public_text_profile`:

| Record fields | Required binding |
| --- | --- |
| `version`, `enabled`, `qualified`, `route`, `capability_id`, `precision` | Version 1; exact public route/model identity; BF16; enabled/qualified must be actual booleans. Keep both false until genuine qualification exists. |
| `pins` | Exact SGLang engine, model/release, checkpoint, image, tokenizer, template and upstream revision from the reviewed manifest. |
| `runtime_settings_sha256`, `limits` | Normalized private endpoints, runtime/context/overhead/concurrency/cache/template/parser settings; exact public 8k/2k limits. |
| `tokenizer_policy_sha256`, `tokenizer_evidence_sha256`, `evidence_sha256` | Exact tokenizer policy and real evidence digests for this profile. |

The public digest hashes this strict record. Discovery additionally checks
authenticated, bounded health/model responses. Private cache reuse remains
disabled. **Do not install the synthetic records used by tests**: they prove
mechanics and provide no operator/model qualification.

JSON requires the separate qualified parser and `fixed_json_profile` too, plus
the authenticated full-request JSON tokenizer configuration. Missing JSON
qualification leaves JSON unavailable even when plain text qualifies. Existing
research calls without the public text-profile binding retain their prior scope.
Neither public SGLang nor native JSON was activated by this packet. Only A100
**0 and 4** are permitted; the recorded foreign allocation still blocks new
model activation. No model, GPU inference or paid provider call was performed.

## Withdrawal, cancellation and safe history

Fresh profile checks run around tokenization, after capacity waits, before
dispatch, during streaming and before publication, including later safety-held
release. Explicit withdrawal clears pending output, fails without charge and
cannot save a stale partial. Polling snapshots and SSE withhold that pending
content. Failed/cancelled prefixes cannot replay after profile restoration.

Plain Stop saves only a currently eligible available prefix and releases the
hold when authoritative terminal usage is unavailable. Cancel discards pending
plain output. JSON Stop uses cancellation semantics and never saves fragments.
Already validated **completed/partial safe history remains readable** after a
later profile/flag withdrawal; temporary health loss does not revoke it. Normal
tenant, retention, rights and unsafe model controls still apply.

## Local and independent evidence

| Packet | Observed result and boundary |
| --- | --- |
| Owner engine/capacity | **212 passed**, no skips: 62 new SGLang cases plus 150 relevant regressions. Local receipt `.data/sglang-engine/final.json` records stable hashes; transports and qualification facts are synthetic CPU fixtures, with isolated PostgreSQL capacity checks. |
| Owner API | **142 passed**, no skips: 55 new SGLang cases, 52 fixed-JSON cases and 35 existing lifecycle/routing/capacity checks. Local receipt `.data/sg-api/accepted.json` records seven stable source/test hashes. The earlier 140-pass/two-fixture-failure attempt is preserved; test fixes retained the immutable-quote protection and corrected the expected native terms table. |
| [Independent API](../../artifacts/verification/public-sglang/api-corrected.json) | **41 passed**, no skips, against a fresh owned PostgreSQL service and actual API/TextClient/worker with authenticated injected private HTTP. Source remained unchanged; owned schemas, service and port were removed. |
| [Independent browser](../../artifacts/verification/public-sglang/browser-20261124T131406Z-b8332b.json) | **One actual Chromium journey / 12 checks** covers plain/JSON completion, retry/reload, copy/Unicode, stop/cancel, withdrawal/polling/replay, safe history and foreign denial. Seven canonical jobs end with 40 credits charged and zero held; native HTTP is a local synthetic fixture. |
| [Actual CI browser-stage wrapper](../../artifacts/verification/public-sglang/ci-stage.json) | **64 guard checks** and the real isolated browser-stage execution pass on committed `c8ea343c`; PostgreSQL, schemas and ports are cleaned up. This local wrapper proof is separate from hosted Actions. |

These packets overlap and are not summed. The root's complete web check passes
**354 unit tests/build**; contracts retain **102 schemas and 102 current codec
snapshots**. Portable codecs are separate from native app/device acceptance.
Sanitized public copies of owner/web/contract/deployment/integration receipts are
being assembled by the coordinator; private logs stay outside Git.

The [first API run](../../artifacts/verification/public-sglang/api-first-candidate.json)
and [first browser run](../../artifacts/verification/public-sglang/browser-20261124T131232Z-75115a.json)
retain verifier-fixture failures: the plain tokenizer response initially omitted
`max_model_len`, and the browser's cookie POST initially omitted normal CSRF
handling. Corrected fixtures passed without product workarounds.

## Remaining work and next packet

This completes the public SGLang wiring item in the earlier fixed-JSON inventory;
it does not complete `I1.structured`, `I2.structured` or `SCENARIO.LLM-01` in full.
Additional approved schema/tool modes and reasoning configurations, genuine
native parser/tokenizer/model qualification, paired-engine semantics, locale
quality and representative latency/yield remain open. FP8 first-forward diagnosis
and public 64K integration/qualification (`I2.research27b`) remain separate from
this BF16, 8k/2k route. General-web synthesis, supported video/LTX and broader
training/private-adapter gaps retain their earlier prerequisites. No production
promotion or completion of all 47 partial rows is claimed.

After the exact SGLang hosted head passes, the next bounded source packet is
**sequential GPU lease accounting** (`EXECUTION.gpu-reservation`,
`SCENARIO.ECON-01`): persist fenced per-attempt lease intervals and outcomes,
derive allocation-time estimates and expose scoped staff summaries. It must
preserve unknown kernel time and actual cost unless genuine measurements and
approved rates exist. Client/lease elapsed time is not CUDA kernel attribution,
and remote batched serving still needs engine-side request correlation. This
work must not change customer credit prices or enable model execution.


## Final local integration evidence

[Integrated source](../../artifacts/verification/public-sglang/integration.json)
compares the entire committed main tree at `47d90ecad5d51bdecb66a21321643da0784da652`
with isolated `877fa552de91bf27aaf6ef7236d3ddee3b414b34`. The final
[CI wrapper proof](../../artifacts/verification/public-sglang/ci-stage.json)
passes the browser journey on that isolated code; its two pre-existing reviewed
metadata edits are explicitly hash-bound. The original c8 wrapper receipt is
preserved separately.

[Owner engine checks](../../artifacts/verification/public-sglang/owner-engine.json)
pass 212 cases and [owner API checks](../../artifacts/verification/public-sglang/owner-api.json)
pass 142. [Web checks](../../artifacts/verification/public-sglang/web.json) pass
354 tests and the production build. [Portable codecs](../../artifacts/verification/public-sglang/contracts.json)
pass 306 current roundtrips, with 102 current and 91 previous-consumer snapshots
per language. These totals overlap other packets and are not added together.
The [first portable attempt](../../artifacts/verification/public-sglang/contracts-first-attempt.json)
retains a fixture-only failure: SDKs decode opaque strings, while OpenAPI/backend
checks enforce fingerprint format. The corrected malformed-wire vector uses the
wrong primitive type; all three portable language lanes now pass.

The [zero-work deployment receipt](../../artifacts/verification/public-sglang/deployment.json)
records the two APIs, eight ordinary workers, two Temporal workers and the two
shared-code admin/cleanup services refreshed, with all 15 managed services alive.
[Current state](../../artifacts/verification/public-sglang/current-state.json)
records zero pending work/holds/drift, zero available GPU models and unchanged
foreign allocation. The collector now derives dates in America/New_York instead
of overwriting a hard-coded November 23 observation.

The composer also hides file inputs and rejects retained attachments for the
known prompt-only native/private text routes, matching their backend restriction.
This preserves the single Create action and avoids submitting unsupported files.

The preceding [c1b99af hosted receipt](../../artifacts/verification/github-ci/hosted-c1b99af.json)
is successful for its exact earlier source: 2341 Python/342 web and three
Chromium checks, with seven environment-dependent skips. The public SGLang source
needs its own exact pushed-head check; no prior hosted result is relabelled.


The [actual cached-tokenizer CPU proof](../../artifacts/verification/public-sglang/tokenizer-cpu.json)
passes three plain/fixed-schema/Unicode render-and-count cases (20/72/39 tokens).
Exact tokenizer and template digests match the pinned SGLang model. Two owned
`runc` containers used the already cached pinned image, no network/GPU devices,
and read-only tokenizer/config/template files only; no weights were mounted and
both containers were removed. Transformers imported Torch transitively; the
separate load-only probe confirms CUDA stayed uninitialized. This verifies the
actual offline tokenizer component, not deployed private endpoint authentication,
native grammar/model behavior, output quality or performance. No qualification
record was created or installed.
