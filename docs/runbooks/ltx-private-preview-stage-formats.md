# Private preview stage formats

This runbook covers the two exact JSON formats used by future custom private
video-comparison agents. It authorizes no new training, deployment, quality
claim, scientific experiment or release. The existing seven
`private-preview-v1` skill files and historical decisions remain unchanged.

## Definitions and current mechanical evidence

The source-owned definitions are in
[preview_decisions.py](../../services/model_lab/preview_decisions.py).
`format_definition(action)` returns the registry entry; `preset(action)` derives
its immutable identity; `registry_document()` exports only the two new entries.
Merge these with any retained approved registry definitions rather than
silently replacing other formats. No exporter writes an approval or qualifies
its synthetic fixture value.

| Identity | Execution | Closing |
| --- | --- | --- |
| Action | `execute` | `complete` |
| Preset ID | `registered-json-4fefa01b7beb63b96b74af043817fe8b452104ca36a512af729e5c3111fd2d14` | `registered-json-d42bc1ea6dabc7c22d86f041183ca87f35f93bcc9fcf748e02e8ea6efcbe7f17` |
| Schema SHA-256 | `9e1bd5c5bfb0851e3a375c690a5870f6c7f87a163ec775d00f6771e247a43039` | `19780acd5582ca258fb56176009dc6bc261b7ca59df2f99477d700cf641d53c4` |
| Tokenizer-policy SHA-256 | `9541b3da6a44015639e32c56cb2e324339617be334510f948bdac7ee91851758` | `b94dd7bce777cc5e20b5304cb3be2b162b8b4c26118f6bd07eaf36c7da28cc60` |

Both closed schemas permit all seven role IDs and all three verdicts. The
execution schema permits `next_task` values `execute`, `revise`, `block`; the
closing schema permits `complete`, `revise`, `block`. The local validator also
requires the exact requested role and consistent verdict/action pair. It does
not normalize an invalid response or override a veto. Actual jobs select
`parameters.output_preset`; they cannot pass arbitrary `response_format` schemas
through the public job API.

On December 21, actual bounded Qwen probes on physical GPU 0 passed 32 requests:
the 26 phase controls below, four retained-format controls and two calculator
model calls. Qualified parser/fixed-format/tool profiles were created only
after those original proofs. Separate CPU tokenizer/proxy checks covered the
30 full JSON requests and two fixed-tool requests, matching original native
token vectors/usage, request hashes and profile bindings without extra
generation. This verifies those mechanical contracts and pins. It does not
qualify video quality or guarantee a future model verdict.

The subsequent full 20-second preview parent
`lab_2c23d82c5fb84ac69e8693148d38004a` remains **failed** with
`MODEL_LAB_PRODUCTION_AGENT_PACKET_TOO_LARGE`. Its two 480-frame, 20-second
videos passed native decode, browser delivery and cleanup audit. Eight agent
jobs completed; all three closing verifiers accepted with `complete` and passed
their deterministic checks. The oversized master-final request was not admitted.
The ten jobs settled 610 test credits with zero holds. The earlier 30-second
parent likewise retains its original blocked state despite its actual decoded,
playable videos. Preserve these facts without converting either parent to success.

The projection fix is source `25ba397`. The grouped 441 CPU controls
passed, including reconstruction of the original 12,181-byte failure and its
11,294-byte projection with the same full-packet digest. Subsequent native
verification of all nine updated real phase contexts passed: five execution
and four closing responses accepted with the correct actions, and exact CPU/
native full-request token counts agreed with zero prefix-cache use. These
operator probes created no customer jobs or credit charges, preserved original
records and finished with GPU 0 stopped and drained. This remains mechanical
phase-contract evidence, not a successful original parent or quality assessment.

The first operator helper rejected a 3,273-token vector under an
inappropriate 1,024-item model-output array cap before any generation intent;
that zero-generation failure remains retained. The successor verification is
complete using a separate strict, bounded tokenizer-response decoder.

Source `25ba397` is deployed with successful API/portal responses. Exactly one
fresh browser POST returned 201 for 20-second parent
`lab_b941e2a9e257434d874e0472f8d6daee`, request
`fb74fae5-e7da-4d49-88ae-af5263005bea`, profile
`tulshe_rank8_custom_preview_20261221_v4`. It **completed** at
2026-12-21T22:41:31.549755Z after 3,253.947745 seconds, approximately 54 minutes
14 seconds, from creation at 21:47:17.602010Z under source `25ba397`.

