# Video prompt guidance and duration controls — December 12, 2026

The Videos composer checks each fresh prompt before model loading, quoting or
generation. A brief needs a visible subject/setting and an action, motion or
explicit still-scene request. A selected reference image can supply the visual
subject. Camera, lighting and style details are optional.

When details are missing, the composer preserves the original text and opens
**Video prompt guidance** with guidelines, labelled proposed additions and an
editable **Suggested video prompt**. **Approve and create** explicitly applies
the current edit and checks it again before normal creation. **Edit original
prompt** returns keyboard focus to the original field. Editing a suggestion
alone starts no work. Unfilled subject placeholders, blank proposals and
over-limit proposals cannot be approved. The proposal counter and approval
check use the selected model’s published input limit (2,000 characters for
these native video profiles), within the shared transport envelope.

Duration now has a horizontal slider, decrease/increase buttons and an editable
**Duration (seconds)** field. Current LTX2.5/Wan2.2 profiles support every whole
second from **1 to 30**. Invalid/empty/fractional/out-of-range values remain
visible and block creation instead of silently using an older duration.
Model-specific sparse duration lists retain only their supported values.

## API and recovery boundaries

Authenticated `POST /v1/video-prompts/analyze` returns the versioned guidance
contract in a read-only transaction. It does not prepare a model, refresh a
plan, moderate or reserve credits, create a project/quote/job, or make a model
call. New video quotes independently enforce the same check and return
`422 video_prompt_needs_detail` with editable guidance when necessary.
Unexpired accepted quotes (including ready quotes awaiting confirmation) and
uncertain admission recovery retain their original input and idempotency key; the new policy does not rewrite them.

Approval is bound to the current user/workspace, model, prompt, sources,
duration and draft revision. Changed or stale analysis/approval cannot create
work for an earlier draft. Duration edits retain the proposal for further
editing but invalidate its earlier approval. Sufficient analysis can be reused
only for the unchanged draft while its original automatic cold preparation
finishes. Valid prompts still use one **Create**, with automatic loading when
needed and no separate video **Prepare model** step.

The check uses explainable deterministic language cues, not a semantic model
or a quality oracle. Short valid prompts and several scripts are covered by
shared test vectors; this does not establish complete vocabulary/language,
negation or artistic-intent understanding. Proposed additions are optional
defaults for explicit human acceptance. Safety, rights, source access and
model limits remain enforced by normal quote/admission validation.

## Verification

Implementation commits: `70627010f10d3f6717284d1a81044b75b67e409b` and
`e3a5a4757a9797a24661cf318b1e29ad5ebb6962` (final source).
The [sanitized summary](../../artifacts/verification/video-prompt-guard-20261212/summary.json)
and [source map](../../artifacts/verification/video-prompt-guard-20261212/source-map.json)
bind the final public source and private receipts.

- 233 backend CPU/read-only ASGI checks passed, including enforcement before
  resource validation, accepted-quote preservation, authentication and contract
  parity. These checks use fixtures; they are not native model runs.
- All 1,020 web unit tests passed. TypeScript and the production build passed.
- All 54 owned-browser tests passed: 30 existing Auto/preparation/recovery
  cases and 24 guidance/duration cases. Every foreign HTTP origin is blocked;
  these tests submit no main jobs or GPU work.
- Contract generation/validation passed: 134 schemas, 14 fixtures, 157 snapshots,
  four price vectors and 52 authentic guidance response vectors. Test scopes
  overlap and are not added as distinct feature totals.

The actual ordinary main-web canary completed on physical **A100 4**: a weak
brief created zero preparations, quotes or jobs; an explicit edited approval
ran a second analysis and admitted exactly one 1-second Wan job. The warm model
required no preparation. Its 24-frame, 1280 × 704 silent H.264 output passed
browser playback/download checks and full strict CPU decode. The single charge
was **225 test credits**, leaving **55,745 available and zero held**. All fourteen
quiet checks passed after asynchronous cleanup. The first immediate quiet
observation refused pending cleanup and is retained; no accepted generation
was retried. The final activation observer first refused an incorrect caller
commit before HTTP, then retained a model-list timeout with zero analysis or
generation dispatch. A fresh observer with a 30-second assertion wait passed;
only observation settings changed. The SQL verifier also refused a receipt
with non-private file permissions before connecting; only its mode was
corrected to 0600. Its next read-only verification passed, preserving every
original row. The linked summary records exact bytes, pins and receipts.

The native canary ran at implementation `7062701`. A subsequent bounded review
fix recognizes explicit motion/movement and anti-stop intent, preserves ready
accepted quotes, and applies the published prompt limit to suggestions. Its
final browser/CPU regressions and authenticated read-only main activation
verify those changes and identical analyzer responses for the original native
canary inputs; they do not claim another GPU forward run.

The native source, images, runtime and preparation inventory
retain their exact V4 identities; this UI/API change requires no model rebuild.
Only the two API processes and web process are refreshed; fourteen worker
epochs and all existing native cell identities are preserved.

The earlier [V3 30-second/source matrix](video-prompt-duration-20261212.md) and
[V4 scene-retention canaries](video-scene-coverage-20261212.md) retain their
original denominators. This follow-up does not repeat 30-second generation or
establish output quality, seamless transitions, representative performance,
actual operating costs or production readiness. Both native video profiles
remain `qualified:false`. Independent human/assistive-technology assessment,
authentic vendor/cloud resources, approved training data and fleet acceptance
remain separate from this bounded request and the original 193 requirements.

## Reproduce the CPU and browser checks

Use the repository's locked Python/Node dependencies. From the project root:

```bash
.venv/bin/python -m pytest -q \
  services/api/test_video_prompt_guidance.py services/api/test_prompt_envelope.py \
  services/api/test_story_video.py services/api/test_routing.py \
  contracts/checks/test_registered_json.py contracts/checks/test_image_pair.py \
  contracts/checks/test_progress.py contracts/checks/test_admin_actions.py \
  contracts/checks/test_calculator_tools.py
.venv/bin/python tools/contracts.py --check --validate
cd apps/web
npm test
npm run build
npx playwright test --config=tests/auto-selection.config.ts
```

The owned browser server binds `127.0.0.1:5198` and refuses an existing server.
Actual native web verification requires the private database/runtime, licensed
weights and exact images described in [video setup](video-prompt-duration-setup.md).
Git includes source, generated contracts/SDKs, tests and sanitized evidence;
credentials, database contents, model weights and raw media stay external.
