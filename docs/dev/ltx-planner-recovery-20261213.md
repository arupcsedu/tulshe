# LTX planning and reference-copy recovery — December 13, 2026

Implementation source: `840135421efee961554602aff7736381bec02ae6`.

The supplied long creative request now reaches a six-scene, 30-second proposal
through the web client with a passing critic. Its selected phone photo is a
4032×3024 JPEG with EXIF orientation 6, exceeding the native 2048-pixel source
limit. The app now catches this before chat-turn/planning admission and offers
**Create compatible copy**. This explicit zero-credit operation creates a
correctly oriented 1536×2048 PNG while preserving the original.

Video planning uses the installed 27B BF16 64K profile on physical A100 0,
automatically loaded through the existing controller. WAN/LTX generation stays
on A100 4. The 64K catalog publishes the checkpoint-revision alias required by
its existing identity guard; mismatched revisions still fail admission. Users
need no separate model-preparation action.

Production headings and science-fiction genre wording no longer become false
factual subjects. Actual named people, places, dates and historical events
retain evidence checks. Advisory constraint lists are bounded to 64 strings;
selections exceeding twelve canonical slots or containing paraphrases recover
the complete authoritative request as literal sections. Canonical context
remains at most twelve sections of 400 characters. Malformed fields and
excessive entity/query lists still fail.

Long briefs receive conservative scene character and word budgets. The compiler
omits a repeated constraint only when its exact full text already occurs in the
rendered scene descriptions. The strict 2,000-character renderer limit stays
in force. One bounded repair can shorten an oversized proposal or reconcile a
critic that incorrectly passes open questions. Repair receives prior scenes
and questions as unverified data. A new final critic must pass; unresolved
questions still block approval. The ceiling stays six text calls / 120 credits
per plan, including any explicit edit check, separate from video pricing.

The compatible-copy endpoint accepts ready original PNG/JPEG uploads only;
generated/private-image origins and derivative chains are excluded. It checks
workspace/project/source authority, fully decodes within the existing isolated
codec cell, fits the entire oriented image without cropping, strips metadata,
limits PNG encoder threads, and validates/moderates the result before use.
The new asset is encrypted under the existing policy, cannot outlive its
original, and records an exact parent hash. Parent withdrawal, expiry or scope
change revokes it. Repeated requests recover the same cached copy. Pending or
blocked safety results are visible and never selected for generation. The
wire response uses optional `reference_copy` metadata; generated artifact
manifests and their real job identities retain their original contract.

Native engine source, installed images, weights, runtime configuration,
inventory and database migrations remain unchanged. Reference flags inform
text agents that a source was selected; they do not imply pixel inspection or
an exact-likeness guarantee.

## Verification

- 207 owned PostgreSQL cases passed across chat, privacy, safety, planning,
  loading/recovery and reference copies. All 20 copy cases were repeated after
  the PNG output-encoder limit adjustment and passed. Codec/model/moderation
  responses in these isolated database cases are synthetic.
- 218 protocol/catalog CPU cases passed, including strict revision mismatch
  rejection. The actual retained 2,001-character native proposal recompiles to
  1,978 characters by removing one exact duplicate while retaining every literal.
- 1,120 web unit cases, 32 intercepted chat browser cases, 54 existing browser
  cases, TypeScript and the production build passed.
- Shared contract generation/validation passed: 159 schemas, 14 canonical
  fixtures and 157 shared snapshots. Generated TypeScript, Swift and Kotlin
  models are included.
- The actual original photo passed a real isolated-codec preflight: complete
  1536×2048 RGB PNG, 6,737,171 bytes, with original ciphertext unchanged and no
  asset/job/credit/model mutation. The live copy has the same checksum.

The final ordinary-browser run verified disabled Send and guarded Enter for
the oversized source with zero new turns, plans, loads, quotes or jobs. Copying
then produced a ready compatible PNG without model work. The full supplied
30-second brief with that copy passed three native 27B stages for 60 credits:
six five-second scenes, a 1,620-character compiled prompt, no open questions,
and a passing critic. A separate abbreviated one-second prompt passed three
more stages for 60 credits and was explicitly approved unchanged.

The one-second native LTX render completed on A100 4 with native image
conditioning and generated audio: 768×512, 24 frames at 24fps, H.264/AAC,
158,913 bytes. Browser playback/download integrity and strict full CPU decoding
passed. It was one accepted video job with zero generation retries. Its checksum
is `6921c5716bcd1685d3f7a8129b49373e262168e9bc8ecd05dcba529e8bc5bb8e`.

## Preserved attempts and accounting

Before the final reference-copy run, four blocked 9B plans had eleven completed
text jobs / 220 credits. The zero-stage 27B catalog-identity rejection cost zero.
The first two successful 27B plans cost 120 credits; the subsequent video quote
rejected the oversized original and admitted no video job. Those receipts and
340 credits remain recorded. The initial browser-guard authoring error admitted
only a message/session, with zero planning or generation; later attempts reused
that original message until the deliberate reference-copy test created new
turns.

The copy test has an explicit sealed scope extension: at most 805 campaign
credits, one compatible-copy asset, two final plans, four total new user turns,
and one accepted native video job with no generation retry. The original
baseline remains byte-for-byte unchanged. Earlier test-fixture envelope
failures and the first rejected private CPU codec preflight are retained with
their actual scopes; none is presented as a successful generation.

The final run cost 345 credits (120 planning + 225 video), and the complete
campaign cost **685 credits**. The reconciled wallet has **53,920 available /
0 held**, with no grant or fiat-event changes. All 18 services and 14 invariants
pass. Original rows and transcript prefixes are preserved except the declared
chat LRU/appended-turn changes and exact expired-plan tombstones. No new chat or
project was created. The original 27B profile remains on GPU 0; the original
music profile is restored on GPU 4. Native IDs, images, configuration contents
and unrelated process/stash state are preserved. The verifier normalizes only
Docker's nondeterministic Mounts list ordering, proving the full original hash
by bounded permutation; startup epochs legitimately changed during switching.

## Reproduction and scope

```bash
PYTHONPATH=. .venv/bin/python -m pytest -q services/api/test_video_planning_protocol.py services/api/test_targeted_catalog.py
.venv/bin/python tools/verify-chat-workspace.py --output-dir .data/reference-copy-verification-new
cd apps/web
npm test
npm run build
npx playwright test --config tests/chat.config.ts
npx playwright test --config tests/auto-selection.config.ts
```

The database runner creates and removes its own CPU PostgreSQL resources; it
never uses main or exposes GPUs. Live replay needs the existing privately
provisioned models, source image, credentials and two-A100 inventory. Raw prompts,
images, cookies, runtime secrets and database receipts stay outside Git.

[Sanitized verification summary](../../artifacts/verification/ltx-planner-recovery-20261213/summary.json)
and [source map](../../artifacts/verification/ltx-planner-recovery-20261213/source-map.json)
bind the implementation and evidence. See [licensed LTX setup](ltx25-local-setup.md).
A verified 30-second proposal
and a one-second technical clip are separate checks. This wave does not repeat
a full 30-second render, produce 8K video, establish exact likeness, independently
qualify visual/audio/lip-sync quality, or close the broader original193 and
human/provider/finance/economics/fleet acceptance gates. GitHub CI repair and
hosted-check waits remain skipped.