The actual main-application workflow passed all nine canonical structured calls
(five execution, four closing; all accepted with correct actions) and all seven
roles. Selected output profiles, original canonical JSON text/value, authoritative
usage and zero cache reuse were checked. The largest admitted/master-final
prompt was 11,294 bytes. Both original preflight events retained the nine
initial and four pre-media exact CPU tokenizer observations before their
respective agent/media spending.

Both native outputs passed complete audio/video decode at 20 seconds, 480 frames,
24 fps, 854 × 480, H.264 + AAC. Native pipeline wall times were 1,501.695476
seconds for baseline and 1,498.361415 seconds for candidate. The candidate's
approved additional adapter at strength 1.0 was observed in both generation
stages; no additional private adapter was applied to baseline. Browser checks
passed two whole end playbacks and two authenticated size/hash-verified downloads,
plus independent full CPU decode and all 480 video timestamps. Temporary scratch
was removed; these delivery checks performed no mutations or new generation.

All eleven jobs/outboxes and original one-claim leases closed, both native purge
acknowledgments and planning-cycle drains passed, and GPU 0 was empty afterward.
The GPU 4 fault, research pause and 94 tracked prior row hashes were preserved.
Accounting charged 630 test credits, released zero and held zero. The completed
parent verifies this tested technical workflow only. Earlier failed/blocked
parents retain their original states; video quality improvement, scientific
acceptance, operating-cost qualification and release remain unqualified.

## Source-only plans and result checks

[preview_qualification.py](../../services/model_lab/preview_qualification.py)
exports these side-effect-free functions:

- `plan()` requires the two staged registered definitions and returns
  `ltx-private-preview-phase-probe-plan-v1`.
- The plan contains 24 explicit synthetic protocol fixtures: eight legal
  role/phase combinations times `accept`, `revise`, `block`. The execution
  combinations are the three developers and master planning; closing covers
  the three verifiers and master final. Two additional controls deliberately
  request the opposite phase action while retaining all three verdict choices.
- The maximum is 26 requests at 512 output tokens each: 13,312 output tokens
  overall, 8,000 input tokens per request and 262,144 response bytes per request.
- `validate_completion(case, payload, input_token_count=...)` checks one
  retained completion against a genuine measured full-request tokenizer count.
- `validate_stream(case, raw, input_token_count=...)` checks bounded retained
  raw SSE, including one choice/index, `stop`, one authoritative usage record,
  `[DONE]`, no reasoning/tool output and no post-finish content. It then checks
  exact role/schema/phase/verdict consistency, fixture branch where applicable,
  usage/count equality and zero prefix-cache tokens.

These helpers send no HTTP, contact no database/GPU, create no credentials and
write no qualification flags. Their synthetic protocol prompts and fixture
verdicts cannot approve actual video delivery. Operator tooling owns each
fresh native request namespace, custody, time bounds, retained response and
genuine tokenizer observation. Unknown or failed attempts are retained and
are not automatically retried.

The native body uses the existing
[`fixed_json.messages` and `parser_parameters`](../../services/workers/fixed_json.py)
with exactly nine fields: `model`, `messages`, `stream`, `stream_options`,
`max_tokens`, `temperature`, `top_p`, `chat_template_kwargs`, `response_format`.
Probe sampling is temperature 0/top-p 1, streaming usage is requested, thinking
is disabled and output is capped at 512 tokens. Full schema instructions are
included in the registered format's system message. A schema label or a
message-only token estimate cannot substitute for exact request tokenization.

Do not replay the historical `infra.gpu.qualify_structured` default workflow:
it includes an old GPU 2/default-engine scope and is a curated smoke probe,
not this format-registration or activation procedure. This host's authorized
physical devices remain 0 and 4; these phase probes use 0.

## Prospective packet preflight

[production_orchestrator.preview_packet_budget](../../services/model_lab/production_orchestrator.py)
constructs bounded prospective views before model or video work. Source
`25ba397` keeps the 12,000-byte limit and the seven original skill files. Full
goal/stage prose and post-generation scene text are explicitly digest-referenced.
Final verifier references carry receipt method/digest, pass status, check count,
check-map digest and every failed name, together with original verdict/action,
`tests_passed`, canonical job ID and decision digest. Full deterministic maps
remain in direct verifier packets and their canonical stored task evidence;
the master does not acquire authority to override them.

The initial nine-view check runs before planning-lane activation and the first
agent admission. A second four-view check uses the actual preparation/developer
receipts before any media admission. Future job/asset ID and failed-check bounds
come from the frozen canonical producers. Hypothetical sizing shapes are never
model verdicts or native-completion evidence, and original records are not
replayed or rewritten.

