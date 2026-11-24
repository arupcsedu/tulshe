# Versioned JSON presets — November 24

The JSON preset registry and `outline-json-v1` are implemented, independently
verified and deployed as product `2171a046f661358a0c8614a21a9d7bdbb171d25c`.
The exact integrated push still needs hosted CI. The preceding lease/report
push [passed](https://github.com/arupcsedu/tulshe/actions/runs/45417210600) with its
own preserved source scope.

## Supported format

The existing **Response format** menu remains under Options and details. It now
supports a server-owned registry of two formats when the selected model has the
required qualification, or in the explicitly enabled synthetic CPU fixture.
There is no new Create/review step or automatic model change.

| Preset | Exact value |
| --- | --- |
| `answer-json-v1` | Only `answer`,0–4096 Unicode codepoints; its schema/instruction/policy/profile identities are unchanged |
| `outline-json-v1` | Required `answer`1–4096, `title`1–160, and1–8 `bullets`, each1–512 codepoints; no extra fields |

The outline schema SHA256 is
`52b229b960cf21b2a30f709e2ba437e3ccf83715980d6fd6b37319e548d9302a`;
its exact instruction/template policy digest is
`f58e0d4e34ec63fde5adbce1ff9d8a330411273253bbf40db6df8f82ea781ad2`.
The [registry](../../services/workers/json_presets.py) returns detached definitions;
callers cannot change a schema by mutating a returned value. Arbitrary schemas,
tools and reasoning options remain unsupported by these public JSON modes.

## Independent authority and delivery

The old private `fixed_json_profile` record remains answer-only. An outline
profile requires its own strict entry under
`fixed_json_profiles["outline-json-v1"]`, exact parser schema allowlist,
tokenizer policy/evidence, runtime/template/model pins and qualification.
Listing its schema in a parser profile or retaining an answer attestation does
not authorize outline. Changes to the outline record alone do not revoke plain
text or independently accepted answer work. Shared parser/runtime changes still
invalidate their affected exact bindings.

Both public native routes enforce the accepted **8,000 input /2,000 output**
ceiling, even when the private runtime allows more. Quote, admission and attempt
preflight count the complete selected schema instruction and template. The
accepted preset/profile/schema must match before tokenizer/hold effects.
Fresh checks cover capacity/preflight waits, streaming, final publication and
safety-held release. Complete validated history remains readable after later
qualification withdrawal, subject to normal rights/retention/safety controls.

Only complete validated objects publish, copy or settle. Cancel/legacy Stop,
invalid/truncated output and active-profile withdrawal deliver no JSON fragments
and release the hold once. One workflow intent still prevents another inference
after uncertain acceptance or lease replacement. No SKU, price, credit policy or
provider transfer changed; the existing20-credit engineering text maximum stays.

## Compatibility and evidence

Shared schemas enforce value/profile/hash pairing. Optional `title`/`bullets`
tail fields retain old typed answer values; the generated Swift overload also
retains the original answer-only initializer. Actual Swift/JVM compile assertions
cover that source compatibility. This is portable evidence, not native-device
acceptance. The web independently validates the complete selected shape and
Unicode bounds, escapes content and copies the full object.

Engine source is `b800868`, API `cfb2fae`, contracts/UI/CI `52fef16`, independent
QA `2171a04`. [Integration](../../artifacts/verification/outline-json/integration.json)
binds the exact same main/isolated committed tree. Counts below overlap and must
not be added as one campaign denominator.

| Evidence | Result |
| --- | --- |
| [Engine/parser/client/tokenizer/registry/cache](../../artifacts/verification/outline-json/engine.json) |241 pass, including63 new cases; seven source hashes stable |
| [API regressions](../../artifacts/verification/outline-json/api-owned.json) |166 pass:49 outline,52 answer,55 SG,10 routing;15 source hashes stable |
| [Independent PG/protocol](../../artifacts/verification/outline-json/api-20261124T151631Z-918911.json) |86 pass,0 skipped; both actual TextClient engine paths over synthetic private HTTP;1,757 input hashes stable |
| [Chromium](../../artifacts/verification/outline-json/browser-20261124T151747Z-bca062.json) |One journey /13 checks: four completed, one cancelled, two failed;80 charged,60 released,0 held |
| [Actual CI wrapper](../../artifacts/verification/outline-json/ci-stage.json) |Same13 milestones, exact per-preset outcomes, no fragments, source custody and independent cleanup pass |
| [Web](../../artifacts/verification/outline-json/web.json) |Build and390 tests pass |
| [Portable contracts](../../artifacts/verification/outline-json/contracts.json) |354 round trips /118 snapshots per language;94 old-consumer reads per language;110 schemas and6 structural wire rejections |
| [CI safeguards](../../artifacts/verification/outline-json/ci-guards.json) |114 pass |

The independent checks include literal schema/policy hashes, strict cross-preset
pairings, Unicode boundaries, withdrawal isolation, safety release and both-engine
reclaim after acceptance with no repeated inference. Browser checks use real
generation/settlement control paths with synthetic model output, reload/replay,
copy/history, cancellation, invalid output and selective authority withdrawal.
There are four result events, three structured results and zero structured token
events; no native/provider/egress/command/GPU/model calls occur.

[Earlier failures](../../artifacts/verification/outline-json/verification-history.json)
remain preserved. They were interface-probe, fixture or environment issues.
[Cleanup](../../artifacts/verification/outline-json/cleanup.json) removed the
owned CPU verification database/volume and empty plaintext scratch.
There is [no SQL change](../../artifacts/verification/outline-json/migration-scope.json);
the hosted push will rerun the existing seven migration prefixes.

## Running environment and next action

[Deployment](../../artifacts/verification/outline-json/deployment.json) refreshed
all14 backend services at zero active work. All15 managed services and API/web
health checks pass; pre-existing lease receipts are preserved. The
[main discovery smoke](../../artifacts/verification/outline-json/main-api.json)
validates the new full public schema, ordinary text availability, no unqualified
format exposure and logout denial without changing jobs, quotes, leases or
credits. Native and synthetic-JSON main flags remain off; no qualification
record or rate was installed. The
[runtime observation](../../artifacts/verification/outline-json/current-state.json)
retains only allowed A100s0/4, the stopped12 cold profiles/backups and unrelated
allocation unchanged. All16 physical GPU capabilities remain unavailable.

The193-row matrix remains145 implemented /47 partial /one superseded. Broader
scoped tools/reasoning and genuine runtime/quality/locale/load acceptance remain.
After this exact push passes, the next bounded source packet is one named local
calculator tool round trip: exact server-owned schema, one pure call, two bounded
model phases, encrypted durable checkpoints, no repeated uncertain inference,
complete-only delivery and one existing reservation. Native activation remains a
separate gate; no provider-generation authority is exposed as a model tool.