[`Client.preflight_packet`](../../services/model_lab/agent_jobs.py) binds each
view to its immutable parent and current frozen phase profile, then calls the
existing exact full-request JSON tokenizer with input/output limits 8,000/512.
Passing both rounds records two `projection_budget_checked` events with all
13 input/output counts, request/output-profile hashes and tokenizer methods
alongside the sizing proof. No quote, credit hold or generation is created by these checks. Full
registered system-schema/template overhead is counted, in addition to the
agent-prompt byte bound.

Tokenizer responses and model decision JSON have different bounds. Validate
real token-ID vectors against the tokenizer's contract: strict UTF-8 JSON,
duplicate/nonfinite rejection, at most 8,000 nonnegative integer IDs with no
boolean coercion, matching count, exact request/profile hashes and context.
Do not truncate a vector, estimate tokens or apply a model-output array cap to
it. A decoder failure must remain a failed pre-generation observation until a
fresh original verification namespace is used.

## Qualify, bind and activate

1. Freeze the source and preserve all original active/unknown work. Stage the
   two exact definitions in an owner-private regular file referenced by
   `TULSHE_JSON_FORMAT_REGISTRY_FILE`; merge retained definitions deliberately.
2. Use a fresh bounded operator namespace for genuine GPU 0 native probes and
   exact pinned-template tokenization. Keep the base model, release, checkpoint,
   tokenizer, template, image, upstream source and runtime settings bound to the
   actual installed Qwen3.5-9B/vLLM profile. Keep thinking and prefix reuse disabled.
   Record measured usage and original completion/cleanup evidence before making
   qualification metadata. Registration and test fixtures alone are insufficient.
3. Bind both exact schema digests in the native parser allowlist. Each preset
   needs its own independently supported `fixed_json_profiles[preset_id]`
   record with current pins, parser-profile digest, runtime-settings digest,
   exact tokenizer protocol/policy and genuine evidence digest. A changed shared
   parser digest affects dependent format/tool bindings; do not copy old
   qualification flags onto changed hashes. Independently verify retained
   enabled dependencies or leave unsupported ones unavailable.
4. Give the actual tokenizer process the same registered-format file and full
   current configuration via `--fixed-json-config`. The file must satisfy its
   owner-private regular-file checks. `/tokenize/fixed-json` checks the exact
   full request and accepted output profile; the app verifies request/profile
   hashes, token IDs/count/context and native usage. An API-only environment
   change does not update the tokenizer process.
5. Roll out the reviewed runtime/configuration environment only after ordinary
   active-work drain and source/current-authority checks. The schema endpoint
   and new admission require both current native format profiles before any
   preview spend. New immutable parents freeze
   `private_video_preview_decision_profiles` with the two preset/schema/policy
   IDs and full output-profile digests. Rechecks stop changed authority; no
   plaintext fallback or descriptor injection is accepted.
6. Recheck the actual application path after activation. Each selected job
   requires its original accepted native profile and published structured
   result. `output_text`, `result.text` and canonical
   `result.structured_output.value` must agree. Preserve every model verdict,
   deterministic failure, missing result and original custody state.

## Refresh planner inventory

`TULSHE_TEXT_RUNTIME_FILE` is part of the installed planner identity. After
changing its path, use the supported inventory writer under the actual managed
operator environment. Choose a fresh filename under the application's
`.data/model-preparation` directory; the writer refuses an existing destination.
For an installation at `/raid/arup/tulshe`, the command shape is:

```bash
cd /raid/arup/tulshe
TULSHE_MODEL_PREPARATION_OPERATOR=1 \
  .venv/bin/python tools/model-preparation.py \
  --write-inventory /raid/arup/tulshe/.data/model-preparation/inventory-stage-formats-NEW.json \
  --allow-unavailable-optional
```

Replace `NEW` with a unique operator-selected suffix. Use the supported writer
to inspect installed metadata and publish the new immutable inventory; do not
hand-edit an old inventory to bypass source/path checks. The optional-unavailable
flag permits an honest unavailable optional entry, not qualification or model
activation. The observed December 21 refresh preserved the same 12 registered
profiles and started no model. Review the new snapshot, configure the managed
services to use it, and refresh the private source/policy pins before new work.

See [cold model preparation](../dev/cold-model-preparation.md) and
[custom comparisons](../dev/ltx-custom-video-comparisons.md) for the remaining
workspace, source, session, safety, credit, retention and GPU custody gates.
